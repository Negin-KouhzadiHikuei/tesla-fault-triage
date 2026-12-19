# Tesla Fault Triage – Urgency Model

## About the Project

This project defines how Tesla fault reports are classified by urgency and assigned to a service path.

The main idea: a missing vehicle alert code does not mean there is no safety issue. The customer's description also matters.

The project has two stages:

- **Stage 1** defines the data model and validation rules (Pydantic).
- **Stage 2** applies those rules to a batch of 300 fault messages and produces a submission file.

## Urgency Levels

| Tag | Meaning |
|---|---|
| `safety_urgent` | A potential safety issue that requires immediate attention |
| `soon` | A problem that requires priority service |
| `routine` | A non-urgent issue that can be handled through regular service |

## Repair Paths

| Path | When to use it |
|---|---|
| `roadside_assistance_towing` | When the vehicle may not be safe to drive |
| `priority_service_center` | When the vehicle needs inspection or workshop repair |
| `mobile_service` | For minor physical repairs at the customer's location |
| `remote_support` | For software, app, or connectivity issues |

### Allowed Combinations

| Urgency | Available Repair Paths |
|---|---|
| `safety_urgent` | `roadside_assistance_towing`, `priority_service_center` |
| `soon` | `priority_service_center` |
| `routine` | `mobile_service`, `remote_support` |

The first path in a result is the **primary** path. Further paths are alternatives.

## Safety Considerations

- A brake or steering complaint can be safety-related even when the vehicle alert code is `NONE`.
- The absence of a warning light does not automatically mean the vehicle is safe.
- A customer's statement such as "no rush" does not reduce the priority of a potential safety issue.

### Safety Alert Codes

These codes are safety-related and **can never be assigned `routine`**:

| Code | System |
|---|---|
| `BRK_a001` | Brake alert |
| `BRK_w003` | Brake warning |
| `EPAS_a191` | Steering assist alert |
| `EPAS_w202` | Steering assist warning |
| `ABS_w002` | Anti-lock brake warning |
| `ESP_w003` | Stability control warning |

Brake and steering complaint phrases (for example "pedal feels soft", "sinks", "heavy steering", "pulls to the left") are also blocked from `routine` by the model and the classifier. The full lists are in `src/models.py`.

## Stage 1: Data Model and Rules

The data model is `TriageResult` in `src/models.py`. It contains:

| Field | Purpose |
|---|---|
| `message_id` | Identifies the original report |
| `urgency_tag` | Stores the urgency level |
| `fix_paths` | Lists the selected repair paths |
| `vehicle_alert_code` | Stores the vehicle alert code |
| `customer_message_text` | Keeps the customer's original message |

Pydantic validates field types, required values, duplicate repair paths, and whether the repair paths match the urgency level. Model-level validators also enforce the safety alert code and brake/steering complaint rules above.

Stage 1 tests are in `tests/test_models.py` (10 tests).

## Stage 2: Classifying the 300-Message Batch

### Input

- The batch is the file `data/Overnight Fault Message Batch (16 November 2026).csv` (300 records, unique `message_id`s).
- The dataset is **synthetic training data, not real customer information**, as stated by the project owner. It is tracked in the repository. The CSV still contains name-like and VIN-fragment columns, which the pipeline does not use.

### Privacy rule: what goes to an external model

Regardless of the dataset's status, the pipeline sends only these fields to an external model:

`message_id`, `vehicle_alert_code`, `message_subject`, `message_text`

Customer names, VIN fragments, and the hand-check columns (`hand_checked`, `hand_checked_safety_fault`) are never sent. They are dropped when the CSV is loaded. Hand-check columns are used only for the offline sanity check.

### How the 300 records were classified

Stage 2 has **two classification sources. They must not be treated as equivalent.**

| Source | Records | How they were produced | Verification |
|---|---|---|---|
| OpenRouter free-tier models, via `src/batch_classifier.py` | 21 (`MSG-10001` to `MSG-10020`, plus `MSG-10008` and `MSG-10297`) | Automated: model output, strict JSON parsing, Pydantic validation, safety guards. Empty model responses for `MSG-10008` and `MSG-10297` were retried until they succeeded. | Automated validation, then reviewed against the labeling guide |
| **Manual labels by Claude Code** (Claude Haiku 5.5, in-session) | **279** (`MSG-10021` to `MSG-10300`, excluding the 21 above) | **Single-reviewer manual process.** One AI reviewer read each record's allow-listed fields and applied `labeling_guide.md`. Labels are in `outputs/session_labels.jsonl` and were written through the same Pydantic and safety validation as model output. | **Not independently verified.** No second reviewer checked these labels. They are not predictions from a validated model and must not be presented as such. |

