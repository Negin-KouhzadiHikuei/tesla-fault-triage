# Tesla Fault Triage – Urgency Model

## About the Project

This project defines how Tesla fault reports can be classified by urgency and assigned to the appropriate service path.

The main idea is simple: a missing vehicle alert code does not always mean there is no safety issue. The customer's description also matters.

The project uses Python and Pydantic to define the data model and validate triage results.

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

## Safety Considerations

One important principle of this project is that the vehicle alert code should not be the only factor used to determine urgency.

For example:

- A brake or steering complaint can be safety-related even when the vehicle alert code is `NONE`.
- The absence of a warning light does not automatically mean the vehicle is safe.
- A customer's statement such as "no rush" should not reduce the priority of a potential safety issue.

The current model includes validation rules for selected steering-related complaints. It also prevents specific safety-related vehicle alert codes from being classified as `routine`.

## Data Model

The main model is `TriageResult`, defined in `src/models.py`.

It contains the following fields:

| Field | Purpose |
|---|---|
| `message_id` | Identifies the original report |
| `urgency_tag` | Stores the urgency level |
| `fix_paths` | Lists the selected repair paths |
| `vehicle_alert_code` | Stores the vehicle alert code |
| `customer_message_text` | Keeps the customer's original message |

Pydantic validates field types, required values, duplicate repair paths, and whether the selected repair paths match the urgency level.

Additional model-level validation checks selected safety conditions.

## Safety Alert Codes

The following vehicle alert codes are classified as safety-related:

| Code | System |
|---|---|
| `BRK_a001` | Brake alert |
| `BRK_w003` | Brake warning |
| `EPAS_a191` | Steering assist alert |
| `EPAS_w202` | Steering assist warning |
| `ABS_w002` | Anti-lock brake warning |
| `ESP_w003` | Stability control warning |

**These safety alert codes cannot be assigned the `routine` urgency tag.**

The model enforces this rule through validation in `src/models.py`.

## Key Prompt

The following was the main instruction used to create the model:

> Create a Python repository with a Pydantic model for Tesla fault triage. Use three urgency tags: `safety_urgent`, `soon`, and `routine`.
>
> Define four repair paths: `roadside_assistance_towing`, `priority_service_center`, `mobile_service`, and `remote_support`.
>
> Make sure each urgency level only allows its assigned repair paths. Treat brake, steering, and wheel-related complaints as potential safety issues, even when the vehicle alert code is `NONE`. Missing warning lights or polite language such as "no rush" must not reduce urgency.
>
> Include validation and tests for valid and invalid combinations. Do not build the full triage application.

## My Additional Changes

After running the initial tests, I added validation for selected steering-related complaints.

The additional test checks that a report describing heavy or unstable steering cannot be classified as `routine` when the alert code is `NONE`, even if the customer says there is no warning light or that there is no rush.

I made this change because our analysis of the November 16 fault messages showed that some safety-related complaints had no vehicle alert code.

I also added a safety alert code list containing six codes related to braking, steering assistance, anti-lock braking, and stability control.

A new validation rule prevents these six codes from being classified as `routine`.

A dedicated test was added using the `BRK_w003` brake warning code to verify this behavior.

## Running the Tests

To run the tests locally:

```bash
python -m pytest -v
```

**Current test result: 9 tests passed.**

The tests cover:

- Valid urgency and repair path combinations.
- Invalid repair path combinations.
- Empty and duplicate repair paths.
- Steering safety complaints with no alert code.
- Safety alert codes that cannot be classified as `routine`.

## Tools Used

- Python
- Pydantic
- pytest
- PyCharm

## Project Structure

```text
Tesla-Triage/
├── data/
│   └── Overnight Fault Message Batch (16 November 2026).csv
├── src/
│   └── models.py
├── tests/
│   └── test_models.py
├── README.md
└── requirements.txt
```