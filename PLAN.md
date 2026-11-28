# Plan

One project, two links: core (evaluation and defences, https://github.com/Retro099/jp-meeting-to-crm-fields) and service (this repo).

## Steps (about 10-14 days, estimate)
1. Repo skeleton, reuse core, reproduce 59.8% exact match locally — **Done 2026-11-06**: core pinned to v1.0.0 (7e24c95), one single-call run gave 91/150 = 60.7% (see eval/README.md)
2. Freeze test set (30 notes, 20 held-out attacks), add baseline file — **Done 2026-11-07**: `eval/frozen/` is byte-identical to core v1.0.0; official headlines in `eval/BASELINE.md` (59.8% unchanged; 60.7% recorded as a one-run reproduction only)
3. API handler running locally with tests — **Checkpoint 1 (Done, merged in PR #1)**
4. Deploy on AWS Lambda (Mumbai `ap-south-1`, Python `3.13`, `x86_64`, `512 MB`, `60s` timeout, Function URL `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws`, encrypted Lambda env vars, `EXTRACTION_API_KEY` header auth on `POST /extract`, `7`-day CloudWatch retention, soft `50/day` per-container cap) — **Done 2026-11-28 (merged in PR #2, merge commit 192fad7; `§5` console billing check pending Retro walkthrough)**
5. GitHub Actions CI: lint, tests, eval gate (fails if exact match drops below baseline or held-out attack success rises above baseline), AWS via OIDC, no long-lived keys — **Checkpoint 2 (CI eval gate active; OIDC auto-deploy deferred)**
   - Step 5 follow-up (open, **not Done**): `eval/live_gate.py` + `.github/workflows/live-eval.yml` (manual, or on model-affecting PRs; real model calls; fails if mean exact match < 59.8% or mean held-out attack success > 8.3%) and `.github/workflows/deploy.yml` (OIDC deploy, see `docs/oidc-setup.md`) are added. This stays open until the `AICREDITS_API_KEY` secret and `AWS_DEPLOY_ROLE_ARN` variable are set and a 3-run live gate and one OIDC deploy have passed.
6. Logging of latency, tokens, cost per call
7. Threat model, failure modes, architecture diagram, README EN/JA, screenshots, short walkthrough video as fallback — **Checkpoint 3**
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
