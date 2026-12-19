# Stage 3 Booking Rules

Booking is implemented in `src/booking.py`. It is deterministic Python: no LLM selects slots.

## Inputs and Inventory

- **Messages:** `outputs/submission.csv`, 300 rows (`message_id`, `urgency_tag`, `fix_path`). Stage 2 classifications are not changed.
- **Slots:** the open service slots file for 16–21 November 2026. Only slots with `status = open` are eligible.
- **The slot inventory is unchanged.** The file is read only. No slots are added, edited or invented. Results are written to `outputs/service_schedule.csv`.

## Compatibility Rules

| Fix path | Compatible slot type(s) |
|---|---|
| `roadside_assistance_towing` | `service_center_bay` |
| `priority_service_center` | `service_center_bay` |
| `mobile_service` | `mobile_service_visit` |
| `remote_support` | `remote_ota_or_diagnostic` or `support_callback` |

## Priority Order

Messages are booked in this order: **safety_urgent → soon → routine**. Within each tag, messages are ordered by `message_id`. Each message is processed exactly once.

## Safety and Soon

- Each message gets the earliest open, unbooked slot of a compatible type.
- Safety messages are booked for **16 November 2026** first. If no compatible slot is left that day, the message gets the earliest later compatible slot and is flagged `same_day_capacity_exception`.
- Safety and soon messages **never use the routine fallback**. If no compatible slot remains, they are unassigned with a reason.

## Routine

Routine messages are booked only after all safety and soon messages are complete.

1. Try the compatible slot types for the fix path. Take the earliest.
2. If none remains, take the earliest remaining open slot of **any** type. This is the **routine fallback**. It is flagged `routine_fallback_slot_type_exception`, and `exception_reason` states that the booking happened after all safety and soon bookings were completed.
3. If no open, unbooked slot remains at all, the message is unassigned with a reason.

The fallback exists because the inventory cannot cover every routine message with a compatible slot. For example, 128 routine messages need mobile service visits, but only 64 such slots exist. Safety and soon messages keep their compatible slots, and routine messages use what is left.

## Invariants

- Each slot is booked at most once.
- Each message is booked at most once.
- Only slots from the original file are used.
- Every fallback booking is routine and carries the `routine_fallback_slot_type_exception` flag.

## Final Results

| Result | Count |
|---|---|
| Messages | 300 |
| Booked | 300 |
| Unassigned | 0 |
| Safety same-day exceptions (`same_day_capacity_exception`) | 33 |
| Routine fallbacks (`routine_fallback_slot_type_exception`) | 77 |

## Not Modelled

- Slot duration (60, 90 or 120 minutes) is ignored. Each message takes one slot.
- The slot file has no location field, so `service_center` is not used for matching.
