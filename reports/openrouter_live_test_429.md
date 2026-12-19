# OpenRouter Live Booking Test: HTTP 429 Failures

## Summary

A live OpenRouter tool-calling test for Stage 3 booking did not succeed. Both free-model requests were rejected with HTTP 429 (Too Many Requests). No tool calls were returned and no bookings were recorded. Live tool calling is therefore **unverified**.

## Test Details

| Item | Value |
|---|---|
| Test script | `scripts/run_booking_api_test.py` |
| Message tested | `MSG-10001` (one message per request) |
| First model | `google/gemma-4-31b-it:free` |
| Alternative model | `google/gemma-4-26b-a4b-it:free` |
| Both models free? | Yes. Catalog pricing is `$0` prompt and `$0` completion. No paid model or paid fallback was used. |
| Total API requests (latest retry) | 2 |
| HTTP status, first model | 429 Too Many Requests |
| HTTP status, alternative model | 429 Too Many Requests |
| Valid tool calls | 0 |
| Bookings recorded | 0 |
| Reported prompt tokens | 0 |
| Reported completion tokens | 0 |
| Reported total tokens | 0 |

## Timestamps

| Attempt | Model | Timestamp |
|---|---|---|
| Earlier 5-message run | `google/gemma-4-31b-it:free` | Unavailable (no request log kept) |
| Single-message retry, after a 4-minute wait | `google/gemma-4-31b-it:free` | Unavailable (no request log kept) |
| Single-message retry | `google/gemma-4-26b-a4b-it:free` | Unavailable (no request log kept) |

The script prints results to the terminal but does not write a timestamped log, so exact times cannot be recovered.

## Interpretation

The HTTP 429 responses are most likely free-tier rate limits on OpenRouter. They are not caused by the booking code, the request payload, or the API key. This is an inference: the response bodies were not captured, so the exact limit that was hit is unknown.

## Next Steps

- Retry once the rate limit resets, with one message first.
- Log the timestamp, HTTP status, and response body for each request.
- Do not treat the booking pipeline as validated against a live model until a valid tool call is recorded.
