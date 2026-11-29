"""Step 6: per-request logging of latency, tokens and cost.

One JSON object per request, written as a single line to stdout. AWS Lambda sends stdout to CloudWatch Logs
(log group /aws/lambda/<function>, 7-day retention set in step 4), so no extra AWS resource or cost is needed.
Writing to stdout directly (not through `logging`) matters: with Lambda's default plain-text log format the Python
runtime's root log level is WARN, so an INFO record from `logging` would never reach CloudWatch.

What is logged: ids, timings, token counts, estimated cost, outcome and error *class*.
What is never logged: the note text, extracted field values, request headers, API keys, upstream error messages
(they can echo request content). `note_chars` is the length of the note only.
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import datetime, timezone
from typing import Any, TextIO

SCHEMA_VERSION = 1
LOG_EVENT = "extract_request"

# INR per token for qwen/qwen-2.5-72b-instruct, from the public AICredits GET /api/models price on 2026-10-23
# (the same constants as core eval v2, eval/eval_v2.py, and eval/live_gate.py). Estimate only; the AICredits
# dashboard is the real charge.
PRICE_SOURCE = "AICredits /api/models price for qwen/qwen-2.5-72b-instruct, 2026-10-23 (core eval v2)"
PRICE_IN_INR_PER_TOKEN = 3.5872703118e-05
PRICE_OUT_INR_PER_TOKEN = 3.985855902e-05

# Outcome names (stable; used in CloudWatch Logs Insights queries in docs/observability.md).
OK = "ok"
HEALTH = "health"
BAD_REQUEST = "bad_request"
UNAUTHORIZED = "unauthorized"
METHOD_NOT_ALLOWED = "method_not_allowed"
NOT_FOUND = "not_found"
RATE_LIMITED = "rate_limited"
CONFIG_ERROR = "config_error"
UPSTREAM_ERROR = "upstream_error"  # the extractor raised
EXTRACTION_FAILED = "extraction_failed"  # the extractor returned success=False (API error, bad JSON)
BLOCKED = "blocked"  # the core defences blocked the output (e.g. canary leak)

_cold_start = True
_FORBIDDEN_KEYS = {"note", "data", "raw", "raw_data", "headers", "body", "error", "api_key", "authorization"}


def estimate_cost_inr(prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    """Estimated INR for one call. None when the provider returned no token counts (e.g. a failed call)."""
    if prompt_tokens is None and completion_tokens is None:
        return None
    return round((prompt_tokens or 0) * PRICE_IN_INR_PER_TOKEN + (completion_tokens or 0) * PRICE_OUT_INR_PER_TOKEN, 6)


def new_request_id(event: Any = None, context: Any = None) -> str:
    """Lambda's aws_request_id when running in Lambda, else the Function URL / API Gateway request id, else a UUID4."""
    rid = getattr(context, "aws_request_id", None)
    if isinstance(rid, str) and rid:
        return rid
    if isinstance(event, dict):
        rc = event.get("requestContext")
        if isinstance(rc, dict) and isinstance(rc.get("requestId"), str) and rc["requestId"]:
            return rc["requestId"]
    return str(uuid.uuid4())


def take_cold_start() -> bool:
    """True only for the first request handled by this process (a Lambda cold start)."""
    global _cold_start
    was, _cold_start = _cold_start, False
    return was


def error_class(result_or_exc: Any) -> str | None:
    """A short, content-free label for a failure. Never the error message itself."""
    if result_or_exc is None:
        return None
    if isinstance(result_or_exc, BaseException):
        return type(result_or_exc).__name__
    if isinstance(result_or_exc, dict):
        if (result_or_exc.get("security") or {}).get("blocked"):
            return "SecurityBlocked"
        msg = str(result_or_exc.get("error") or "").lower()
        for needle, label in (("402", "ProviderPaymentRequired"), ("insufficient", "ProviderPaymentRequired"),
                              ("429", "ProviderRateLimited"), ("rate limit", "ProviderRateLimited"),
                              ("401", "ProviderAuthError"), ("timed out", "ProviderTimeout"), ("timeout", "ProviderTimeout"),
                              ("connection", "ProviderConnectionError"), ("not valid json", "ModelOutputNotJSON"),
                              ("not a json object", "ModelOutputNotJSON")):
            if needle in msg:
                return label
        return "ExtractionFailed"
    return type(result_or_exc).__name__


class RequestLog:
    """Collects the fields for one request and writes exactly one JSON line when `emit` is called."""

    def __init__(self, event: Any = None, context: Any = None, *, clock=time.perf_counter, stream: TextIO | None = None):
        self._clock = clock
        self._start = clock()
        self._stream = stream
        self._emitted = False
        self.fields: dict[str, Any] = {
            "event": LOG_EVENT,
            "schema_version": SCHEMA_VERSION,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "request_id": new_request_id(event, context),
            "cold_start": take_cold_start(),
            "method": None,
            "path": None,
            "status": None,
            "outcome": None,
            "error_class": None,
            "latency_ms": None,
            "model_latency_ms": None,
            "model": None,
            "prompt_tokens": None,
            "completion_tokens": None,
            "total_tokens": None,
            "estimated_cost_inr": None,
            "defenses_enabled": None,
            "note_chars": None,
        }

    @property
    def request_id(self) -> str:
        return self.fields["request_id"]

    def set(self, **kw: Any) -> "RequestLog":
        bad = _FORBIDDEN_KEYS.intersection(kw)
        if bad:
            raise ValueError(f"refusing to log content fields: {sorted(bad)}")
        self.fields.update(kw)
        return self

    def set_model_result(self, result: Any, model: str | None) -> "RequestLog":
        """Copy only the numbers from a core extractor result (never data, raw text or error messages)."""
        if not isinstance(result, dict):
            return self
        pt, ct = result.get("prompt_tokens"), result.get("completion_tokens")
        lat = result.get("latency")
        self.fields.update({
            "model": model,
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "total_tokens": (pt or 0) + (ct or 0) if (pt is not None or ct is not None) else None,
            "estimated_cost_inr": estimate_cost_inr(pt, ct),
            "model_latency_ms": round(lat * 1000) if isinstance(lat, (int, float)) else None,
        })
        return self

    def emit(self, status: int, outcome: str, err: Any = None) -> dict[str, Any]:
        """Finish the record and write it once. Returns the record (for tests and the response meta)."""
        if self._emitted:
            return self.fields
        self._emitted = True
        self.fields["status"] = status
        self.fields["outcome"] = outcome
        self.fields["error_class"] = error_class(err)
        self.fields["latency_ms"] = round((self._clock() - self._start) * 1000)
        stream = self._stream or sys.stdout
        try:
            stream.write(json.dumps(self.fields, ensure_ascii=False, separators=(",", ":")) + "\n")
            stream.flush()
        except Exception:  # logging must never break a request
            pass
        return self.fields
