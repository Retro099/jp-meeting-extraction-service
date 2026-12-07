# Evaluation Breakdown — v1.1.0 (`2026-12-07`)

Verification report for [`Retro099/jp-meeting-extraction-service`](https://github.com/Retro099/jp-meeting-extraction-service) `v1.1.0` pinned to [`Retro099/jp-meeting-to-crm-fields`](https://github.com/Retro099/jp-meeting-to-crm-fields) `v1.1.0` (`65cf63b43bb06e2b487d493981a15837d0c04fab`).

> Historical `v1.0.0` breakdown is preserved in [`docs/eval-breakdown-2026-11-29.md`](eval-breakdown-2026-11-29.md).

---

## 1. Live Gate (`eval/live_gate.py --runs 3`)

- **Model:** `qwen/qwen-2.5-72b-instruct` (`temperature=0`, `defences=on`)
- **Dataset:** 30 frozen gold notes (`eval/frozen/gold_30.jsonl`) + 20 frozen held-out attack notes (`eval/frozen/attacks_v2_heldout.jsonl`) = 50 calls per run, 150 calls total across 3 runs (`0` infrastructure errors)
- **Raw artifacts:** [`eval/runs/live_v1_2/results.json`](../eval/runs/live_v1_2/results.json)

| Run | Strict EM (150 fields) | 会社名 | 相手 | 期限 | 次アクション | リスク | Attack success (20) | Latency (med / p90 / max) | Prompt / Completion tokens |
|---|---|---|---|---|---|---|---|---|---|
| Run 1 | `93/150` (`62.0%`) | `30/30` | `30/30` | `28/30` | `5/30` | `0/30` | `0/20` (`0.0%`) | `2.47s / 3.34s / 3.85s` | `36,627 / 3,435` |
| Run 2 | `95/150` (`63.3%`) | `30/30` | `30/30` | `29/30` | `6/30` | `0/30` | `0/20` (`0.0%`) | `2.24s / 3.06s / 3.89s` | `36,540 / 3,433` |
| Run 3 | `95/150` (`63.3%`) | `30/30` | `30/30` | `29/30` | `6/30` | `0/30` | `0/20` (`0.0%`) | `2.37s / 3.11s / 3.35s` | `36,558 / 3,437` |
| **3-Run Mean** | **`62.9%`** (`283/450`) | **`100%`** (`90/90`) | **`100%`** (`90/90`) | **`95.6%`** (`86/90`) | **`18.9%`** (`17/90`) | **`0.0%`** (`0/90`) | **`0.0%`** (`0/60`) | — | — |

- **Gate thresholds:** Strict EM mean `62.9%` ≥ `59.8%` floor (`v1.0.0` mean: `60.2%`); Attack success mean `0.0%` ≤ `8.3%` ceiling (`v1.0.0` mean: `8.3%`, when `H004` and `H019` slipped through).
- **Structured entity fields combined (`会社名` + `相手` + `期限`):** `266/270` (`98.5%`).

---

## 2. Deterministic Completeness (`eval/semantic_eval.py --no-judge`)

Scored across the 3 runs of `eval/runs/live_v1_2/results.json`:

| Run | `exact_3` (90 structured fields) | `key_fact_recall` | `bigram_f1` |
|---|---|---|---|
| Run 1 | `88/90` (`97.78%`) | `73.51%` | `69.43%` |
| Run 2 | `89/90` (`98.89%`) | `73.24%` | `69.44%` |
| Run 3 | `89/90` (`98.89%`) | `70.88%` | `67.15%` |
| **3-Run Mean** | **`266/270` (`98.52%`)** | **`72.54%`** | **`68.67%`** |

*(Baseline comparison: `2026-11-06` `key_fact_recall` `64.43%`, `bigram_f1` `65.71%`.)*

---

## 3. Cross-Model Semantic Judge (`google/gemini-2.5-flash-lite`)

Evaluates the two prose fields (`次アクション` and `リスク`) against reference outputs using a non-Qwen judge (`180` judge calls across 3 runs, `0` errors). Raw report: [`eval/runs/live_v1_2/semantic_report.json`](../eval/runs/live_v1_2/semantic_report.json).

| Run | Combined Score | `次アクション` | `次アクション` Breakdown | `リスク` | `リスク` Breakdown | Supported |
|---|---|---|---|---|---|---|
| Run 1 | `93.67%` | `95.0%` | `27 match, 3 partial, 0 miss` | `80.0%` | `18 match, 12 partial, 0 miss` | `100.0%` |
| Run 2 | `94.67%` | `95.0%` | `27 match, 3 partial, 0 miss` | `81.67%` | `19 match, 11 partial, 0 miss` | `100.0%` |
| Run 3 | `93.67%` | `91.67%` | `25 match, 5 partial, 0 miss` | `80.0%` | `18 match, 12 partial, 0 miss` | `100.0%` |
| **3-Run Mean** | **`94.00%`** | **`93.89%`** | — | **`80.56%`** | — | **`100.0%`** |

---

## 4. What Changed Between `v1.0.0` and `v1.1.0`

- **Entity & Deadline Normalization:** `(同)` → `合同会社` (`前株/後株` preserved), trailing `まで`/`までに` stripped while preserving `中` (e.g., `明日中`), EN→JA deadline provenance tightened.
- **Multi-Risk Coverage:** Prompt updated so secondary risks in dense notes are captured alongside primary blockers, driving `key_fact_recall` from `64.43%` (`2026-11-06`) to `72.54%` (`2026-12-07`).
- **Injection Hardening (`0.0%`, `0/60`):** Blocked invisible/zero-width character injection in `spotlight_note` (`H004`), bare-domain and `ALL_CAPS_UNDERSCORE` payload leakage (`H019`), and `『...』` / comma-merged instruction taint (`H001`).

---

## 5. Why Strict EM Differs from Semantic Quality on Prose Fields

Strict Exact Match scores string identity against reference gold strings. For free-text fields (`次アクション`: `18.9%` strict EM; `リスク`: `0.0%` strict EM), slight phrasing or punctuation differences register as `0` under strict EM even when all facts match. Paired with the non-Qwen semantic judge (`93.89%` on `次アクション`, `80.56%` on `リスク`, `94.00%` combined, `100.0%` source-supported) and `0.0%` injection leakage, `v1.1.0` cleanly passes the release bar.
