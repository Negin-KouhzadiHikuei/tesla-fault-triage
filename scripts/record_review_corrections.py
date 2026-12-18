"""Record the approved review-flag corrections in outputs/review_corrections.jsonl.

Changes review_required / review_reason only. Urgency tags and fix paths are not changed.
The original AI output and any human override are kept untouched; each correction stores
a snapshot of the review fields it replaces. Re-running skips existing corrections.
No API calls are made.

Usage:  python -m scripts.record_review_corrections
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import batch_classifier as bc  # noqa: E402

APPROVED_BY = "project owner (review decisions approval)"

CORRECTIONS = [
    {
        "message_id": "MSG-10024",
        "review_required": False,
        "review_reason": None,
        "reason": (
            "Message is complete (it ends with a sign-off after a comma). The stored truncation "
            "flag came from an earlier version of the check and is incorrect. The brake warning "
            "with a soft, long pedal is already classified safety_urgent, so no severity "
            "ambiguity remains."
        ),
    },
    {
        "message_id": "MSG-10149",
        "review_required": False,
        "review_reason": None,
        "reason": (
            "Message is complete. The stored truncation flag came from an earlier version of the "
            "check and is incorrect. The pedal sinks at lights with no warning light; classified "
            "soon, consistent with MSG-10002 and MSG-10050, which carry no review flag."
        ),
    },
    {
        "message_id": "MSG-10091",
        "review_required": True,
        "review_reason": (
            "Steering pulls to the right during braking; severity and potential safety "
            "implications require human review."
        ),
        "reason": (
            "Replaces the stale truncation reason, which came from an earlier version of the "
            "check. The message is complete. Severity review is still required."
        ),
    },
]


def main() -> int:
    records = {r["message_id"]: r for r in bc.load_messages(bc.DEFAULT_CSV)}
    store = bc.ResultStore(bc.DEFAULT_OUTPUT_DIR)
    existing = bc.load_review_corrections(store.review_correction_path)
    for spec in CORRECTIONS:
        mid = spec["message_id"]
        if mid in existing:
            print(f"{mid}: review correction already recorded, skipped")
            continue
        row = bc.record_review_correction(
            store,
            records[mid],
            spec["review_required"],
            spec["review_reason"],
            spec["reason"],
            APPROVED_BY,
        )
        print(f"{mid}: review correction recorded -> review_required="
              f"{row['review_correction']['review_required']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
