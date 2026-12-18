"""Mocked tests for src/batch_classifier.py. No real HTTP requests are made."""

import csv
import json

import pytest
import requests

from src import batch_classifier as bc

API_KEY = "sk-or-test-SECRET-KEY-123"


# --------------------------------------------------------------------------- #
# Fakes and helpers
# --------------------------------------------------------------------------- #


class FakeResponse:
    def __init__(self, status_code=200, body=None, headers=None, text=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeSession:
    """Returns queued responses (or raises queued exceptions) in order."""

    def __init__(self, items):
        self.items = list(items)
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def ok_response(content, model="test/model:free"):
    return FakeResponse(200, {"model": model, "choices": [{"message": {"content": content}}]})


def model_json(record, urgency="soon", paths=("priority_service_center",),
               review=False, reason=None, **overrides):
    data = {
        "message_id": record["message_id"],
        "urgency_tag": urgency,
        "fix_paths": list(paths),
        "vehicle_alert_code": record["vehicle_alert_code"],
        "review_required": review,
        "review_reason": reason,
    }
    data.update(overrides)
    return json.dumps(data)


def make_client(items, sleeps=None, max_retries=3):
    sleeps = sleeps if sleeps is not None else []
    return bc.OpenRouterClient(
        API_KEY,
        session=FakeSession(items),
        sleep=sleeps.append,
        jitter=lambda: 0.0,
        max_retries=max_retries,
    )


class ScriptedClient:
    """Stands in for OpenRouterClient.chat: maps message_id -> content or exception."""

    def __init__(self, script):
        self.script = script
        self.calls = []

    def chat(self, messages):
        sent = json.loads(messages[-1]["content"].split("\n", 1)[1])
        mid = sent["message_id"]
        self.calls.append(mid)
        item = self.script[mid]
        if isinstance(item, Exception):
            raise item
        return item, "test/model:free"

    def _redact(self, text):
        return text.replace(API_KEY, "***")


BRAKE = {
    "message_id": "MSG-1",
    "vehicle_alert_code": "NONE",
    "message_subject": "pedal feels soft lately",
    "message_text": "No rush at all. The brake pedal feels a bit softer and sinks before it bites.",
}
WIPER = {
    "message_id": "MSG-2",
    "vehicle_alert_code": "WIP_w001",
    "message_subject": "wiper streaks",
    "message_text": "The rear wiper leaves streaks on the glass. Not urgent.",
}
ABS = {
    "message_id": "MSG-3",
    "vehicle_alert_code": "ABS_w002",
    "message_subject": "ABS light",
    "message_text": "ABS light came on this morning. Car drives normally.",
}
TRUNCATED_STEERING = {
    "message_id": "MSG-4",
    "vehicle_alert_code": "NONE",
    "message_subject": "advisor note",
    "message_text": "Customer says the steering wheel vibrates at speed and she wants to book for the",
}
SYSTEM_PROMPT = "test system prompt"


# --------------------------------------------------------------------------- #
# JSON parsing
# --------------------------------------------------------------------------- #


def test_parse_plain_json():
    data = bc.parse_model_json(model_json(WIPER, "routine", ["mobile_service"]))
    assert data["urgency_tag"] == "routine"


def test_parse_accepts_whole_response_code_fence():
    content = "```json\n" + model_json(WIPER, "routine", ["mobile_service"]) + "\n```"
    assert bc.parse_model_json(content)["message_id"] == "MSG-2"


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "   ",
        "not json",
        '{"message_id": "MSG-2",',  # truncated JSON
        "Here is the result: {\"message_id\": \"MSG-2\"}",  # prose around JSON
        "[1, 2, 3]",  # not an object
    ],
)
def test_parse_rejects_non_strict_json(content):
    with pytest.raises(bc.ResponseParseError):
        bc.parse_model_json(content)


def test_parse_rejects_missing_keys():
    data = json.loads(model_json(WIPER))
    del data["review_required"]
    with pytest.raises(bc.ResponseParseError, match="missing keys"):
        bc.parse_model_json(json.dumps(data))


def test_parse_rejects_unexpected_keys():
    with pytest.raises(bc.ResponseParseError, match="unexpected keys"):
        bc.parse_model_json(model_json(WIPER, customer_name="Somebody"))


def test_parse_rejects_string_boolean():
    with pytest.raises(bc.ResponseParseError, match="boolean"):
        bc.parse_model_json(model_json(WIPER, review=True, review_required="true"))


