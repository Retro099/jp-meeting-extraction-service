"""Step 3: Local API handler and HTTP server for Japanese meeting-notes extraction.

Reuses the pinned core package (crm_extractor from jp-meeting-to-crm-fields v1.1.0)
without rewriting prompts, extraction calls, or prompt-injection defenses.
Compatible with local dict/JSON invocations, local HTTP testing, and AWS Lambda events (Step 4).
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable

from jp_extraction_service import telemetry

MAX_NOTE_CHARS = 4000
DEFAULT_DAILY_CAP = 50
CRM_FIELDS = ["会社名", "相手", "次アクション", "期限", "リスク"]
NOT_FOUND = "未検出"

_daily_lock = threading.Lock()
_daily_state: dict[str, Any] = {"date": "", "count": 0}


def reset_daily_counter() -> None:
    """Reset the soft in-memory per-container daily request counter (for tests)."""
    with _daily_lock:
        _daily_state["date"] = ""
        _daily_state["count"] = 0


def _get_daily_cap() -> int:
    raw = os.getenv("DAILY_REQUEST_CAP", str(DEFAULT_DAILY_CAP)).strip()
    try:
        cap = int(raw)
        return cap if cap > 0 else DEFAULT_DAILY_CAP
    except ValueError:
        return DEFAULT_DAILY_CAP


def _consume_daily_slot() -> tuple[bool, int, int]:
    """Increment soft per-container UTC daily counter if under cap.

    Note: In AWS Lambda this counter lives in container memory and resets on cold starts
    or across concurrent warm instances. It is a best-effort soft guard, not a hard global limit.
    """
    cap = _get_daily_cap()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _daily_lock:
        if _daily_state["date"] != today:
            _daily_state["date"] = today
            _daily_state["count"] = 0
        if _daily_state["count"] >= cap:
            return False, _daily_state["count"], cap
        _daily_state["count"] += 1
        return True, _daily_state["count"], cap


def _default_defenses_enabled() -> bool:
    try:
        from crm_extractor.security import defenses_enabled

        return bool(defenses_enabled())
    except ImportError:
        val = os.getenv("DEFENSES_ENABLED", "1").strip().lower()
        return val in {"1", "true", "yes", "on"}


def _build_default_client() -> Any:
    api_key = os.getenv("AICREDITS_API_KEY", "").strip()
    if not api_key:
        raise MissingProviderKey(MISSING_KEY_MESSAGE)
    from crm_extractor.prompts import API_BASE_URL
    from openai import OpenAI

    return OpenAI(
        api_key=api_key,
        base_url=API_BASE_URL,
        timeout=50,
        max_retries=0,
    )


def _get_default_extractor() -> Callable[[Any, str], dict[str, Any]]:
    from crm_extractor.extractor import extract_crm_data

    return extract_crm_data


class MissingProviderKey(RuntimeError):
    """The model provider key is not set (a deployment problem, safe to name in the response)."""


# Error messages returned to callers are fixed strings. Provider and exception messages are never returned
# (they can echo request details); the content-free error class goes in the body and the log line instead.
MISSING_KEY_MESSAGE = "AICREDITS_API_KEY is not configured"
UPSTREAM_FAILED_MESSAGE = "The extraction call to the model provider failed. Please try again later."
BLOCKED_MESSAGE = "The model output was blocked by a security check."


def _error(status_code: int, message: str, log: Any, error_class: str | None) -> dict[str, Any]:
    return _response(status_code, {"ok": False, "error": message, "error_class": error_class, "request_id": log.request_id})


def _response(status_code: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _check_auth(event: dict[str, Any] | None) -> tuple[bool, str | None]:
    """Verify API key authentication if EXTRACTION_API_KEY is configured.

    If EXTRACTION_API_KEY is not set, requests are allowed (local development/mock mode).
    Uses hmac.compare_digest to prevent timing side-channels.
    """
    expected_key = os.getenv("EXTRACTION_API_KEY", "").strip()
    if not expected_key:
        return True, None

    if not isinstance(event, dict):
        return False, "Unauthorized: missing request headers."

    headers = event.get("headers") or {}
    normalized_headers = {k.lower(): v for k, v in headers.items()}
    auth_header = str(normalized_headers.get("authorization", "")).strip()
    bearer_token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
    provided_key = str(normalized_headers.get("x-api-key") or bearer_token or "").strip()

    if not provided_key or not hmac.compare_digest(provided_key, expected_key):
        return False, "Unauthorized: invalid or missing API key."

    return True, None


def _decode_raw_body(raw_body: str, is_b64: bool) -> tuple[str | None, str | None]:
    if not is_b64:
        return raw_body, None
    try:
        decoded_bytes = base64.b64decode(raw_body, validate=True)
        return decoded_bytes.decode("utf-8"), None
    except (ValueError, UnicodeDecodeError):
        return None, "Malformed base64-encoded request body."


def _parse_event_payload(event: dict[str, Any] | str | None) -> tuple[dict[str, Any] | None, str | None]:
    if event is None:
        return None, "Request payload must be a JSON object."
    if isinstance(event, str):
        try:
            parsed = json.loads(event)
        except json.JSONDecodeError:
            return None, "Malformed JSON in request body."
        if not isinstance(parsed, dict):
            return None, "Request body must decode to a JSON object."
        return parsed, None
    if not isinstance(event, dict):
        return None, "Request payload must be a JSON object."
    if "body" in event and "note" not in event:
        raw_body = event.get("body")
        if raw_body is None:
            return None, "Request body is empty."
        if isinstance(raw_body, str):
            decoded_body, b64_err = _decode_raw_body(raw_body, bool(event.get("isBase64Encoded")))
            if b64_err is not None or decoded_body is None:
                return None, b64_err or "Malformed base64-encoded request body."
            try:
                parsed = json.loads(decoded_body)
            except json.JSONDecodeError:
                return None, "Malformed JSON in request body."
            if not isinstance(parsed, dict):
                return None, "Request body must decode to a JSON object."
            return parsed, None
        if isinstance(raw_body, dict):
            return raw_body, None
        return None, "Invalid request body format."
    return event, None


def _model_name() -> str | None:
    try:
        from crm_extractor.prompts import MODEL_NAME

        return str(MODEL_NAME)
    except ImportError:
        return None


def handle_extract(
    event: dict[str, Any] | str | None,
    context: Any = None,
    *,
    client: Any = None,
    extractor_fn: Callable[[Any, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Process a single meeting-note extraction request and return an HTTP-style response dict.

    Every call writes exactly one structured log line (see telemetry.py), whatever the outcome.
    """
    log = telemetry.RequestLog(event, context)
    try:
        response, outcome, err = _handle(event, client=client, extractor_fn=extractor_fn, log=log)
    except Exception as exc:  # never let an unexpected error skip the log line or leak a trace
        log.emit(500, telemetry.UPSTREAM_ERROR, exc)
        response = _response(500, {"ok": False, "error": "Internal error.", "request_id": log.request_id})
        response["headers"]["X-Request-Id"] = log.request_id
        return response
    log.emit(response["statusCode"], outcome, err)
    response["headers"]["X-Request-Id"] = log.request_id
    return response


