"""Step 6 tests: one structured log line per request, with latency, tokens, cost and outcome; never content or keys."""

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jp_extraction_service import telemetry  # noqa: E402
from jp_extraction_service.handler import handle_extract, reset_daily_counter  # noqa: E402

SECRET_NOTE_MARKER = "極秘メモ内容ZZQ"  # if this ever shows up in a log line, note content leaked
NOTE = f"株式会社テスト 山田様。来週月曜までに見積書を送付。{SECRET_NOTE_MARKER}"
FAKE_SERVICE_KEY = "test-service-key-not-real-0001"
FAKE_PROVIDER_KEY = "test-provider-key-not-real-0002"

LOG_FIELDS = {
    "event", "schema_version", "ts", "request_id", "cold_start", "method", "path", "status", "outcome", "error_class",
    "latency_ms", "model_latency_ms", "model", "prompt_tokens", "completion_tokens", "total_tokens",
    "estimated_cost_inr", "defenses_enabled", "note_chars",
}


def ok_extractor(client, text):
    return {"success": True, "data": {"会社名": "株式会社テスト", "相手": "山田", "次アクション": "見積書を送付",
                                      "期限": "来週月曜", "リスク": SECRET_NOTE_MARKER},
            "raw_data": {"x": SECRET_NOTE_MARKER}, "latency": 1.234, "prompt_tokens": 650, "completion_tokens": 70}


def failing_extractor(client, text):
    return {"success": False, "error": f"Error code: 402 insufficient credits while reading {SECRET_NOTE_MARKER}", "latency": 0.5}


def blocked_extractor(client, text):
    return {"success": False, "error": "blocked: output contained the secret canary (possible prompt leak)",
            "security": {"blocked": True, "canary_leak": True}, "latency": 0.8}


def raising_extractor(client, text):
    raise TimeoutError(f"upstream timed out on {SECRET_NOTE_MARKER}")


def _post(note=NOTE, headers=None, **kw):
    return handle_extract({"httpMethod": "POST", "path": "/extract", "headers": headers or {},
                           "body": json.dumps({"note": note}, ensure_ascii=False)}, client="c", **kw)


def _log_lines(out):
    return [json.loads(line) for line in out.splitlines() if line.startswith("{") and '"extract_request"' in line]


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("EXTRACTION_API_KEY", raising=False)
    monkeypatch.setenv("AICREDITS_API_KEY", FAKE_PROVIDER_KEY)
    reset_daily_counter()
    yield
    reset_daily_counter()


def test_success_logs_one_line_with_all_fields(capsys):
    res = _post(extractor_fn=ok_extractor)
    assert res["statusCode"] == 200
    lines = _log_lines(capsys.readouterr().out)
    assert len(lines) == 1
    e = lines[0]
    assert set(e) == LOG_FIELDS
    assert e["outcome"] == "ok" and e["status"] == 200 and e["error_class"] is None
    assert e["model_latency_ms"] == 1234 and isinstance(e["latency_ms"], int) and e["latency_ms"] >= 0
    assert e["prompt_tokens"] == 650 and e["completion_tokens"] == 70 and e["total_tokens"] == 720
    assert e["estimated_cost_inr"] == telemetry.estimate_cost_inr(650, 70)
    assert e["note_chars"] == len(NOTE)
    assert e["ts"].endswith("Z")
    body = json.loads(res["body"])
    assert body["meta"]["request_id"] == e["request_id"] == res["headers"]["X-Request-Id"]


@pytest.mark.parametrize("extractor,status,outcome,err_class", [
    (failing_extractor, 502, "extraction_failed", "ProviderPaymentRequired"),
    (blocked_extractor, 502, "blocked", "SecurityBlocked"),
    (raising_extractor, 502, "upstream_error", "TimeoutError"),
])
def test_failures_are_logged_with_class_not_message(capsys, extractor, status, outcome, err_class):
    res = _post(extractor_fn=extractor)
    assert res["statusCode"] == status
    out = capsys.readouterr().out
    (e,) = _log_lines(out)
    assert e["outcome"] == outcome and e["error_class"] == err_class and e["status"] == status
    assert SECRET_NOTE_MARKER not in out  # upstream messages can echo content; only the class is logged


def test_failed_call_without_usage_has_null_tokens_and_cost(capsys):
    _post(extractor_fn=failing_extractor)
    (e,) = _log_lines(capsys.readouterr().out)
    assert e["prompt_tokens"] is None and e["estimated_cost_inr"] is None and e["model_latency_ms"] == 500


def test_rejected_requests_are_logged(capsys, monkeypatch):
    monkeypatch.setenv("EXTRACTION_API_KEY", FAKE_SERVICE_KEY)
    assert _post(extractor_fn=ok_extractor)["statusCode"] == 401
    assert _post(note="", headers={"x-api-key": FAKE_SERVICE_KEY}, extractor_fn=ok_extractor)["statusCode"] == 400
    assert handle_extract({"httpMethod": "PUT", "path": "/extract"}, client="c")["statusCode"] == 405
    monkeypatch.setenv("DAILY_REQUEST_CAP", "1")
    hdr = {"x-api-key": FAKE_SERVICE_KEY}
    assert _post(headers=hdr, extractor_fn=ok_extractor)["statusCode"] == 200
    assert _post(headers=hdr, extractor_fn=ok_extractor)["statusCode"] == 429
    outcomes = [(e["status"], e["outcome"]) for e in _log_lines(capsys.readouterr().out)]
    assert outcomes == [(401, "unauthorized"), (400, "bad_request"), (405, "method_not_allowed"), (200, "ok"), (429, "rate_limited")]


