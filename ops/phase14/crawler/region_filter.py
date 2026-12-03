"""
마이옥션 검색 페이지 지역(시/군/구) 선택 — 010(myauction.py)·043(court_results.py) 공용 (14단계, 2026-12-03)

12-03 새벽 010이 "span#searchea에 항목이 없음"으로 멈춤. 확인한 것:
  - 마이옥션 지역 목록은 서버 세션에 저장되고, 추가는 /auction/searchea.php 응답("success|..." 또는 "No|메시지")
  - "No|소재지 추가는 5개까지만 할 수 있습니다." — 5개 제한이 있음
  - 실패하면 사이트가 alert만 띄우고(크롤러는 자동 확인) 목록 칸이 비어 있어, 왜 실패했는지 로그에 안 남았음
  - 비어 있는 <div id="plus__wrap">도 children 1개로 세어져, 기존 검사는 실패를 성공으로 볼 수 있었음
그래서:
  1) 시작 전에 서버에 남은 지역을 지움 (회원 세션에 남아 5개 제한에 걸리는 경우 대비)
  2) 5개 넘으면 창원 전체(179)가 있을 때 창원 구 코드를 빼고, 그래도 넘으면 앞 5개만
  3) 추가 뒤 고정 0.8초 대신 서버 목록에 들어갔는지 최대 6초 확인
  4) 실패하면 사이트 alert 문구와 서버 응답을 오류 메시지에 그대로 넣음
"""
import asyncio
import logging

logger = logging.getLogger(__name__)

MAX_REGIONS = 5
CHANGWON_ALL = "179"
CHANGWON_GU = {"7957", "7947", "7949", "7952", "7954"}

_JS_POST = """async (body) => {
    const r = await fetch('/auction/searchea.php', {method: 'POST',
        headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=utf-8'}, body});
    return (await r.text()).trim();
}"""


def fit_codes(codes):
    """중복 제거 + 5개 제한에 맞추기"""
    codes = list(dict.fromkeys(str(c).strip() for c in codes if str(c).strip()))
    if len(codes) > MAX_REGIONS and CHANGWON_ALL in codes:
        codes = [c for c in codes if c not in CHANGWON_GU]
    if len(codes) > MAX_REGIONS:
        logger.warning(f"지역 {len(codes)}개 — 마이옥션은 5개까지라 앞 5개만 씀: 빠짐 {codes[MAX_REGIONS:]}")
        codes = codes[:MAX_REGIONS]
    return codes


async def _server_list(page):
    """서버에 저장된 지역 목록 ['4 179_경남 창원시', ...]"""
    try:
        txt = await page.evaluate(_JS_POST, "bbsdata=ok")
    except Exception as e:
        return None, f"목록 조회 실패: {e}"
    parts = txt.split("|")
    if parts[0] != "success":
        return None, txt[:200]
    return [p for p in parts[1:] if p.strip()], txt[:200]


def _has_code(entries, code):
    # 항목 형식: "4 179_경남 창원시" / "4 179 1234_..." → 두 번째 칸이 시/군/구 코드
    for e in entries or []:
        head = e.split("_", 1)[0].split()
        if len(head) >= 2 and head[1] == code:
            return True
    return False


async def apply_regions(page, sd_code, codes, err_cls=Exception):
    """search.php가 열린 상태에서 호출. 성공한 코드 목록을 돌려줌. 하나도 못 넣으면 err_cls로 중단."""
    dialogs = []

    def _on_dialog(d):
        dialogs.append(d.message)
    page.on("dialog", _on_dialog)   # 확인(accept)은 기존 핸들러가 함 — 여기서는 문구만 기록
    try:
        codes = fit_codes(codes)

        # 1) 남은 지역 지우기
        entries, raw = await _server_list(page)
        if entries:
            logger.info(f"서버에 남은 지역 {len(entries)}개 삭제: {entries}")
            for e in entries:
                try:
                    await page.evaluate(_JS_POST, "mode=strdel&bbsdata=" + _enc(e))
                except Exception as ex:
                    logger.warning(f"남은 지역 삭제 실패 ({e}): {ex}")

        # 2) 시/도 (화면용 — 실패해도 진행. 실제 추가는 아래 직접 요청)
        try:
            await page.locator('select[name="address1_01"]').select_option(value=str(sd_code), timeout=5000)
        except Exception as ex:
            logger.warning(f"시/도 셀렉트 선택 실패 (무시하고 진행): {ex}")

        # 3) 시/군/구 하나씩 추가 — '추가' 버튼이 부르는 searchea.php를 직접 호출
        #    (시/군/구 드롭다운이 늦게/안 채워져도 막히지 않음. 043의 30초 타임아웃 원인 후보)
        added = []
        for code in codes:
            ok = False
            for attempt in range(3):
                try:
                    resp = await page.evaluate(
                        _JS_POST,
                        f"address1_01={sd_code}&address1_02={code}&address1_03=&bbsdata=&pagename=%2Fauction%2Fsearch.php")
                    if resp.startswith("No|"):
                        dialogs.append(resp[3:])
                except Exception as ex:
                    logger.warning(f"지역 추가 요청 실패 code={code} 시도{attempt + 1}: {ex}")
                    await asyncio.sleep(2)
                    continue
                for _ in range(6):           # 최대 3초

                    await asyncio.sleep(0.5)
                    entries, raw = await _server_list(page)
                    if _has_code(entries, code):
                        ok = True
                        break
                if ok:
                    break
                logger.warning(f"지역 추가 미반영 code={code} 시도{attempt + 1} / 서버 응답: {raw} / 알림: {dialogs[-3:]}")
            if ok:
                added.append(code)
                logger.info(f"시/군/구 추가 완료: code={code}")

        # 4) 화면 목록 갱신 (검색 폼은 #searchea 안의 addrfor[] hidden input으로 지역을 보냄)
        try:
            await page.evaluate("() => { if (typeof selchea === 'function') selchea('ok'); }")
        except Exception:
            pass
        n_inputs = 0
        for _ in range(10):
            await asyncio.sleep(0.5)
            n_inputs = await page.evaluate(
                "() => document.querySelectorAll('#searchea input[name=\"addrfor[]\"]').length")
            if n_inputs >= len(added) and n_inputs > 0:
                break

        if not added or n_inputs == 0:
            entries, raw = await _server_list(page)
            raise err_cls(
                f"지역 필터 설정 실패: 지역이 하나도 안 들어감 (요청 {codes}, 화면 {n_inputs}개) "
                f"— 사이트 알림: {dialogs[-3:] or '없음'} / 서버 응답: {raw}"
            )
        if len(added) < len(codes):
            logger.warning(f"일부 지역만 적용: {added} / 요청 {codes} / 알림: {dialogs[-3:]}")
        logger.info(f"지역 필터 적용: {added} (화면 {n_inputs}개)")
        return added
    finally:
        page.remove_listener("dialog", _on_dialog)


def _enc(s):
    from urllib.parse import quote
    return quote(s, safe="")
