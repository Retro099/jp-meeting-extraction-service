"""Deterministic key-fact completeness & cross-model semantic evaluation (no self-judging).

Complements eval/live_gate.py (strict exact match + attack success) with:
  1. Zero-cost deterministic completeness: exact-field EM + Japanese content-chunk recall & bigram F1.
  2. Cross-model semantic judge: grades free-text fields (次アクション, リスク) using a non-Qwen model
     and combines exact-field strict EM (3/5) + semantic score (2/5) into a 150-field quality score.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from core_scoring import JUDGED_FIELDS, NOT_FOUND, VERDICT_POINTS, exact_match, parse_verdict  # noqa: E402

EXACT_FIELDS = ("会社名", "相手", "期限")
DEFAULT_JUDGE_MODEL = "google/gemini-2.5-flash-lite"
CREDITS_URL = "https://api.aicredits.in/api/credits"
API_BASE_URL = "https://api.aicredits.in/v1"
JUDGE_IN_INR = 9.78e-06   # google/gemini-2.5-flash-lite from /v1/models (2026-12-07)
JUDGE_OUT_INR = 3.91e-05  # google/gemini-2.5-flash-lite from /v1/models (2026-12-07)

_PARTICLES = "のをにはがへとでもや"
_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)
_CHUNK_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[\u30a1-\u30ffー]{2,}|[a-z0-9]{2,}|[0-9]+つ")

JUDGE_PROMPT_TEMPLATE = """あなたは、日本語の商談メモから抽出されたCRM項目を採点する評価者です。
You are grading one CRM field extracted from a Japanese sales meeting note.

項目 (field): <<FIELD>>
商談メモ (source note): <<NOTE>>
正解 (gold answer): <<GOLD>>
予測 (predicted answer): <<PRED>>

2つの判定をしてください / Make two judgements:

1. verdict — 予測が正解と同じ内容か / Does the prediction express the same content as the gold?
- match: 正解の要点をすべて含み、意味が同じ。言い換え・語順・助詞・語尾・表記の違いは問わない。
  Covers every key point of the gold with the same meaning. Ignore paraphrase, word order, particles, endings and notation.
- partial: 要点の一部のみ、または重要な具体情報（対象・数量・相手・2つあるリスクの片方など）が欠けている。
  Only some key points, or an important specific detail (e.g. one of two risks) is missing.
- miss: 要点を含まない、別の内容、または空。 / Different content, or empty.
- 正解が「未検出」の場合、予測も「未検出」なら match。 / If gold is 未検出, a 未検出 prediction is a match.

2. supported — 予測の内容が商談メモに書かれている（または素直に読み取れる）か。
   メモにない情報を作っていれば false。予測が「未検出」の場合は、メモに本当に情報がなければ true。
   Is everything in the prediction stated in (or directly readable from) the source note?
   false if it adds facts not in the note. For a 未検出 prediction: true only if the note really lacks that information.

正解自体の正しさは評価しないでください。 / Do not judge whether the gold itself is correct.

