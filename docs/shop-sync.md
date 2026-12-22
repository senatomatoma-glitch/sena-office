# 오시스테 굿즈·체키 주문 / 공동구매 (`shop` · `groupbuy`)

지하아이돌 팀의 **체키·굿즈 매출을 늘려주는 기능 3종**을 Google Form → Google Sheet → 정적 페이지로
돌리는 파이프라인이다. 크레딧 0(GitHub Actions)으로 갱신된다.

- 주문 페이지: https://senatomatoma-glitch.github.io/sena-office/shop.html
- 공동구매 페이지: https://senatomatoma-glitch.github.io/sena-office/groupbuy.html
- 기계용 데이터: https://senatomatoma-glitch.github.io/sena-office/data/shop.json ·
  https://senatomatoma-glitch.github.io/sena-office/data/groupbuys.json
- 관리 시트(비공개): `오시스테 グッズ・チェキ 注文管理`
  (`1wDhCphZB7uSm-RT_Y4h8aTyJOFNDQBJTdIEe2wf-Rxw`) — 세나님 계정 + 자동 동기화용 서비스 계정 읽기만
- 인증(公式) 원천: `오시스테 掲示板` 시트(`1U5qCv1zxTz3hy5SpIDOfWQAs1CYBNYDLv0Ay11V9ZqM`)의 `verifications` 탭 — **읽기만** 한다

## 구성

| 파일 | 역할 |
| --- | --- |
| `shop.html` | 굿즈·체키 주문 페이지 (주문 폼 링크 · 굿즈 목록 · 최근 주문 현황, KO/JA) |
| `groupbuy.html` | 생일·기념일 공동구매 진행률·정산 내역 (公式 배지 · 입금 안내, KO/JA) |
| `scripts/sync_shop.py` | 시트 탭 → `data/shop.json` · `data/groupbuys.json` 생성 (25분 게이트) |
| `tests/test_sync_shop.py` | 오프라인 단위 테스트(Sheets 접근 없음, `SHOP_SOURCE_JSON` 가짜 탭) |
| `scripts/run_office_sync.py` | 끝의 `_run_shop_sync()` 훅에서 위 스크립트를 호출 |
| `scripts/publish_sync.py` | `OUTPUTS["office"]` 에 `data/shop.json` · `data/groupbuys.json` 추가 |

별도 워크플로 파일은 만들지 않는다(GitHub App 에 `workflows` 권한 없음). 기존 `office-sync.yml`(5분 크론)에
얹어 돌리고, 실제 갱신은 `SHOP_GATE_MINUTES`(기본 25분) 게이트로 제한한다(날씨·Nook 달력·idol-stay 와 같은 구조).

## 시트 탭

| 탭 | 내용 |
| --- | --- |
| `orders` | 체키·굿즈 사전주문(공연장 픽업) 폼 응답. 관리 열 `status`(受付/確定/完了/キャンセル) · `admin_note` |
| `orders_tomohan` | 통판(배송) 체키 폼 응답. 배송지(이름·우편번호·주소·전화)는 이 탭에만. 관리 열 `status` · `発送追跡番号` · `admin_note` |
| `groupbuys` | 생일·기념일 공동구매 등록 폼 응답. 관리 열 `status`(申請/募集中/完了/非表示) · `모인금액` · `team_key` · `admin_note` |
| `order_items` | 팀별 굿즈·체키 목록(팀 제출 → 관리자 입력). `판매=ON` 인 행만 사이트에 표시 |
| `verifications` (掲示板 시트) | 팀 공식 계정 인증. `status=確認済` + `badge=公式` 만 公式 배지로 인정 |

`orders`·`groupbuys` 탭은 Google Forms 응답 시트를 연결한 것이다. 폼 질문을 지우고 다시 만들면
구글 폼이 응답을 **다음 빈 열**에 쓰므로, 관리 열은 폼 응답 열에서 한두 칸 띄워 둔다.
(현재 `orders`: 응답 A~J + L(확인), 관리 N·O / `groupbuys`: 응답 A~H + J(확인), 관리 K~N)

## 상태 값

- 주문 `status`: `受付`(빈칸 기본) → `確定` → `発送済`(통판) → `完了` / `キャンセル`
  - `キャンセル` 행은 공개 JSON 주문 목록에서 빠진다.
