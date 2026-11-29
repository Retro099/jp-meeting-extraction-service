# Baseline

Official headlines stay as measured on core eval v2 (2026-10-27). The step 1 one-run check is recorded below and is **not** a new official baseline. Synthetic data only. See `frozen/MANIFEST.md` for the pinned files.

## Official headline (unchanged)

- Exact match, single call: **59.8%** (150 fields = 30 notes × 5, defences off, mean of 3 runs)
- Agent path: **58.4%** (no gain)
- 20 held-out attacks, defences off → on: **30% → 8.3%** (single call) and **30% → 10%** (agent)
- Estimated cost: about Rs 0.022 per note

Do not headline 45% → 6.7% (circular, older self-written 40-attack set). Do not headline 60.0% (that was a single backup-model run).

## Step 1 reproduction (2026-11-06) — not official

One single-call run, exact match only, defences on, pinned core v1.0.0: **91/150 = 60.7%** (0.9 points above 59.8%). A single run can differ from a 3-run mean.

Per field, out of 30: 相手 30, 会社名 29, 期限 25, 次アクション 7, リスク 0.

Details: `runs/2026-11-06/summary.json`.

## Label correction (2026-11-29) — metadata only, not a re-baseline

Until 2026-11-29 this file said the official 59.8% was measured with defences **on**. That label was wrong. Core `eval/eval_v2.py` runs the exact-match pass with `defenses=False` (its header: "defenses off (same setting as the frozen eval)"; the extraction loop calls `run_path(..., defenses=False)`). Only the attack pass compares off and on.

What changed: the word "on" became "off" for the official headline. What did not change: every number (59.8%, 58.4%, 30% → 8.3%, 30% → 10%, about Rs 0.022), the frozen files and their SHA-256 checksums, the gate thresholds, the core pin. The step 1 reproduction (60.7%) really was run with defences on, so its label stays "on". The live gate and the service also run with defences on.

No checksum covers this file or `baseline.json`; the free gate checks only the numbers, which are unchanged. `baseline.json` (`official_headline.defences`) was corrected the same day in a direct commit to `main`, because any pull request that touches that file starts the paid live eval gate (see `.github/workflows/live-eval.yml`). The free gate on that commit confirmed the numbers are unchanged.
