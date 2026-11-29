# Architecture

Service: `jp-meeting-extraction-service` · Core: `jp-meeting-to-crm-fields` v1.0.0 (`7e24c95`) · Runtime: AWS Lambda, Python 3.13, x86_64, 512 MB, 60 s timeout, `ap-south-1`.

## 1. Request flow

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant H as Lambda handler<br/>(handler.py)
    participant X as Core extractor<br/>(crm_extractor v1.0.0)
    participant Q as Qwen 2.5 72B<br/>(AICredits API)
    participant L as CloudWatch Logs
    C->>H: POST /extract {"note": "..."} + x-api-key
    H->>H: method check, API key (hmac.compare_digest),<br/>JSON parse, 1–4,000 chars, soft daily cap
    alt rejected
        H-->>C: 400 / 401 / 405 / 429
    else accepted
        H->>X: extract_crm_data(client, note)
        X->>X: wrap note in random NOTE delimiters,<br/>rule after the note, canary in system prompt
        X->>Q: chat completion (JSON mode, temperature 0, 50 s timeout, no retries)
        Q-->>X: JSON + token usage
        X->>X: canary scan → schema check (≤200 chars, one line)<br/>→ 5-key allowlist → instruction-like filter → provenance check
        X-->>H: 5 fields (or failure)
        H-->>C: 200 {"ok", "data", "meta"} or 502
    end
    H-)L: one JSON line: request_id, status, outcome, error_class,<br/>latency, tokens, ₹ estimate (no note text, no keys)
```

The handler does not change prompts or defences; it reuses the core exactly as pinned.
Defences are switched on by the `DEFENSES_ENABLED` Lambda environment variable (the live `/health` reports `"defenses_enabled": true`).

## 2. Components

| Part | Where | Does |
|---|---|---|
| HTTP / Lambda handler | `src/jp_extraction_service/handler.py` | Routing (`GET /health`, `POST /extract`), API-key auth, payload checks, soft daily cap, calls the core, shapes the response |
| Telemetry | `src/jp_extraction_service/telemetry.py` | One structured log line per request (step 6), ₹ cost estimate |
| Core extractor and defences | `crm_extractor` (pinned dependency) | Prompt, model call, the six output-side checks |
| Free CI gate | `eval/eval_gate.py`, `tests/` | Frozen-data checksums, baseline metadata, re-scores recorded predictions; no model calls |
| Live eval gate | `eval/live_gate.py`, `.github/workflows/live-eval.yml` | Real model, 30 gold notes + 20 attacks per run, fails on regression vs `eval/baseline.json` |
| Deploy | `.github/workflows/deploy.yml`, `scripts/package_lambda.py` | Builds the Lambda ZIP and updates the function via OIDC (live since 2026-11-29) |

## 3. CI / CD

```mermaid
flowchart TB
    P[push / pull request] --> CI[CI workflow<br/>ruff + pytest on Python 3.11 and 3.13<br/>+ eval_gate.py + HTTP smoke test]
    PR[PR touching model path<br/>or manual run] --> LE[Live eval gate<br/>paid, 50 calls per run, default 3 runs]
    LE -->|mean EM ≥ 59.8%<br/>mean attacks ≤ 8.3%| OK[pass]
    LE -->|otherwise| F[fail / inconclusive]
    CI -->|success on main| DP[Deploy workflow]
    DP -->|AWS_DEPLOY_ROLE_ARN set, live since 2026-11-29| AWS[OIDC → IAM role → update Lambda code → GET /health]
    DP -->|variable missing| SK[skip with a warning]
```

- No long-lived AWS keys are stored in GitHub. The deploy uses GitHub's OIDC token to assume a narrowly scoped role (`docs/oidc-setup.md`). First successful deploy: [run 46228492791](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46228492791), 2026-11-29.
- The live gate refuses to spend money if the frozen files changed or the key is missing (exit code 3).

## 4. Trust boundaries

| Boundary | What crosses it | Controls in place | Not covered |
|---|---|---|---|
| Internet → handler | Untrusted requests | API key on `POST /extract` (constant-time compare), 4,000-char limit, JSON-only parsing, soft 50/day cap per container | No hard global rate limit; the Function URL itself is public |
| Handler → model provider | The note, over HTTPS | Key read from an encrypted Lambda environment variable, never logged; 50 s timeout | The provider sees the note text |
| Model output → caller | Untrusted model text | Canary scan, schema check, allowlist, instruction-like filter, provenance check | Injected text that is literally in the note (H004, H019) |

## 5. Observability

One JSON line per request to CloudWatch (`/aws/lambda/jp-meeting-extraction-service`, 7-day retention), the same request id in the
`X-Request-Id` header, and latency/tokens/₹ in the response `meta`. Fields, queries and limits: [observability.md](observability.md).

## 6. Cost

- Idle: ₹0 (Lambda and Function URL bill per request; no always-on resources).
- Per extraction: about ₹0.026 estimated with defences on (≈650 prompt + 70 completion tokens).
- Live gate: about ₹0.8 per run for the 30 gold calls (measured tokens); the full 50-call run is estimated at about ₹1.4.
