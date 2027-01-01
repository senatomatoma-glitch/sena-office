"""Build one-use comparison data for the four Office tabs.

Only digests pass between the read-only source step and the browser. The
publisher keeps the matching revision anchors inside the encrypted payload.
"""
import hashlib
import json
import os
from pathlib import Path
import re


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def queue_proof(rows):
    # Keep this projection independent of the ticket builder. Header and
    # untitled rows are part of the revision, but not displayable tickets.
    header = next((i for i, row in enumerate(rows) if len(row) >= 17
                   and re.sub(r"\s+", "", str(row[5])) == "상태"
                   and re.sub(r"\s+", "", str(row[14])) in {"제목·요청요약", "제목요청요약", "제목"}
                   and re.sub(r"\s+", "", str(row[16])) in {"티켓번호", "티켓"}), None)
    if header is None:
        raise ValueError("QUEUE_PROOF_HEADER")
    tickets = [(row + [""] * 17)[:17] for row in rows[header + 1:]
               if len(row) > 14 and str(row[14]).strip()]
    return {"source": digest(rows), "tickets": digest(tickets)}


PANEL_KEYS = ("opinions", "ceo_briefings", "lounge", "done_total", "done_recent",
              "done_by_owner", "archive_decision_total")


def panel_proof(batch, projection):
    # Stable ordering across Python and JS, including maps keyed by staff.
    panels = [projection[k] for k in PANEL_KEYS]
    canonical = json.dumps(panels, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {"core_source": digest(batch), "panels": hashlib.sha256(canonical.encode()).hexdigest()}


def proof_file():
    return Path(os.environ["RUNNER_TEMP"]) / "office-queue-proof.json"


def prepare_proof():
    """Only the dedicated Sheets step gets the service account key."""
    try:
        from run_office_sync import fetch_ranges, get_google_token, expected_core_projection
        from office_source_audit import CORE_RANGES, normalize_queue_rows
        token = get_google_token(json.loads(os.environ.pop("GOOGLE_SA_JSON")))
        batch = list(fetch_ranges(token, list(CORE_RANGES)))
        # run_office_sync.main()과 같은 정규화를 여기에도 적용해야 지문이 맞는다.
        batch[0], _ = normalize_queue_rows(batch[0])
        projection, _ = expected_core_projection(*batch)
        proof = queue_proof(batch[0])
        proof.update(panel_proof(batch, projection))
        with os.fdopen(os.open(proof_file(), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            json.dump(proof, f)
        print("DEPLOY_QUEUE_SOURCE read")
    except Exception:
        # Never emit a response, URL, credential or business text. Still
        # run the browser, but do not authorize a verification cache marker.
        print("::warning::DEPLOY_QUEUE_SOURCE unavailable")


def take_proof():
    if not os.environ.get("RUNNER_TEMP"):
        return None
    path = proof_file()
    try:
        proof = json.loads(path.read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    finally:
        path.unlink(missing_ok=True)
    if (isinstance(proof, dict) and set(proof) == {"source", "tickets", "core_source", "panels"}
            and all(isinstance(x, str) and re.fullmatch("[0-9a-f]{64}", x) for x in proof.values())):
        return proof
    return None


if __name__ == "__main__":
    prepare_proof()