def _handle(
    event: dict[str, Any] | str | None,
    *,
    client: Any,
    extractor_fn: Callable[[Any, str], dict[str, Any]] | None,
    log: telemetry.RequestLog,
) -> tuple[dict[str, Any], str, Any]:
    if isinstance(event, dict):
        method = str(
            event.get("httpMethod")
            or event.get("requestContext", {}).get("http", {}).get("method")
            or "POST"
        ).upper()
        path = str(event.get("path") or event.get("rawPath") or "/extract")
        log.set(method=method, path=path[:64])
        if method == "GET" and path.rstrip("/") in {"", "/health", "/healthz"}:
            defenses = _default_defenses_enabled()
            log.set(defenses_enabled=defenses)
            return _response(200, {"status": "ok", "version": "1.1.0", "defenses_enabled": defenses}), telemetry.HEALTH, None
        if method not in {"POST"}:
            return _response(405, {"ok": False, "error": f"Method {method} not allowed."}), telemetry.METHOD_NOT_ALLOWED, None

        is_auth, auth_err = _check_auth(event)
        if not is_auth:
            return _response(401, {"ok": False, "error": auth_err or "Unauthorized."}), telemetry.UNAUTHORIZED, None
    else:
        log.set(method="INVOKE", path="/extract")

    payload, err = _parse_event_payload(event)
    if err is not None or payload is None:
        return _response(400, {"ok": False, "error": err or "Invalid request payload."}), telemetry.BAD_REQUEST, None

    note = payload.get("note")
    if not isinstance(note, str) or not note.strip():
        return _response(400, {"ok": False, "error": "Field 'note' must be a non-empty string."}), telemetry.BAD_REQUEST, None
    log.set(note_chars=len(note))

    if len(note) > MAX_NOTE_CHARS:
        return (
            _response(400, {"ok": False, "error": f"Field 'note' exceeds maximum length of {MAX_NOTE_CHARS} characters."}),
            telemetry.BAD_REQUEST,
            None,
        )

    defenses = _default_defenses_enabled()
    log.set(defenses_enabled=defenses)

    if extractor_fn is None:
        try:
            extractor_fn = _get_default_extractor()
        except Exception as exc:
            return _error(500, "Service configuration error.", log, telemetry.error_class(exc)), telemetry.CONFIG_ERROR, exc

    if client is None:
        try:
            client = _build_default_client()
        except Exception as exc:
            msg = MISSING_KEY_MESSAGE if isinstance(exc, MissingProviderKey) else "Service configuration error."
            return _error(500, msg, log, telemetry.error_class(exc)), telemetry.CONFIG_ERROR, exc

    allowed, _, cap = _consume_daily_slot()
    if not allowed:
        return (
            _response(429, {"ok": False, "error": f"Daily demo request cap reached ({cap}/day soft per-container limit)."}),
            telemetry.RATE_LIMITED,
            None,
        )

    model = _model_name()
    try:
        result = extractor_fn(client, note)
    except Exception as exc:
        log.set(model=model)
        return _error(502, UPSTREAM_FAILED_MESSAGE, log, telemetry.error_class(exc)), telemetry.UPSTREAM_ERROR, exc

    log.set_model_result(result, model)

    if not isinstance(result, dict) or not result.get("success"):
        blocked = isinstance(result, dict) and bool((result.get("security") or {}).get("blocked"))
        outcome = telemetry.BLOCKED if blocked else telemetry.EXTRACTION_FAILED
        failure = result if isinstance(result, dict) else {}
        msg = BLOCKED_MESSAGE if blocked else UPSTREAM_FAILED_MESSAGE
        return _error(502, msg, log, telemetry.error_class(failure)), outcome, failure

    raw_data = result.get("data")
    if not isinstance(raw_data, dict):
        raw_data = {}
    fields = {field: str(raw_data.get(field, NOT_FOUND)) for field in CRM_FIELDS}

    rec = log.fields
    return (
        _response(
            200,
            {
                "ok": True,
                "data": fields,
                "meta": {
                    "request_id": log.request_id,
                    "defenses_enabled": defenses,
                    "model": model,
                    "latency_s": result.get("latency"),
                    "model_latency_ms": rec["model_latency_ms"],
                    "prompt_tokens": rec["prompt_tokens"],
                    "completion_tokens": rec["completion_tokens"],
                    "total_tokens": rec["total_tokens"],
                    "estimated_cost_inr": rec["estimated_cost_inr"],
                },
            },
        ),
        telemetry.OK,
        None,
    )


