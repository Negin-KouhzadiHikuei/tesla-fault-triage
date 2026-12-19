from datetime import date

import pytest

from src.booking import (
    SAME_DAY,
    COMPATIBLE_SLOT_TYPES,
    BookingState,
    Slot,
    book_message,
    build_schedule,
)
from src.models import FixPath, UrgencyTag


def make_slot(slot_id, slot_type="service_center_bay", day=SAME_DAY, time="09:00", status="open"):
    return Slot(
        slot_id=slot_id,
        slot_date=day,
        slot_start_time=time,
        duration_minutes=60,
        slot_type=slot_type,
        bay_id="BAY-01",
        technician_id="TECH-01",
        status=status,
    )


LATER = date(2026, 11, 18)


@pytest.mark.parametrize(
    "fix_path, urgency, slot_type",
    [
        (FixPath.ROADSIDE_ASSISTANCE_TOWING, UrgencyTag.SAFETY_URGENT, "service_center_bay"),
        (FixPath.PRIORITY_SERVICE_CENTER, UrgencyTag.SOON, "service_center_bay"),
        (FixPath.MOBILE_SERVICE, UrgencyTag.ROUTINE, "mobile_service_visit"),
        (FixPath.REMOTE_SUPPORT, UrgencyTag.ROUTINE, "remote_ota_or_diagnostic"),
        (FixPath.REMOTE_SUPPORT, UrgencyTag.ROUTINE, "support_callback"),
    ],
)
def test_booking_uses_compatible_slot_type(fix_path, urgency, slot_type):
    all_types = {"service_center_bay", "mobile_service_visit", "remote_ota_or_diagnostic", "support_callback"}
    decoy_type = sorted(all_types - set(COMPATIBLE_SLOT_TYPES[fix_path]))[0]
    slots = [make_slot("S1", slot_type=decoy_type), make_slot("S2", slot_type=slot_type)]
    row = book_message(BookingState(slots), "MSG-1", urgency, fix_path)

    assert row.booking_status == "booked"
    assert row.slot_id == "S2"
    assert row.slot_type in COMPATIBLE_SLOT_TYPES[fix_path]


def test_incompatible_slots_are_never_used():
    slots = [make_slot("S1", slot_type="service_center_bay")]
    row = book_message(BookingState(slots), "MSG-1", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE)

    assert row.booking_status == "unassigned"
    assert row.slot_id == ""


def test_non_open_slots_are_never_used():
    slots = [make_slot("S1", status="booked")]
    row = book_message(BookingState(slots), "MSG-1", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER)

    assert row.booking_status == "unassigned"


def test_disallowed_fix_path_for_urgency_is_rejected():
    with pytest.raises(ValueError):
        book_message(
            BookingState([make_slot("S1")]),
            "MSG-1",
            UrgencyTag.SAFETY_URGENT,
            FixPath.MOBILE_SERVICE,
        )


def test_safety_is_booked_before_soon_and_routine_for_last_same_day_slot():
    slots = [make_slot("S1")]  # one same-day bay slot, contested by all three
    messages = [
        ("MSG-R", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER),
        ("MSG-Z", UrgencyTag.SAFETY_URGENT, FixPath.PRIORITY_SERVICE_CENTER),
    ]
    rows = {r.message_id: r for r in build_schedule(slots, messages)}

    assert rows["MSG-Z"].booking_status == "booked"
    assert rows["MSG-R"].booking_status == "unassigned"


def test_routine_is_processed_after_soon():
    slots = [make_slot("S1", slot_type="mobile_service_visit")]
    messages = [
        ("MSG-A", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE),
        ("MSG-B", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER),
    ]
    rows = build_schedule(
        slots + [make_slot("S2")], messages
    )

    assert [r.message_id for r in rows] == ["MSG-B", "MSG-A"]


def test_safety_overflow_goes_to_earliest_later_slot_with_flag():
    slots = [make_slot("S1", day=SAME_DAY), make_slot("S2", day=LATER, time="10:00"), make_slot("S3", day=LATER, time="08:00")]
    messages = [
        ("MSG-1", UrgencyTag.SAFETY_URGENT, FixPath.PRIORITY_SERVICE_CENTER),
        ("MSG-2", UrgencyTag.SAFETY_URGENT, FixPath.PRIORITY_SERVICE_CENTER),
    ]
    rows = {r.message_id: r for r in build_schedule(slots, messages)}

    assert rows["MSG-1"].slot_id == "S1"
    assert rows["MSG-1"].exception_flag == ""
    assert rows["MSG-2"].slot_id == "S3"  # earliest later slot (08:00)
    assert rows["MSG-2"].slot_date == LATER.isoformat()
    assert rows["MSG-2"].exception_flag == "same_day_capacity_exception"
    assert rows["MSG-2"].exception_reason != ""


def test_same_slot_is_never_booked_twice():
    slots = [make_slot("S1")]
    messages = [
        ("MSG-1", UrgencyTag.SAFETY_URGENT, FixPath.PRIORITY_SERVICE_CENTER),
        ("MSG-2", UrgencyTag.SAFETY_URGENT, FixPath.ROADSIDE_ASSISTANCE_TOWING),
    ]
    rows = build_schedule(slots, messages)
    booked_ids = [r.slot_id for r in rows if r.booking_status == "booked"]

    assert booked_ids == ["S1"]
    assert len(booked_ids) == len(set(booked_ids))


