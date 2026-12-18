"""Record the two approved human overrides (Option A) in outputs/human_overrides.jsonl.

Original AI output in outputs/classified.jsonl is preserved untouched; each override
stores a snapshot of the original it replaces. Re-running is safe: records that already
have an override are skipped, never replaced. No API calls are made.

Usage:  python -m scripts.record_human_overrides
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src import batch_classifier as bc  # noqa: E402

APPROVED_BY = "project owner (Option A approval)"

OVERRIDES = [
    {
        "message_id": "MSG-10018",
        "urgency_tag": "safety_urgent",
        "fix_paths": ["roadside_assistance_towing"],
        "reason": (
            "Brake pedal dropped to the floor while driving. The vehicle may not be safe "
            "to drive, so roadside_assistance_towing is the primary path. The AI output "
            "listed only priority_service_center."
        ),
    },
    {
        "message_id": "MSG-10015",
        "urgency_tag": "routine",
        "fix_paths": ["mobile_service"],
        "reason": (
            "Wiper streaking and grinding complaint with no safety signal. The message is "
            "complete (ends with a sign-off), so the truncation flag was a false positive. "
            "Matches the wiper-grinding precedent MSG-10001 (routine / mobile_service)."
        ),
    },
    {
        "message_id": "MSG-10012",
        "urgency_tag": "safety_urgent",
        "fix_paths": ["roadside_assistance_towing", "priority_service_center"],
        "reason": (
            "Active brake warning light on the dash with the pedal lower than usual when "
            "stopping. The car is not being driven. Same facts as MSG-10045 and MSG-10100, "
            "which are safety_urgent. The AI output (soon) was inconsistent with them."
        ),
    },
]


def main() -> int:
    records = {r["message_id"]: r for r in bc.load_messages(bc.DEFAULT_CSV)}
    store = bc.ResultStore(bc.DEFAULT_OUTPUT_DIR)
    existing = bc.load_overrides(store.override_path)
    for spec in OVERRIDES:
        mid = spec["message_id"]
        if mid in existing:
            print(f"{mid}: override already recorded, skipped")
            continue
        row = bc.record_human_override(
            store,
            records[mid],
            spec["urgency_tag"],
            spec["fix_paths"],
            spec["reason"],
            APPROVED_BY,
        )
        print(f"{mid}: override recorded -> {row['human_override']['urgency_tag']} "
              f"{row['human_override']['fix_paths']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
