import asyncio
import threading
import traceback
import os
import logging
from flask import Flask, request, jsonify
from crawler.myauction import crawl_my_auction, CrawlerException
from crawler.myauction_tracker import track_my_auction_results, TrackerException
from crawler.court_results import collect_court_results, to_events, CourtResultsException
from crawler.real_trade import fetch_real_trades
import uuid
import datetime as _dt

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')

# 2026-12-03: 공유 폴더(data/logs)에도 로그를 남긴다 — 하루 한 파일, 최근 7일치만 두고 오래된 파일은 자동 삭제
#   (컨테이너가 00:50~04:00에만 켜져도, 켜질 때 파일 날짜를 보고 지난 날짜 파일을 넘기고 8일째 것을 지운다)
try:
    from logging.handlers import TimedRotatingFileHandler
    os.makedirs('/app/data/logs', exist_ok=True)
    _fh = TimedRotatingFileHandler('/app/data/logs/crawler.log', when='midnight', backupCount=6, encoding='utf-8')
    _fh.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
    logging.getLogger().addHandler(_fh)
except Exception as _e:   # 로그 파일을 못 만들어도 크롤러는 그대로 동작
    logging.warning(f"파일 로그 설정 실패: {_e}")
app = Flask(__name__)

# 크롤링 동시 실행 방지 (대시보드 버튼 + 스케줄 실행이 겹치면 브라우저/메모리 부하가 두 배가 되어 NAS가 멈출 수 있음)
crawl_lock = threading.Lock()

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "ok"})

@app.route('/crawl', methods=['POST'])
def crawl():
    if not crawl_lock.acquire(blocking=False):
        return jsonify({
            "success": False,
            "error": "이미 크롤링이 실행 중입니다. 끝난 뒤 다시 시도하세요."
        }), 429
    try:
        return _crawl()
    finally:
        crawl_lock.release()


