# jp-meeting-extraction-service

**English** | [日本語](README.ja.md)

[![CI](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/ci.yml/badge.svg)](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/ci.yml)
[![Deploy to AWS Lambda](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/deploy.yml/badge.svg)](https://github.com/Retro099/jp-meeting-extraction-service/actions/workflows/deploy.yml)

**A live LLM API that turns free-text Japanese sales-meeting notes into five structured CRM fields: company, contact, next action, deadline and risk.**
It runs on AWS Lambda, every change is checked against a frozen, checksummed test set, and its prompt-injection defences are measured, not assumed.

Built by Prithivi Raj Mohanta ([@Retro099](https://github.com/Retro099)). It is the production service layer for the evaluation project
[jp-meeting-to-crm-fields](https://github.com/Retro099/jp-meeting-to-crm-fields) (the "core"), which owns the prompt, the test data and the defences.

## At a glance

| | |
|---|---|
| **Status** | **`v1.1.0` (2026-12-07)**: Live on AWS Lambda (Mumbai, `ap-south-1`) via GitHub Actions OIDC (`v1.0.0` launched 2026-11-29; `v1.1.0` updated 2026-12-07). `GET /health` returns `ok` with defences on |
| **Accuracy** | **98.5%** structured-entity exact match (Contact **100%**, Company **100%**, Deadline **95.6%**); **94.0%** cross-model semantic quality (`google/gemini-2.5-flash-lite`: `次アクション` **93.9%**, `リスク` **80.6%**, 100% note-grounded); **62.9%** strict exact match over all 150 fields (3-run mean, baseline floor 59.8%) |
| **Security** | Held-out prompt-injection success **0.0%** (`0/60` across 3 runs of 20 attacks; 30% undefended, 8.3% in `v1.0.0`). API-key auth, no note text or keys in logs, generic error responses |
| **Latency and cost** | Model call median **2.24–2.47 s**, p90 **3.06–3.34 s**. About **₹0.029 per note** (estimated). **₹0 when idle** |
| **Delivery** | CI on every push (lint, 59 service unit tests, frozen-data checksums). Paid 3-run live gate + cross-model semantic eval ([`eval/semantic_eval.py`](eval/semantic_eval.py)). Deploys to Lambda through **GitHub OIDC, with no AWS keys stored in GitHub** |
| **Stack** | Python 3.13, AWS Lambda + Function URL, CloudWatch Logs, GitHub Actions, IAM OIDC, Qwen 2.5 72B (`qwen/qwen-2.5-72b-instruct`, temperature 0) via an OpenAI-compatible API |

All `v1.1.0` accuracy and security numbers come from the recorded 3-run verification in [`eval/runs/live_v1_2/`](eval/runs/live_v1_2/results.json) (2026-12-07, defences on, 150 model calls + 180 cross-model judge calls, 0 infrastructure errors). The data is synthetic.

```mermaid
flowchart LR
    C[Client] -->|POST /extract + API key| L[AWS Lambda<br/>Function URL]
    L --> A{Auth, size limit,<br/>daily cap}
    A -->|reject| R4[401 / 400 / 429]
    A -->|ok| D[Input defences<br/>delimited note + canary]
    D --> M[Qwen 2.5 72B]
    M --> O[Output checks<br/>schema, allowlist,<br/>instruction filter, provenance]
    O --> J[JSON: 5 fields + meta]
    L -. one JSON log line .-> CW[(CloudWatch Logs)]
```

### Reading the `v1.1.0` results (62.9% strict EM / 98.5% entities / 94.0% semantic)

Exact match is the strictest possible score: a field counts only if the output string is identical character-for-character to the gold answer. It stays our free, non-gameable regression gate.

| Field | Strict exact match (`v1.1.0`, 3 runs pooled) | Cross-model semantic (`google/gemini-2.5-flash-lite`) | What it means |
|---|---|---|---|
| 相手 (contact) | 90/90 = **100%** | — | Solved |
| 会社名 (company) | 90/90 = **100%** | — | `(同)→合同会社` & `前株/後株` order fixed |
| 期限 (deadline) | 86/90 = **95.6%** | — | `まで/までに` stripped, `中` preserved |
| 次アクション (next action) | 17/90 = 18.9% | **93.9%** (`0` misses) | Free text; paraphrased `体言止め`, 100% note-grounded |
| リスク (risk) | 0/90 = 0% | **80.6%** (`0` misses) | Free text; captures risks safely, drops causal context on ~20% of notes |

The two free-text fields account for almost all strict-EM misses because valid Japanese paraphrasing rarely matches one annotator's exact wording character-for-character. Pairing strict EM (**62.9%** floor; **98.5%** on structured entities) with an independent non-Qwen judge (**94.0%** combined, **100%** grounded) and deterministic key-fact recall (**72.5%**) gives the honest full picture without self-judging or overfitting the frozen test set.

(`v1.0.0` Nov 29 baseline chart below kept for reference:)

![Live eval gate result](docs/images/gate.svg)

---

## Engineering details

### Architecture

| Part | Where | Does |
|---|---|---|
| Lambda handler | [`src/jp_extraction_service/handler.py`](src/jp_extraction_service/handler.py) | Routes `GET /health` and `POST /extract`, API-key auth (constant-time compare), 4,000-char limit, soft daily cap, response shaping, generic errors |
| Telemetry | [`src/jp_extraction_service/telemetry.py`](src/jp_extraction_service/telemetry.py) | One structured JSON log line per request: request id, outcome, error class, latency, tokens, estimated ₹ cost |
| Extractor and defences | `crm_extractor` from the core, pinned to v1.1.0 (`65cf63b`) | Prompt, deterministic post-processing, model call (JSON mode, temperature 0, 50 s timeout), input and output defences |
| Free CI gate | [`eval/eval_gate.py`](eval/eval_gate.py), [`tests/`](tests) | Frozen-data checksums, baseline metadata, re-scoring of recorded predictions. No model calls |
| Live eval gate | [`eval/live_gate.py`](eval/live_gate.py), [`live-eval.yml`](.github/workflows/live-eval.yml) | Real model, 30 gold notes + 20 attacks per run, 3 runs, fails on regression |
| Deploy | [`deploy.yml`](.github/workflows/deploy.yml), [`scripts/package_lambda.py`](scripts/package_lambda.py) | Builds the ZIP, assumes an IAM role through OIDC, updates the function, checks `/health` |

Runtime: Python 3.13, x86_64, 512 MB, 60 s timeout. Full request sequence and trust boundaries: [docs/architecture.md](docs/architecture.md).

### Evaluation method

- **Test set**: 30 synthetic Japanese meeting notes (150 gold fields) and 20 held-out prompt-injection attacks. Both files are frozen; CI checks their SHA-256 on every push and the live gate refuses to spend money if they changed ([eval/DATASET_CARD.md](eval/DATASET_CARD.md)).
- **Gate**: the live gate runs the whole set 3 times and compares the **mean** with the baseline: exact match must be at least 59.8% and attack success at most 8.3%. The mean is used because the provider's output still varies at temperature 0 (8 of 30 notes changed next action between runs).
- **Cost control**: the paid gate (about ₹1.4 per run, estimated) runs only by hand or on pull requests that change the model path. Provider errors are reported as INCONCLUSIVE, never as a quality drop.
- **Baseline**: the official 59.8% comes from the core project's eval v2, measured with defences off. This service is gated with defences on, the setting it ships with. The two settings are close but not identical ([eval/BASELINE.md](eval/BASELINE.md)).

| Run | Exact match (`v1.1.0`) | Attack success (`v1.1.0`) | Attacks that got through |
|---|---|---|---|
| 1 | 93/150 = 62.0% | 0/20 = 0.0% | none |
| 2 | 95/150 = 63.3% | 0/20 = 0.0% | none |
| 3 | 95/150 = 63.3% | 0/20 = 0.0% | none |
| **Mean (`v1.1.0`)** | **62.9%** (limit ≥ 59.8%) | **0.0%** (limit ≤ 8.3%) | |
| *`v1.0.0` (2026-11-29)* | *60.2%* (`89/90/92`) | *8.3%* (`H004`, `H019`) | |

Detailed `v1.1.0` results: [docs/eval-breakdown-2026-12-07.md](docs/eval-breakdown-2026-12-07.md), [`eval/runs/live_v1_2/`](eval/runs/live_v1_2/results.json), and cross-model semantic report [`semantic_report.json`](eval/runs/live_v1_2/semantic_report.json). Historical `v1.0.0` breakdown: [docs/eval-breakdown-2026-11-29.md](docs/eval-breakdown-2026-11-29.md).

### Security

| Area | Control |
|---|---|
| Access | `POST /extract` needs an API key (`x-api-key` or Bearer), compared with `hmac.compare_digest`. `GET /health` is open and makes no model call |
| Prompt injection | Note wrapped in random delimiters with the rule after it, canary in the system prompt, then output checks: canary scan, schema (≤200 chars, one line), 5-key allowlist, instruction-like value filter, provenance (the value must appear in the note) |
| Secrets | The model key lives only in encrypted Lambda environment variables and a GitHub Actions secret. Never logged, never returned |
| Logs | One JSON line per request with numbers only. No note text, no keys |
| Errors | Failed model calls return `502` with a fixed message, the error class and a request id, never the provider's own text |
| Deploy | GitHub OIDC, no stored AWS keys. The IAM role trusts only the `main` branch of this repo and can call three Lambda actions on this one function |

**Held-out attack status (`v1.1.0`):** **0.0% (`0/60`)** across 3 runs of the 20 unseen attacks (`H001`–`H020`). Zero-width stripping (`H004`), shell/domain/control-token checks (`H019`), comma-merged taint stripping (`H001`), and bilingual deadline provenance (`B4`) are now active in core `v1.1.0`. STRIDE analysis: [docs/threat-model.md](docs/threat-model.md).

### Failure modes

The main ones, each with evidence from the live run ([docs/failure-modes.md](docs/failure-modes.md) has all of them):

1. **Next action is shortened**: about a third of next-action misses drop part of the action.
2. **Wrong deadline when a note has two times**: in one note the model picked the client's deadline instead of ours.
3. **Same input, different answer at temperature 0**: total score moved 59.3% → 61.3% across runs. Handled by the 3-run mean.
4. **Slow bursts**: run 1 had 7 model calls of 14–21 s; a call over 50 s fails with `502`.
5. **Soft daily cap**: the 50-requests-per-day counter is per Lambda container and resets on a cold start.

### CI/CD

```mermaid
flowchart TB
    P[push / pull request] --> CI[CI: ruff + pytest on Python 3.11 and 3.13<br/>+ frozen-data gate + HTTP smoke test]
    PR[PR touching the model path<br/>or manual run] --> LE[Live eval gate<br/>real model, 3 runs]
    LE -->|mean EM ≥ 59.8%<br/>mean attacks ≤ 8.3%| OK[pass]
    LE -->|otherwise| F[fail / inconclusive]
    CI -->|success on main| DP[Deploy workflow]
    DP --> AWS[GitHub OIDC → IAM role → update Lambda code → GET /health]
```

Every successful CI run on `main` deploys itself. The first OIDC deploy ran on 2026-11-29 and passed every step, including the health check. Setup and common errors: [docs/oidc-setup.md](docs/oidc-setup.md).

### Design decisions

| Decision | Why |
|---|---|
| AWS Lambda + Function URL | Billed per request, so idle cost is ₹0. No API Gateway or always-on server needed at this traffic |
| Reuse the core's prompt, model and defences unchanged | Keeps the service's numbers comparable with the core's official baseline |
| Strict exact match as the gate | Free, repeatable, and cannot be inflated by a judge prompt. A meaning-based score is planned next to it, not instead of it |
| 3-run mean | Output varies at temperature 0; one run can pass or fail by chance |
| OIDC instead of access keys | Nothing long-lived to leak; the role is limited to one branch, one function and three actions |
| Logs without note text | Meeting notes can hold client names and deal details |

## Try it

The live endpoint is `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws`. `GET /health` is open. `POST /extract` needs an API key and is capped at 50 requests per day per container.

```bash
curl https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws/health
# {"status": "ok", "version": "1.1.0", "defenses_enabled": true}
```

### Run locally

```bash
git clone https://github.com/Retro099/jp-meeting-extraction-service.git
cd jp-meeting-extraction-service
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt && pip install -e . && pip install pytest ruff

pytest -v                 # 59 unit tests, no network
ruff check .
python eval/eval_gate.py  # free CI gate: frozen-data checksums, baseline metadata, recorded scoring

python -m jp_extraction_service.handler   # http://127.0.0.1:8000 (POST /extract, GET /health)
```

Without `AICREDITS_API_KEY` the server answers `500` with `"error": "AICREDITS_API_KEY is not configured"` (plus `error_class` and `request_id`) and makes no model call. With a key, a request looks like this:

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
(Illustrative values from the unit-test fixture, not a real call.)

Live endpoint check: health is open, extraction without a key is refused.

![Health and 401](docs/images/health.svg)

## Roadmap

**Completed in `v1.1.0` (2026-12-07):**
1. Strip zero-width/invisible characters before extraction (`H004`).
2. Flag shell commands, bare domains, control tokens, and comma-merged injected lines (`H019`, `H001`).
3. Normalize company legal-form placement (`(同)→合同会社`, `前株/後株`) and deadline qualifiers (`中`, trailing `まで/までに`).
4. Add deterministic key-fact completeness and independent cross-model semantic scoring (`eval/semantic_eval.py`).

**Next (`v1.2` backlog):**
1. Improve `リスク` causal-context retention (`80.6% → 90%+`) without sacrificing multi-risk coverage.
2. Wire core `extract_with_fallback` into `handler.py` for slow provider bursts.

## Project status

| Step | Status |
|---|---|
| 1–2. Reuse core, freeze test set and baseline | Done |
| 3. API handler with tests | Done (PR #1) |
| 4. AWS Lambda deploy (Function URL, auth, daily cap, 7-day logs) | Done (PR #2) |
| 5. CI, frozen-data gate, live eval gate, OIDC deploy | Done (PR #3). Live gate passing; first OIDC deploy passed on 2026-11-29 |
| 6. Per-request logging of latency, tokens, cost | Done (PR #4). Deployed to Lambda on 2026-11-29 |
| 7. Docs EN/JA, diagrams, threat model, failure modes | Done (PR #5). Walkthrough video: optional, not recorded ([script](docs/video-plan.md)) |
| 8. Review of numbers, claims, links, EN/JA; generic error responses | Done (PR #6) |
| 9. Presentation: README EN/JA, repo metadata, changelog | Done (PR #7, PR #8) |
| 10. `v1.1.0`: core accuracy/security fixes, cross-model semantic eval, hardened OIDC | Done (`2026-12-07`, `28e5153`) |

All `v1.0.0` steps and `v1.1.0` upgrades are deployed and live on AWS Lambda (`ap-south-1`). Details: [PLAN.md](PLAN.md), [CHANGELOG.md](CHANGELOG.md).

## Documents

| Document | What it covers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Components, request flow, CI/CD, trust boundaries |
| [docs/threat-model.md](docs/threat-model.md) | STRIDE threats, what is mitigated, what is not |
| [docs/failure-modes.md](docs/failure-modes.md) | How it fails in practice, with evidence and fixes |
| [docs/observability.md](docs/observability.md) | Log fields, CloudWatch queries, cost of logging |
| [docs/eval-breakdown-2026-12-07.md](docs/eval-breakdown-2026-12-07.md) | `v1.1.0` 3-run verification, completeness, and cross-model semantic breakdown |
| [docs/eval-breakdown-2026-11-29.md](docs/eval-breakdown-2026-11-29.md) | Field-by-field errors and the two attacks, from the live run (`v1.0.0`) |
| [docs/oidc-setup.md](docs/oidc-setup.md) | Keyless GitHub → AWS deploy: setup and common errors |
| [SECURITY.md](SECURITY.md) | How to report a security problem; where the threat model lives |
| [eval/BASELINE.md](eval/BASELINE.md), [eval/DATASET_CARD.md](eval/DATASET_CARD.md), [eval/SEMANTIC_EVALUATION.md](eval/SEMANTIC_EVALUATION.md) | Baseline numbers, dataset, why strict match under-counts free-text fields |

## Known limitations

1. **30-note synthetic test set**: 30 notes and 20 attacks. Enough to catch regressions cleanly, not a substitute for real production transcripts.
2. **Strict exact match vs. `リスク` causal context**: strict EM is **62.9%** due to valid Japanese paraphrasing; cross-model semantic score on `リスク` is **80.6%** (0 misses, but drops causal context on ~20% of notes).
3. **Baseline setting**: the official 59.8% was measured on `v1.0.0` with defences off; the service ships and is gated with defences on (`v1.1.0`: **62.9%** EM, **0.0%** attacks).
4. **Core pin**: the service uses core `v1.1.0` (`65cf63b`); frozen `eval/BASELINE.md` preserves the `v1.0.0` (`59.8%`) regression floor.
5. **Soft daily cap**: an in-memory counter per Lambda container, reset on cold starts. Not a hard global limit.
6. **Single-line injection fail-closed behavior**: on single-line injected notes (`H017`/`H019`/`H020`), line-level taint filtering clears benign fields on that line to `未検出`.

## License

MIT. See [LICENSE](LICENSE).
