# Tesla Fault Triage – Labeling Guide

## 1. Urgency Tags

- safety_urgent: A potentially immediate safety risk requiring urgent attention.
- soon: A safety-related or operational issue that needs timely service but is not clearly an immediate emergency.
- routine: A non-safety-related issue that can be handled through normal service scheduling.

## 2. Fix Paths

- roadside_assistance_towing
- priority_service_center
- mobile_service
- remote_support

## 3. Critical Safety Rule

Calm wording must never reduce the urgency of a safety-related complaint.

If a customer describes a potential brake or steering problem, NEVER classify the message as routine.

This rule applies even if:
- The customer says "no rush" or "not urgent".
- The customer is happy to wait.
- The alert code is NONE.
- No warning light is showing.

Choose between safety_urgent and soon based on the actual symptoms.

## 4. Safety Alert Codes

These codes must never be classified as routine:

- BRK_a001
- BRK_w003
- EPAS_a191
- EPAS_w202
- ABS_w002
- ESP_w003

## 5. Incomplete Messages

Never invent missing information.

If a message is incomplete but contains safety-related signals:
- Do not classify it as routine.
- Flag it for human review.
- Explain why human review is needed.

## 6. Classification Principles

- Classify based on the actual fault and symptoms, not emotional wording.
- Do not assume a severe fault without supporting evidence.
- Select only fix paths appropriate to the urgency.
- Return structured JSON only.