def _crawl():
    try:
        data = request.get_json() or {}

        # ── 마이옥션 전용 지역 코드 변환 ──────────────────────────────
        # n8n 검색설정 노드는 국토부 lawdCd(sdCd=48, sggCd=48250 등)를 사용하므로
        # 마이옥션 address1_01/02 value로 변환해야 함
        MY_AUCTION_SD_MAP = {
            "48": "4",   # 경상남도
            "11": "10",  # 서울
            "41": "3",   # 경기
            "28": "12",  # 인천
            "26": "9",   # 부산
            "31": "11",  # 울산
            "27": "7",   # 대구
            "30": "8",   # 대전
            "29": "6",   # 광주
        }
        MY_AUCTION_SGG_MAP = {
            # 김해시 / 양산시 / 거제시 / 진주시 / 밀양시 / 사천시 / 통영시
            "48250": ["168"], "250": ["168"], "김해시": ["168"], "김해": ["168"], "168": ["168"],  # 김해시
            "48330": ["173"], "330": ["173"], "양산시": ["173"], "양산": ["173"], "173": ["173"],  # 양산시
            "48310": ["165"], "310": ["165"], "거제시": ["165"], "거제": ["165"], "165": ["165"],  # 거제시
            "48170": ["177"], "170": ["177"], "진주시": ["177"], "진주": ["177"], "177": ["177"],  # 진주시
            "48270": ["333"], "270": ["333"], "밀양시": ["333"], "밀양": ["333"], "333": ["333"],  # 밀양시
            "48240": ["171"], "240": ["171"], "사천시": ["171"], "사천": ["171"], "171": ["171"],  # 사천시
            "48220": ["180"], "220": ["180"], "통영시": ["180"], "통영": ["180"], "180": ["180"],  # 통영시

            # 창원시 각 구 (마이옥션 실제 코드)
            "48121": ["7957"], "121": ["7957"], "의창구": ["7957"],       # 창원시 의창구
            "48123": ["7947"], "123": ["7947"], "성산구": ["7947"],       # 창원시 성산구
            "48125": ["7949"], "125": ["7949"], "마산합포구": ["7949"],   # 창원시 마산합포구
            "48127": ["7952"], "127": ["7952"], "마산회원구": ["7952"],   # 창원시 마산회원구
            "48129": ["7954"], "129": ["7954"], "진해구": ["7954"],       # 창원시 진해구
            
            # 창원시 전체
            "48120": ["179"], "120": ["179"], "창원시": ["179"], "창원": ["179"], "179": ["179"],
        }

        raw_sdCd  = str(data.get("sdCd",  "48"))
        raw_sggCd = data.get("sggCd", "250")

        sdCd = MY_AUCTION_SD_MAP.get(raw_sdCd, raw_sdCd)

        # 다중 시/군/구 파싱
        sggCd = []
        if isinstance(raw_sggCd, list):
            sgg_inputs = [str(x).strip() for x in raw_sggCd if str(x).strip()]
        else:
            sgg_inputs = [x.strip() for x in str(raw_sggCd).split(",") if x.strip()]

        for item in sgg_inputs:
            if item in MY_AUCTION_SGG_MAP:
                sggCd.extend(MY_AUCTION_SGG_MAP[item])
            elif item:
                # 매핑 실패: 원시 코드를 그냥 넣으면 의도치 않은 지역이 검색될 수 있으므로 무시
                # 새 지역을 추가하려면 MY_AUCTION_SGG_MAP에 코드를 등록하세요
                import logging as _log
                _log.getLogger(__name__).warning(
                    f"SGG 코드 매핑 실패: '{item}' — MY_AUCTION_SGG_MAP에 없음, 무시됨 "
                    f"(새 지역 추가 시 app.py의 MY_AUCTION_SGG_MAP에 등록 필요)"
                )
        # ──────────────────────────────────────────────────────────────

        cortOfcCd = data.get("cortOfcCd", "B000210")
        usage_lcl = data.get("usageLcl",  "건물")
        usage_mcl = data.get("usageMcl",  "주거용건물")
        usage_scl = data.get("usageScl",  "아파트")
        start_date = data.get("termStartDt", "")
        end_date   = data.get("termEndDt",   "")

        # 감정가 상한 (n8n에서 lwsDspslPrcMax로 넘기거나 maxAppraisalAmt으로 넘겨도 수용)
        max_appraisal_amt = data.get("maxAppraisalAmt") or data.get("lwsDspslPrcMax")
        if max_appraisal_amt:
            max_appraisal_amt = int(max_appraisal_amt)

        # 최대 수집 건수 (n8n에서 maxItems / max_items 파라미터 전달 수용)
        max_items = data.get("maxItems") or data.get("max_items")
        if max_items:
            max_items = int(max_items)

        # 6단계(2026-11-17): 지정 물건만 다시 수집 — {"uids": ["1531874", ...]} (최대 20건, 12-03 15→20)
        # 검색·목록·가격·용도·지역 필터를 건너뛰고 상세 페이지의 서류·실거래만 다시 받는다.
        only_uids = [str(u).strip() for u in (data.get("uids") or []) if str(u).strip().isdigit()][:20]
        if only_uids:
            max_appraisal_amt = None
            usage_scl = ""
            max_items = len(only_uids)

        # NocoDB 사전 중복 필터링 설정 (환경변수 기반)
        nocodb_url         = os.environ.get("NOCODB_URL", "http://nocodb_app:8080")
        nocodb_token       = os.environ.get("NOCODB_TOKEN", "")
        nocodb_project_id  = os.environ.get("NOCODB_PROJECT_ID", "pwmyhpb0tu3b4m6")
        nocodb_table_id    = os.environ.get("NOCODB_TABLE_ID", "mfim9xo11ob6gp9")

        results = asyncio.run(
            crawl_my_auction(
                sdCd, sggCd, cortOfcCd,
                start_date, end_date,
                usage_lcl, usage_mcl, usage_scl,
                max_appraisal_amt=max_appraisal_amt,
                max_items=max_items,
                nocodb_url=nocodb_url,
                nocodb_token=nocodb_token,
                nocodb_project_id=nocodb_project_id,
                nocodb_table_id=nocodb_table_id,
                only_uids=only_uids or None,
            )
        )
        
        return jsonify({
            "success": True,
            "count": len(results),
            "data": results
        })

    except CrawlerException as ce:
        tb = traceback.format_exc()
        print(tb)
        return jsonify({
            "success": False,
            "error": str(ce),
            "current_url": ce.current_url,
            "traceback": tb
        }), 500
    except Exception as e:
        tb = traceback.format_exc()
        print(tb)
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": tb
        }), 500