# --------------------------------------------------------------------------- #
# Valid classification
# --------------------------------------------------------------------------- #


def test_valid_classification_preserves_source_fields():
    client = make_client([ok_response(model_json(ABS, "safety_urgent",
                                                 ["roadside_assistance_towing", "priority_service_center"]))])
    result, model_used = bc.classify_record(client, ABS, SYSTEM_PROMPT)

    assert result.message_id == "MSG-3"
    assert result.urgency_tag.value == "safety_urgent"
    assert result.vehicle_alert_code == "ABS_w002"
    assert result.customer_message_text == ABS["message_text"]
    assert result.review_required is False and result.review_reason is None
    assert model_used == "test/model:free"


def test_model_echo_of_text_is_ignored_in_favour_of_source():
    content = model_json(WIPER, "routine", ["mobile_service"], customer_message_text="paraphrased")
    result, _ = bc.classify_record(make_client([ok_response(content)]), WIPER, SYSTEM_PROMPT)
    assert result.customer_message_text == WIPER["message_text"]


def test_request_sends_only_allow_listed_fields():
    full_row = dict(BRAKE, customer_name="Jane Doe", vin_last6="ABC123",
                    hand_checked="TRUE", hand_checked_safety_fault="TRUE")
    session = FakeSession([ok_response(model_json(BRAKE))])
    client = bc.OpenRouterClient(API_KEY, session=session, sleep=lambda s: None)

    bc.classify_record(client, full_row, SYSTEM_PROMPT)

    body = json.dumps(session.calls[0]["json"])
    for forbidden in ("Jane Doe", "ABC123", "customer_name", "vin_last6", "hand_checked"):
        assert forbidden not in body
    sent = json.loads(session.calls[0]["json"]["messages"][-1]["content"].split("\n", 1)[1])
    assert set(sent) == set(bc.MODEL_INPUT_FIELDS)
    assert session.calls[0]["json"]["model"] == "openrouter/free"
    assert session.calls[0]["timeout"] is not None


def test_load_messages_drops_identifying_and_label_columns(tmp_path):
    path = tmp_path / "in.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["message_id", "customer_name", "vin_last6",
                                           "vehicle_alert_code", "message_subject", "message_text",
                                           "hand_checked", "hand_checked_safety_fault"])
        w.writeheader()
        w.writerow({"message_id": "MSG-9", "customer_name": "Jane", "vin_last6": "X1",
                    "vehicle_alert_code": "NONE", "message_subject": "s", "message_text": "t.",
                    "hand_checked": "TRUE", "hand_checked_safety_fault": "TRUE"})
    records = bc.load_messages(path)
    assert records == [{"message_id": "MSG-9", "vehicle_alert_code": "NONE",
                        "message_subject": "s", "message_text": "t."}]