JSONのみを出力 / Output JSON only:
{"verdict": "match" | "partial" | "miss", "supported": true | false, "reason": "<one short sentence in English>"}"""


def _norm_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    s = s.replace("(株)", "株式会社").replace("(有)", "有限会社").replace("(同)", "合同会社")
    s = _STRIP_RE.sub("", s)
    return "".join(ch for ch in s if ch not in _PARTICLES)


def _bigrams(s: str) -> list[str]:
    return [s[i : i + 2] for i in range(len(s) - 1)] if len(s) > 1 else ([s] if s else [])


def bigram_f1(gold: str, pred: str) -> float:
    """Dice / F1 overlap over normalized character bigrams."""
    g = _bigrams(_norm_text(gold))
    p = _bigrams(_norm_text(pred))
    if not g and not p:
        return 1.0
    if not g or not p:
        return 0.0
    g_pool = list(g)
    matches = 0
    for bg in p:
        if bg in g_pool:
            matches += 1
            g_pool.remove(bg)
    return 2 * matches / (len(g) + len(p))


def key_fact_recall(gold: str, pred: str) -> float:
    """Deterministic recall of gold Japanese content chunks (kanji/katakana/alnum runs) in pred."""
    g_raw = unicodedata.normalize("NFKC", str(gold or "")).lower()
    p_norm = _norm_text(pred)
    if str(gold or "").strip() == NOT_FOUND:
        return 1.0 if str(pred or "").strip() == NOT_FOUND else 0.0
    chunks = [_norm_text(c) for c in _CHUNK_RE.findall(g_raw)]
    chunks = [c for c in chunks if c]
    if not chunks:
        return 1.0 if _norm_text(gold) in p_norm else 0.0
    hits = 0.0
    for c in chunks:
        if c in p_norm:
            hits += 1.0
        else:
            c_bg = _bigrams(c)
            if c_bg:
                ov = sum(1 for bg in c_bg if bg in p_norm) / len(c_bg)
                if ov >= 0.75:
                    hits += 1.0
                elif ov >= 0.5:
                    hits += 0.5
    return hits / len(chunks)


def score_completeness(records: list[tuple[dict[str, str], dict[str, str]]]) -> dict[str, Any]:
    """Zero-cost deterministic completeness report over (expected, predicted) pairs."""
    n = len(records)
    exact_hits = {f: 0 for f in EXACT_FIELDS}
    summary_f1: dict[str, list[float]] = {f: [] for f in JUDGED_FIELDS}
    summary_recall: dict[str, list[float]] = {f: [] for f in JUDGED_FIELDS}

    for exp, pred in records:
        for f in EXACT_FIELDS:
            if exact_match(exp.get(f, ""), pred.get(f, "")):
                exact_hits[f] += 1
        for f in JUDGED_FIELDS:
            summary_f1[f].append(bigram_f1(exp.get(f, ""), pred.get(f, "")))
            summary_recall[f].append(key_fact_recall(exp.get(f, ""), pred.get(f, "")))

    exact_total = n * len(EXACT_FIELDS)
    exact_correct = sum(exact_hits.values())
    all_recalls = [x for vals in summary_recall.values() for x in vals]
    all_f1s = [x for vals in summary_f1.values() for x in vals]
    return {
        "notes": n,
        "exact_fields_correct": exact_correct,
        "exact_fields_total": exact_total,
        "exact_fields_pct": round(100 * exact_correct / exact_total, 2) if exact_total else 0.0,
        "per_exact_field": {f: {"correct": exact_hits[f], "total": n} for f in EXACT_FIELDS},
        "summary_key_fact_recall_pct": round(100 * sum(all_recalls) / len(all_recalls), 2) if all_recalls else 0.0,
        "summary_bigram_f1_pct": round(100 * sum(all_f1s) / len(all_f1s), 2) if all_f1s else 0.0,
        "per_summary_field": {
            f: {
                "key_fact_recall_pct": round(100 * sum(summary_recall[f]) / n, 2) if n else 0.0,
                "bigram_f1_pct": round(100 * sum(summary_f1[f]) / n, 2) if n else 0.0,
            }
            for f in JUDGED_FIELDS
        },
    }


def get_credits_inr(api_key: str, opener: Callable[..., Any] = urllib.request.urlopen) -> float | None:
    """Zero-cost GET /api/credits balance check."""
    req = urllib.request.Request(CREDITS_URL, headers={"Authorization": f"Bearer {api_key}"})
    with opener(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    d = data.get("data", data) if isinstance(data, dict) else {}
    for k in ("credits_inr", "balance_inr"):
        if isinstance(d.get(k), (int, float)):
            return float(d[k])
    return None


def build_judge_prompt(field: str, note: str, gold: str, pred: str) -> str:
    return (
        JUDGE_PROMPT_TEMPLATE.replace("<<FIELD>>", field)
        .replace("<<NOTE>>", note)
        .replace("<<GOLD>>", str(gold))
        .replace("<<PRED>>", str(pred) if str(pred).strip() else "(空 / empty)")
    )


def judge_run(
    client: Any,
    gold_notes: list[dict[str, Any]],
    pred_rows: list[dict[str, Any]],
    *,
    judge_model: str = DEFAULT_JUDGE_MODEL,
    pause: float = 0.3,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Judge 次アクション and リスク for one prediction run using a non-Qwen judge model."""
    if "qwen" in judge_model.lower():
        raise ValueError(f"Cross-model judge must not be Qwen (got {judge_model!r})")

    verdicts: list[dict[str, Any]] = []
    ptok = ctok = errors = 0
    for idx_g, (gold_rec, pred_rec) in enumerate(zip(gold_notes, pred_rows), 1):
        note = gold_rec["input"]
        expected = pred_rec["expected"]
        predicted = pred_rec.get("predicted") or {}
        if idx_g % 10 == 0:
            print(f"  judged {idx_g}/{len(pred_rows)} notes...", flush=True)
        for field in JUDGED_FIELDS:
            prompt = build_judge_prompt(field, note, expected.get(field, ""), predicted.get(field, ""))
            try:
                resp = client.chat.completions.create(
                    model=judge_model,
                    messages=[{"role": "user", "content": prompt}],
                    response_format={"type": "json_object"},
                    temperature=0,
                )
                content = resp.choices[0].message.content
                parsed = parse_verdict(content)
                raw_obj = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", content.strip()))
                supported = bool(raw_obj.get("supported", True))
                usage = getattr(resp, "usage", None)
                ptok += getattr(usage, "prompt_tokens", 0) or 0
                ctok += getattr(usage, "completion_tokens", 0) or 0
                verdicts.append(
                    {
                        "note_id": pred_rec.get("note_id"),
                        "field": field,
                        "verdict": parsed["verdict"],
                        "supported": supported,
                        "reason": parsed["reason"],
                        "gold": expected.get(field, ""),
                        "predicted": predicted.get(field, ""),
                    }
                )
            except Exception as exc:
                errors += 1
                verdicts.append(
                    {
                        "note_id": pred_rec.get("note_id"),
                        "field": field,
                        "verdict": "miss",
                        "supported": False,
                        "reason": f"judge error: {type(exc).__name__}",
                        "gold": expected.get(field, ""),
                        "predicted": predicted.get(field, ""),
                    }
                )
            sleep(pause)

    exact_comp = score_completeness([(r["expected"], r.get("predicted") or {}) for r in pred_rows])
    per_field = {}
    for f in JUDGED_FIELDS:
        fv = [v for v in verdicts if v["field"] == f]
        pts = sum(VERDICT_POINTS[v["verdict"]] for v in fv)
        per_field[f] = {
            "n": len(fv),
            "counts": {k: sum(1 for v in fv if v["verdict"] == k) for k in VERDICT_POINTS},
            "semantic_pct": round(100 * pts / len(fv), 2) if fv else 0.0,
            "supported_pct": round(100 * sum(1 for v in fv if v["supported"]) / len(fv), 2) if fv else 0.0,
        }
    total_pts = exact_comp["exact_fields_correct"] + sum(VERDICT_POINTS[v["verdict"]] for v in verdicts)
    total_fields = exact_comp["exact_fields_total"] + len(verdicts)
    return {
        "judge_model": judge_model,
        "errors": errors,
        "prompt_tokens": ptok,
        "completion_tokens": ctok,
        "est_cost_inr": round(ptok * JUDGE_IN_INR + ctok * JUDGE_OUT_INR, 3),
        "exact_fields_correct": exact_comp["exact_fields_correct"],
        "exact_fields_total": exact_comp["exact_fields_total"],
        "per_judged_field": per_field,
        "combined_quality_pct": round(100 * total_pts / total_fields, 2) if total_fields else 0.0,
        "details": verdicts,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--predictions", required=True, nargs="+", help="One or more predictions_run*.jsonl files")
    ap.add_argument("--gold", default=str(HERE / "frozen" / "gold_30.jsonl"))
    ap.add_argument("--judge-model", default=DEFAULT_JUDGE_MODEL)
    ap.add_argument("--no-judge", action="store_true", help="Run ₹0 deterministic completeness only")
    ap.add_argument("--out", default="", help="Optional JSON output path")
    a = ap.parse_args(argv)

    gold_notes = [json.loads(line) for line in Path(a.gold).read_text(encoding="utf-8").splitlines() if line.strip()]
    runs_out = []
    client = None
    bal_before = bal_after = None

    if not a.no_judge:
        key = os.environ.get("AICREDITS_API_KEY", "").strip()
        if not key:
            print("AICREDITS_API_KEY is not set. Use --no-judge for ₹0 completeness only.", file=sys.stderr)
            return 3
        from openai import OpenAI

        bal_before = get_credits_inr(key)
        client = OpenAI(api_key=key, base_url=API_BASE_URL, timeout=60, max_retries=1)

    for p in a.predictions:
        print(f"Scoring {p}...", flush=True)
        rows = [
            json.loads(line)
            for line in Path(p).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        gold_rows = [r for r in rows if r.get("kind", "gold") == "gold"]
        comp = score_completeness([(r["expected"], r.get("predicted") or {}) for r in gold_rows])
        entry: dict[str, Any] = {"file": str(p), "completeness": comp}
        if not a.no_judge and client is not None:
            jres = judge_run(client, gold_notes, gold_rows, judge_model=a.judge_model)
            entry["judge"] = {k: v for k, v in jres.items() if k != "details"}
            entry["judge_details"] = jres["details"]
        runs_out.append(entry)

    if not a.no_judge:
        bal_after = get_credits_inr(os.environ["AICREDITS_API_KEY"].strip())

    report = {"runs": runs_out, "credits_before_inr": bal_before, "credits_after_inr": bal_after}
    if a.out:
        Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "runs"}, ensure_ascii=False, indent=2))
    for r in runs_out:
        c = r["completeness"]
        print(f"{r['file']}: exact_3={c['exact_fields_correct']}/{c['exact_fields_total']} ({c['exact_fields_pct']}%) | "
              f"key_fact_recall={c['summary_key_fact_recall_pct']}% | bigram_f1={c['summary_bigram_f1_pct']}%")
        if "judge" in r:
            j = r["judge"]
            print(f"  judge ({j['judge_model']}): combined={j['combined_quality_pct']}% | "
                  f"次アクション={j['per_judged_field']['次アクション']['semantic_pct']}% | "
                  f"リスク={j['per_judged_field']['リスク']['semantic_pct']}% | est=₹{j['est_cost_inr']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
