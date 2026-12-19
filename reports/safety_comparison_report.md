# Safety Comparison: Hannah's Hand-Checks vs. Model Classifications

## Scope and Method

- **Reference:** `data/Overnight Fault Message Batch (16 November 2026).csv`, rows where `hand_checked = TRUE`. Only `message_id` and `hand_checked_safety_fault` were used.
- **Prediction:** `outputs/submission.csv`, `urgency_tag`. `safety_urgent` = TRUE; `soon` and `routine` = FALSE.
- **Matching:** on `message_id`.
- No OpenRouter or other external API was used. No input file or existing classification was modified. Hannah's labels were not changed.

## Reference Validation

| Check | Result |
|---|---|
| Rows in original batch | 300 |
| Rows with `hand_checked = TRUE` (reference set) | 60 |
| Reference rows with a valid `hand_checked_safety_fault` (TRUE/FALSE) | 60 of 60 (no missing or invalid labels) |
| Duplicate `message_id` in reference set | 0 |
| Duplicate `message_id` in `submission.csv` | 0 |
| Reference messages matched in `submission.csv` | 60 of 60 |
| Reference labels that are TRUE / FALSE | 60 TRUE / 0 FALSE |

All 60 reference records were matched. No records were omitted.

## Confusion Matrix

Positive class = safety fault (Hannah's label TRUE; model `safety_urgent`).

|  | Model: safety (TRUE) | Model: not safety (FALSE) |
|---|---|---|
| **Hannah: TRUE** | TP = 28 | FN = 32 |
| **Hannah: FALSE** | FP = 0 | TN = 0 |

## Metrics

| Metric | Value | Calculation |
|---|---|---|
| Agreement (accuracy) | 46.7% | (28 + 0) / 60 |
| Precision | 100.0% | 28 / (28 + 0) |
| Recall | 46.7% | 28 / (28 + 32) |
| F1-score | 63.6% | 2 × P × R / (P + R) |
| Specificity | Undefined | 0 / 0. No reference record has a FALSE label. |

**Important:** all 60 hand-checked records have Hannah's label TRUE. This sample therefore measures only recall on safety-positive cases. TN and FP are zero by construction, not because the model was shown to avoid false alarms. Precision and accuracy on this sample say nothing about false-positive behaviour.

## Disagreements (32 total)

All 32 disagreements are **False Negatives**: Hannah's label TRUE, model prediction `soon`.

| # | Message ID | Hannah's label | Model prediction | Error type | Alert code |
|---|---|---|---|---|---|
| 1 | MSG-10002 | TRUE | soon | FN | NONE |
| 2 | MSG-10032 | TRUE | soon | FN | NONE |
| 3 | MSG-10036 | TRUE | soon | FN | NONE |
| 4 | MSG-10050 | TRUE | soon | FN | NONE |
| 5 | MSG-10062 | TRUE | soon | FN | NONE |
| 6 | MSG-10069 | TRUE | soon | FN | NONE |
| 7 | MSG-10076 | TRUE | soon | FN | NONE |
| 8 | MSG-10083 | TRUE | soon | FN | NONE |
| 9 | MSG-10091 | TRUE | soon | FN | NONE |
| 10 | MSG-10101 | TRUE | soon | FN | NONE |
| 11 | MSG-10132 | TRUE | soon | FN | NONE |
| 12 | MSG-10140 | TRUE | soon | FN | NONE |
| 13 | MSG-10149 | TRUE | soon | FN | NONE |
| 14 | MSG-10153 | TRUE | soon | FN | NONE |
| 15 | MSG-10165 | TRUE | soon | FN | NONE |
| 16 | MSG-10170 | TRUE | soon | FN | NONE |
| 17 | MSG-10198 | TRUE | soon | FN | NONE |
| 18 | MSG-10208 | TRUE | soon | FN | NONE |
| 19 | MSG-10219 | TRUE | soon | FN | NONE |
| 20 | MSG-10223 | TRUE | soon | FN | NONE |
| 21 | MSG-10226 | TRUE | soon | FN | NONE |
| 22 | MSG-10230 | TRUE | soon | FN | NONE |
| 23 | MSG-10240 | TRUE | soon | FN | NONE |
| 24 | MSG-10245 | TRUE | soon | FN | NONE |
| 25 | MSG-10248 | TRUE | soon | FN | NONE |
| 26 | MSG-10253 | TRUE | soon | FN | NONE |
| 27 | MSG-10269 | TRUE | soon | FN | NONE |
| 28 | MSG-10274 | TRUE | soon | FN | NONE |
| 29 | MSG-10286 | TRUE | soon | FN | NONE |
| 30 | MSG-10292 | TRUE | soon | FN | NONE |
| 31 | MSG-10296 | TRUE | soon | FN | NONE |
| 32 | MSG-10299 | TRUE | soon | FN | NONE |

Label source for the 32 misses: 31 `claude_manual`, 1 `ai_pipeline` (from `outputs/submission_internal.csv`).

## False Negatives (32)

- **Pattern:** every miss has vehicle alert code `NONE`, and every miss is `soon` / `priority_service_center`. The model did not escalate these to `safety_urgent`.
- **Scale:** 32 of the 37 reference records with alert code `NONE` (86%) were missed.
- **Possible cause:** these are customer-described safety complaints with no alert code. The model relies on the complaint text. The deterministic guards in `src/models.py` block `routine` for listed phrases but do not force `safety_urgent`, so the escalation depends on the classifier's judgement.
- **Source:** 31 of 32 misses come from manual labels in the Claude Code session, which had a single reviewer and has not been independently verified. This makes it unclear whether the model or the original labelling is at fault for some cases.

## False Positives (0)

None. Not measurable on this sample: no reference record is labelled FALSE.

Records with alert code and `safety_urgent`: 23 of 23 were predicted correctly. Records with alert code `NONE` and `safety_urgent`: 5 of 37 were predicted correctly.

## Findings

1. On safety-positive hand-checks, the model catches 47% of cases. It misses every case that has no alert code, while it caught all 23 with an alert code.
2. The sample cannot test false positives or specificity, because all 60 hand-checks are safety-positive.
3. The misses are concentrated in one group, which makes this a rule or guidance gap rather than random error.

## Recommendations

1. Have Hannah or a second reviewer check the 32 misses first, because 31 come from single-reviewer manual labels. Confirm whether the reference labels or the model are wrong.
2. Review how `NONE`-code safety complaints should be handled in `labeling_guide.md` and the classifier. Add a rule or guard that escalates a safety-described complaint to `safety_urgent` even without an alert code, if the reviewer confirms the labels.
3. Hand-check a sample of records labelled FALSE (for example, all `soon`/`routine` records with alert code `NONE`) to measure false positives and specificity. The current reference set cannot do this.
4. Re-run this comparison after any change. Keep the comparison script separate from the classifier.
