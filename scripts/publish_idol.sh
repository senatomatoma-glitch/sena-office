#!/usr/bin/env bash
# 오시스테(推しステ) — 미니앱 正본 → 미니앱 배포 + 웹(idol-stay.html) 갱신을 한 번에.
# 사용법:  bash work/publish_idol.sh ["커밋 메시지"]
# 하는 일:
#   1) mini-app-src/idol-stay/index.html 을 저장소 정본(miniapp/idol-stay/index.html)으로 복사
#   2) 미니앱 소스의 일정 JSON(idol-events-data)·공용 CSS·필터 HTML을 웹 입력으로 동기화 (scripts/idol_from_miniapp.py)
#   3) scripts/sync_idol_stay.py 로 웹(idol-stay.html·data/*.json) 생성
#   4) sena-office 커밋·푸시 (GitHub Actions 가 테스트·배포 실행)
#   5) mini-app update 로 미니앱 배포 (seen 토큰 자동 조회)
set -euo pipefail
WS="${WS:-/workspace}"
SRC="$WS/mini-app-src/idol-stay/index.html"
REPO="$WS/sena-office"
APP_ID="2be5f46b-5f0c-4b45-b65b-da1388f9cad7"
MSG="${1:-idol-stay: 미니앱 소스에서 웹 자동 갱신}"

mkdir -p "$REPO/miniapp/idol-stay"
cp "$SRC" "$REPO/miniapp/idol-stay/index.html"
cp "$WS/mini-app-src/idol-stay/oshiste-mark.png" "$REPO/miniapp/idol-stay/oshiste-mark.png"

python3 "$REPO/scripts/idol_from_miniapp.py" >/dev/null

cd "$REPO"
# GOOGLE_SA_JSON(비공개 ics 시트 자격증명)이 없는 로컬 수동 배포에서는
# sync_idol_stay 가 csv 모드로 떨어져 라이브 ics 기반 빈방(open/unknown)을 덮어쓰지 않도록
# 빈방 재계산을 건너뛰고 직전 data/idol_availability.json 을 보존한다.
if [ -n "${GOOGLE_SA_JSON:-}" ]; then
  IDOL_FORCE=1 python3 scripts/sync_idol_stay.py | grep -E "IDOL_STAY |IDOL_TEAMS |IDOL_PORTAL |FAIL" || true
else
  echo "publish_idol: GOOGLE_SA_JSON 없음 → 빈방 재계산 건너뛰고 직전 빈방 JSON 보존(IDOL_PRESERVE_AVAILABILITY=1)"
  IDOL_FORCE=1 IDOL_PRESERVE_AVAILABILITY=1 python3 scripts/sync_idol_stay.py | grep -E "IDOL_STAY |IDOL_AVAIL |IDOL_TEAMS |IDOL_PORTAL |FAIL" || true
fi

git add miniapp data/idol_events.json data/idol_availability.json data/idol_events_auto.json \
        data/idol_portal_events.json data/idol_teams.json data/idol_team_profiles.json \
        data/idol_events_i18n.json scripts/idol_ja_ko.py scripts/idol_ja_ko_dict.gz \
        idol-stay.html config/idol_stay_template.html scripts/sync_idol_stay.py scripts/idol_from_miniapp.py \
        scripts/publish_idol.sh tests/test_miniapp_sync.py tests/test_idol_stay.py \
        assets/oshiste-mark.png assets/oshiste-wordmark.png assets/team-card.js \
        board.html shop.html groupbuy.html legal.html
git commit -m "$MSG" || echo "publish_idol: no web changes to commit"
git pull --rebase --autostash origin main
git push origin main

SEEN=$(mini-app list | python3 -c "import sys,json; t=sys.stdin.read(); d=json.loads(t[t.find('{'):t.rfind('}')+1]); print(next(a['seen'] for a in d['data']['mini_apps'] if a['id']=='$APP_ID'))")
mini-app update "$APP_ID" --file "$SRC" --seen "$SEEN"
echo "publish_idol: done (web pushed + mini-app updated)"
