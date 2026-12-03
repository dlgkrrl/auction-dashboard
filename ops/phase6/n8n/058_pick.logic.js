// 058 · 서류 재수집 대상 고르기 (매일 02:15 — 크롤러·browserless 켜진 00:50~04:00 중 012·043과 010 사이 빈 시간)
// refetch_status: '대기 · …'(대시보드 요청) → 이번에 수집, '수집중 · …'(지난밤에 끝나지 못함) → 실패로 정리
const list = ($input.first().json.list) || [];
const stamp = new Date(Date.now() + 9 * 3600e3).toISOString().slice(5, 16).replace('T', ' ');
const MAX = 20;   // 12-03: 10→20. 보통 1건 10초, OCR 걸리면 1~1.5분 → 20건 최악 30분(browserless 세션 30분) 안, 03:00 010 전에 끝남
const uidOf = (u) => { const m = String(u || '').match(/\/view\/(\d+)|idx=(\d+)/); return m ? (m[1] || m[2]) : ''; };

const marks = [];
const targets = [];
const waiting = list.filter((it) => /^대기/.test(String(it.refetch_status || '')));
for (const it of list) {
  if (/^수집중/.test(String(it.refetch_status || ''))) {
    marks.push({ Id: it.Id, refetch_status: `실패 · ${stamp} · 지난 수집이 끝나지 않음(크롤러 중단 추정) — 다시 요청하세요` });
  }
}
for (const it of waiting) {
  const uid = uidOf(it.court_url);
  if (!uid) { marks.push({ Id: it.Id, refetch_status: `실패 · ${stamp} · 상세번호(court_url) 없음` }); continue; }
  if (targets.length >= MAX) continue;   // 나머지는 '대기' 그대로 → 다음날
  // 메뉴 글자만 들어간 가짜 서류(11-24 이전 크롤러)는 '없음'으로 본다 → 진짜 서류로 바뀌면 '새로 채움'이 되어 AI 재분석이 돈다
  const menuOnly = (v) => { const s = String(v || ''); return s.length < 800 && /본\s*정보는\s*참고용으로/.test(s) && /\nclose\n/.test(s); };
  const has = (v) => !!(v && String(v).trim() && String(v).trim() !== '정보 없음') && !menuOnly(v);
  targets.push({ Id: it.Id, uid, complex_name: it.complex_name, area_m2: it.area_m2,
    had: { doc_spec_text: has(it.doc_spec_text), doc_survey_text: has(it.doc_survey_text), doc_appraisal_text: has(it.doc_appraisal_text),
           doc_registry_text: has(it.doc_registry_text), doc_ledger_text: has(it.doc_ledger_text), real_trade_history: has(it.real_trade_history) } });
  marks.push({ Id: it.Id, refetch_status: `수집중 · ${stamp} 시작` });
}
return [{ json: { marks, targets, uids: targets.map((t) => t.uid), left: Math.max(0, waiting.length - MAX) } }];