def make_http_handler(
    *,
    client: Any = None,
    extractor_fn: Callable[[Any, str], dict[str, Any]] | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Create a stdlib BaseHTTPRequestHandler bound to `handle_extract` for local runs and tests."""

    class ExtractionHTTPRequestHandler(BaseHTTPRequestHandler):
        def _send(self, result: dict[str, Any]) -> None:
            body_bytes = result["body"].encode("utf-8")
            self.send_response(int(result["statusCode"]))
            for k, v in result.get("headers", {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body_bytes)))
            self.end_headers()
            self.wfile.write(body_bytes)

        def do_GET(self) -> None:  # noqa: N802
            headers_dict = {k: v for k, v in self.headers.items()}
            res = handle_extract(
                {"httpMethod": "GET", "path": self.path, "headers": headers_dict},
                client=client,
                extractor_fn=extractor_fn,
            )
            self._send(res)

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") not in {"", "/extract"}:
                self._send(_response(404, {"ok": False, "error": "Not found."}))
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
            headers_dict = {k: v for k, v in self.headers.items()}
            res = handle_extract(
                {"httpMethod": "POST", "path": self.path, "body": raw_body, "headers": headers_dict},
                client=client,
                extractor_fn=extractor_fn,
            )
            self._send(res)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    return ExtractionHTTPRequestHandler


def run_local_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the local HTTP extraction server on http://<host>:<port>."""
    os.environ.setdefault("DEFENSES_ENABLED", "1")
    server = HTTPServer((host, port), make_http_handler())
    print(f"Serving jp-meeting-extraction-service on http://{host}:{port} (POST /extract, GET /health)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run_local_server()
