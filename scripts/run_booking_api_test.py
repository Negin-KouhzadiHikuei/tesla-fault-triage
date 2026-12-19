"""Live test: the model books 5 messages through real OpenRouter tool calls.

One request per message. The booking executes only if the model returns a valid
tool call whose arguments match the message. Nothing is retried. Not run by pytest.
"""

import argparse
import csv
import json
from pathlib import Path

import requests

from src.batch_classifier import API_URL, load_api_key
from src.booking import (
    DEFAULT_SLOTS_PATH,
    DEFAULT_SUBMISSION_PATH,
    BookingState,
    book_message,
    load_slots,
)
from src.models import FixPath, UrgencyTag

MODEL = "google/gemma-4-31b-it:free"  # free; lists tools and tool_choice on OpenRouter
MESSAGE_COUNT = 5
MAX_TOKENS = 200
TOOL_NAME = "book_service_slot"

SYSTEM_PROMPT = (
    f"Call {TOOL_NAME} exactly once, copying message_id, urgency_tag and fix_path "
    "from the user's JSON. Do not write any other text."
)

TOOL = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": "Book one service slot for a message.",
        "parameters": {
            "type": "object",
            "properties": {
                "message_id": {"type": "string"},
                "urgency_tag": {"type": "string", "enum": [u.value for u in UrgencyTag]},
                "fix_path": {"type": "string", "enum": [f.value for f in FixPath]},
            },
            "required": ["message_id", "urgency_tag", "fix_path"],
        },
    },
}


def call_model(api_key: str, record: dict[str, str]) -> dict:
    payload = {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(record)},
        ],
        "tools": [TOOL],
        "tool_choice": "required",
    }
    response = requests.post(
        API_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        json=payload,
        timeout=120,
    )
    response.raise_for_status()
    return response.json()


def extract_tool_call(body: dict) -> tuple[dict | None, str]:
    """Return (arguments, error). Arguments are None if no valid tool call exists."""
    try:
        message = body["choices"][0]["message"]
        calls = message.get("tool_calls") or []
    except (KeyError, IndexError, TypeError):
        return None, "malformed response"
    if len(calls) != 1:
        return None, f"expected 1 tool call, got {len(calls)}"
    call = calls[0]
    if call.get("function", {}).get("name") != TOOL_NAME:
        return None, "wrong tool name"
    try:
        return json.loads(call["function"]["arguments"]), ""
    except (KeyError, json.JSONDecodeError):
        return None, "tool arguments are not valid JSON"


def main() -> None:
    global MODEL
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--count", type=int, default=MESSAGE_COUNT)
    args = parser.parse_args()
    MODEL = args.model

    api_key = load_api_key()
    slots = load_slots(Path(DEFAULT_SLOTS_PATH))
    with open(DEFAULT_SUBMISSION_PATH, newline="", encoding="utf-8") as handle:
        records = list(csv.DictReader(handle))[:args.count]

    state = BookingState(slots)  # shared across all calls
    totals = {"requests": 0, "valid_tool_calls": 0, "recorded": 0,
              "prompt": 0, "completion": 0, "total": 0}

    for record in records:
        mid = record["message_id"]
        expected = {"message_id": mid, "urgency_tag": record["urgency_tag"],
                    "fix_path": record["fix_path"]}
        line = {"message_id": mid}
        totals["requests"] += 1
        try:
            body = call_model(api_key, expected)
        except requests.RequestException as exc:
            print(f"{mid}: API ERROR {type(exc).__name__}: {exc}")
            continue

        usage = body.get("usage") or {}
        totals["prompt"] += usage.get("prompt_tokens", 0)
        totals["completion"] += usage.get("completion_tokens", 0)
        totals["total"] += usage.get("total_tokens", 0)

        args, error = extract_tool_call(body)
        if args is None:
            print(f"{mid}: no valid tool call ({error}); not recorded")
            continue
        totals["valid_tool_calls"] += 1
        if args != expected:
            print(f"{mid}: tool arguments {args} do not match message; not recorded")
            continue

        try:
            row = book_message(state, mid, UrgencyTag(expected["urgency_tag"]),
                               FixPath(expected["fix_path"]))
        except ValueError as exc:
            print(f"{mid}: booking rejected: {exc}")
            continue

        totals["recorded"] += 1
        if row.booking_status == "booked":
            detail = f"slot {row.slot_id} {row.slot_date} {row.slot_start_time} ({row.slot_type})"
        else:
            detail = f"unassigned: {row.exception_reason}"
        print(f"{mid}: tool call {TOOL_NAME} OK; {detail}; recorded=yes "
              f"(tokens in/out {usage.get('prompt_tokens')}/{usage.get('completion_tokens')})")

    print(f"model={MODEL}")
    print(f"requests={totals['requests']} valid_tool_calls={totals['valid_tool_calls']} "
          f"recorded={totals['recorded']}")
    print(f"prompt_tokens={totals['prompt']} completion_tokens={totals['completion']} "
          f"total_tokens={totals['total']}")


if __name__ == "__main__":
    main()
