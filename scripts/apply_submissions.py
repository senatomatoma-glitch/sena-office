#!/usr/bin/env python3
"""반영 스크립트 — 시트 `submissions` 의 status=反映済 행만 팀·공연 데이터에 반영한다.

자동 반영 금지 원칙:
  - 反映済 로 사람이 바꾼 행만 반영한다 (빈칸·新着·非表示 는 절대 반영하지 않는다).
  - 같은 팀 + 같은 날짜의 제보는 한 공연으로 병합한다.
  - 인증(verifications) status=確認済 배지를 팀·공연에 붙인다 (자동 승인 없음).

출력:
  data/idol_events_user.json   제보 유입 공연 일정
  data/teams_user.json         제보·인증으로 만든 팀 마스터 (공식 X·사이트·YouTube 링크)

보통은 sync_board.main() 이 같은 계산을 함께 수행한다. 이 파일은 지정된 두 파일만
따로 다시 만들고 싶을 때 쓰는 얇은 래퍼다:

    python3 scripts/apply_submissions.py            # 시트 읽고 두 파일 갱신
    DRY_RUN=1 python3 scripts/apply_submissions.py  # 파일을 쓰지 않고 결과만 출력
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

import sync_board as sb


def apply_from_workbook(workbook: dict, *, dry: bool = False) -> dict:
    """워크북(탭 값들)에서 反映済 제보만 골라 두 JSON 을 만들고(쓰기 옵션) 통계를 돌려준다."""
    today = datetime.now(sb.JST).date()
    tables = sb.detect_tables(workbook)
    badges_by_handle, badges_by_teamkey, _pending, _verified = sb.build_verifications(
        tables.get("verifications"), today, ko_tab=tables.get("ko_verifications"))
    events_doc, teams_doc, stats = sb.build_user_documents(
        tables.get("submissions"), today=today,
        badges_by_handle=badges_by_handle, badges_by_teamkey=badges_by_teamkey,
        ko_sub_tab=tables.get("ko_submissions"))
    texts = {
        sb.USER_EVENTS_JSON: json.dumps(events_doc, ensure_ascii=False, indent=1) + "\n",
        sb.TEAMS_JSON: json.dumps(teams_doc, ensure_ascii=False, indent=1) + "\n",
    }
    if not dry:
        wrote = [sb.write_if_changed(path, text) for path, text in texts.items()]
    else:
        wrote = [False, False]
    print("APPLY_SUBMISSIONS applied=%d pending=%d hidden=%d skipped=%d events=%d teams=%d merged=%d"
          % (stats["applied"], stats["pending"], stats["hidden"], stats["skipped"],
             stats["events"], stats["teams"], stats["merged_events"]))
    return {"stats": stats, "wrote": wrote}


def main(argv=None) -> int:
    dry = os.environ.get("DRY_RUN", "") == "1"
    sa_raw = os.environ.get("GOOGLE_SA_JSON", "").strip()
    if not sa_raw:
        print("APPLY_SUBMISSIONS skip: GOOGLE_SA_JSON empty")
        return 0
    try:
        sa_info = json.loads(sa_raw)
        sheet_id = os.environ.get("BOARD_SHEET_ID", "").strip() or sb.SHEET_ID_DEFAULT
        token = sb.get_sa_token(sa_info)
        workbook = sb.fetch_workbook(token, sheet_id)
        apply_from_workbook(workbook, dry=dry)
        return 0
    except Exception as exc:  # noqa: BLE001
        print("FAIL %s: %s" % (type(exc).__name__, str(exc)[:240]))
        return 2


if __name__ == "__main__":
    sys.exit(main())
