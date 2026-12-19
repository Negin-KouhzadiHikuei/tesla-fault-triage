"""Stage 3: deterministic service slot booking.

No LLM is involved. Each message is booked once, in priority order, against
the open slots. Slot data is read as-is and never modified.
"""

import argparse
import csv
from dataclasses import asdict, dataclass, fields
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

from src.models import ALLOWED_FIX_PATHS, FixPath, UrgencyTag


SAME_DAY = date(2026, 11, 16)

DEFAULT_SLOTS_PATH = Path(
    "/home/negin/Downloads/Open Service Slots, Week of 16-21 November 2026.csv"
)
DEFAULT_SUBMISSION_PATH = Path("outputs/submission.csv")
DEFAULT_SCHEDULE_PATH = Path("outputs/service_schedule.csv")

COMPATIBLE_SLOT_TYPES = {
    FixPath.ROADSIDE_ASSISTANCE_TOWING: ("service_center_bay",),
    FixPath.PRIORITY_SERVICE_CENTER: ("service_center_bay",),
    FixPath.MOBILE_SERVICE: ("mobile_service_visit",),
    FixPath.REMOTE_SUPPORT: ("remote_ota_or_diagnostic", "support_callback"),
}

URGENCY_PRIORITY = {
    UrgencyTag.SAFETY_URGENT: 0,
    UrgencyTag.SOON: 1,
    UrgencyTag.ROUTINE: 2,
}


class Slot(BaseModel):
    """One row of the open service slots file, kept as supplied."""

    slot_id: str = Field(min_length=1)
    slot_date: date
    slot_start_time: str = Field(min_length=1)
    duration_minutes: int = Field(gt=0)
    slot_type: str = Field(min_length=1)
    bay_id: str
    technician_id: str
    status: str


@dataclass
class ScheduleRow:
    message_id: str
    urgency_tag: str
    fix_path: str
    booking_status: str  # "booked" or "unassigned"
    slot_id: str = ""
    slot_date: str = ""
    slot_start_time: str = ""
    duration_minutes: str = ""
    slot_type: str = ""
    bay_id: str = ""
    technician_id: str = ""
    exception_flag: str = ""
    exception_reason: str = ""


class BookingState:
    """Tracks which slots are taken and which messages were processed."""

    def __init__(self, slots: list[Slot]):
        # Sorted once: earliest date, then time, then id. Booking takes the first match.
        self.slots = sorted(
            slots, key=lambda s: (s.slot_date, s.slot_start_time, s.slot_id)
        )
        self.booked_slot_ids: set[str] = set()
        self.processed_message_ids: set[str] = set()