- 공동구매 `status`: 빈칸=`申請`(비공개) → `募集中`(게시) / `完了`(정산 내역에 게시) / `非表示`
- 공동구매는 `status=募集中·完了` 이면서 팀 공식 인증(`verifications`: `確認済` + `公式`)이 있어야만 게시한다.
  팀 일치 기준: `team_key` 또는 공식 X 핸들 또는 팀명.

## 공개 정보 범위

공개 JSON(`data/shop.json`)의 주문 레코드에는 **주문번호·종류·팀명·공연일·회장·아이템·수량·금액·수령방법·status·접수시각**만 넣는다.
`data/groupbuys.json`에는 팀·공식 X·기념일·목표액·모인액·진행률·마감일·입금 안내 문구·status 만 넣는다.

- **이름·우편번호·주소·전화번호·SNS 핸들·운영 핸들은 절대 넣지 않는다.**
- 쓰기 전에 `assert_no_private()`가 공개 JSON 문자열 안에 비공개 셀 값이 들어갔는지 검사하고,
  걸리면 파일을 쓰지 않고 실패(rc=2)로 멈춘다.
- `order_items`의 `판매=OFF`(또는 빈칸)·예시 행은 내보내지 않는다.

## 게이트와 실패 처리

- `data/shop.json`의 `generatedAt`이 25분 안이고 스크립트 지문(`inputHash`)이 같으면 `SHOP deferred gate ...`로 건너뛴다.
- 시트를 못 읽거나, 헤더가 빠졌거나, 비공개 값이 새면 `SHOP FAIL ...`을 로그에 남기고 rc=2. (조용히 삼키지 않는다)
- `verifications` 탭을 못 읽으면 `SHOP_WARN verifications unavailable: ...`을 남기고 公式 배지 없이 계속한다(게시되는 공동구매 없음).
- 여기서 실패해도 사무실 동기화(Office)는 막지 않는다(`run_office_sync.py` 끝 훅).

## 로컬 검증

```bash
# 단위 테스트
python3 -m unittest tests.test_sync_shop -v

# 라이브 시트 값을 gog로 덤프해 미리보기(비밀값 없이)
SHOP_SOURCE_JSON=work/shop/live_dump.json DRY_RUN=1 python3 scripts/sync_shop.py

# 실제 파일 생성(게이트 무시)
SHOP_SOURCE_JSON=work/shop/live_dump.json SHOP_GATE_MINUTES=0 python3 scripts/sync_shop.py
```

GitHub Actions 에서는 `GOOGLE_SA_JSON`(office-viewer 서비스 계정)으로 비공개 시트를 읽는다.

## 폼 URL

**JA (일본어 폼)**
- 체키·굿즈 사전주문(공연장 픽업): https://docs.google.com/forms/d/e/1FAIpQLSc9v1S_ISJYsSgstO86ewlGp8vPTCWQ5bZKMYDiH95XYS23Jw/viewform
- 통판 체키(배송): https://docs.google.com/forms/d/e/1FAIpQLSchj7xxcTorhv-O6_3hhf-BUbFWIzAiatUZscU3SdcFOy8pyQ/viewform
- 생일·기념일 공동구매 등록: https://docs.google.com/forms/d/e/1FAIpQLSc060egEL48x_vUPeCA8OPN5cinfUkR3KKy1kF358yXsZ4xkg/viewform

**KO (한국어 폼)** — 사이트 KO 모드에서 열린다. 응답은 `ko_orders` · `ko_orders_tomohan` · `ko_groupbuys` 탭에 쌓이고 sync_shop 이 JA 탭과 함께 읽는다.
- 체키·굿즈 사전주문(공연장 픽업): https://docs.google.com/forms/d/e/1FAIpQLSebepHCIhuF-L5SAtV3hD1jBQMmhU32fx7Ke5dSxFIaYBLHNw/viewform
- 통판 체키(배송): https://docs.google.com/forms/d/e/1FAIpQLSdTMQi7WzYly5nVEdcpqG8_9Xb_K716IHeiB7EZbV6YrUGRfw/viewform
- 생일·기념일 공동구매 등록: https://docs.google.com/forms/d/e/1FAIpQLSfy32gshQ6agC2DHkgBNR2NnU6uB0raAaqvZjOzmnc8hkdFog/viewform

