# 사업부별 매출 변동 알림 (ntfy · iPhone)

`scripts/run_office_sync.py`가 5분 동기화(`office-sync.yml`) 안에서 사무실 탭 **💰 사업부별 매출** 카드가 쓰는 네 사업부 당월 숫자를 이전 기록과 비교하고, 바뀐 사업부만 ntfy 토픽(`NTFY_TOPIC`, 기본 `sena-office-9283`)으로 iPhone 푸시 1건을 보낸다. 클릭하면 대시보드(`https://senatomatoma-glitch.github.io/sena-office/`)가 열린다. 새 워크플로·예약 액션·크레딧은 쓰지 않는다.

## 값의 정본 (index.html `renderBizSummary()`와 같은 식)

| 사업부 | 값 | 기간 키(`period`) | 확인 불가(`ok:false`) 조건 |
|---|---|---|---|
| 부동산 | `real_estate.cur_block.revenue` (이번 달 매출 입력분, 0이면 집계 전) | `cur_block.month` 예 `26/12` | `cur_block` 없음·revenue ≤ 0 |
| 숙박 | `airbnb_board.months` 중 `role == "당월"` 의 `total` (공식 수입, `has_rev` 필요) | 월 키 예 `2026-12` | 당월 행 없음·`has_rev` 아님 |
| 청소 | 정산월(전월 25일~당월 24일) **확정** 매출 = `cleaning_revenue.days`(`s`+`f`+`o`) + `cleaning_pay.transport.a`, 오늘(`payload.today`)까지 · `mint-ux.js cleanRevenue()` 식 그대로 | `YYYY-MM-25~YYYY-MM-24` | `cleaning_revenue` 실패·이 기간 청구 0건(`has:false`) |
| 개호 | 이번 달 입금 기준 利用月 매출 = `homecare_board.deposit_basis`(month가 이번 달일 때) 또는 `deposit.date`가 이번 달인 달, 없으면 3개월 전 利用月 → 최신. 실입금(`deposit.amount`) 있으면 그 값, 없으면 `benefit` · `hcBizDepositBasis()` 식 그대로 | 利用月 키 예 `2026/09` | `homecare_board.ok` 거짓·값 없음 |

값은 원 단위 정수로 반올림(JavaScript `Math.round`와 같음)해 비교한다.

## 상태 파일 `data/revenue_state.json`

동기화 결과와 함께 `publish_sync.py`의 office 출력 목록에 들어가 커밋된다. 나중에 대시보드·다른 알림에서 그대로 읽을 수 있다.

```json
{
  "version": 1,
  "updated": "2026-12-16T16:30:00+09:00",
  "businesses": {
    "부동산": {"ok": true, "value": 2431350, "period": "26/12", "label": "12월 · 24건"},
    "숙박":   {"ok": true, "value": 1113540, "period": "2026-12", "label": "2026-12 · 공식 수입"},
    "청소":   {"ok": true, "value": 780920, "period": "2026-11-25~2026-12-24", "label": "2026년 12월 (11/25 ~ 12/24) · 확정"},
    "개호":   {"ok": true, "value": 1561442, "period": "2026/09", "label": "2026/09 利用月 · 실입금 · 10건"}
  }
}
```

- `businesses.<사업부>`는 **마지막으로 신뢰할 수 있었던 기준값**이다. 시트 실패로 확인 불가가 되면 `ok:false`와 `error`만 붙고 `value`·`period`는 유지된다.
- 내용이 그대로면 파일을 다시 쓰지 않는다(`updated`도 안 바뀜 → NO_CHANGES 커밋 없음). 바뀔 때만 원자적으로 교체한다.
- `updated`는 상태 파일을 마지막으로 바꾼 시각(JST ISO 8601)이다.

## 알림이 오는 조건 / 안 오는 조건

**온다**
- `ok:true`였던 사업부의 값이 **같은 기간** 안에서 이전 기준값과 다를 때(오르면 `▲ +¥…`, 내리면 `▼ -¥…`, 현재 누적값 `→ ¥…` 포함).
- 한 회차에 여러 사업부가 바뀌면 푸시 1건으로 묶는다. 제목은 `📈/📉/📊 사업부 매출 변동`.
- 푸시 전달에 성공해야 상태 파일의 기준값을 새 값으로 올린다. 전달 실패 시 기준값을 되돌려 두고 다음 동기화에서 다시 시도한다.

**안 온다 (조용)**
- 변동이 없을 때(같은 값이 반복될 때 재발송 없음).
- 첫 실행(기준값 기록만) · 사업부 행이 새로 생김.
- 정산월/이용월/당월 키가 바뀌었을 때: 달이 넘어가서 숫자가 리셋되는 것은 매출 변동이 아니므로 새 기준값만 기록한다.
- 시트 실패·집계 전(`ok:false`, 예: 개호 `ok:false`, 부동산 0/빈 값): `-¥1,363,623` 같은 가짜 하락을 만들지 않는다. 기존 완료·결정 필요 알림과 source_health 경고 규칙을 따른다.
- 실패 상태에서 기준값과 **같은 값**으로 복구됐을 때. 기준값과 다른 값으로 복구되면 실제 변동으로 알린다.

## 배포 확인

- `publish_sync.py` `OUTPUTS["office"]`에 `data/revenue_state.json` 포함.
- 라이브 1회: `gh workflow run office-sync.yml -R senatomatoma-glitch/sena-office` → `OFFICE_CHECK` 결과와 상태 파일 갱신 확인.
- 테스트: `python3 -m unittest tests.test_revenue_alerts -v`
