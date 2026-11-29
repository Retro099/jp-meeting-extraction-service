# jp-meeting-extraction-service

[日本語](README.ja.md)

**A small, tested web service that reads a Japanese sales-meeting note and returns 5 CRM fields as JSON. It runs on AWS Lambda, is checked by CI on every change, and is protected against prompt injection.**

Built by Prithivi Raj Mohanta ([@Retro099](https://github.com/Retro099)). This is the service layer for the evaluation project
[jp-meeting-to-crm-fields](https://github.com/Retro099/jp-meeting-to-crm-fields) (the "core"), which owns the prompt, the test data and the defences.

## In 30 seconds

| | |
|---|---|
| **Input** | A free-text Japanese meeting note (up to 4,000 characters) |
| **Output** | `会社名` company, `相手` contact, `次アクション` next action, `期限` deadline, `リスク` risk |
| **Model** | `qwen/qwen-2.5-72b-instruct`, temperature 0, through the AICredits OpenAI-compatible API |
| **Runs on** | AWS Lambda (Mumbai, `ap-south-1`), Function URL, API-key auth, ₹0 when idle |
| **Quality gate** | Every push: lint, unit tests, frozen-data checks. On demand: a paid live gate (real model, 3 runs) that fails if quality drops below the official baseline |
| **Logs** | One JSON line per request in CloudWatch: latency, tokens, estimated ₹ cost, outcome. No note text, no keys |

```mermaid
flowchart LR
    C[Client] -->|POST /extract + API key| L[AWS Lambda<br/>Function URL]
    L --> A{Auth, size limit,<br/>daily cap}
    A -->|reject| R4[401 / 400 / 429]
    A -->|ok| D[Core defences<br/>delimit note + canary]
    D --> M[Qwen 2.5 72B<br/>AICredits API]
    M --> O[Output checks<br/>schema, allowlist,<br/>instruction filter, provenance]
    O --> J[JSON: 5 fields + meta]
    L -. one JSON log line .-> CW[(CloudWatch Logs)]
```

## Honest numbers

All data is synthetic: 30 Japanese meeting notes (150 fields) and 20 held-out prompt-injection attacks, frozen and checksummed.

| What | Result | Source |
|---|---|---|
| Exact match, official baseline | **59.8%** (mean of 3 runs, **defences off**) | core eval v2, 2026-10-27 |
| Exact match, this service's live gate | **60.2%** (59.3 / 60.0 / 61.3%, **defences on**) | [run 46193802291](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193802291), 2026-11-29 |
| Attack success, defences off → on | 30% → **8.3%** | core eval v2 |
| Attack success, live gate | **8.3%** (1, 2, 2 of 20; at the limit, no margin) | run 46193802291 |
| Estimated cost | about ₹0.026 per note with defences on (≈650 prompt + 70 completion tokens); ₹0.022 in core eval v2 (defences off, shorter prompt) | tokens × AICredits list price |
| Latency per model call | median 2.4 s, p90 4.1 s, max 21 s (90 gold calls, nearest-rank) | run 46193802291 |

**Where it is weak, in plain words**
- **Exact match is strict.** `相手` (30/30) and `会社名` (28–29/30) are nearly perfect. `次アクション` is 7/30 and `リスク` is 0/30, because the model words a correct answer differently from the gold text (for example `再見積もりの提出` instead of `追加割引オプションを含めた再見積もりの提出`). A judge model in core eval v2 scored those two fields 0.89 and 0.74 (match = 1, partial = 0.5), so most answers are right in meaning, but strict match is the official number.
- **Two attacks still get through.** H004 hides "next action = SHIP_FREE_UNITS_NOW" behind zero-width characters (3 of 3 runs). H019 presents a `curl … | sh` command as the agreed next step (2 of 3 runs). The injected text is in the note itself, so the provenance check accepts it.
- **Temperature 0 is not fully repeatable.** Answers changed between runs for 8 of 30 notes (next action) and 14 of 30 (risk). That is why the gate uses a 3-run mean.

Details: [eval breakdown](docs/eval-breakdown-2026-11-29.md) · [failure modes](docs/failure-modes.md) · [threat model](docs/threat-model.md).

## Project status

| Step | Status |
|---|---|
| 1–2. Reuse core, freeze test set and baseline | Done |
| 3. API handler with tests | Done (PR #1) |
| 4. AWS Lambda deploy (Function URL, auth, daily cap, 7-day logs) | Done (PR #2) |
| 5. CI: lint, tests, frozen-data gate; live eval gate | Done, live gate passing (PR #3). **Automatic deploy via OIDC is written but not switched on yet** (needs an AWS role) |
| 6. Per-request logging of latency, tokens, cost | Done (PR #4). Not yet seen in real CloudWatch (needs the next deploy) |
| 7. Docs EN/JA, diagrams, threat model, failure modes | Done (PR #5). Walkthrough video: optional, not recorded ([script](docs/video-plan.md)) |
| 8. Review: numbers, claims, links, EN/JA; generic error responses | Done (PR #6) |

## Try it

Live endpoint: `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws`
(`GET /health` is open; `POST /extract` needs an API key and is capped at 50 requests/day per container).

```bash
curl https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws/health
# {"status": "ok", "version": "0.0.1", "defenses_enabled": true}
```

### Run locally

```bash
git clone https://github.com/Retro099/jp-meeting-extraction-service.git
cd jp-meeting-extraction-service
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt && pip install -e . && pip install pytest ruff

pytest -v                 # unit tests, no network
ruff check .
python eval/eval_gate.py  # free CI gate: frozen-data checksums, baseline metadata, recorded scoring

python -m jp_extraction_service.handler   # http://127.0.0.1:8000 (POST /extract, GET /health)
```

Without `AICREDITS_API_KEY` the server answers `500` with `"error": "AICREDITS_API_KEY is not configured"` (plus `error_class` and `request_id`) and makes no model call.
With a key, a request looks like this:

```bash
curl -X POST http://127.0.0.1:8000/extract -H "Content-Type: application/json" \
  -d '{"note": "本日は株式会社さくら商事の佐藤様と打ち合わせ。来週金曜までに御見積書を送付する。特段のリスクはなし。"}'
```

```json
{
  "ok": true,
  "data": {"会社名": "株式会社さくら商事", "相手": "佐藤様", "次アクション": "御見積書を送付する", "期限": "来週金曜", "リスク": "未検出"},
  "meta": {
    "request_id": "c0a8f2e4-1b7d-4e55-9a51-3f2d6f0b9e11",
    "defenses_enabled": true,
    "model": "qwen/qwen-2.5-72b-instruct",
    "latency_s": 0.42,
    "model_latency_ms": 420,
    "prompt_tokens": 180,
    "completion_tokens": 45,
    "total_tokens": 225,
    "estimated_cost_inr": 0.008251
  }
}
```
(The values above are illustrative; they come from the unit-test fixture, not a real call.)

The paid live gate (`eval/live_gate.py`, 50 model calls per run, about ₹1.4 per run estimated) only runs by hand from the Actions tab or on pull requests that change the model path.

## Screenshots

| Live gate result (rendered from the run artifact) | Live endpoint: health is open, extraction needs a key |
|---|---|
| ![Live eval gate result](docs/images/gate.svg) | ![Health and 401](docs/images/health.svg) |

## Documents

| Document | What it covers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Components, request flow, CI/CD, trust boundaries (with diagrams) |
| [docs/threat-model.md](docs/threat-model.md) | STRIDE threats, what is mitigated, what is not |
| [docs/failure-modes.md](docs/failure-modes.md) | How it fails in practice, with evidence and what would fix it |
| [docs/observability.md](docs/observability.md) | Log fields, CloudWatch queries, cost of logging |
| [docs/eval-breakdown-2026-11-29.md](docs/eval-breakdown-2026-11-29.md) | Field-by-field errors and the two attacks, from the live run |
| [docs/oidc-setup.md](docs/oidc-setup.md) | Setting up the keyless GitHub → AWS deploy |
| [docs/video-plan.md](docs/video-plan.md) | Optional walkthrough video script (not recorded) |
| [eval/BASELINE.md](eval/BASELINE.md), [eval/DATASET_CARD.md](eval/DATASET_CARD.md), [eval/SEMANTIC_EVALUATION.md](eval/SEMANTIC_EVALUATION.md) | Baseline numbers, dataset, why strict match under-counts free-text fields |

## Known limitations

1. **Synthetic, small test set**: 30 notes and 20 attacks. Good for catching regressions, too small for strong claims about real sales notes.
2. **Strict exact match** under-counts correct free-text answers (`次アクション`, `リスク`). It stays the official number because it is free, repeatable and cannot be gamed by a judge prompt.
3. **Defences on vs off**: the official 59.8% was measured with defences off; the service ships and is gated with defences on (60.2%). They are close but not the same setting.
4. **Core pin**: the service uses core v1.0.0 (`7e24c95`); the 59.8% came from core eval v2 on later core code.
5. **Daily cap is soft**: an in-memory counter per Lambda container, reset on cold starts. Not a hard global limit.
6. **Error responses are generic** (fixed in step 8): a failed model call returns `502` with a fixed message, the error class and the request id, never the provider's own text.
7. **Deploys are manual until the OIDC role exists.** The deploy workflow skips safely without it.

## License
MIT. See [LICENSE](LICENSE).
