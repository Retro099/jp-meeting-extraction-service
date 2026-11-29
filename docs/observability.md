# Observability (Step 6): latency, tokens and cost per request

## What gets logged

`src/jp_extraction_service/telemetry.py` writes **one JSON line per request** to stdout, for every outcome
(success, 400/401/405/429 rejections, upstream failures, security blocks, unexpected errors).
On AWS Lambda, stdout goes to CloudWatch Logs, log group `/aws/lambda/jp-meeting-extraction-service` (7-day retention, set in step 4).
It writes to stdout directly instead of using `logging`: with Lambda's default plain-text log format the Python runtime's
root log level is WARN ([AWS docs](https://docs.aws.amazon.com/lambda/latest/dg/python-logging.html)), and the step 3 code never
lowered it, so its `logger.info(...)` line was dropped before reaching CloudWatch.

Example (success):

```json
{"event":"extract_request","schema_version":1,"ts":"2026-11-29T03:46:54.239Z","request_id":"9054676c-2fb2-4041-81ae-08565c6e1cf7","cold_start":true,"method":"POST","path":"/extract","status":200,"outcome":"ok","error_class":null,"latency_ms":2410,"model_latency_ms":2380,"model":"qwen/qwen-2.5-72b-instruct","prompt_tokens":652,"completion_tokens":71,"total_tokens":723,"estimated_cost_inr":0.026219,"defenses_enabled":true,"note_chars":143}
```

| Field | Meaning |
|---|---|
| `request_id` | Lambda `aws_request_id`; else the Function URL `requestContext.requestId`; else a random UUID (local runs). Also returned as the `X-Request-Id` header and in `meta.request_id`. |
| `cold_start` | `true` only for the first request a container handles. |
| `status`, `outcome` | HTTP status and one of `ok`, `health`, `bad_request`, `unauthorized`, `method_not_allowed`, `rate_limited`, `config_error`, `upstream_error`, `extraction_failed`, `blocked`. |
| `error_class` | Short label only, e.g. `ProviderPaymentRequired`, `ProviderRateLimited`, `ProviderTimeout`, `ModelOutputNotJSON`, `SecurityBlocked`, or the exception class name. Never the message. |
| `latency_ms` | Whole request inside the handler (parse, auth, model call, response). |
| `model_latency_ms` | The model call only, as measured by the core extractor. |
| `prompt_tokens`, `completion_tokens`, `total_tokens` | From the provider's `usage`. `null` when the call failed before usage came back. |
| `estimated_cost_inr` | tokens × AICredits list price for `qwen/qwen-2.5-72b-instruct` (₹3.587e-5 per prompt token, ₹3.986e-5 per completion token; public `/api/models`, 2026-10-23, the same constants as core eval v2 and `eval/live_gate.py`). An estimate; the AICredits dashboard is the real charge. |
| `defenses_enabled`, `note_chars` | Security flag, and the note **length** (never the text). |

**Never logged:** the note, extracted field values, request headers, API keys, upstream error messages (they can echo
the request). `RequestLog.set()` refuses content keys, and `tests/test_telemetry.py` sends a marker string and fake keys
through every path and checks none of them reach the log.

**Known gaps (honest limits):**
- When the core extractor fails after the provider has answered (bad JSON, canary block), the pinned core v1.0.0 does not
  return token counts, so that call's tokens and cost are logged as `null` even though it was billed. Fixing this needs a
  core change (new pin), which needs Retro's OK.
- The USD estimate from step 3 was removed: its rates had no recorded source. Cost is reported in ₹ only.

## Cost of the logging itself

No new AWS resources: no metric filters, alarms, dashboards or extra log groups. The only cost is CloudWatch Logs ingestion
and storage for about 0.5 KB per request: at the 50/day soft cap that is under 1 MB a month (7-day retention).
Compare it with the CloudWatch free tier during the billing walkthrough. Idle cost stays ₹0. Logs Insights queries are billed by data scanned, only when someone runs them.

## Reading the logs (CloudWatch Logs Insights)

Open the log group directly (sign in to the AWS console first; region Mumbai):
<https://ap-south-1.console.aws.amazon.com/cloudwatch/home?region=ap-south-1#logsV2:log-groups/log-group/$252Faws$252Flambda$252Fjp-meeting-extraction-service>

The newest log stream should show lines with `"event":"extract_request"`. `GET /health` is free and also writes a line
(`"outcome":"health"`), so calling it is a zero-cost way to produce a fresh line to look for. Reading logs needs AWS
console access or `logs:FilterLogEvents`; the GitHub deploy role deliberately does not have it.

Pick log group `/aws/lambda/jp-meeting-extraction-service`, then:

Per-day calls, errors, latency and cost:
```
filter event = "extract_request" and outcome != "health"
| stats count(*) as requests,
        sum(outcome = "ok") as ok,
        pct(latency_ms, 50) as p50_ms, pct(latency_ms, 90) as p90_ms, max(latency_ms) as max_ms,
        sum(total_tokens) as tokens, sum(estimated_cost_inr) as inr_est
  by bin(1d)
```

Failures by class:
```
filter event = "extract_request" and status >= 400
| stats count(*) by outcome, error_class
```

Find one request (from the `X-Request-Id` header):
```
filter request_id = "<id>"
```

## Live eval results

`eval/live_gate.py` now also records latency and tokens for the 20 attack calls and adds a
"Latency, tokens and estimated cost" table to `results.md` (median, p90, max latency; prompt/completion tokens;
₹ estimate for all 50 calls per run; a warning when some calls returned no token counts). The first live run
(46193802291) predates this, so its artifact only has gold-note tokens: ₹0.79 per run for the 30 gold calls.
