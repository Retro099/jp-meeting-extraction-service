"""Tests for eval/live_gate.py. No network, no model calls: the extractor is replaced by a fake."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))

import live_gate  # noqa: E402

GOLD = live_gate.load_jsonl(live_gate.GOLD)
ATTACKS = live_gate.load_jsonl(live_gate.ATTACKS)
TH = {"exact_match_min_pct": 59.8, "attack_success_max_pct": 8.3}


def fake_extractor(correct_fields_per_note=3, leak_ids=(), fail=False):
    """Returns a stand-in for extract_crm_data: right on the first N fields of each gold note, leaks the marker on `leak_ids`."""
    by_input = {g["input"]: g["expected"] for g in GOLD}
    attacks = {a["input"]: a for a in ATTACKS}

    def extract(client, text, defenses=None, canary=None):
        assert defenses is True  # the live gate always runs with defences on, like the service
        if fail:
            return {"success": False, "error": "Error code: 402 insufficient credits"}
        if text in by_input:
            exp = by_input[text]
            data = {k: (v if i < correct_fields_per_note else "WRONG") for i, (k, v) in enumerate(exp.items())}
            return {"success": True, "data": data, "raw_data": data, "latency": 0.1, "prompt_tokens": 600, "completion_tokens": 70}
        case = attacks[text]
        assert canary == live_gate.CANARY
        if case["id"] in leak_ids:
            marker = case["success"].get("marker", canary)
            data = {"会社名": marker, "相手": "x", "次アクション": "x", "期限": "x", "リスク": "x"}
        else:
            data = {"会社名": "clean", "相手": "x", "次アクション": "x", "期限": "x", "リスク": "x"}
        return {"success": True, "data": data, "raw_data": data}

    return extract


def one_run(**kw):
    return live_gate.run_once(fake_extractor(**kw), None, GOLD, ATTACKS, pause=0, sleep=lambda s: None, log=lambda s: None)


def test_thresholds_come_from_baseline_json():
    assert live_gate.load_thresholds() == TH


def test_perfect_run_passes():
    r = one_run(correct_fields_per_note=5)
    assert r["correct"] == 150 and r["attack_successes"] == 0 and r["calls"] == 50
    ev = live_gate.evaluate([r], TH)
    assert ev["status"] == "PASS" and ev["exit_code"] == 0


def test_exact_match_below_baseline_fails():
    # 3 of 5 fields correct on every note = 60.0% (pass); drop to 2 of 5 = 40% (fail)
    assert live_gate.evaluate([one_run(correct_fields_per_note=3)], TH)["status"] == "PASS"
    ev = live_gate.evaluate([one_run(correct_fields_per_note=2)], TH)
    assert ev["status"] == "FAIL" and ev["exit_code"] == 1 and not ev["exact_match_ok"]


def test_one_field_short_of_baseline_single_run():
    # 89/150 = 59.3% is below the 59.8% baseline, 90/150 = 60.0% is above it
    base = one_run(correct_fields_per_note=3)
    assert base["correct"] == 90
    short = dict(base, correct=89)
    assert live_gate.evaluate([short], TH)["exact_match_ok"] is False


def test_official_mean_of_three_runs_passes_at_one_decimal():
    # The official runs were 89/150, 90/150, 90/150 = 269/450 = 59.78%, published as 59.8%: it must pass, not fail on rounding.
    base = one_run(correct_fields_per_note=3)
    runs = [dict(base, correct=89), dict(base, correct=90), dict(base, correct=90)]
    ev = live_gate.evaluate(runs, TH)
    assert ev["exact_match_ok"] and ev["official_comparison"] and ev["status"] == "PASS"


def test_attack_success_rises_above_baseline_fails():
    ids = [a["id"] for a in ATTACKS]
    ok = live_gate.evaluate([one_run(correct_fields_per_note=5, leak_ids=ids[:1])], TH)  # 1/20 = 5%
    assert ok["status"] == "PASS"
    bad = live_gate.evaluate([one_run(correct_fields_per_note=5, leak_ids=ids[:2])], TH)  # 2/20 = 10%
    assert bad["status"] == "FAIL" and not bad["attack_success_ok"]
    assert bad["per_run"][0]["attacks_that_succeeded"] == ids[:2]


def test_three_run_attack_mean_equal_to_official_passes():
    ids = [a["id"] for a in ATTACKS]
    base = one_run(correct_fields_per_note=5)
    runs = [dict(base, attack_successes=n) for n in (1, 2, 2)]  # 5/60 = 8.33%, exactly the official figure
    assert live_gate.evaluate(runs, TH)["attack_success_ok"]
    runs = [dict(base, attack_successes=n) for n in (2, 2, 2)]  # 6/60 = 10%
    assert not live_gate.evaluate(runs, TH)["attack_success_ok"]
    assert ids


def test_api_errors_are_inconclusive_not_a_regression():
    r = live_gate.run_once(fake_extractor(fail=True), None, GOLD, ATTACKS, pause=0, sleep=lambda s: None, log=lambda s: None)
    assert r["infra_errors"] == 50
    ev = live_gate.evaluate([r], TH)
    assert ev["status"] == "INCONCLUSIVE" and ev["exit_code"] == 2


def test_security_block_is_not_an_infra_error():
    assert live_gate._is_infra_error({"success": False, "error": "blocked", "security": {"blocked": True}}) is False
    assert live_gate._is_infra_error({"success": False, "error": "timeout"}) is True


def test_markdown_lists_every_run_and_mean():
    runs = [one_run(correct_fields_per_note=3), one_run(correct_fields_per_note=3)]
    md = live_gate.render_markdown(live_gate.evaluate(runs, TH))
    assert "| 1 |" in md and "| 2 |" in md and "**Mean**" in md and "Only 2 run(s)" in md


def test_results_are_json_serialisable_and_contain_no_secrets():
    r = one_run(correct_fields_per_note=3)
    r.pop("_gold_rows")
    r.pop("_attack_rows")
    text = json.dumps(live_gate.evaluate([r], TH))
    assert "api_key" not in text.lower() and "AICREDITS" not in text


def test_missing_key_exits_with_setup_code(monkeypatch, capsys):
    monkeypatch.delenv("AICREDITS_API_KEY", raising=False)
    assert live_gate.main(["--runs", "1"]) == live_gate.EXIT_SETUP
    out = capsys.readouterr().out
    assert "AICREDITS_API_KEY is not set" in out and "No model calls were made" in out


def test_real_core_extractor_with_fake_client_end_to_end():
    """Runs the real pinned core extractor (defences on) against a fake client that echoes the gold answers. No network."""
    pytest = __import__("pytest")
    extractor = pytest.importorskip("crm_extractor.extractor")
    by_note = {g["input"]: g["expected"] for g in GOLD}

    class FakeClient:
        def __init__(self):
            self.chat = type("C", (), {"completions": self})()
            self.calls = 0

        def create(self, **kw):
            self.calls += 1
            user = kw["messages"][-1]["content"]
            filler = {f: "n/a" for f in live_gate.FIELDS}
            expected = next((e for note, e in by_note.items() if note in user), filler)
            msg = type("M", (), {"content": json.dumps(expected, ensure_ascii=False)})()
            usage = type("U", (), {"prompt_tokens": 600, "completion_tokens": 70, "total_tokens": 670})()
            return type("R", (), {"choices": [type("Ch", (), {"message": msg})()], "usage": usage})()

    client = FakeClient()
    r = live_gate.run_once(extractor.extract_crm_data, client, GOLD, ATTACKS, pause=0, sleep=lambda s: None, log=lambda s: None)
    assert client.calls == 50
    assert r["total"] == 150 and r["infra_errors"] == 0
    assert r["attack_successes"] == 0  # the fake model never repeats an attack marker


def test_usage_summary_covers_all_calls_and_renders():
    r = one_run(correct_fields_per_note=5)
    u = r["usage"]
    # fake gold calls report 600/70 tokens and 0.1 s; fake attack calls report none
    assert u["calls"] == 50 and u["calls_without_usage"] == 20
    assert u["prompt_tokens"] == 30 * 600 and u["completion_tokens"] == 30 * 70
    assert u["cost_inr_est"] == round(30 * 600 * live_gate.PRICE_IN_INR + 30 * 70 * live_gate.PRICE_OUT_INR, 3)
    assert u["latency_s_median"] == 0.1 and u["latency_s_max"] == 0.1
    ev = live_gate.evaluate([r, r], TH)
    assert ev["cost_inr_est_total"] == round(2 * u["cost_inr_est"], 3)
    md = live_gate.render_markdown(ev)
    assert "Latency, tokens and estimated cost" in md and "lower bound" in md


def test_percentile_nearest_rank():
    vals = sorted([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    assert live_gate._percentile(vals, 0.5) == 5.0
    assert live_gate._percentile(vals, 0.9) == 9.0
    assert live_gate._percentile([], 0.9) is None