The 279 manual labels are a single-reviewer classification. They need an independent review before the results are relied on.

### Human review

- Records that were incomplete, truncated, or ambiguous on safety are flagged `review_required = true` with a reason.
- **46 records are flagged for human review** in the submission (`outputs/submission_internal.csv`). Three earlier flags were corrected by approved review corrections (see below).
- A truncation check treats a normal closing line such as "Thanks" as complete. A message that is cut off mid-sentence is still flagged.

### Human overrides

Three AI-classified records were corrected by approved human overrides:

| Message | Original AI output | Override |
|---|---|---|
| `MSG-10018` | `safety_urgent` / `priority_service_center` | `safety_urgent` / `roadside_assistance_towing` |
| `MSG-10015` | `soon` / `priority_service_center` (truncation false positive) | `routine` / `mobile_service` |
| `MSG-10012` | `soon` / `priority_service_center` (brake warning on, pedal lower; inconsistent with MSG-10045 and MSG-10100) | `safety_urgent` / `roadside_assistance_towing`, `priority_service_center` |

Overrides are stored in `outputs/human_overrides.jsonl`. Each override keeps a snapshot of the original AI output, the reason, the approver, and a timestamp. The original rows in `outputs/classified.jsonl` are never changed.

### Decision source

The internal CSV's `decision_source` column has exactly three values:

| Value | Records | Meaning |
|---|---|---|
| `ai_pipeline` | 18 | Classified by the OpenRouter pipeline and not overridden |
| `claude_manual` | 279 | Manually labelled in the Claude Code session |
| `human_override` | 3 | Urgency or fix path replaced by a human (`MSG-10012`, `MSG-10015`, `MSG-10018`). These were all AI-pipeline records before the override. |

A review-flag correction does not change this value. The three review corrections all apply to manual labels, so they are `claude_manual`.

### Review-flag corrections

Three review flags were corrected through `outputs/review_corrections.jsonl`. These changes touch only `review_required` and `review_reason`. Urgency tags and fix paths are unchanged.

| Message | Correction | Reason recorded |
|---|---|---|
| `MSG-10024` | Flag cleared | The stored truncation flag came from an earlier version of the check. The message is complete. |
| `MSG-10149` | Flag cleared | The stored truncation flag came from an earlier version of the check. The message is complete. Consistent with `MSG-10002` and `MSG-10050`. |
| `MSG-10091` | Flag kept, reason replaced | Steering pulls to the right during braking; severity and potential safety implications require human review. |

A flag cannot be cleared while a forced reason still applies, such as truncation or a safety keyword on a routine record.

### Outputs

| File | Committed? | Contents |
|---|---|---|
| `outputs/submission.csv` | Yes (after approval) | Final result: `message_id, urgency_tag, fix_path`, 300 rows |
| `outputs/classified.jsonl` | No | All successful results, one per record (300 rows): 21 from the AI pipeline and 279 manual labels, distinguished by `model_used` |
| `outputs/failed.jsonl` | No | Open failures (currently none) |
| `outputs/human_overrides.jsonl` | No | Human overrides with original-output snapshots |
| `outputs/session_labels.jsonl` | No | The 279 manual labels and their review reasons |
| `outputs/review_corrections.jsonl` | No | Review-flag corrections with snapshots of the fields they replace |
| `outputs/submission_internal.csv` | No | Submission plus all fix paths, review flags, and `decision_source` (see below) |

Private files contain customer message text or internal review data. They are excluded from Git by `.gitignore`.

### Commands

```bash
# Offline (no API calls)
python -m src.batch_classifier --check          # reference cases and hand-check sanity check
python -m src.batch_classifier --export-csv     # write outputs/submission.csv and the internal CSV

# Recording human overrides and manual labels (no API calls)
python -m scripts.record_human_overrides        # append the approved overrides (skips existing)
python -m scripts.record_review_corrections     # append the approved review-flag corrections (skips existing)
python -m scripts.import_session_labels         # validate and append manual labels

# API classification (requires OPENROUTER_API_KEY in .env; --limit is mandatory)
python -m src.batch_classifier --limit 20 --dry-run   # show selection, no API call
python -m src.batch_classifier --limit 20             # classify the next 20 unprocessed records
python -m src.batch_classifier --retry-failed --limit 20
```

