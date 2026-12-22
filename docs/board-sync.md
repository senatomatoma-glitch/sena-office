# 오시스테 掲示板 (`board.html`) — 정가양도·同行·팬 제보·인증 파이프라인

아이돌 공연 × 숙소 `오시스테(推しステ)`의 **팬끼리 표를 정가로 양도·교환하고 같이 갈 사람을 구하는 게시판**과
**팀·공연 제보**, **공식·본인 계정 인증 배지**를 GitHub Actions에서 크레딧 0으로 갱신하는 파이프라인이다.

- 공개 게시판: https://senatomatoma-glitch.github.io/sena-office/board.html
- 게시판 데이터: https://senatomatoma-glitch.github.io/sena-office/data/board.json
- 제보 공연: https://senatomatoma-glitch.github.io/sena-office/data/idol_events_user.json
- 팀 마스터: https://senatomatoma-glitch.github.io/sena-office/data/teams_user.json

## 시트·폼 (senatomatoma@gmail.com)

| 용도 | 스프레드시트 `오시스테 掲示板` 탭 | Google Form |
| --- | --- | --- |
| 게시글 등록 | `posts` | 【오시스테】チケット掲示板 登録 / 티켓 게시판 등록 |
| 팀·공연 제보 | `submissions` | 【오시스테】チーム・公演 情報提供 / 팀·공연 제보 |
| 인증 신청 | `verifications` | 【오시스테】公式・本人アカウント認証 申請 / 인증 신청 |
| 신고·거래완료 | `reports` | 【오시스테】通報・取引完了 / 신고·거래완료 |
| 설정 | `config` | — (`expire_days`·`report_hide_threshold`·각 폼 URL·신고 폼 prefill entry id) |
| 운영 안내 | `guide` | — |

스프레드시트 ID: `1U5qCv1zxTz3hy5SpIDOfWQAs1CYBNYDLv0Ay11V9ZqM`
읽기 전용 서비스 계정 `office-viewer@temporal-ground-460405-a7.iam.gserviceaccount.com` 에 **뷰어**로 공유돼 있다
(공개 링크는 켜지 않는다). 폼 응답은 각 폼의 응답 탭이 이 스프레드시트에 연결돼 있다.

## 파일

| 파일 | 역할 |
| --- | --- |
| `board.html` | 게시판 정적 페이지. `data/board.json`을 읽어 필터·검색·KO↔JA·배지 툴팁을 렌더 |
| `scripts/sync_board.py` | 시트 → `data/board.json` + 제보/팀 JSON. 게시글 검증·만료·통報·배지 매칭 |
| `scripts/apply_submissions.py` | `status=反映済` 제보만 골라 공연 일정·팀 마스터에 반영(중복 병합). 단독 실행도 가능 |
| `tests/test_board.py` · `tests/test_idol_user_events.py` | 오프라인 단위 테스트(시트 접근 없음) |
| `scripts/sync_idol_stay.py` | `data/idol_events_user.json`을 읽어 `idol-stay.html` 카드로 합침(`IDOL_USER_EVENTS=0`으로 끔) |
| `config/idol_stay_template.html` | 「자동 수집 포함」 옆 **「팬 제보 포함」** 토글 · `팬 제보`/`公式`/`本人` 배지 · 게시판 링크 |
| `scripts/publish_sync.py` | `OUTPUTS["office"]` 에 `data/board.json`·`data/idol_events_user.json`·`data/teams_user.json` 추가 |
| `scripts/run_office_sync.py` | 끝의 `_run_board_sync()` 훅에서 `sync_board.main()` 호출 |

별도 워크플로 파일은 만들지 않는다(GitHub App 에 workflows 권한 없음). 기존 `office-sync.yml`(5분 크론 + 수동 dispatch)
안에서 돌고, 게시는 공통 `publish_sync.py office` 단계가 맡는다. `BOARD_GATE_MINUTES`(기본 4분) 게이트로 제한한다.
내용이 그대로면 `generatedAt`을 유지해 불필요한 커밋을 만들지 않는다.

## 게시글 규칙 (등록 단계 · 시트 수식 · 스크립트 3중 차단)

- **정가 이하만**: `定価(円) > 0` 이고 `譲渡価格(円) > 定価` 이면 거부. `無料譲渡` 인데 가격 > 0 이어도 거부
  (チケット不正転売禁止法). 시트 `posts` 의 `check (auto)` 열 수식이 같은 검사를 표시한다.
