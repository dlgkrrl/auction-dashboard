#!/bin/bash
# 14단계(2026-12-03): 12-03 새벽 010 "span#searchea에 항목이 없음" + 043 타임아웃 대응
#   지역 선택을 공용 region_filter.py로: 남은 지역 삭제 → searchea.php 직접 추가(5개 제한) → 서버 목록으로 확인
#   실패 시 사이트 알림 문구를 오류에 넣음
#   되돌리기: cp $LIVE/crawler/myauction.py.bak-20261203 $LIVE/crawler/myauction.py
#             cp $LIVE/crawler/court_results.py.bak-20261203 $LIVE/crawler/court_results.py
#             rm $LIVE/crawler/region_filter.py
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
LIVE=/Volumes/docker/auction-crawler
for f in myauction.py court_results.py; do
  cp -p "$LIVE/crawler/$f" "$LIVE/crawler/$f.bak-20261203"
done
for f in myauction.py court_results.py region_filter.py; do
  cp "$HERE/crawler/$f" "$LIVE/crawler/$f"
done
echo "적용 완료 — 컨테이너는 00:50 자동 시작 때 새 파일로 뜸"