def test_health_is_logged_without_model_fields(capsys):
    res = handle_extract({"requestContext": {"http": {"method": "GET"}, "requestId": "fn-url-req-1"}, "rawPath": "/health"})
    assert res["statusCode"] == 200
    (e,) = _log_lines(capsys.readouterr().out)
    assert e["outcome"] == "health" and e["request_id"] == "fn-url-req-1" and e["prompt_tokens"] is None


def test_lambda_request_id_wins(capsys):
    _post(extractor_fn=ok_extractor)  # warm up so cold_start below is False
    capsys.readouterr()
    ctx = SimpleNamespace(aws_request_id="lambda-req-42")
    handle_extract({"httpMethod": "POST", "body": json.dumps({"note": NOTE}), "requestContext": {"requestId": "other"}},
                   ctx, client="c", extractor_fn=ok_extractor)
    (e,) = _log_lines(capsys.readouterr().out)
    assert e["request_id"] == "lambda-req-42" and e["cold_start"] is False


def test_no_content_or_keys_in_any_log_line(capsys, monkeypatch):
    monkeypatch.setenv("EXTRACTION_API_KEY", FAKE_SERVICE_KEY)
    hdr = {"x-api-key": FAKE_SERVICE_KEY, "Authorization": f"Bearer {FAKE_SERVICE_KEY}"}
    for fn in (ok_extractor, failing_extractor, blocked_extractor, raising_extractor):
        _post(headers=hdr, extractor_fn=fn)
    _post(headers={"x-api-key": "wrong-" + FAKE_SERVICE_KEY}, extractor_fn=ok_extractor)
    out = capsys.readouterr().out
    assert len(_log_lines(out)) == 5
    for forbidden in (SECRET_NOTE_MARKER, FAKE_SERVICE_KEY, FAKE_PROVIDER_KEY, "株式会社テスト", "山田"):
        assert forbidden not in out


def test_request_log_refuses_content_fields():
    log = telemetry.RequestLog(stream=io.StringIO())
    with pytest.raises(ValueError):
        log.set(note="anything")
    with pytest.raises(ValueError):
        log.set(headers={})


def test_emit_writes_once_and_never_raises():
    class Broken(io.StringIO):
        def write(self, s):
            raise OSError("disk full")

    buf = io.StringIO()
    log = telemetry.RequestLog(stream=buf)
    log.emit(200, telemetry.OK)
    log.emit(500, telemetry.UPSTREAM_ERROR)
    assert len(buf.getvalue().splitlines()) == 1
    telemetry.RequestLog(stream=Broken()).emit(200, telemetry.OK)  # must not raise


def test_unexpected_handler_error_still_logs(capsys, monkeypatch):
    import jp_extraction_service.handler as h

    def boom(*a, **k):
        raise RuntimeError(f"bug {SECRET_NOTE_MARKER}")

    monkeypatch.setattr(h, "_parse_event_payload", boom)
    res = _post(extractor_fn=ok_extractor)
    assert res["statusCode"] == 500 and SECRET_NOTE_MARKER not in res["body"]
    out = capsys.readouterr().out
    (e,) = _log_lines(out)
    assert e["status"] == 500 and e["error_class"] == "RuntimeError" and SECRET_NOTE_MARKER not in out


def test_price_matches_live_gate_and_core_eval():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
    import live_gate

    assert live_gate.PRICE_IN_INR == telemetry.PRICE_IN_INR_PER_TOKEN
    assert live_gate.PRICE_OUT_INR == telemetry.PRICE_OUT_INR_PER_TOKEN


@pytest.mark.parametrize("extractor,message", [
    (failing_extractor, "The extraction call to the model provider failed. Please try again later."),
    (raising_extractor, "The extraction call to the model provider failed. Please try again later."),
    (blocked_extractor, "The model output was blocked by a security check."),
])
def test_error_responses_never_echo_provider_text(capsys, extractor, message):
    res = _post(extractor_fn=extractor)
    body = json.loads(res["body"])
    assert res["statusCode"] == 502 and body["error"] == message
    # "402" is checked in the error text only: the random request_id in the body can contain "402" by chance.
    assert SECRET_NOTE_MARKER not in res["body"] and "402" not in body["error"] and "canary" not in body["error"]
    assert body["request_id"] == res["headers"]["X-Request-Id"]


def test_config_errors_are_generic(monkeypatch, capsys):
    import jp_extraction_service.handler as h

    def broken_import():
        raise ImportError(f"No module named crm_extractor at /secret/path/{SECRET_NOTE_MARKER}")

    monkeypatch.setattr(h, "_get_default_extractor", broken_import)
    res = h.handle_extract({"note": NOTE})
    body = json.loads(res["body"])
    assert res["statusCode"] == 500 and body["error"] == "Service configuration error." and body["error_class"] == "ImportError"
    assert "/secret/path" not in res["body"]

    monkeypatch.delenv("AICREDITS_API_KEY", raising=False)
    res = h.handle_extract({"note": NOTE}, extractor_fn=ok_extractor)
    assert res["statusCode"] == 500 and json.loads(res["body"])["error"] == "AICREDITS_API_KEY is not configured"
