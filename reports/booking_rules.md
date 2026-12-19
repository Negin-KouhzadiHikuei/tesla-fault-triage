# Stage 3 Booking Rules

Implemented in `src/booking.py`. The booking is deterministic Python. No LLM chooses slots.

## Inputs

- **Messages:** `outputs/submission.csv` (300 rows: `message_id`, `urgency_tag`, `fix_path`). Stage 2 classifications are not changed.
- **Slots:** the open service slots file for the week of 16–21 November 2026. The file is read only and is not modified. Only slots with `status = open` are eligible.

## Fix Path to Slot Type

| Fix path | Compatible slot type(s) |
|---|---|
| `roadside_assistance_towing` | `service_center_bay` |
| `priority_service_center` | `service_center_bay` |
| `mobile_service` | `mobile_service_visit` |
| `remote_support` | `remote_ota_or_diagnostic` or `support_callback` |

No other slot type is ever used for a message.

## Priority Order

Messages are booked one at a time in this order:

1. `safety_urgent`
2. `soon`
3. `routine`

Within a tag, messages are ordered by `message_id`. The order is fixed, so results are reproducible.

## Slot Selection

- Among compatible, open, unbooked slots, the earliest is chosen by date, then start time, then `slot_id`.
- Each slot is booked at most once. A booked slot is removed from the pool for all later messages.
- Each message is processed once. A second attempt raises an error.

## Same-Day Rule for Safety

- Safety messages are booked for **16 November 2026** first, if a compatible slot exists that day.
- If none is left, the message gets the earliest later compatible slot. It is flagged `same_day_capacity_exception` with a reason.
- A safety message is never left unassigned while any compatible slot exists.

## Unassigned Messages

A message is `unassigned` only when no compatible open, unbooked slot remains. The row records the fix path and the slot types it needed.

## Not Modelled

- Slot duration (60, 90 or 120 minutes) is not used. Each message takes one slot.
- The slot file has no location field, so `service_center` is not used for matching.

## Result (current run)

| Tag | Booked | Unassigned |
|---|---|---|
| `safety_urgent` | 57 | 0 |
| `soon` | 50 | 0 |
| `routine` | 126 | 67 |

Same-day capacity exceptions: 33. Output: `outputs/service_schedule.csv`.