@app.route('/track', methods=['POST'])
def track():
    try:
        data = request.get_json() or {}
        case_nos = data.get("case_nos", [])
        court = data.get("court", "")
        
        if not case_nos or not isinstance(case_nos, list):
            return jsonify({"success": False, "error": "Invalid or missing 'case_nos' list"}), 400

        # NocoDB 종결 사전 스킵용 설정
        nocodb_url         = os.environ.get("NOCODB_URL", "http://nocodb_app:8080")
        nocodb_token       = os.environ.get("NOCODB_TOKEN", "")
        nocodb_project_id  = os.environ.get("NOCODB_PROJECT_ID", "pwmyhpb0tu3b4m6")
        nocodb_table_id    = os.environ.get("NOCODB_TABLE_ID", "mfim9xo11ob6gp9")

        results = asyncio.run(track_my_auction_results(
            case_nos, court,
            nocodb_url=nocodb_url,
            nocodb_token=nocodb_token,
            nocodb_project_id=nocodb_project_id,
            nocodb_table_id=nocodb_table_id,
        ))
        
        return jsonify({
            "success": True,
            "count": len(results),
            "data": results
        })

    except TrackerException as ce:
        tb = traceback.format_exc()
        print(tb)
        return jsonify({
            "success": False,
            "error": str(ce),
            "current_url": ce.current_url,
            "traceback": tb
        }), 500
    except Exception as e:
        tb = traceback.format_exc()
        print(tb)
        return jsonify({
            "success": False,
            "error": str(e),
            "traceback": tb
        }), 500


# ─────────────────────────────────────────────────────────────────────
# 법원 매각결과 표본 수집 (2026-11-13, 2단계) — 작업(job) 방식
# n8n은 POST로 작업을 시작하고 30초 간격으로 GET해서 결과를 받는다 (긴 HTTP 대기 없음).
# crawl_lock을 함께 써서 /crawl(신규 수집)과 동시에 브라우저를 쓰지 않는다.
# ─────────────────────────────────────────────────────────────────────
COURT_JOBS = {}          # job_id → {status, started_at, progress, items/events, error}
COURT_JOB_KEEP = 20      # 오래된 작업 정리

# n8n 검색설정과 같은 국토부 코드 → 마이옥션 코드 (app._crawl의 매핑과 같은 값)
_CR_SD_MAP = {"48": "4", "26": "9", "31": "11"}
_CR_SGG_MAP = {"48120": "179", "48250": "168", "48330": "173", "48121": "7957", "48123": "7947",
               "48125": "7949", "48127": "7952", "48129": "7954", "48310": "165", "48170": "177",
               "48270": "333", "48240": "171", "48220": "180", "48730": "182"}


def _run_court_job(job_id, params):
    job = COURT_JOBS[job_id]
    if not crawl_lock.acquire(timeout=60):
        job.update(status="error", error="다른 크롤링이 실행 중이라 시작하지 못함 (crawl_lock)")
        return
    try:
        sweep = params.get("mode") == "sweep"
        items = asyncio.run(collect_court_results(
            params["sd"], params["sgg"], params["date_from"], params["date_to"],
            statuses=params["statuses"], max_items=params["max_items"], progress=job["progress"],
            sweep=sweep, time_budget=params.get("time_budget")))
        if sweep:   # 유찰 보강: 기일표의 지난 유찰 전부 (오늘 이전)
            yday = (_dt.datetime.utcnow() + _dt.timedelta(hours=9) - _dt.timedelta(days=1)).strftime("%Y-%m-%d")
            job["events"] = to_events(items, "2000-01-01", yday, only=("유찰",))
        else:
            job["events"] = to_events(items, params["date_from"], params["date_to"])
        job["items_count"] = len(items)
        job["status"] = "done"
    except Exception as e:
        logging.getLogger(__name__).error(f"court-results 작업 실패: {e}", exc_info=True)
        job.update(status="error", error=str(e))
    finally:
        crawl_lock.release()
        job["finished_at"] = _dt.datetime.now().isoformat(timespec="seconds")


