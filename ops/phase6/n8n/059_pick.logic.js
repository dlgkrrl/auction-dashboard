// 059 · AI 재분석 대기 물건 → Dify 입력 (한 번에 3건, 10분마다)
// 대시보드 [🤖 AI 권리분석 다시] 또는 058 서류 재수집 뒤 ai_reanalyze_status = '대기 · …'
const list = ($input.first().json.list) || [];
const doc = (v) => (v && String(v).trim() ? String(v) : '정보 없음');
return list
  .filter((it) => /^대기/.test(String(it.ai_reanalyze_status || '')))
  .slice(0, 3)
  .map((it) => ({
    json: {
      Id: it.Id,
      case_no: it.case_no || '',
      // GAP 점수 다시 계산용 이전 값 (결과 파싱에서 권리 점수만 바꿔 끼운다)
      prev: { ai_risk: it.ai_risk, inherited_amount: it.inherited_amount, gap_score: it.gap_score, bid_strategy_text: it.bid_strategy_text },
      inputs: {
        doc_spec_text: doc(it.doc_spec_text),
        doc_survey_text: doc(it.doc_survey_text),
        doc_appraisal_text: doc(it.doc_appraisal_text),
        doc_ledger_text: doc(it.doc_ledger_text),
        doc_registry_text: doc(it.doc_registry_text),
        real_trade_history: doc(it.real_trade_history),
      },
    },
  }));
