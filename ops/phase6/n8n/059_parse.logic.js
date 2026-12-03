// 059 · Dify 응답 → 물건 PATCH 행 (010 'Dify 결과 파싱'과 같은 규칙, 권리분석 칸만 바꿈)
// 입력: 'Dify 재분석' HTTP 응답(항목마다), 짝이 되는 '대상 고르기' 항목(같은 순서)
const targets = $('대상 고르기').all().map((x) => x.json);
const stamp = new Date(Date.now() + 9 * 3600e3).toISOString().slice(5, 16).replace('T', ' ');
const DANGER_KW = ['유치권', '대항력', '법정지상권', '인수', '가처분', '위반건축', '공유'];
const CAUTION_KW = ['임차인', '전세', '점유', '분쟁', '선순위'];
const safeNum = (v) => {
  if (v === undefined || v === null || v === '') return -1;
  const n = Number(String(v).replace(/[^0-9.]/g, ''));
  return isNaN(n) ? -1 : n;
};

// GAP 점수 = 시세 차이(0~70) + 권리(0~20) + 데이터(0~10) — 엔진 V4(010·012·050)와 같은 규칙.
// AI 재분석으로 바뀌는 건 권리 점수뿐이라, 이전 권리 점수를 빼고 새 권리 점수를 더한다(나머지 두 항목은 그대로).
const num = (v) => (v === null || v === undefined || v === '' ? 0 : Number(v) || 0);
const riskPart = (risk, inh) => {
  const r = risk || '주의';
  const n = num(inh);
  return Math.max(0, (r === '안전' ? 20 : r === '주의' ? 10 : 0) - (n > 0 || n === -1 ? 10 : 0));
};
const gradeOf = (g) => (g >= 80 ? 'S' : g >= 65 ? 'A' : g >= 50 ? 'B' : g >= 35 ? 'C' : 'D');
const toEok = (v) => `${(Math.round(v / 1000000) / 100).toFixed(2)}억`;
function regap(prev, risk, inherited, tenantDeposit) {
  if (!prev || prev.gap_score === null || prev.gap_score === undefined || prev.gap_score === '') return {};   // 엔진이 아직 안 돈 물건
  const old = num(prev.gap_score);
  const score = Math.max(0, Math.min(100, old - riskPart(prev.ai_risk, prev.inherited_amount) + riskPart(risk, inherited)));
  const grade = gradeOf(score);
  const out = { gap_score: score, gap_score_grade: grade, gap_calculated_at: new Date().toISOString().replace('T', ' ').substring(0, 19) };
  const text = String(prev.bid_strategy_text || '');
  if (text) {
    // GAP 줄의 등급·점수, 인수금액·임차인 경고 줄을 새 분석에 맞게 바꾼다
    let t = text.replace(/→ [SABCD]급 \d+점/, `→ ${grade}급 ${score}점`)
      .split('\n').filter((l) => !/^⚠️ (인수금액|임차인 보증금)/.test(l)).join('\n').replace(/\n+$/, '\n');
    if (inherited > 0) t += `⚠️ 인수금액 ${toEok(inherited)} — 추천가는 시장 낙찰가 추정이며 인수금액은 별도 부담\n`;
    if (inherited === -1) t += '⚠️ 인수금액 불명 — 실제 부담 추가될 수 있음\n';
    if (tenantDeposit > 0) t += `⚠️ 임차인 보증금 ${toEok(tenantDeposit)} — 대항력 여부 재확인 필요\n`;
    out.bid_strategy_text = t;
  }
  return out;
}

const rows = [];
$input.all().forEach((res, i) => {
  const t = targets[i];
  if (!t) return;
  const j = res.json || {};
  if (j.error || (!j.answer && !j.text && !j.body)) {
    const msg = String((j.error && (j.error.message || j.error)) || '응답 없음').slice(0, 120);
    rows.push({ Id: t.Id, ai_reanalyze_status: `실패 · ${stamp} · Dify 오류: ${msg}` });
    return;
  }
  let raw = j.answer || j.text || j.body || '';
  if (typeof raw === 'string' && raw.includes('data:')) {
    let gathered = '';
    for (const line of raw.split('\n')) {
      const tr = line.trim();
      if (!tr.startsWith('data:')) continue;
      try { const p = JSON.parse(tr.replace(/^data:\s*/, '')); if (p.answer) gathered += p.answer; } catch (_) { /* message_end 등 */ }
    }
    if (gathered) raw = gathered;
  }
  const cleaned = String(raw).replace(/```json\s*/gi, '').replace(/```\s*/g, '').trim();
  let ai, parseOk = false;
  try { ai = JSON.parse(cleaned); parseOk = true; } catch (_) {
    const fd = DANGER_KW.filter((k) => cleaned.includes(k));
    const fc = CAUTION_KW.filter((k) => cleaned.includes(k));
    ai = fd.length ? { risk: '위험', summary: `위험요소: ${fd.join(', ')}`, recommend: '입찰비권고', flags: fd }
      : fc.length ? { risk: '주의', summary: `주의사항: ${fc.join(', ')}`, recommend: '검토필요', flags: fc }
      : { risk: '안전', summary: 'AI 파싱 실패 — 직접 확인 필요', recommend: '수동확인필요', flags: [] };
  }
  const flags = JSON.stringify(ai.pdf_risk_flags || []);
  const risk = ai.risk || '분석실패';
  const inherited = safeNum(ai.inherited_amount);
  const gap = regap(t.prev, risk, inherited, safeNum(ai.tenant_deposit_total));
  rows.push({
    Id: t.Id,
    ai_risk: ai.risk || '분석실패',
    ai_summary: ai.summary || '',
    ai_recommend: ai.recommend || '수동확인필요',
    ai_flags: (ai.flags || []).join(', '),
    tenant_deposit_total: safeNum(ai.tenant_deposit_total),
    senior_lien_total: safeNum(ai.senior_lien_total),
    cancellation_standard: ai.cancellation_standard || '',
    inherited_amount: inherited,
    tenant_count: safeNum(ai.tenant_count),
    pdf_risk_flags: flags,
    docs_risk_flags: flags,
    parsing_status: parseOk ? 'ok' : 'partial',
    ...gap,
    ai_reanalyze_status: `완료 · ${stamp} · ${risk}${parseOk ? '' : ' (JSON 아님, 키워드로 판단)'}${gap.gap_score !== undefined ? ` · GAP ${num(t.prev.gap_score)}→${gap.gap_score}점` : ''}`,
  });
});
return [{ json: { rows } }];
