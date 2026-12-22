# 아이돌 공연 × 숙소 — 빈방 자동 갱신 (`idol-stay`)

`아이돌 공연 × 숙소` 미니앱의 **난바 추천 숙소(누쿠하우스 1~5) 빈방 대조**를 GitHub Actions에서
크레딧 0으로 돌리는 파이썬 파이프라인이다. 결과물은 GitHub Pages 정적 페이지로 배포된다.

- 정적 페이지: https://senatomatoma-glitch.github.io/sena-office/idol-stay.html
- 기계용 데이터: https://senatomatoma-glitch.github.io/sena-office/data/idol_availability.json
- 라이브하우스 자동 수집분: https://senatomatoma-glitch.github.io/sena-office/data/idol_events_auto.json

## 구성

| 파일 | 역할 |
| --- | --- |
| `data/idol_events.json` | 손으로 큐레이션한 공연 일정 원장(공개용) |
| `data/idol_events_auto.json` | 아메무라 라이브하우스(DROP · BEYOND) 공식 달력 자동 수집분 (생성물) |
| `config/idol_stay_template.html` | 페이지 틀. `<!--IDOL_CARDS-->` 자리에 카드가 생성된다 |
| `scripts/sync_idol_stay.py` | 빈방 계산 + 라이브하우스 수집 → JSON 2종 · `idol-stay.html` 생성 |
| `tests/test_idol_stay.py` | 오프라인 단위 테스트(Sheets·iCal 접근 없음) |
| `scripts/run_office_sync.py` | 끝의 `_run_idol_stay_sync()` 훅에서 위 스크립트를 호출 |
| `scripts/publish_sync.py` | `OUTPUTS["office"]` 에 생성물 3개를 더해 기존 게시 단계로 커밋·배포 |

별도 워크플로 파일은 만들지 않는다. GitHub App 에 `workflows` 권한이 없어 `.github/workflows/`를
푸시할 수 없기 때문에(날씨 `fetch_weather.py`·Nook 달력 `sync_blog_calendar.py`와 같은 이유),
기존 `office-sync.yml`(5분 크론 + `workflow_dispatch`) 안에 얹어 돌린다.
갱신 주기는 `IDOL_GATE_MINUTES`(기본 25분) 게이트로 조절한다.

## 동작

1. 게이트: `data/idol_availability.json`의 `generatedAt`이 25분 안이고 입력 지문(`inputHash`)이 그대로면 건너뛴다.
   수동 일정·템플릿·방 설정이 바뀐 경우(`inputHash`가 달라지면) 게이트를 무시하고 바로 다시 만든다.
2. 라이브하우스 자동 수집: `https://www.clubdrop.jp/schedule/calendar/{YYYY}/{MM}/` ·
   `https://www.beyond-osaka.jp/schedule/calendar/{YYYY}/{MM}/` 를 이번 달~수동 일정 마지막 달까지 읽는다.
   - `night` 표시 이벤트는 빼고, **지난 날짜**는 뺀다.
   - 수동 일정(지하아이돌)과 같은 날·같은 공연명이면 자동 수집에서 빼고, 같은 날 같은 공연명은 한 번만 남긴다.
   - 실패(타임아웃·구조 변경)하면 직전 `data/idol_events_auto.json`을 그대로 두고 수동 일정만으로 계속 간다.
   - 끄려면 `IDOL_LIVEHOUSE=0`.
3. 빈방 계산: 아래 두 출처 중 하나.
4. 쓰기 전에 공개 안전 가드를 돌린다(호실 번호·iCal 흔적 탐지 → 있으면 파일을 쓰지 않고 중단).

## 빈방 출처

1. **ics (기본, `GOOGLE_SA_JSON` 비밀값이 있을 때)**
   비공개 시트 `Nook 달력 ics 설정`의 `ics` 탭에서 리스팅별 iCal 주소를 읽어 직접 받는다.
   `scripts/sync_blog_calendar.py`의 `get_token` · `load_ics_map` · `fetch_ics` · `parse_ics`를 그대로 재사용한다.
   시트 창(3개월) 밖의 3~4월 일정까지 정확하다.
   빈 캘린더(VEVENT 0개)는 장애일 수 있으므로 **두 번 확인**한 뒤에만 받아들인다.
2. **csv (대체, 비밀값이 없을 때 또는 `IDOL_SOURCE=csv`)**
   공개 시트 `Nook 예약가능일`의 gviz CSV(링크 열람 전용)를 읽는다.
   시트 창(이번 달 1일~다다음 달 말일) 밖 날짜는 `unknown`으로 남긴다.