def test_load_messages_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "in.csv"
    path.write_text("message_id,vehicle_alert_code,message_subject,message_text\n"
                    "MSG-1,NONE,a,b.\nMSG-1,NONE,c,d.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        bc.load_messages(path)


# --------------------------------------------------------------------------- #
# Invalid classification
# --------------------------------------------------------------------------- #


def test_brake_complaint_with_none_code_cannot_be_routine():
    client = make_client([ok_response(model_json(BRAKE, "routine", ["mobile_service"]))])
    with pytest.raises(bc.ClassificationValidationError, match="routine"):
        bc.classify_record(client, BRAKE, SYSTEM_PROMPT)


def test_safety_alert_code_cannot_be_routine():
    client = make_client([ok_response(model_json(ABS, "routine", ["remote_support"]))])
    with pytest.raises(bc.ClassificationValidationError, match="ABS_w002"):
        bc.classify_record(client, ABS, SYSTEM_PROMPT)


def test_safety_term_only_in_subject_cannot_be_routine():
    record = dict(WIPER, message_id="MSG-5", vehicle_alert_code="NONE",
                  message_subject="steering feels loose", message_text="Please call me back.")
    client = make_client([ok_response(model_json(record, "routine", ["mobile_service"]))])
    with pytest.raises(bc.ClassificationValidationError):
        bc.classify_record(client, record, SYSTEM_PROMPT)


def test_invalid_fix_path_for_urgency_is_rejected():
    client = make_client([ok_response(model_json(BRAKE, "soon", ["remote_support"]))])
    with pytest.raises(bc.ClassificationValidationError, match="fix_paths|Fix paths"):
        bc.classify_record(client, BRAKE, SYSTEM_PROMPT)


def test_validation_error_does_not_echo_customer_text():
    client = make_client([ok_response(model_json(BRAKE, "routine", ["mobile_service"]))])
    with pytest.raises(bc.ClassificationValidationError) as exc:
        bc.classify_record(client, BRAKE, SYSTEM_PROMPT)
    assert "sinks before it bites" not in str(exc.value)


def test_unknown_urgency_tag_is_rejected():
    client = make_client([ok_response(model_json(WIPER, "whenever", ["mobile_service"]))])
    with pytest.raises(bc.ClassificationValidationError):
        bc.classify_record(client, WIPER, SYSTEM_PROMPT)


def test_changed_message_id_is_rejected():
    client = make_client([ok_response(model_json(WIPER, "routine", ["mobile_service"], message_id="MSG-999"))])
    with pytest.raises(bc.ClassificationValidationError, match="message_id"):
        bc.classify_record(client, WIPER, SYSTEM_PROMPT)


def test_changed_alert_code_is_rejected():
    client = make_client([ok_response(model_json(BRAKE, vehicle_alert_code="BRK_w003"))])
    with pytest.raises(bc.ClassificationValidationError, match="vehicle_alert_code"):
        bc.classify_record(client, BRAKE, SYSTEM_PROMPT)


def test_malformed_json_is_reasked_once_then_succeeds():
    good = model_json(WIPER, "routine", ["mobile_service"])
    client = make_client([ok_response("oops not json"), ok_response(good)])
    result, _ = bc.classify_record(client, WIPER, SYSTEM_PROMPT)
    assert result.message_id == "MSG-2"


def test_malformed_json_twice_raises_parse_error():
    client = make_client([ok_response("nope"), ok_response("still nope")])
    with pytest.raises(bc.ResponseParseError):
        bc.classify_record(client, WIPER, SYSTEM_PROMPT)


# --------------------------------------------------------------------------- #
# HTTP retry behaviour
# --------------------------------------------------------------------------- #


def test_retries_429_and_5xx_with_exponential_backoff():
    sleeps = []
    client = make_client(
        [FakeResponse(429, {"error": {"message": "rate limited"}}),
         FakeResponse(503, {"error": {"message": "unavailable"}}),
         FakeResponse(502, None, text="bad gateway"),
         ok_response("{}")],
        sleeps=sleeps,
    )
    content, _ = client.chat([{"role": "user", "content": "x"}])
    assert content == "{}"
    assert sleeps == [2.0, 4.0, 8.0]


def test_retry_after_header_is_honoured():
    sleeps = []
    client = make_client([FakeResponse(429, {}, headers={"Retry-After": "30"}), ok_response("{}")],
                         sleeps=sleeps)
    client.chat([])
    assert sleeps == [30.0]


def test_timeouts_and_connection_errors_are_retried():
    sleeps = []
    client = make_client([requests.Timeout("read timed out"),
                          requests.ConnectionError("reset"),
                          ok_response("{}")], sleeps=sleeps)
    assert client.chat([])[0] == "{}"
    assert len(sleeps) == 2


def test_retryable_provider_error_in_200_body_is_retried():
    client = make_client([FakeResponse(200, {"error": {"code": 429, "message": "upstream busy"}}),
                          ok_response("{}")])
    assert client.chat([])[0] == "{}"


def test_gives_up_after_max_retries():
    sleeps = []
    client = make_client([FakeResponse(503, {})] * 4, sleeps=sleeps, max_retries=3)
    with pytest.raises(bc.APIRequestError, match="after 4 attempts"):
        client.chat([])
    assert sleeps == [2.0, 4.0, 8.0]


def test_non_retryable_4xx_fails_immediately():
    sleeps = []
    client = make_client([FakeResponse(400, {"error": {"message": "bad request"}})], sleeps=sleeps)
    with pytest.raises(bc.APIRequestError, match="HTTP 400"):
        client.chat([])
    assert sleeps == []


def test_auth_error_is_fatal_and_redacts_key():
    client = make_client([FakeResponse(401, {"error": {"message": f"invalid key {API_KEY}"}})])
    with pytest.raises(bc.FatalAPIError) as exc:
        client.chat([])
    assert API_KEY not in str(exc.value)
    assert "REDACTED" in str(exc.value)


def test_backoff_is_capped():
    client = make_client([])
    assert client.backoff_delay(20) == bc.BACKOFF_MAX_S


def test_missing_api_key_gives_clear_error(tmp_path, monkeypatch):
    monkeypatch.delenv(bc.API_KEY_ENV, raising=False)
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    with pytest.raises(bc.ConfigError, match=bc.API_KEY_ENV):
        bc.load_api_key(empty_env)


# --------------------------------------------------------------------------- #
# Failure logging and duplicate prevention
# --------------------------------------------------------------------------- #


def read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_failures_are_logged_separately_without_customer_text(tmp_path):
    store = bc.ResultStore(tmp_path)
    client = ScriptedClient({
        "MSG-1": model_json(BRAKE, "routine", ["mobile_service"]),  # invalid
        "MSG-2": model_json(WIPER, "routine", ["mobile_service"]),  # valid
        "MSG-3": bc.APIRequestError("Gave up after 6 attempts; last error: HTTP 503"),
    })
    summary = bc.run_batch([BRAKE, WIPER, ABS], client, store, SYSTEM_PROMPT, delay=0)

    assert summary["succeeded"] == 1 and summary["failed"] == 2
    successes = read_jsonl(store.success_path)
    failures = read_jsonl(store.failed_path)
    assert [r["message_id"] for r in successes] == ["MSG-2"]
    assert {f["message_id"]: f["error_type"] for f in failures} == {
        "MSG-1": "validation_error", "MSG-3": "api_error"}
    assert all(f["review_required"] and f["attempts"] == 1 for f in failures)
    assert all(f["safety_related"] for f in failures)
    assert "sinks before it bites" not in store.failed_path.read_text(encoding="utf-8")


def test_incomplete_input_fails_without_api_call(tmp_path):
    record = dict(WIPER, message_id="MSG-6", message_text="")
    client = ScriptedClient({})
    bc.run_batch([record], client, bc.ResultStore(tmp_path), SYSTEM_PROMPT, delay=0)
    assert client.calls == []
    assert read_jsonl(tmp_path / bc.FAILED_FILENAME)[0]["error_type"] == "incomplete_input"


def test_fatal_error_aborts_run_without_blaming_record(tmp_path):
    store = bc.ResultStore(tmp_path)
    client = ScriptedClient({"MSG-2": bc.FatalAPIError("HTTP 401")})
    with pytest.raises(bc.FatalAPIError):
        bc.run_batch([WIPER, ABS], client, store, SYSTEM_PROMPT, delay=0)
    assert client.calls == ["MSG-2"]
    assert read_jsonl(store.failed_path) == []


def test_rerun_does_not_duplicate_successes(tmp_path):
    records = [WIPER, ABS]
    script = {
        "MSG-2": model_json(WIPER, "routine", ["mobile_service"]),
        "MSG-3": model_json(ABS, "soon", ["priority_service_center"]),
    }
    store = bc.ResultStore(tmp_path)
    bc.run_batch(bc.select_records(records, store, 10, False), ScriptedClient(script), store,
                 SYSTEM_PROMPT, delay=0)

    store2 = bc.ResultStore(tmp_path)  # fresh process
    assert bc.select_records(records, store2, 10, False) == []
    # Even if a caller forces already-classified records through, nothing is re-sent or re-written.
    client = ScriptedClient(script)
    summary = bc.run_batch(records, client, store2, SYSTEM_PROMPT, delay=0)
    assert client.calls == [] and summary["skipped_duplicate"] == 2
    ids = [r["message_id"] for r in read_jsonl(store2.success_path)]
    assert sorted(ids) == ["MSG-2", "MSG-3"]


def test_append_success_refuses_duplicate_id(tmp_path):
    store = bc.ResultStore(tmp_path)
    assert store.append_success({"message_id": "MSG-1"}) is True
    assert store.append_success({"message_id": "MSG-1"}) is False
    assert len(read_jsonl(store.success_path)) == 1


def test_retry_failed_processes_only_failures_and_closes_them(tmp_path):
    records = [BRAKE, WIPER, ABS]
    store = bc.ResultStore(tmp_path)
    first = ScriptedClient({
        "MSG-1": bc.APIRequestError("HTTP 503"),
        "MSG-2": model_json(WIPER, "routine", ["mobile_service"]),
    })
    bc.run_batch(bc.select_records(records, store, 2, False), first, store, SYSTEM_PROMPT, delay=0)

    # A normal run skips both the success and the open failure.
    assert [r["message_id"] for r in bc.select_records(records, store, 10, False)] == ["MSG-3"]

    # Retry fails again -> attempts counter increments, still one open entry.
    store = bc.ResultStore(tmp_path)
    selected = bc.select_records(records, store, 10, True)
    assert [r["message_id"] for r in selected] == ["MSG-1"]
    bc.run_batch(selected, ScriptedClient({"MSG-1": bc.APIRequestError("HTTP 503")}), store,
                 SYSTEM_PROMPT, delay=0)
    failures = read_jsonl(store.failed_path)
    assert len(failures) == 1 and failures[0]["attempts"] == 2

    # Retry succeeds -> moved to successes, failed file emptied.
    store = bc.ResultStore(tmp_path)
    ok = ScriptedClient({"MSG-1": model_json(BRAKE, "soon", ["priority_service_center"])})
    bc.run_batch(bc.select_records(records, store, 10, True), ok, store, SYSTEM_PROMPT, delay=0)
    assert read_jsonl(store.failed_path) == []
    ids = [r["message_id"] for r in read_jsonl(store.success_path)]
    assert sorted(ids) == ["MSG-1", "MSG-2"]


def test_limit_bounds_selection():
    records = [dict(WIPER, message_id=f"MSG-{i}") for i in range(300)]
    store = bc.ResultStore.__new__(bc.ResultStore)
    store.success_ids = set()
    store.open_failures = lambda: {}
    assert len(bc.select_records(records, store, 20, False)) == 20
    with pytest.raises(ValueError):
        bc.select_records(records, store, 0, False)


# --------------------------------------------------------------------------- #
# Human-review flagging
# --------------------------------------------------------------------------- #


def test_truncated_safety_message_is_flagged_for_review():
    content = model_json(TRUNCATED_STEERING, "soon", ["priority_service_center"])
    result, _ = bc.classify_record(make_client([ok_response(content)]), TRUNCATED_STEERING, SYSTEM_PROMPT)
    assert result.review_required is True
    assert "truncated" in result.review_reason and "safety" in result.review_reason


def test_model_review_flag_and_reason_are_preserved():
    content = model_json(BRAKE, "soon", ["priority_service_center"], review=True,
                         reason="Severity unclear from description")
    result, _ = bc.classify_record(make_client([ok_response(content)]), BRAKE, SYSTEM_PROMPT)
    assert result.review_required is True
    assert result.review_reason == "Severity unclear from description"


def test_review_required_without_reason_is_rejected():
    content = model_json(BRAKE, "soon", ["priority_service_center"], review=True, reason="")
    with pytest.raises(bc.ClassificationValidationError, match="review_reason"):
        bc.classify_record(make_client([ok_response(content)]), BRAKE, SYSTEM_PROMPT)


def test_routine_with_safety_keyword_is_flagged_not_rejected():
    record = dict(WIPER, message_id="MSG-7", vehicle_alert_code="NONE",
                  message_subject="heated steering wheel",
                  message_text="The heated steering wheel does not warm up in the morning.")
    content = model_json(record, "routine", ["mobile_service"])
    result, _ = bc.classify_record(make_client([ok_response(content)]), record, SYSTEM_PROMPT)
    assert result.urgency_tag.value == "routine"
    assert result.review_required is True and "steering" in result.review_reason


def test_complete_non_safety_message_is_not_flagged():
    content = model_json(WIPER, "routine", ["mobile_service"])
    result, _ = bc.classify_record(make_client([ok_response(content)]), WIPER, SYSTEM_PROMPT)
    assert result.review_required is False and result.review_reason is None


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def test_cli_requires_limit():
    with pytest.raises(SystemExit):
        bc.parse_args([])


def test_cli_rejects_non_positive_limit():
    with pytest.raises(SystemExit):
        bc.parse_args(["--limit", "0"])


def test_cli_dry_run_makes_no_api_call(tmp_path, monkeypatch, capsys):
    csv_path = tmp_path / "in.csv"
    csv_path.write_text("message_id,vehicle_alert_code,message_subject,message_text\n"
                        + "".join(f"MSG-{i},NONE,s,t.\n" for i in range(5)), encoding="utf-8")

    def no_key(*a, **k):
        raise AssertionError("dry run must not load the API key")

    monkeypatch.setattr(bc, "load_api_key", no_key)
    code = bc.main(["--limit", "2", "--dry-run", "--csv", str(csv_path),
                    "--output-dir", str(tmp_path / "out")])
    out = capsys.readouterr().out
    assert code == 0
    assert "MSG-0" in out and "MSG-1" in out and "MSG-2" not in out
    assert not (tmp_path / "out").exists()


def test_cli_missing_key_exits_cleanly(tmp_path, monkeypatch, capsys):
    csv_path = tmp_path / "in.csv"
    csv_path.write_text("message_id,vehicle_alert_code,message_subject,message_text\nMSG-0,NONE,s,t.\n",
                        encoding="utf-8")
    monkeypatch.delenv(bc.API_KEY_ENV, raising=False)
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")
    monkeypatch.setattr(bc, "ENV_FILE", empty_env)
    code = bc.main(["--limit", "1", "--csv", str(csv_path), "--output-dir", str(tmp_path / "out")])
    assert code == 2
    assert bc.API_KEY_ENV in capsys.readouterr().err


# --------------------------------------------------------------------------- #
# Truncation check: normal sign-offs vs genuinely incomplete text
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("text", [
    "Driver side wiper streaks the glass. Can this be swapped at my next visit? Thanks",
    "Could you have a look before the weekend please? Thanks.",
    "Light rattle on rough roads, no rush. Thank you",
    "Wiper streaks since the storm. Cheers!",
    "Wiper streaks since the storm. Kind regards,",
    # comma before the sign-off belongs to the sign-off (regression: MSG-10020)
    "Light rattle from the dash, no rush at all whenever you get a chance, thanks.",
])
def test_complete_message_with_sign_off_is_not_truncated(text):
    assert bc.looks_truncated(text) is False


@pytest.mark.parametrize("text", [
    "Customer says the steering wheel vibrates at speed and she wants to book for the",
    "ABS light came on and the pedal went long before it",
    "Brake pedal feels soft and it sinks Thanks for the",
    "Wiper streaks since the storm and I wanted to ask thanks",  # no comma: clause unfinished
    "Thanks",  # a sign-off with no message body
    "",
])
def test_genuinely_incomplete_message_is_still_truncated(text):
    assert bc.looks_truncated(text) is True


def test_complete_wiper_message_ending_in_thanks_is_not_flagged():
    wiper = {
        "message_id": "MSG-15",
        "vehicle_alert_code": "NONE",
        "message_subject": "wiper streaking",
        "message_text": "Driver side wiper leaves a streak. Awful grinding when it parks. "
                        "Can this be swapped at my next visit? Thanks",
    }
    content = model_json(wiper, "routine", ["mobile_service"])
    result, _ = bc.classify_record(make_client([ok_response(content)]), wiper, SYSTEM_PROMPT)
    assert result.urgency_tag == bc.UrgencyTag.ROUTINE
    assert result.review_required is False
    assert result.review_reason is None


# --------------------------------------------------------------------------- #
# Human overrides: original AI output preserved, overrides validated and audited
# --------------------------------------------------------------------------- #

PEDAL_FLOOR = {
    "message_id": "MSG-18",
    "vehicle_alert_code": "BRK_a001",
    "message_subject": "brake pedal goes to floor sometimes",
    "message_text": "My brake pedal dropped to the floor again on the way to work. "
                    "The car is at home now and I have not driven it since.",
}
WIPER_THANKS = {
    "message_id": "MSG-15",
    "vehicle_alert_code": "NONE",
    "message_subject": "wiper streaking",
    "message_text": "Driver side wiper leaves a streak. Awful grinding when it parks. "
                    "Can this be swapped at my next visit? Thanks",
}


def _store_with_ai_row(tmp_path, record, urgency, paths, review=False, reason=None):
    """Write one successful AI row exactly as run_batch does."""
    store = bc.ResultStore(tmp_path / "out")
    content = model_json(record, urgency, paths, review=review, reason=reason)
    result, model_used = bc.classify_record(make_client([ok_response(content)]), record, SYSTEM_PROMPT)
    row = result.model_dump(mode="json")
    row["primary_fix_path"] = bc.primary_fix_path(result)
    row["model_used"] = model_used
    row["classified_at"] = "2026-12-18T18:54:30+00:00"
    assert store.append_success(row)
    return store


def test_override_leaves_original_ai_output_untouched(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    before = store.success_path.read_bytes()

    bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                             "vehicle may not be safe to drive", "tester")

    assert store.success_path.read_bytes() == before  # AI output never rewritten
    ov = bc.load_overrides(store.override_path)["MSG-18"]
    assert ov["original_ai_output"]["urgency_tag"] == "safety_urgent"
    assert ov["original_ai_output"]["fix_paths"] == ["priority_service_center"]
    assert ov["original_ai_output"]["model_used"] == "test/model:free"
    assert ov["human_override"]["fix_paths"] == ["roadside_assistance_towing"]
    assert ov["reason"] == "vehicle may not be safe to drive"
    assert ov["approved_by"] == "tester"


def test_effective_result_uses_override_and_marks_source(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                             "vehicle may not be safe to drive", "tester")

    results, sources = bc.load_effective_results(store)

    result, _ = results["MSG-18"]
    assert [p.value for p in result.fix_paths] == ["roadside_assistance_towing"]
    assert result.vehicle_alert_code == "BRK_a001"
    assert result.customer_message_text == PEDAL_FLOOR["message_text"]
    assert sources["MSG-18"] == "human_override"


def test_override_cannot_be_replaced(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                             "first decision", "tester")
    with pytest.raises(ValueError, match="already has a human override"):
        bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"],
                                 "second decision", "tester")
    assert bc.load_overrides(store.override_path)["MSG-18"]["reason"] == "first decision"


