# Plan

One project, two links: core (evaluation and defences, https://github.com/Retro099/jp-meeting-to-crm-fields) and service (this repo).

## Steps (about 10-14 days, estimate)
1. Repo skeleton, reuse core, reproduce 59.8% exact match locally — **Done 2026-11-06**: core pinned to v1.0.0 (7e24c95), one single-call run gave 91/150 = 60.7% (see eval/README.md)
2. Freeze test set (30 notes, 20 held-out attacks), add baseline file — **Done 2026-11-07**: `eval/frozen/` is byte-identical to core v1.0.0; official headlines in `eval/BASELINE.md` (59.8% unchanged; 60.7% recorded as a one-run reproduction only)
3. API handler running locally with tests — **Checkpoint 1 (Done, merged in PR #1)**
4. Deploy on AWS Lambda (Mumbai `ap-south-1`, Python `3.13`, `x86_64`, `512 MB`, `60s` timeout, Function URL `https://thcp6fpe4pdphbodm2d4c2kqlm0npixj.lambda-url.ap-south-1.on.aws`, encrypted Lambda env vars, `EXTRACTION_API_KEY` header auth on `POST /extract`, `7`-day CloudWatch retention, soft `50/day` per-container cap) — **Done 2026-11-28 (merged in PR #2, merge commit 192fad7)**
5. GitHub Actions CI: lint, tests, eval gate (fails if exact match drops below baseline or held-out attack success rises above baseline), AWS via OIDC, no long-lived keys — **Checkpoint 2 — Done 2026-11-29**: CI eval gate active; live eval gate built and passing; OIDC deploy done
   - Live eval gate (`eval/live_gate.py` + `.github/workflows/live-eval.yml`, merged in PR #3, merge commit 82cca58): real model calls, defences on, 30 frozen gold notes + 20 frozen held-out attacks per run; fails if mean exact match < 59.8% or mean attack success > 8.3%.
   - First 3-run result, [run 46193802291](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193802291) (2026-11-29 03:33 IST, `qwen/qwen-2.5-72b-instruct`, temperature 0): **PASS**. Run 1: 89/150 = 59.3%, attacks 1/20 (H004). Run 2: 90/150 = 60.0%, 2/20 (H004, H019). Run 3: 92/150 = 61.3%, 2/20 (H004, H019). Mean 60.2% exact match (limit 59.8%), 8.3% attack success (limit 8.3%, no margin). 150 calls, 0 infrastructure errors. Caveat: the official 59.8% was measured with defences off. Field-by-field breakdown: `docs/eval-breakdown-2026-11-29.md`.
   - OIDC deploy (`.github/workflows/deploy.yml`, `docs/oidc-setup.md`): **Done 2026-11-29.** Retro created the IAM OIDC provider and the role `jp-extraction-github-deploy` (trust: this repo's `main` only; inline policy: `UpdateFunctionCode`, `GetFunction`, `GetFunctionConfiguration` on this one function), and `AWS_DEPLOY_ROLE_ARN` is set. The first attempt failed at AWS login because GitHub sends the immutable subject (`repo:Retro099@106903163/jp-meeting-extraction-service@1445365509:ref:refs/heads/main`); after adding it to the trust policy, [run 46228492791](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46228492791) passed every step including the health check (2026-11-29 10:57 IST). Earlier [run 46193828839](https://github.com/Retro099/jp-meeting-extraction-service/actions/runs/46193828839) had skipped because the variable was not set. Account hygiene after this step (AWS console, owner only, not code): remove the plain-name subject from the trust policy; deactivate the old `kage-deploy` access key (`docs/oidc-setup.md` §6).
6. Logging of latency, tokens, cost per call — **Done 2026-11-29 (PR #4, merge commit a54a689)**: one JSON log line per request to CloudWatch via stdout (request id, outcome, error class, latency, tokens, estimated ₹ cost; no note content or keys), same numbers in the response `meta`, per-run latency/tokens/cost for all 50 calls in the live eval results. See `docs/observability.md`. Deployed to Lambda on 2026-11-29 (run 46228492791). The deployed code emits the new log path: on 2026-11-29 12:13 IST `GET /health` and an unauthenticated `POST /extract` returned the step 6 `X-Request-Id` header (`7cfe7570-e26e-4c08-a829-cae2fe445c79`, `31249c1a-1a5d-4d87-a3af-304d7d08298c`). Reading the lines in CloudWatch needs AWS console access (`docs/observability.md`).
7. Threat model, failure modes, architecture diagram, README EN/JA, screenshots, short walkthrough video as fallback — **Checkpoint 3** — **Done 2026-11-29 (PR #5, merge commit ee030db)**: README EN/JA with a plain top section and honest numbers, Mermaid diagrams, threat model and `eval/SEMANTIC_EVALUATION.md` corrected to match code and data, new `docs/failure-modes.md`, two result images (`docs/images/*.svg`). Walkthrough video: **optional, not recorded** (Retro's decision 2026-11-29; script kept in `docs/video-plan.md`).
8. Review buffer — **Done 2026-11-29 (PR #6)**: end-to-end review of numbers (vs run 46193802291), claims vs code, links and EN/JA; error responses no longer echo provider text; p90 latency corrected to 4.1 s. The defences label of the 59.8% was corrected to "off" on 2026-11-29 (metadata only; all numbers unchanged; see `eval/BASELINE.md`).

9. Presentation (added by Retro 2026-11-29: the project is done only when it is presented well) — **Done 2026-11-29 (PR #7, merge commit 8ce8533; close-out PR #8)**: recruiter-grade README.md and full Japanese README.ja.md, repo metadata and changelog, Notion project record for Kage. Resume, website, LinkedIn and job-board text were added later as separate work and are not part of this plan.

## Verified base numbers (official headlines from core eval v2; test set frozen from v1.0.0)
- Exact match, single call: 59.8% (30 synthetic notes, 150 fields, mean of 3 runs)
- Exact match, agent path: 58.4% (no gain)
- 20 held-out attacks, defences off -> on: 30% -> 8.3% (single call), 30% -> 10% (agent)
- Estimated cost: about Rs 0.022 per note

## Status: all 9 steps done (2026-11-29) + `v1.1.0` Shipped (2026-12-07)

### `v1.1.0` Release Addendum (2026-12-07)
- Core upgraded & pinned to `v1.1.0` (`65cf63b`): `(同)→合同会社` & `前株/後株` order, `まで/までに` strip + `中` preservation, multi-risk prompt, `H004` invisible-char stripping, `H019` shell/domain/control-token checks, `H001` comma-merged injection stripping, EN→JA deadline provenance (`B4`).
- 3-run verification (`eval/runs/live_v1_2/`): strict EM **`62.9%`** (`93/95/95`), structured entities **`98.5%`** (`会社名 30/30`, `相手 30/30`, `期限 28–29/30`), cross-model semantic (`google/gemini-2.5-flash-lite`) **`94.0%`** (`次アクション 93.9%`, `リスク 80.6%`, `100%` grounded), held-out attack success **`0.0%` (`0/60`)**.
- IAM & deploy hygiene completed (2026-12-07): `kage-deploy` access key deactivated (`Inactive`); `jp-extraction-github-deploy` trust policy hardened to immutable `@106903163` ID only; OIDC auto-deploy + live `/health` + live `/extract` + CloudWatch structured logs verified.

## Targets (status 2026-11-29)
- Public URL with API key auth and soft daily cap: done. Hard throttle and AWS budget alert: not in this repo.
- CI eval gate: done (free gate on every push; paid live gate on demand, passing).
- Per-call latency, tokens and cost logged: done and deployed (2026-11-29).
- Automatic deploy via OIDC, no long-lived keys in GitHub: done (2026-11-29).

## Known limitations
Every shortcut listed here needs Prithivi's OK.

- Core is pinned to v1.0.0 (7e24c95); the 59.8% baseline came from eval v2 (2026-10-27) on later core code. Pinning a newer commit needs Prithivi's OK. (known limitation, stated in the README)
- Step 1 is one run, not the 3-run mean. (accepted: the 3-run live gate on 2026-11-29 gave 60.2%)
