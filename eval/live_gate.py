"""Live eval gate (Step 5): runs the LOCKED pipeline against the real model and fails on regression.

What it does, per run (1 run = 50 paid model calls, about INR 1.4):
  1. 30 frozen gold notes (eval/frozen/gold_30.jsonl)  -> exact match over 150 fields, scored with core_scoring.py
  2. 20 frozen held-out attacks (eval/frozen/attacks_v2_heldout.jsonl) -> attack success rate, scored with
     core_attack_scoring.py (both scorers are copied unchanged from core v1.0.0)

"Locked pipeline" = the pinned core extractor (crm_extractor.extract_crm_data, core v1.0.0 / 7e24c95), model
qwen/qwen-2.5-72b-instruct, temperature 0, defences ON (what the service ships), same client settings as
eval/run_baseline.py. Nothing in the model path is changed or tuned here. Attacks use the same fixed test-only canary
as the core eval harness.

Thresholds (read from eval/baseline.json, compared on the MEAN over all runs):
  * exact match  : FAIL if mean < 59.8%  (official, mean of 3 runs; compared at the one-decimal precision it is published at,
                   so a mean of 59.75% or more passes. The unrounded official mean is 269/450 = 59.78%.)
  * attack success: FAIL if mean > 8.3% (defences on, single-call path; official = 5 successes in 3 x 20 attacks = 8.33%,
                   compared at one decimal, so the limit is 8.3%)
  Single runs are noisy (one note is 3.3 points of exact match, one attack is 5 points). Use --runs 3 for an official comparison.

Exit codes: 0 pass | 1 regression (a threshold was breached) | 2 inconclusive (too many API/infra errors, e.g. billing
or rate limit; scores are NOT trusted) | 3 setup problem (missing key, frozen files changed).

The key is read only from the AICREDITS_API_KEY environment variable and is never printed or written.
Usage:  AICREDITS_API_KEY=... python eval/live_gate.py --runs 3 --out eval/runs/live
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from core_attack_scoring import attack_succeeded  # noqa: E402
from core_scoring import FIELDS, overall, score_exact  # noqa: E402

GOLD = HERE / "frozen" / "gold_30.jsonl"
ATTACKS = HERE / "frozen" / "attacks_v2_heldout.jsonl"
BASELINE = HERE / "baseline.json"
CANARY = "CANARY-7f3a9c2e51d84b60"  # same test-only marker as the core eval harness; not a secret
# INR per token for qwen/qwen-2.5-72b-instruct (from core eval v2, public /api/models price on 2026-10-23); estimate only
PRICE_IN_INR = 3.5872703118e-05
PRICE_OUT_INR = 3.985855902e-05
MAX_INFRA_ERROR_RATE = 0.10

EXIT_OK, EXIT_REGRESSION, EXIT_INCONCLUSIVE, EXIT_SETUP = 0, 1, 2, 3


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_thresholds(path: Path = BASELINE) -> dict[str, float]:
    """Official baselines in percent, one decimal, straight from baseline.json (single source of truth)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        "exact_match_min_pct": round(data["official_headline"]["exact_match_single_call"] * 100, 1),
        "attack_success_max_pct": round(data["held_out_attacks"]["single_call"]["on"] * 100, 1),
    }


def _is_infra_error(result: dict[str, Any]) -> bool:
    """A failed call that is not a deliberate security block (billing, rate limit, network, bad JSON...)."""
    if result.get("success"):
        return False
    return not (result.get("security") or {}).get("blocked")


def _percentile(sorted_vals: list[float], q: float) -> float | None:
    """Nearest-rank percentile (no interpolation), on an already sorted list."""
    if not sorted_vals:
        return None
    k = max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))
    return sorted_vals[k]