def book_message(
    state: BookingState,
    message_id: str,
    urgency_tag: UrgencyTag,
    fix_path: FixPath,
    allow_fallback: bool = False,
) -> ScheduleRow:
    """Book one message. Call once per message, in priority order.

    allow_fallback lets a routine message take any remaining open slot when no
    compatible slot is left. It is ignored for safety_urgent and soon.
    """
    if message_id in state.processed_message_ids:
        raise ValueError(f"{message_id} has already been booked")
    if fix_path not in ALLOWED_FIX_PATHS[urgency_tag]:
        raise ValueError(
            f"{fix_path.value} is not allowed for urgency '{urgency_tag.value}'"
        )
    state.processed_message_ids.add(message_id)

    slot_types = COMPATIBLE_SLOT_TYPES[fix_path]
    base = {
        "message_id": message_id,
        "urgency_tag": urgency_tag.value,
        "fix_path": fix_path.value,
    }

    candidates = [
        s
        for s in state.slots
        if s.status == "open"
        and s.slot_type in slot_types
        and s.slot_id not in state.booked_slot_ids
    ]
    fallback = False
    if not candidates and allow_fallback and urgency_tag == UrgencyTag.ROUTINE:
        candidates = [
            s
            for s in state.slots
            if s.status == "open" and s.slot_id not in state.booked_slot_ids
        ]
        fallback = True
    if not candidates:
        return ScheduleRow(
            **base,
            booking_status="unassigned",
            exception_reason=(
                f"No open slot of type {' or '.join(slot_types)} "
                f"remains for {fix_path.value}"
            ),
        )

    # Candidates are sorted by date, so the first one is the earliest.
    slot = candidates[0]
    exception_flag = ""
    exception_reason = ""
    if urgency_tag == UrgencyTag.SAFETY_URGENT and slot.slot_date != SAME_DAY:
        exception_flag = "same_day_capacity_exception"
        exception_reason = (
            f"No compatible slot left on {SAME_DAY.isoformat()}; "
            f"assigned earliest later compatible slot on {slot.slot_date.isoformat()}"
        )
    if fallback:
        exception_flag = "routine_fallback_slot_type_exception"
        exception_reason = (
            f"Routine message assigned to remaining {slot.slot_type} slot after all "
            f"safety and soon bookings were completed; no compatible "
            f"{' or '.join(slot_types)} slot remained"
        )

    state.booked_slot_ids.add(slot.slot_id)
    return ScheduleRow(
        **base,
        booking_status="booked",
        slot_id=slot.slot_id,
        slot_date=slot.slot_date.isoformat(),
        slot_start_time=slot.slot_start_time,
        duration_minutes=str(slot.duration_minutes),
        slot_type=slot.slot_type,
        bay_id=slot.bay_id,
        technician_id=slot.technician_id,
        exception_flag=exception_flag,
        exception_reason=exception_reason,
    )


def build_schedule(
    slots: list[Slot],
    messages: list[tuple[str, UrgencyTag, FixPath]],
) -> list[ScheduleRow]:
    """Book every message in priority order: safety, then soon, then routine.

    Routine messages come last, so they only use slots left after all safety
    and soon bookings. Only routine messages may use the any-type fallback.
    """
    state = BookingState(slots)
    ordered = sorted(messages, key=lambda m: (URGENCY_PRIORITY[m[1]], m[0]))
    return [
        book_message(
            state,
            message_id,
            urgency,
            fix_path,
            allow_fallback=urgency == UrgencyTag.ROUTINE,
        )
        for message_id, urgency, fix_path in ordered
    ]


def load_slots(path: Path) -> list[Slot]:
    with open(path, newline="", encoding="utf-8") as handle:
        return [Slot(**row) for row in csv.DictReader(handle)]


def load_messages(path: Path) -> list[tuple[str, UrgencyTag, FixPath]]:
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    messages = [
        (row["message_id"], UrgencyTag(row["urgency_tag"]), FixPath(row["fix_path"]))
        for row in rows
    ]
    if len({m[0] for m in messages}) != len(messages):
        raise ValueError("Duplicate message_id in submission file")
    return messages


def write_schedule(rows: list[ScheduleRow], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [f.name for f in fields(ScheduleRow)]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(asdict(row) for row in rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the Stage 3 service schedule.")
    parser.add_argument("--slots", type=Path, default=DEFAULT_SLOTS_PATH)
    parser.add_argument("--submission", type=Path, default=DEFAULT_SUBMISSION_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_SCHEDULE_PATH)
    args = parser.parse_args()

    rows = build_schedule(load_slots(args.slots), load_messages(args.submission))
    write_schedule(rows, args.out)

    booked = sum(r.booking_status == "booked" for r in rows)
    exceptions = sum(r.exception_flag == "same_day_capacity_exception" for r in rows)
    fallbacks = sum(r.exception_flag == "routine_fallback_slot_type_exception" for r in rows)
    unassigned = sum(r.booking_status == "unassigned" for r in rows)
    print(f"Messages: {len(rows)}")
    print(f"Booked: {booked}")
    print(f"Same-day capacity exceptions: {exceptions}")
    print(f"Routine fallback bookings: {fallbacks}")
    print(f"Unassigned: {unassigned}")
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