- **개인정보 금지**: 공연명·회장·좌석·메모에 전화번호·메일주소·URL 이 있으면 거부. 연락 핸들은 공개 SNS
  핸들(`@id`) 또는 X/Instagram URL 만 허용(다른 호스트 URL 거부).
- **14일 자동 만료**(`config.expire_days`): `expiresAt` 지나면 숨김. 카드에 `D-n` 표시.
- **지난 공연 숨김**: 공연일이 오늘보다 전이면 숨김.
- **통報 3건 이상 자동 비표시**(`config.report_hide_threshold`). `reports` 탭의 `取引完了` 은 그 글을 `成立`(closed)로.
- **관리 열**: `posts` 의 `status` 에 `成立` → 成立 표시(기본 숨김, 페이지의 「成立·取引完了も表示」로 표시),
  `非表示`(임의의 비모집 문자열) → 숨김. `admin_note` 는 메모.
- **정렬**: 募集中 → 인증 배지 글 상단 우대 → 공연일 빠른 순 → 최신 글.

## 인증 (verifications) — 자동 승인 금지

1. 인증 신청 폼을 받으면 `status` 빈칸(＝`申請中`)로 줄이 쌓이고, `code` 열 수식이 1회용 코드를 만든다:
   `OSHISTE-` + `base36((row*2654435761 + 971) mod 36^5)` 5자리 (예: 2행 `OSHISTE-SRK8D`).
   `sync_board.py` 의 `verify_code_for_row(row)` 와 같은 값이다. 대기 코드는 `board.html` 「申請中の認証コード」에 표시된다.
2. 신청자가 공식 X 게시물/공식 사이트에 코드를 게재.
3. 운영자(미카·미유)가 게시물 URL을 직접 열어 확인 후 `status=確認済`, `verified_at`(YYYY-MM-DD),
   `method`(예: `X post`), `url`(확인한 게시물 URL)을 적는다. `badge` 종류는 폼 답(公式/本人)을 그대로 쓴다.
4. 게시물이 삭제되면 `status=解除` → 배지가 내려간다.

배지는 `公式`(팀 공식/사무소) · `本人`(멤버 본인) 두 가지. 카드·게시판·팀 목록에 표시하고
툴팁은 "公式 — 공식 X 게시물로 확인됨 (확인일 …)". 배지가 붙은 핸들의 게시글은 목록 상단 정렬 우대(유료 노출 아님).

## 제보 (submissions) — 자동 반영 금지

- 폼 응답은 `status` 빈칸(＝`新着`)으로 쌓인다. 운영자가 확인 후 `status=反映済` 로 바꾸면 그때 반영된다.
  `非表示` 는 제외.
- `apply_submissions.py`(또는 `sync_board.main`)가 反映済 행만 읽어
  ① `data/idol_events_user.json` — 같은 팀(`team_key`) + 같은 날짜 + 비슷한 공연명은 한 공연으로 **병합**
  ② `data/teams_user.json` — 팀 마스터(공식 X·사이트·YouTube·활동 거점) + 인증 배지.
  `出典URL（必須）` 이 http(s) 가 아니면 그 행은 건너뛴다(로그 `BOARD_SUBMISSION skipped`).
- `idol-stay.html` 에서는 `팬 제보` 배지(및 인증 公式/本人 배지)와 출처(공식) 링크가 붙고,
  「팬 제보 포함」 토글로 켜고 끌 수 있다. `board.html` 「チーム·公演 제보」 탭에도 표시된다.

## 로컬 확인

```bash
# 단위 테스트(시트 접근 없음)
python3 -m unittest tests.test_board tests.test_idol_user_events -v

# 시트에 실제로 붙지 않고 렌더만 (제보 0건 상태)
IDOL_LIVEHOUSE=0 IDOL_PORTAL=0 IDOL_SOURCE=csv DRY_RUN=1 IDOL_GATE_MINUTES=0 python3 scripts/sync_idol_stay.py

# 反映済 제보만 두 JSON 으로 따로 반영 (환경변수 GOOGLE_SA_JSON 필요)
python3 scripts/apply_submissions.py
```

## 공개 안전

- `board.json`·`teams_user.json`·`idol_events_user.json` 에 시트의 관리 메모(`admin_note`)나 폼의 연락용 핸들·이메일류는 내보내지 않는다.
- 게시글의 연락처는 공개 SNS 핸들(및 그 링크)만. 자유 텍스트의 전화·메일·URL 은 스크립트가 거부한다.
- `board.html` 은 모든 사용자 입력을 `textContent` 로만 그린다(HTML 주입 없음). 링크는 `http(s)` 만 허용한다.
