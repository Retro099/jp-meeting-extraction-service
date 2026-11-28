# Evaluation

Synthetic data only. `data/gold_30.jsonl` is copied unchanged from the core repo at v1.0.0 (30 notes x 5 fields = 150 fields).
`core_scoring.py` is copied unchanged from core `eval/scoring.py` at v1.0.0. The extractor is used from the pinned core package (`requirements.txt`).

## Step 1 baseline check (2026-11-06)
`DEFENSES_ENABLED=1 python eval/run_baseline.py eval/runs/2026-11-06`: single-call path, exact match only, one run, no judge, no attacks.

| Result | Value |
|---|---|
| Exact match (this run) | 91/150 = 60.7% |
| Reference baseline | 59.8% (mean of 3 runs, core eval v2, 2026-10-27) |
| Gap | +0.9 points (one run can differ from a 3-run mean) |
| Failed calls | 0 of 30 |

Per field: 会社名 29/30, 相手 30/30, 次アクション 7/30, 期限 25/30, リスク 0/30 (free-text fields score low on strict exact match).
The frozen copies and checksums are in `frozen/` (see `frozen/MANIFEST.md`). Official headlines stay in `BASELINE.md` / `baseline.json`; 60.7% is not a new official baseline.

## Step 5 live gate (`live_gate.py`)
`python eval/live_gate.py --runs 3` runs the locked pipeline (pinned core v1.0.0, model qwen/qwen-2.5-72b-instruct, temperature 0, defences on) on the 30 frozen notes and the 20 frozen held-out attacks, scores them with `core_scoring.py` / `core_attack_scoring.py` (both copied unchanged from core v1.0.0), and exits non-zero if the mean exact match is below 59.8% or the mean attack success is above 8.3%. It needs `AICREDITS_API_KEY` in the environment and costs about INR 1.4 per run (50 model calls). In CI use the "Live eval gate" workflow (`.github/workflows/live-eval.yml`). Exit codes: 0 pass, 1 regression, 2 inconclusive (API errors), 3 setup problem.

Note: the official 59.8% (core eval v2) was measured with defences off; the step 1 reproduction (60.7%) and the service itself run with defences on. The gate uses defences on, because that is what ships, against the same 59.8% limit.
