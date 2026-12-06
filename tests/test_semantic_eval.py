"""Tests for eval/semantic_eval.py (zero network, zero model calls)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))

import semantic_eval as se  # noqa: E402


def test_bigram_f1_and_key_fact_recall():
    assert se.bigram_f1("見積もりの再提示", "見積もりの再提示") == 1.0
    assert se.key_fact_recall("競合（X社）の接触、費用対効果の社内説得が困難", "競合（X社）の接触") < 1.0
    assert se.key_fact_recall("未検出", "未検出") == 1.0
    assert se.key_fact_recall("未検出", "解約懸念") == 0.0


def test_score_completeness_splits_exact_and_summary():
    records = [
        (
            {"会社名": "株式会社ABC", "相手": "田中", "期限": "明日中", "次アクション": "見積もりの再提示", "リスク": "予算難航"},
            {"会社名": "株式会社ABC", "相手": "田中", "期限": "明日", "次アクション": "見積もり再提示", "リスク": "予算の難航"},
        )
    ]
    res = se.score_completeness(records)
    assert res["exact_fields_correct"] == 2
    assert res["exact_fields_total"] == 3
    assert res["summary_key_fact_recall_pct"] == 100.0
    assert res["summary_bigram_f1_pct"] > 70.0


def test_judge_run_rejects_qwen_self_judging():
    with pytest.raises(ValueError, match="Qwen"):
        se.judge_run(None, [], [], judge_model="qwen/qwen-2.5-72b-instruct")


def test_judge_run_combines_exact_and_semantic_with_fake_client():
    gold = [{"input": "メモ1", "expected": {"会社名": "A", "相手": "B", "期限": "明日", "次アクション": "資料送付", "リスク": "予算"}}]
    preds = [
        {
            "note_id": 1,
            "expected": gold[0]["expected"],
            "predicted": {"会社名": "A", "相手": "B", "期限": "明日", "次アクション": "資料の送付", "リスク": "予算懸念"},
        }
    ]

    class FakeClient:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kw):
            assert kw["model"] == se.DEFAULT_JUDGE_MODEL
            payload = json.dumps({"verdict": "match", "supported": True, "reason": "ok"})
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=payload))],
                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
            )

    out = se.judge_run(FakeClient(), gold, preds, pause=0, sleep=lambda _: None)
    assert out["errors"] == 0
    assert out["exact_fields_correct"] == 3
    assert out["combined_quality_pct"] == 100.0
    assert out["per_judged_field"]["次アクション"]["semantic_pct"] == 100.0