@app.route('/court-results', methods=['POST'])
def court_results_start():
    data = request.get_json() or {}
    yesterday = (_dt.datetime.utcnow() + _dt.timedelta(hours=9) - _dt.timedelta(days=1)).strftime("%Y-%m-%d")
    mode = data.get("mode") or "daily"
    today = (_dt.datetime.utcnow() + _dt.timedelta(hours=9)).strftime("%Y-%m-%d")
    if mode == "sweep":   # 유찰 보강: 다음 기일이 오늘~60일 뒤인 진행(유찰/재진행) 물건
        date_from = data.get("dateFrom") or today
        date_to = data.get("dateTo") or (_dt.datetime.utcnow() + _dt.timedelta(hours=9, days=60)).strftime("%Y-%m-%d")
    else:
        date_from = data.get("dateFrom") or yesterday
        date_to = data.get("dateTo") or date_from
    sgg_raw = data.get("sggCd", "48120,48250,48330")
    sgg = [_CR_SGG_MAP.get(x.strip()) for x in str(sgg_raw).split(",") if x.strip()]
    if not sgg or None in sgg:
        return jsonify({"success": False, "error": f"지원하지 않는 sggCd: {sgg_raw}"}), 400
    params = {
        "sd": _CR_SD_MAP.get(str(data.get("sdCd", "48")), "4"),
        "sgg": sgg, "date_from": date_from, "date_to": date_to,
        "statuses": data.get("statuses") or ["매각", "유찰"],
        "max_items": int(data.get("maxItems") or 150),
        "mode": mode,
        "time_budget": min(int(data.get("timeBudgetSec") or 12 * 60), 18 * 60),
    }
    for old in sorted(COURT_JOBS, key=lambda k: COURT_JOBS[k]["started_at"])[:-COURT_JOB_KEEP]:
        COURT_JOBS.pop(old, None)
    job_id = uuid.uuid4().hex[:12]
    COURT_JOBS[job_id] = {"status": "running", "params": params, "progress": {},
                          "started_at": _dt.datetime.now().isoformat(timespec="seconds")}
    threading.Thread(target=_run_court_job, args=(job_id, params), daemon=True).start()
    return jsonify({"success": True, "job_id": job_id, "params": params}), 202


@app.route('/court-results/<job_id>', methods=['GET'])
def court_results_status(job_id):
    job = COURT_JOBS.get(job_id)
    if not job:
        return jsonify({"success": False, "error": "작업 없음 (컨테이너 재시작 등)"}), 404
    out = {k: v for k, v in job.items() if k != "events"}
    if job["status"] == "done":
        out["events"] = job.get("events", [])
    return jsonify(out)


# ─────────────────────────────────────────────────────────────────────
# 실거래만 다시 받기 (2026-11-15, 5단계) — court-results 와 같은 작업(job) 방식
# POST /real-trade {"uids": ["1531874", ...]} → 202 {job_id} / GET /real-trade/<job_id> → {status, results}
# ─────────────────────────────────────────────────────────────────────
RT_JOBS = {}

def _run_rt_job(job_id, uids):
    job = RT_JOBS[job_id]
    if not crawl_lock.acquire(timeout=60):
        job.update(status="error", error="다른 크롤링이 실행 중이라 시작하지 못함 (crawl_lock)")
        return
    try:
        job["results"] = asyncio.run(fetch_real_trades(uids, progress=job["progress"]))
        job["status"] = "done"
    except Exception as e:
        logging.getLogger(__name__).error(f"real-trade 작업 실패: {e}", exc_info=True)
        job.update(status="error", error=str(e))
    finally:
        crawl_lock.release()
        job["finished_at"] = _dt.datetime.now().isoformat(timespec="seconds")


@app.route('/real-trade', methods=['POST'])
def real_trade_start():
    data = request.get_json() or {}
    uids = [str(u).strip() for u in (data.get("uids") or []) if str(u).strip().isdigit()][:200]
    if not uids:
        return jsonify({"success": False, "error": "uids(숫자 상세번호 목록)가 필요합니다"}), 400
    for old in sorted(RT_JOBS, key=lambda k: RT_JOBS[k]["started_at"])[:-10]:
        RT_JOBS.pop(old, None)
    job_id = uuid.uuid4().hex[:12]
    RT_JOBS[job_id] = {"status": "running", "count": len(uids), "progress": {},
                       "started_at": _dt.datetime.now().isoformat(timespec="seconds")}
    threading.Thread(target=_run_rt_job, args=(job_id, uids), daemon=True).start()
    return jsonify({"success": True, "job_id": job_id, "count": len(uids)}), 202


@app.route('/real-trade/<job_id>', methods=['GET'])
def real_trade_status(job_id):
    job = RT_JOBS.get(job_id)
    if not job:
        return jsonify({"success": False, "error": "작업 없음 (컨테이너 재시작 등)"}), 404
    return jsonify(job)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5001)