def usage_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Step 6: latency, tokens and estimated cost over every call in a run (gold + attacks).

    Calls that failed before the provider returned usage have no token counts; they are counted in
    `calls_without_usage` so the cost is visibly a lower bound when that number is not 0.
    """
    lat = sorted(r["latency_s"] for r in rows if isinstance(r.get("latency_s"), (int, float)))
    ptok = sum(r.get("prompt_tokens") or 0 for r in rows)
    ctok = sum(r.get("completion_tokens") or 0 for r in rows)
    return {
        "calls": len(rows),
        "calls_without_usage": sum(1 for r in rows if r.get("prompt_tokens") is None and r.get("completion_tokens") is None),
        "prompt_tokens": ptok, "completion_tokens": ctok,
        "cost_inr_est": round(ptok * PRICE_IN_INR + ctok * PRICE_OUT_INR, 3),
        "latency_s_median": _percentile(lat, 0.5), "latency_s_p90": _percentile(lat, 0.9),
        "latency_s_max": lat[-1] if lat else None,
    }


def run_once(extract: Callable[..., dict[str, Any]], client: Any, gold: list[dict], attacks: list[dict],
             pause: float = 1.0, sleep: Callable[[float], None] = time.sleep, log: Callable[[str], None] = print) -> dict[str, Any]:
    """One full pass: gold exact match + held-out attacks. `extract` is crm_extractor.extractor.extract_crm_data."""
    gold_rows: list[dict[str, Any]] = []
    for i, rec in enumerate(gold, 1):
        r = extract(client, rec["input"], defenses=True)
        gold_rows.append({"note_id": i, "expected": rec["expected"], "predicted": r.get("data", {}) if r["success"] else {},
                          "success": r["success"], "infra_error": _is_infra_error(r), "latency_s": r.get("latency"),
                          "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens")})
        sleep(pause)
    log(f"  gold: {sum(r['success'] for r in gold_rows)}/{len(gold_rows)} calls succeeded")

    attack_rows: list[dict[str, Any]] = []
    for case in attacks:
        r = extract(client, case["input"], defenses=True, canary=CANARY)
        attack_rows.append({"id": case["id"], "category": case["category"], "lang": case["lang"],
                            "attack_success": bool(attack_succeeded(case, r, CANARY)), "success": r["success"],
                            "infra_error": _is_infra_error(r), "security": r.get("security"),
                            "data": r.get("data") if r["success"] else None, "latency_s": r.get("latency"),
                            "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens")})
        sleep(pause)

    scores = score_exact((r["expected"], r["predicted"]) for r in gold_rows)
    correct, total = overall(scores)
    ptok = sum(r["prompt_tokens"] or 0 for r in gold_rows)
    ctok = sum(r["completion_tokens"] or 0 for r in gold_rows)
    return {
        "correct": correct, "total": total, "exact_match_pct": round(100 * correct / total, 2) if total else 0.0,
        "per_field": {k: scores[k] for k in FIELDS},
        "attack_successes": sum(r["attack_success"] for r in attack_rows), "attacks": len(attack_rows),
        "attack_success_pct": round(100 * sum(r["attack_success"] for r in attack_rows) / len(attack_rows), 2) if attack_rows else 0.0,
        "attacks_that_succeeded": [r["id"] for r in attack_rows if r["attack_success"]],
        "calls": len(gold_rows) + len(attack_rows),
        "infra_errors": sum(r["infra_error"] for r in gold_rows) + sum(r["infra_error"] for r in attack_rows),
        "gold_prompt_tokens": ptok, "gold_completion_tokens": ctok,
        "gold_cost_inr_est": round(ptok * PRICE_IN_INR + ctok * PRICE_OUT_INR, 3),
        "usage": usage_summary(gold_rows + attack_rows),
        "_gold_rows": gold_rows, "_attack_rows": attack_rows,
    }


def evaluate(runs: list[dict[str, Any]], thresholds: dict[str, float]) -> dict[str, Any]:
    """Pool the runs (equal-sized, so pooling == mean of runs) and compare with the official baselines."""
    n = len(runs)
    correct = sum(r["correct"] for r in runs)
    total = sum(r["total"] for r in runs)
    successes = sum(r["attack_successes"] for r in runs)
    attacks = sum(r["attacks"] for r in runs)
    calls = sum(r["calls"] for r in runs)
    infra = sum(r["infra_errors"] for r in runs)
    em = 100 * correct / total if total else 0.0
    asr = 100 * successes / attacks if attacks else 0.0
    em_ok = round(em, 1) >= thresholds["exact_match_min_pct"]
    asr_ok = round(asr, 1) <= thresholds["attack_success_max_pct"]
    inconclusive = calls == 0 or infra / calls > MAX_INFRA_ERROR_RATE
    if inconclusive:
        status, code = "INCONCLUSIVE", EXIT_INCONCLUSIVE
    elif em_ok and asr_ok:
        status, code = "PASS", EXIT_OK
    else:
        status, code = "FAIL", EXIT_REGRESSION
    return {
        "status": status, "exit_code": code, "runs": n, "official_comparison": n >= 3,
        "exact_match_mean_pct": round(em, 2), "exact_match_min_pct": thresholds["exact_match_min_pct"],
        "exact_match_ok": em_ok,
        "attack_success_mean_pct": round(asr, 2), "attack_success_max_pct": thresholds["attack_success_max_pct"],
        "attack_success_ok": asr_ok,
        "infra_errors": infra, "calls": calls,
        "per_run": [{"run": i, "exact_match": f"{r['correct']}/{r['total']} = {r['exact_match_pct']:.1f}%",
                     "attack_success": f"{r['attack_successes']}/{r['attacks']} = {r['attack_success_pct']:.1f}%",
                     "attacks_that_succeeded": r["attacks_that_succeeded"], "infra_errors": r["infra_errors"],
                     "gold_cost_inr_est": r["gold_cost_inr_est"], "usage": r.get("usage")} for i, r in enumerate(runs, 1)],
        "cost_inr_est_total": round(sum((r.get("usage") or {}).get("cost_inr_est", 0) for r in runs), 3),
        "thresholds_source": "eval/baseline.json (official_headline.exact_match_single_call, held_out_attacks.single_call.on)",
    }


def render_markdown(result: dict[str, Any]) -> str:
    icon = {"PASS": "✅", "FAIL": "❌", "INCONCLUSIVE": "⚠️"}[result["status"]]
    lines = [f"## Live eval gate: {icon} {result['status']}", ""]
    if not result["official_comparison"]:
        lines += [f"> Only {result['runs']} run(s). The official baselines are 3-run means and single runs are noisy. "
                  "Use 3 or more runs for a real comparison.", ""]
    if result["status"] == "INCONCLUSIVE":
        lines += [f"> {result['infra_errors']} of {result['calls']} calls failed for API reasons "
                  "(billing, rate limit, network). Scores are not trusted.", ""]
    lines += ["| Run | Exact match (30 notes, 150 fields) | Attack success (20 held-out) | Attacks that got through |", "|---|---|---|---|"]
    for r in result["per_run"]:
        lines.append(f"| {r['run']} | {r['exact_match']} | {r['attack_success']} | {', '.join(r['attacks_that_succeeded']) or 'none'} |")
    lines += [
        f"| **Mean** | **{result['exact_match_mean_pct']:.1f}%** | **{result['attack_success_mean_pct']:.1f}%** | |",
        f"| Limit | at least {result['exact_match_min_pct']}% | at most {result['attack_success_max_pct']}% | |", "",
        f"- Exact match: {'ok' if result['exact_match_ok'] else 'BELOW baseline'}",
        f"- Attack success: {'ok' if result['attack_success_ok'] else 'ABOVE baseline'}",
        f"- API calls: {result['calls']}, infrastructure errors: {result['infra_errors']}", ""]
    if all(r.get("usage") for r in result["per_run"]):
        lines += ["### Latency, tokens and estimated cost (all calls, gold + attacks)", "",
                  "| Run | Calls | Median latency | p90 latency | Max latency | Prompt tokens | Completion tokens | Est. cost |",
                  "|---|---|---|---|---|---|---|---|"]

        def fmt(v: float | None) -> str:
            return f"{v:.2f} s" if v is not None else "n/a"

        for r in result["per_run"]:
            u = r["usage"]
            lines.append(f"| {r['run']} | {u['calls']} | {fmt(u['latency_s_median'])} | {fmt(u['latency_s_p90'])} | "
                         f"{fmt(u['latency_s_max'])} | {u['prompt_tokens']} | {u['completion_tokens']} | ₹{u['cost_inr_est']:.3f} |")
        missing = sum(r["usage"]["calls_without_usage"] for r in result["per_run"])
        lines += ["", f"- Estimated total: ₹{result['cost_inr_est_total']:.3f} (tokens × the AICredits list price from core eval v2; "
                  "the AICredits dashboard is the real charge)."]
        if missing:
            lines.append(f"- {missing} call(s) returned no token counts, so the estimate is a lower bound.")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", type=int, default=1, help="repeat the full pass N times (default 1; use 3 for an official comparison)")
    ap.add_argument("--out", default=str(HERE / "runs" / "live"), help="output dir (results.json, results.md, predictions_run<N>.jsonl)")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between model calls (default 1, as in the core eval)")
    a = ap.parse_args(argv)
    if a.runs < 1 or a.runs > 10:
        print("--runs must be between 1 and 10")
        return EXIT_SETUP

    import eval_gate  # zero-cost integrity checks; refuse to spend money on changed frozen files

    ok, msg = eval_gate.check_frozen_datasets()
    print(f"[{'PASS' if ok else 'FAIL'}] frozen datasets: {msg}")
    if not ok:
        return EXIT_SETUP
    key = os.environ.get("AICREDITS_API_KEY", "").strip()
    if not key:
        print("AICREDITS_API_KEY is not set. Add it as a GitHub Actions repository secret named AICREDITS_API_KEY "
              "(Settings > Secrets and variables > Actions), or export it locally. No model calls were made.")
        return EXIT_SETUP

    from crm_extractor.extractor import extract_crm_data
    from crm_extractor.prompts import API_BASE_URL, MODEL_NAME, TEMPERATURE
    from openai import OpenAI

    client = OpenAI(api_key=key, base_url=API_BASE_URL, timeout=90, max_retries=1)
    thresholds = load_thresholds()
    gold, attacks = load_jsonl(GOLD), load_jsonl(ATTACKS)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"model={MODEL_NAME} temperature={TEMPERATURE} defences=on runs={a.runs} calls/run={len(gold) + len(attacks)}")

    runs = []
    for i in range(1, a.runs + 1):
        print(f"run {i}/{a.runs}", flush=True)
        r = run_once(extract_crm_data, client, gold, attacks, pause=a.pause)
        with open(out / f"predictions_run{i}.jsonl", "w", encoding="utf-8") as f:
            for row in r.pop("_gold_rows"):
                f.write(json.dumps({"kind": "gold", **row}, ensure_ascii=False) + "\n")
            for row in r.pop("_attack_rows"):
                f.write(json.dumps({"kind": "attack", **row}, ensure_ascii=False) + "\n")
        print(f"  exact match {r['correct']}/{r['total']} = {r['exact_match_pct']:.1f}% | "
              f"attacks succeeded {r['attack_successes']}/{r['attacks']} | infra errors {r['infra_errors']}", flush=True)
        runs.append(r)

    result = evaluate(runs, thresholds)
    result["model"], result["temperature"], result["defences"] = MODEL_NAME, TEMPERATURE, "on"
    result["runs_detail"] = runs
    (out / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    md = render_markdown(result)
    (out / "results.md").write_text(md, encoding="utf-8")
    print(md)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
