# Why strict exact match under-counts free-text fields

The official metric is **strict exact match** (`eval/core_scoring.py::exact_match`: the strings must be equal after trimming spaces).
It is free, repeatable, and cannot be gamed by a judge prompt, so it stays the gate. This page explains what it misses and what is
known from a judge-based score. (Rewritten 2026-11-29: the earlier version used example cases that are not in the dataset and said
that gold risks use `未検出`; no gold value in `gold_30.jsonl` is `未検出`.)

## 1. Strict exact match by field

| Field | Official, core eval v2 (defences off, 3-run mean) | Live gate, run 46193802291 (defences on, runs 1 / 2 / 3) |
|---|---|---|
| 会社名 | 96.7% | 29 / 28 / 29 of 30 |
| 相手 | 100% | 30 / 30 / 30 |
| 次アクション | 23.3% | 7 / 7 / 7 |
| 期限 | 78.9% | 23 / 25 / 26 |
| リスク | 0.0% | 0 / 0 / 0 |
| **Overall** | **59.8%** | 59.3% / 60.0% / 61.3% (mean 60.2%) |

## 2. Real examples (gold → model, live gate run 1)

| Field | Gold | Model | Same meaning? |
|---|---|---|---|
| 次アクション | `役員向け決裁資料ドラフトの作成` | `役員向け決裁資料のドラフト作成` | Yes, particles only |
| 次アクション | `サポートSLA定義書の提出` | `サポートのSLA定義書の提出` | Yes |
| 次アクション | `追加割引オプションを含めた再見積もりの提出` | `再見積もりの提出` | Partly: the discount option is lost |
| リスク | `競合（B社）の強烈な値引き` | `競合のB社の強烈な値引き` | Yes |
| リスク | `現状の運用フローへの不満、解約の可能性` | `解約の可能性` | Partly: one of two risks |
| リスク | `導入後のオンボーディング担当者の不在` | `導入後のオンボーディング担当者による揉め事` | No |

All rows score 0 under strict match. More examples and counts: [docs/eval-breakdown-2026-11-29.md](../docs/eval-breakdown-2026-11-29.md).

## 3. What a judge says (core eval v2)

The core repo ran an LLM judge on every field ([results_v2.md](https://github.com/Retro099/jp-meeting-to-crm-fields/blob/main/eval/results_v2.md),
prompt `eval/judge_v2_prompt.txt` there): match = 1, partial = 0.5, miss = 0, plus a "supported by the note" check.

| Field | Judge score (3-run mean) | Supported by the note |
|---|---|---|
| 会社名 | 0.983 | 1.000 |
| 相手 | 1.000 | 1.000 |
| 次アクション | 0.889 | 1.000 |
| 期限 | 0.989 | 1.000 |
| リスク | 0.739 | 1.000 |

Read this with care:
- The judge was the **same model** that did the extraction (`qwen/qwen-2.5-72b-instruct`), so it may be lenient to its own wording.
- It was measured with defences off, on core eval v2, not by this service's live gate.
- It is a diagnostic, not a headline. The headline stays **59.8% strict exact match**.

## 4. Helpers in this repo

`eval/core_scoring.py` (copied unchanged from core) contains `parse_verdict` and `summarize_verdicts` for judge output, but this repo
does **not** run a judge. Running one costs model calls and needs budget approval.

## 5. Why not change the gold answers?

Editing `gold_30.jsonl` to match the model's wording would inflate the score without improving the model. The frozen files are
checksummed in CI for that reason.