def test_same_message_cannot_be_booked_twice():
    state = BookingState([make_slot("S1"), make_slot("S2")])
    book_message(state, "MSG-1", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER)

    with pytest.raises(ValueError):
        book_message(state, "MSG-1", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER)


def test_unassigned_message_has_reason():
    row = book_message(BookingState([]), "MSG-1", UrgencyTag.ROUTINE, FixPath.REMOTE_SUPPORT)

    assert row.booking_status == "unassigned"
    assert row.exception_reason.startswith("No open slot")
    assert "remote_support" in row.exception_reason


def test_input_slots_are_not_modified():
    slots = [make_slot("S1")]
    before = [s.model_copy() for s in slots]
    build_schedule(slots, [("MSG-1", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER)])

    assert slots == before


def test_every_message_is_accounted_for():
    slots = [make_slot("S1")]
    messages = [
        ("MSG-1", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER),
        ("MSG-2", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE),
    ]
    rows = build_schedule(slots, messages)

    assert sorted(r.message_id for r in rows) == ["MSG-1", "MSG-2"]
    assert all(r.booking_status == "booked" or r.exception_reason for r in rows)


FALLBACK_FLAG = "routine_fallback_slot_type_exception"


def test_routine_falls_back_to_remaining_service_center_bay():
    slots = [make_slot("S1", slot_type="service_center_bay")]
    rows = build_schedule(slots, [("MSG-1", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE)])

    assert rows[0].booking_status == "booked"
    assert rows[0].slot_id == "S1"
    assert rows[0].slot_type == "service_center_bay"
    assert rows[0].exception_flag == FALLBACK_FLAG
    assert "after all safety and soon bookings" in rows[0].exception_reason


def test_routine_fallback_never_takes_slot_before_safety_and_soon():
    slots = [make_slot("S1", slot_type="service_center_bay")]
    messages = [
        ("MSG-R", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE),
        ("MSG-S", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER),
    ]
    rows = {r.message_id: r for r in build_schedule(slots, messages)}

    assert rows["MSG-S"].slot_id == "S1"
    assert rows["MSG-S"].exception_flag == ""
    assert rows["MSG-R"].booking_status == "unassigned"


def test_safety_and_soon_never_use_fallback():
    slots = [make_slot("S1", slot_type="mobile_service_visit")]
    messages = [
        ("MSG-S", UrgencyTag.SAFETY_URGENT, FixPath.ROADSIDE_ASSISTANCE_TOWING),
        ("MSG-Q", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER),
    ]
    rows = {r.message_id: r for r in build_schedule(slots, messages)}

    for mid in ("MSG-S", "MSG-Q"):
        assert rows[mid].booking_status == "unassigned"
        assert rows[mid].exception_flag == ""
        assert rows[mid].exception_reason != ""


def test_routine_prefers_compatible_slot_over_fallback():
    slots = [
        make_slot("S1", slot_type="service_center_bay", time="08:00"),
        make_slot("S2", slot_type="mobile_service_visit", time="10:00"),
    ]
    rows = build_schedule(slots, [("MSG-1", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE)])

    assert rows[0].slot_id == "S2"
    assert rows[0].exception_flag == ""


def test_all_messages_booked_when_enough_slots_exist():
    slots = [
        make_slot("S1", slot_type="service_center_bay", time="09:00"),
        make_slot("S2", slot_type="service_center_bay", time="10:00"),
        make_slot("S3", slot_type="mobile_service_visit"),
        make_slot("S4", slot_type="remote_ota_or_diagnostic"),
    ]
    messages = [
        ("MSG-1", UrgencyTag.SAFETY_URGENT, FixPath.ROADSIDE_ASSISTANCE_TOWING),
        ("MSG-2", UrgencyTag.SOON, FixPath.PRIORITY_SERVICE_CENTER),
        ("MSG-3", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE),
        ("MSG-4", UrgencyTag.ROUTINE, FixPath.REMOTE_SUPPORT),
    ]
    rows = build_schedule(slots, messages)

    assert all(r.booking_status == "booked" for r in rows)
    booked_ids = [r.slot_id for r in rows]
    assert len(booked_ids) == len(set(booked_ids)) == 4


def test_fallback_bookings_are_unique_and_come_from_input():
    slots = [
        make_slot("S1", slot_type="mobile_service_visit"),
        make_slot("S2", slot_type="mobile_service_visit", time="10:00"),
        make_slot("S3", slot_type="service_center_bay", time="11:00"),
        make_slot("S4", slot_type="service_center_bay", time="12:00"),
        make_slot("S5", slot_type="support_callback", time="13:00"),
    ]
    messages = [(f"MSG-{i}", UrgencyTag.ROUTINE, FixPath.MOBILE_SERVICE) for i in range(5)]
    rows = build_schedule(slots, messages)
    booked = [r for r in rows if r.booking_status == "booked"]
    booked_ids = [r.slot_id for r in booked]

    assert len(booked) == 5
    assert len(booked_ids) == len(set(booked_ids))
    assert set(booked_ids) == {s.slot_id for s in slots}
    assert sum(r.exception_flag == FALLBACK_FLAG for r in booked) == 3
