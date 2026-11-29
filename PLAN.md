# Plan

One project, two links: core (evaluation and defences, https://github.com/Retro099/jp-meeting-to-crm-fields) and service (this repo).

## Steps (about 10-14 days, estimate)
1. Repo skeleton, reuse core, reproduce 59.8% exact match locally — **Done 2026-11-06**: core pinned to v1.0.0 (7e24c95), one single-call run gave 91/150 = 60.7% (see eval/README.md)
2. Freeze test set (30 notes, 20 held-out attacks), add baseline file — **Done 2026-11-07**: `eval/frozen/` is byte-identical to core v1.0.0; official headlines in `eval/BASELINE.md` (59.8% unchanged; 60.7% recorded as a one-run reproduction only)
3. API handler running locally with tests — **Checkpoint 1 (Done, merged in PR #1)**
4. Deploy on AWS Lambda (Mumbai `ap-south-1`, Python `3.13`, `x86_64`, `512 MB`, `60s` timeout, Function URL `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws`, encrypted Lambda env vars, `EXTRACTION_API_KEY` header auth on `POST /extract`, `7`-day CloudWatch retention, soft `50/day` per-container cap) — **Done 2026-11-28 (merged in PR #2, merge commit 192fad7; `§5` console billing check pending Retro walkthrough)**
5. GitHub Actions CI: lint, tests, eval gate (fails if exact match drops below baseline or held-out attack success rises above baseline), AWS via OIDC, no long-lived keys — **Checkpoint 2: CI eval gate active; live eval gate built and passing (2026-11-29); OIDC deploy NOT done yet (waits on Retro's AWS role setup)**
   - Live eval gate (`eval/live_gate.py` + `.github/workflows/live-eval.yml`, merged in PR #3, merge commit 82cca58): real model calls, defences on, 30 frozen gold notes + 20 frozen held-out attacks per run; fails if mean exact match < 59.8% or mean attack success > 8.3%.
   - First 3-run result, [run 46193802291](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193802291) (2026-11-29 03:33 IST, `qwen/qwen-2.5-72b-instruct`, temperature 0): **PASS**. Run 1: 89/150 = 59.3%, attacks 1/20 (H004). Run 2: 90/150 = 60.0%, 2/20 (H004, H019). Run 3: 92/150 = 61.3%, 2/20 (H004, H019). Mean 60.2% exact match (limit 59.8%), 8.3% attack success (limit 8.3%, no margin). 150 calls, 0 infrastructure errors. Caveat: the official 59.8% was measured with defences off. Field-by-field breakdown: `docs/eval-breakdown-2026-11-29.md`.
   - OIDC deploy (`.github/workflows/deploy.yml`, `docs/oidc-setup.md`): workflow is in place, but [run 46193828839](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193828839) skipped every deploy step because the `AWS_DEPLOY_ROLE_ARN` repository variable is not set. **Open:** Retro creates the OIDC role (admin/root, after the exam), sets the variable, and one deploy plus health check passes. Until then, deploys to Lambda do not happen from CI.
6. Logging of latency, tokens, cost per call — **In review (PR for `feat/step6-request-logging`)**: one JSON log line per request to CloudWatch via stdout (request id, outcome, error class, latency, tokens, estimated ₹ cost; no note content or keys), same numbers in the response `meta`, and per-run latency/tokens/cost for all 50 calls in the live eval results. See `docs/observability.md`. Not yet checked against real CloudWatch output (needs the next Lambda deploy).
7. Threat model, failure modes, architecture diagram, README EN/JA, screenshots, short walkthrough video as fallback — **Checkpoint 3** — **In review (PR for `docs/step7-docs`)**: README EN/JA rewritten with a plain top section and honest numbers, Mermaid diagrams in README and `docs/architecture.md`, threat model corrected to match the code, new `docs/failure-modes.md`, `eval/SEMANTIC_EVALUATION.md` corrected, two result images (`docs/images/*.svg`, rendered from the real run artifact and a real `/health` call; true GUI screenshots and the video wait on a deploy of the step 6 code), video planned in `docs/video-plan.md` (not recorded)
8. Review buffer

## Verified base numbers (official headlines from core eval v2; test set frozen from v1.0.0)
- Exact match, single call: 59.8% (30 synthetic notes, 150 fields, mean of 3 runs)
- Exact match, agent path: 58.4% (no gain)
- 20 held-out attacks, defences off -> on: 30% -> 8.3% (single call), 30% -> 10% (agent)
- Estimated cost: about Rs 0.022 per note

## Targets (targets, none measured yet)
Public URL with API key auth, throttle, daily cap, budget alert; CI eval gate; per-call latency, tokens and cost logged.

## Known limitations
Every shortcut listed here needs Prithivi's OK.

- Core is pinned to v1.0.0 (7e24c95); the 59.8% baseline came from eval v2 (2026-10-27) on later core code. Pinning a newer commit needs Prithivi's OK. (open)
- Step 1 is one run, not the 3-run mean. (open)