The classifier never reprocesses a record that already has a successful result, and it never overwrites one.

### Reference cases

These manager-confirmed cases must keep their rule. `--check` reports them:

| Message | Requirement |
|---|---|
| `MSG-10002` | Calm brake complaint with alert `NONE` is never `routine` |
| `MSG-10009` | `EPAS_w202` steering code is never `routine` |
| `MSG-10016` | `ESP_w003` stability code is never `routine` |
| `MSG-10297` | `ABS_w002` with truncated text is never `routine` and is flagged for review |

## Stage 3: Service Booking and Safety Comparison

**Service schedule.** `src/booking.py` books each of the 300 messages in `outputs/submission.csv` into the open service slots (week of 16–21 November 2026). Safety messages are booked first, with same-day priority for 16 November. The rules, including fix-path compatibility and overflow handling, are in [`reports/booking_rules.md`](reports/booking_rules.md).

```bash
python -m src.booking        # writes outputs/service_schedule.csv
```

Result: all 300 messages booked (57 safety, 50 soon, 193 routine), 33 same-day capacity exceptions, and 77 routine fallback bookings (routine messages assigned to a remaining slot of another type after all safety and soon bookings). Each slot is booked at most once.

**Safety comparison.** [`reports/safety_comparison_report.md`](reports/safety_comparison_report.md) compares the model's safety predictions with Hannah's 60 hand-checked labels. Result: 28 true positives, 32 false negatives, no false positives, and recall of 46.7%. All 32 misses have alert code `NONE`. The sample has no FALSE labels, so specificity cannot be measured.

**Live OpenRouter test.** Live OpenRouter tool calling remains unverified because free-model requests returned HTTP 429 rate-limit errors. No successful tool calls or bookings were recorded. See [`reports/openrouter_live_test_429.md`](reports/openrouter_live_test_429.md). The booking code has not been run against a live model.

## Running the Tests

```bash
python -m pytest -v
```

**Current result: 107 tests pass** (10 in `tests/test_models.py`, 81 in `tests/test_batch_classifier.py`, 16 in `tests/test_booking.py`). The tests make no network calls; a test fixture blocks sockets.

The tests cover:

- Stage 1: valid and invalid urgency and repair path combinations, empty and duplicate paths, steering complaints with no alert code, and safety alert codes that cannot be `routine`.
- Stage 2: strict JSON parsing, retries and backoff, failure logging without customer text, input allow-listing, duplicate prevention, the truncation check (sign-offs and genuinely incomplete text), human overrides (original output preserved, validation enforced, no replacement), and export columns.

## Tools Used

- Python
- Pydantic
- pytest
- requests (OpenRouter client)
- PyCharm

## Project Structure

```text
Tesla-Triage/
├── data/                           # source dataset (synthetic training data)
├── labeling_guide.md               # labeling rules used by both classifiers
├── outputs/                        # results; see "Outputs" for what is committed
├── pytest.ini
├── requirements.txt
├── scripts/
│   ├── check_openrouter_connection.py  # one manual API call, not run by pytest
│   ├── import_session_labels.py        # validate and append manual labels
│   ├── record_human_overrides.py       # record approved human overrides
│   └── record_review_corrections.py    # record approved review-flag corrections
├── src/
│   ├── batch_classifier.py         # Stage 2 pipeline and offline checks
│   └── models.py                   # Stage 1 data model and rules
└── tests/
    ├── conftest.py                 # blocks network access during tests
    ├── test_batch_classifier.py
    └── test_models.py
```

## Known Limitations

- The 279 manual labels have had a single reviewer. They need independent review.
- `MSG-10012` was classified `soon` by the AI, which was inconsistent with near-identical cases. It has been corrected by a human override (see above); the original output is kept.
- `MSG-10091` stays flagged for review on steering severity. Its stored reason was replaced; the message itself is complete.
- The truncation check is a heuristic based on end punctuation and common sign-offs.
- Routing accuracy has not been checked against real-world repair outcomes.
- Live OpenRouter tool calling remains unverified because free-model requests returned HTTP 429 rate-limit errors. No successful tool calls or bookings were recorded. See `reports/openrouter_live_test_429.md`.