`data/idol_events.json`의 `stay.mode`:

- `fixed` — `stay.checkin` → `stay.checkout` 그대로 사용
- `rolling` — 장기 팝업(1박 연동). 체크인 = `max(오늘, start)`, 일정이 끝나면 마지막 날 1박으로 고정

## 상태 값

| status | 뜻 |
| --- | --- |
| `open` | `freeRooms` 순서대로 빈방. `bookingUrl` = 첫 빈방 예약 링크 |
| `full` | 해당 숙박 모든 밤이 5실 모두 예약 마감 |
| `unknown` | 확인 범위 밖(csv 모드에서 시트 창 밖) |
| `ended` | 일정 종료 |
| `na` | 난바 연계 대상 아님(오사카·`nook` 아님, 예: 도쿄·고베) |

한 방에 리스팅이 둘(달빛 테라스 = 기본 + 두 번째 리스팅)이면, 기본이 막힌 날만 두 번째 리스팅으로 연결한다.

## 공개 안전 규칙

- 출력(JSON·HTML)에는 **공개명(누쿠하우스 1~5)·slug·공개 Airbnb URL만** 쓴다.
- 호실 번호는 공개 저장소 어디에도 두지 않는다. `config/nook_listings.json`에는 `room` 키가 없고,
  스크립트가 비공개 ics 시트 URL 안의 공개 리스팅 ID(`/rooms/<id>`)로 calendar 열쇠를 찾는다
  (`sync_blog_calendar.resolve_calendar_name` · `room_calendar_names`).
- `.ics` 주소는 어디에도 쓰지 않는다(시트에서만 읽는다).
- 쓰기 전에 `public_safety_violations()`가 출력 전체를 검사해 위반이면 파일을 쓰지 않고 멈춘다.

## 페이지 구성 (최신)

- 공연 카드 3·9·16번째 뒤에 **인라인 제휴 스트립**(공항 특급 / 일본 eSIM / 호텔·패스) 3종이 들어간다.
  미니앱의 검증된 Travelpayouts 링크 7종 그대로(`marker=810526`, `sub_id=idol-stay`,
  `rel="sponsored nofollow noopener"`), 스트립마다 제휴 고지 1줄.
- 카테고리·지역(오사카·고베·도쿄·요코하마·나고야·후쿠오카 4개) 필터와 함께 **자동 수집 토글**이 있다
  (`수동 큐레이션만` ↔ `자동 수집 포함`). 자동 수집 카드는 점선 상단·보라 종이로 구분하고,
  공연명에 아이돌 키워드(生誕·対バン·ワンマン·LIVE·FES·SP·GIRLS 등)가 있으면 강조 표시한다.
- `KO ↔ JA` 전환은 스트립 제목·PR·고지·버튼과 배지·본문까지 동작한다. JA 모드는 둥근 일본어 폰트
  (`Hiragino Maru Gothic ProN`).

## 로컬 실행

```bash
# 비밀값 없이(공개 시트 CSV, 3개월 창) 미리보기
IDOL_SOURCE=csv DRY_RUN=1 python3 scripts/sync_idol_stay.py

# 실제 파일 생성(CSV) · 게이트 무시
IDOL_SOURCE=csv IDOL_GATE_MINUTES=0 python3 scripts/sync_idol_stay.py

# 라이브하우스 수집 끄기
IDOL_LIVEHOUSE=0 IDOL_SOURCE=csv DRY_RUN=1 python3 scripts/sync_idol_stay.py

# 단위 테스트
python3 -m unittest tests.test_idol_stay -v
```

## 공연 일정 갱신

`data/idol_events.json`의 `events` 배열을 고친다(추가·수정·삭제). 주요 필드:

- `id`, `cat`(kpop·jidol·chika·oshi), `catLabel`, `region`(osaka·tokyo·kobe·other), `regionLabel`, `nook`
- `artist`, `tour`, `venue`, `start`, `end`, `dateLabel`, `time`, `ticketNote`
- `tipTitle`(있으면 난바 연계 박스), `tip`, `transit`, `overlapNote`
- `stay`: `{mode, checkin, checkout, nights, adults}`
- `searchQuery`(에어비앤비 검색어), `search`(카드 검색용 문자열)

저장해 main에 올리면 다음 `office-sync.yml` 실행(5분 크론 또는 수동)에서 `inputHash`가 달라져
게이트를 건너뛰고 바로 다시 계산된다.