def test_override_needs_reason_and_approver(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    with pytest.raises(ValueError):
        bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                                 "  ", "tester")
    with pytest.raises(ValueError):
        bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                                 "reason", "")
    assert not store.override_path.exists()


def test_override_without_ai_classification_is_refused(tmp_path):
    store = bc.ResultStore(tmp_path / "out")
    with pytest.raises(ValueError, match="no original AI classification"):
        bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                                 "reason", "tester")


def test_override_cannot_make_safety_complaint_routine(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    with pytest.raises(bc.ClassificationValidationError):
        bc.record_human_override(store, PEDAL_FLOOR, "routine", ["mobile_service"], "reason", "tester")
    assert not store.override_path.exists()


def test_override_fix_path_must_match_urgency(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    with pytest.raises(bc.ClassificationValidationError):
        bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["remote_support"], "reason", "tester")


def test_override_clears_false_truncation_flag_and_is_audited(tmp_path):
    # Old AI output: soon, flagged by the false-positive truncation rule.
    store = _store_with_ai_row(tmp_path, WIPER_THANKS, "soon", ["priority_service_center"],
                               review=True, reason="Message text appears truncated")
    before = store.success_path.read_bytes()

    bc.record_human_override(store, WIPER_THANKS, "routine", ["mobile_service"],
                             "complete message; truncation flag was a false positive", "tester")

    assert store.success_path.read_bytes() == before
    results, _ = bc.load_effective_results(store)
    result, _ = results["MSG-15"]
    assert result.urgency_tag == bc.UrgencyTag.ROUTINE
    assert result.review_required is False
    ov = bc.load_overrides(store.override_path)["MSG-15"]
    assert ov["original_ai_output"]["review_required"] is True
    assert ov["original_ai_output"]["review_reason"] == "Message text appears truncated"


def test_export_submission_applies_override_with_exact_columns(tmp_path):
    store = _store_with_ai_row(tmp_path, PEDAL_FLOOR, "safety_urgent", ["priority_service_center"])
    bc.record_human_override(store, PEDAL_FLOOR, "safety_urgent", ["roadside_assistance_towing"],
                             "vehicle may not be safe to drive", "tester")

    info = bc.export_submission([PEDAL_FLOOR], store)

    assert info["written"] == 1 and info["missing"] == []
    with open(store.output_dir / "submission.csv", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["message_id", "urgency_tag", "fix_path"]
        assert list(reader) == [{"message_id": "MSG-18", "urgency_tag": "safety_urgent",
                                 "fix_path": "roadside_assistance_towing"}]
    with open(store.output_dir / "submission_internal.csv", newline="", encoding="utf-8") as fh:
        assert list(csv.DictReader(fh))[0]["decision_source"] == "human_override"


# --------------------------------------------------------------------------- #
# Review-flag corrections: change review fields only, keep AI output, audited
# --------------------------------------------------------------------------- #


def test_review_correction_clears_stale_flag_and_keeps_ai_output(tmp_path):
    store = _store_with_ai_row(tmp_path, BRAKE, "soon", ["priority_service_center"],
                               review=True, reason="Message text appears truncated")
    before = store.success_path.read_bytes()

    bc.record_review_correction(store, BRAKE, False, None, "stale truncation flag", "tester")

    assert store.success_path.read_bytes() == before
    results, sources = bc.load_effective_results(store)
    result, _ = results["MSG-1"]
    assert result.review_required is False and result.review_reason is None
    assert result.urgency_tag == bc.UrgencyTag.SOON
    assert [p.value for p in result.fix_paths] == ["priority_service_center"]
    assert sources["MSG-1"] == "ai_pipeline"
    rc = bc.load_review_corrections(store.review_correction_path)["MSG-1"]
    assert rc["replaces_review"] == {"review_required": True,
                                     "review_reason": "Message text appears truncated"}
    assert rc["approved_by"] == "tester"


def test_review_correction_cannot_clear_flag_still_forced_by_truncation(tmp_path):
    store = _store_with_ai_row(tmp_path, TRUNCATED_STEERING, "soon", ["priority_service_center"],
                               review=True, reason="Message text appears truncated")
    with pytest.raises(ValueError, match="cannot clear review"):
        bc.record_review_correction(store, TRUNCATED_STEERING, False, None, "x", "tester")
    assert not store.review_correction_path.exists()


def test_review_correction_requires_reason_when_flag_kept(tmp_path):
    store = _store_with_ai_row(tmp_path, BRAKE, "soon", ["priority_service_center"],
                               review=True, reason="old")
    with pytest.raises(ValueError, match="review_reason is required"):
        bc.record_review_correction(store, BRAKE, True, "   ", "reason", "tester")


def test_review_correction_cannot_be_replaced(tmp_path):
    store = _store_with_ai_row(tmp_path, BRAKE, "soon", ["priority_service_center"],
                               review=True, reason="old")
    bc.record_review_correction(store, BRAKE, False, None, "first", "tester")
    with pytest.raises(ValueError, match="already has a review correction"):
        bc.record_review_correction(store, BRAKE, True, "new reason", "second", "tester")
    results, _ = bc.load_effective_results(store)
    assert results["MSG-1"][0].review_required is False


def test_review_correction_can_keep_flag_and_update_reason(tmp_path):
    store = _store_with_ai_row(tmp_path, BRAKE, "soon", ["priority_service_center"],
                               review=True, reason="Message text appears truncated")
    bc.record_review_correction(store, BRAKE, True,
                                "Steering pulls; severity and safety implications need review.",
                                "reason", "tester")
    results, sources = bc.load_effective_results(store)
    result, _ = results["MSG-1"]
    assert result.review_required is True
    assert result.review_reason == "Steering pulls; severity and safety implications need review."
    assert result.urgency_tag == bc.UrgencyTag.SOON
    assert sources["MSG-1"] == "ai_pipeline"


def test_override_and_review_correction_stack_without_changing_urgency(tmp_path):
    store = _store_with_ai_row(tmp_path, BRAKE, "soon", ["priority_service_center"],
                               review=True, reason="Message text appears truncated")
    bc.record_human_override(store, BRAKE, "safety_urgent", ["roadside_assistance_towing"],
                             "brake complaint needs urgent towing", "tester")
    bc.record_review_correction(store, BRAKE, False, None, "stale flag", "tester")

    results, sources = bc.load_effective_results(store)
    result, _ = results["MSG-1"]
    assert result.urgency_tag == bc.UrgencyTag.SAFETY_URGENT
    assert [p.value for p in result.fix_paths] == ["roadside_assistance_towing"]
    assert result.review_required is False
    assert sources["MSG-1"] == "human_override"

    bc.export_submission([BRAKE], store)
    with open(store.output_dir / "submission_internal.csv", newline="", encoding="utf-8") as fh:
        row = list(csv.DictReader(fh))[0]
    assert row["decision_source"] == "human_override"
    assert row["review_required"] == "false"


def test_decision_source_uses_exactly_three_values():
    assert bc._origin_source("claude-haiku-5-5 (Claude Code session, manual label)") == "claude_manual"
    assert bc._origin_source("nvidia/nemotron-3.5-super-vl:free") == "ai_pipeline"
    assert bc._origin_source(None) == "ai_pipeline"
    assert {bc.SOURCE_AI_PIPELINE, bc.SOURCE_CLAUDE_MANUAL, bc.SOURCE_HUMAN_OVERRIDE} == {
        "ai_pipeline", "claude_manual", "human_override"}
