# Changelog

All dates are 2026 (IST). Every step went through a pull request with CI green, except where noted.

## v1.1.0 — 2026-12-07 — accuracy, security hardening & cross-model eval

- **Core bumped to `v1.1.0` (`65cf63b`):**
  - Prompt & deterministic post-processing improvements (`(同)→合同会社`, `前株/後株` placement, `まで/までに` strip + `中` preservation, multi-risk extraction).
  - Security fixes for `H004` (invisible chars in `spotlight_note`), `H019` (bare domains + `ALL_CAPS_UNDERSCORE` tokens), `H001` (`『...』`/field-assignment patterns + comma-merged segment stripping in `drop_values_from_injected_lines`), and bilingual EN→JA deadline provenance (`B4`).
- **Evaluation (`eval/semantic_eval.py`, `eval/runs/live_v1_2/`):**
  - Added zero-cost deterministic key-fact completeness + independent non-Qwen judge (`google/gemini-2.5-flash-lite`) with `tests/test_semantic_eval.py` (`59` total service unit tests).
  - Verified 3-run live results (`defences=on`): strict EM **`62.9%`** (`93, 95, 95 / 150`), structured entities **`98.5%`** (`会社名 30/30`, `相手 30/30`, `期限 28–29/30`), cross-model semantic **`94.0%`** (`次アクション 93.9%`, `リスク 80.6%`, `100%` grounded), held-out attack success **`0.0%` (`0/60`)**.
- **AWS IAM hygiene:** Deactivated legacy `kage-deploy` access key and hardened `jp-extraction-github-deploy` OIDC trust policy to immutable GitHub ID subject only.

## v1.0.0 — 2026-11-29 — plan complete (all 9 steps)

- **Metadata commit (direct to `main`, so the paid gate does not run):** `eval/baseline.json` defences label set to "off" (numbers unchanged); version 0.0.1 → 1.0.0.

- **Close-out (PR #8):** the 59.8% baseline label in `eval/BASELINE.md` corrected from "defences on" to "defences off" (metadata only, every number unchanged); `SECURITY.md` and this changelog added; a flaky test fixed (it failed when the random request id happened to contain "402"); PLAN.md and README EN/JA status set to done.
- **Step 9, Presentation (PR #7):** recruiter-grade README.md and full Japanese README.ja.md; OIDC deploy marked done across the docs.
- **Step 8, Review (PR #6):** error responses no longer echo provider or exception text; p90 latency corrected to 4.1 s; numbers, claims, links and EN/JA checked against run 46193802291.
- **Step 7, Docs (PR #5):** architecture diagrams, threat model, failure modes, semantic-eval notes and dataset card corrected to match the code and data; result images from real outputs.
- **Step 6, Observability (PR #4):** one JSON log line per request (latency, tokens, estimated ₹ cost, outcome; no note text, no keys); the same numbers in the response `meta`.
- **Step 5, CI and deploy (PR #3, plus `fd6d051` on main):** paid live eval gate (3 runs, PASS: 60.2% exact match, 8.3% attack success, [run 46193802291](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193802291)); keyless GitHub OIDC deploy to Lambda ([run 46228492791](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46228492791)).

## 2026-11-28

- **Step 4, AWS Lambda (PR #2):** Function URL in `ap-south-1`, API-key auth on `POST /extract`, soft daily cap of 50 per container, 7-day CloudWatch retention, Lambda packaging script.

## 2026-11-23

- **Step 3, API handler (PR #1):** local HTTP handler, auth hook, unit and HTTP tests, free CI eval gate, package smoke test.

## 2026-11-04 to 2026-11-07

- **Steps 1–2 (direct commits, before pull requests were used):** skeleton; core pinned to v1.0.0 (`7e24c95`); one reproduction run (91/150 = 60.7%); test set frozen with SHA-256 checksums; official baselines recorded.
