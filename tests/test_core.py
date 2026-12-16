from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from owen.core.config import _expand_env
from owen.core.safety import Safety, is_yes, log_action
from owen.llm.client import BudgetExceeded, LLMClient
from owen.voice.stt import is_hallucination


@pytest.mark.parametrize("text,expected", [
    ("yes", True), ("Yes, do it.", True), ("yeah go ahead", True), ("confirm", True),
    ("no", False), ("yes, no wait", False), ("don't", False), ("", False), (None, False),
    ("maybe", False), ("yes but cancel", False), ("never mind", False),
])
def test_is_yes(text, expected):
    assert is_yes(text) is expected


def test_log_action(tmp_path):
    path = tmp_path / "actions.log"
    log_action(Safety.AUTO, "get_time", "time", "done", path)
    assert not path.exists()
    log_action(Safety.CONFIRM, "send_email", "Send to Mum", "declined", path)
    rec = json.loads(path.read_text(encoding="utf-8"))
    assert rec["level"] == "confirm" and rec["outcome"] == "declined"


def test_expand_env(monkeypatch):
    monkeypatch.setenv("JV_KEY", "abc")
    monkeypatch.delenv("JV_MISSING", raising=False)
    out = _expand_env({"a": "${JV_KEY}", "b": ["x-${JV_KEY}"], "c": 3, "d": "${JV_MISSING}"})
    assert out["a"] == "abc" and out["b"] == ["x-abc"] and out["c"] == 3
    assert out["d"] in ("", None)


@pytest.mark.parametrize("text,expected", [
    ("Thank you.", True), ("you", True), ("", True), ("open spotify", False),
])
def test_is_hallucination(text, expected):
    assert is_hallucination(text) is expected


def test_memory_store(memory):
    memory.add_turn("user", "old", ts=0)
    memory.add_turn("user", "hi")
    memory.add_turn("assistant", "hello")
    assert [t["content"] for t in memory.recent_turns(max_age_hours=6)] == ["hi", "hello"]
    assert memory.recent_turns(limit=1) == []  # never starts on an assistant reply
    assert [t["content"] for t in memory.recent_turns(limit=2)] == ["hi", "hello"]
    memory.clear()
    assert memory.recent_turns() == []


LLM_CFG = {
    "providers": {"openrouter": {"base_url": "x"}, "ollama": {"base_url": "y"}},
    "routes": {"fast": "a/fast", "smart": "a/smart"},
    "fallback": ["a/fast", "b/back"],
    "monthly_budget_usd": 5, "budget_warn_at": 0.8,
    "prices": {"a/fast": [1.0, 2.0]},
}


def write_usage(path, *costs, month="2026-12"):
    path.write_text("".join(json.dumps({"month": month, "cost_usd": c}) + "\n" for c in costs)
                    + "not json\n", encoding="utf-8")


def test_chain_and_split(tmp_path):
    c = LLMClient(LLM_CFG, tmp_path / "u.jsonl")
    assert c.chain("fast") == ["a/fast", "b/back"]
    assert c.chain("smart") == ["a/smart", "a/fast", "b/back"]
    assert c.chain("unknown")[0] == "a/fast"
    assert c._split("ollama:llama3.2") == ("ollama", "llama3.2")
    assert c._split("qwen/x:free") == ("openrouter", "qwen/x:free")


def test_month_spend(tmp_path):
    p = tmp_path / "u.jsonl"
    write_usage(p, 1.5, 2.0)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps({"month": "2026-11", "cost_usd": 9}) + "\n")
    assert LLMClient(LLM_CFG, p).month_spend("2026-12") == pytest.approx(3.5)


def test_budget_warn_and_stop(tmp_path, monkeypatch):
    p = tmp_path / "u.jsonl"
    c = LLMClient(LLM_CFG, p)
    warnings: list[str] = []
    c.on_budget_warning = warnings.append
    monkeypatch.setattr(c, "month_spend", lambda month=None: 4.2)
    c._check_budget(essential=False)
    c._check_budget(essential=False)
    assert len(warnings) == 1
    monkeypatch.setattr(c, "month_spend", lambda month=None: 5.0)
    with pytest.raises(BudgetExceeded):
        c._check_budget(essential=False)
    c._check_budget(essential=True)  # essential calls still allowed


def test_cost(tmp_path):
    c = LLMClient(LLM_CFG, tmp_path / "u.jsonl")
    assert c._cost("a/fast", None) == 0.0
    assert c._cost("a/fast", SimpleNamespace(cost=0.01)) == 0.01
    u = SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=500_000)
    assert c._cost("a/fast", u) == pytest.approx(2.0)
    assert c._cost("unpriced", u) == 0.0
