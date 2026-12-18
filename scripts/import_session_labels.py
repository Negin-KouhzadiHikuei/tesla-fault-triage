"""Import manually written classifications for records that have no successful result yet.

Labels live in outputs/session_labels.jsonl (one JSON object per line):
    {"message_id", "urgency_tag", "fix_paths", "review_required", "review_reason"}

Each label is validated by the same code path as model output (build_validated_record:
Pydantic TriageResult rules, safety-alert and brake/steering guards, truncation and
safety-keyword review flags). Only validated labels are appended to classified.jsonl.
Rejected labels are reported and not written. Existing successes are never rewritten
or duplicated. No network access is made.

Usage:  python -m scripts.import_session_labels [labels_file]
"""

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import batch_classifier as bc  # noqa: E402

MODEL_USED = "claude-haiku-5-5 (Claude Code session, manual label)"
DEFAULT_LABELS = bc.DEFAULT_OUTPUT_DIR / "session_labels.jsonl"
LABEL_KEYS = {"message_id", "urgency_tag", "fix_paths", "review_required", "review_reason"}


def main(argv: list[str]) -> int:
    labels_path = Path(argv[0]) if argv else DEFAULT_LABELS
    records = {r["message_id"]: r for r in bc.load_messages(bc.DEFAULT_CSV)}
    store = bc.ResultStore(bc.DEFAULT_OUTPUT_DIR)
    added, skipped, rejected = 0, 0, []

    seen = set()
    for line_no, line in enumerate(labels_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            label = json.loads(line)
        except json.JSONDecodeError as exc:
            rejected.append((f"line {line_no}", f"not JSON: {exc.msg}"))
            continue
        mid = label.get("message_id")
        if set(label) != LABEL_KEYS:
            rejected.append((mid or f"line {line_no}", f"keys must be exactly {sorted(LABEL_KEYS)}"))
            continue
        if mid in seen:
            rejected.append((mid, "duplicate label in labels file"))
            continue
        seen.add(mid)
        if mid in store.success_ids:
            skipped += 1
            continue
        if mid not in records:
            rejected.append((mid, "unknown message_id"))
            continue
        record = records[mid]
        try:
            bc.check_input_complete(record)
            result = bc.build_validated_record(record, {
                "message_id": mid,
                "urgency_tag": label["urgency_tag"],
                "fix_paths": label["fix_paths"],
                "vehicle_alert_code": record["vehicle_alert_code"],
                "review_required": label["review_required"],
                "review_reason": label["review_reason"],
            })
        except bc.ClassifierError as exc:
            rejected.append((mid, f"{exc.error_type}: {exc}"))
            continue
        row = result.model_dump(mode="json")
        row["primary_fix_path"] = bc.primary_fix_path(result)
        row["model_used"] = MODEL_USED
        row["classified_at"] = bc._now()
        if store.append_success(row):
            added += 1

    print(f"imported={added} already_classified_skipped={skipped} rejected={len(rejected)}")
    for mid, why in rejected:
        print(f"  REJECTED {mid}: {why}")
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
