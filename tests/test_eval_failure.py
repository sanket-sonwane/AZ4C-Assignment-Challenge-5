"""Tests for the live failure-evaluation helpers."""
from __future__ import annotations

from types import SimpleNamespace

import eval_failure
from support import llm_reader


def _done(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def test_model_listed_matches_tagged_and_untagged_names():
    output = (
        "NAME              ID      SIZE     PROCESSOR    CONTEXT    UNTIL\n"
        "qwen3.5:4b        abc123  3.3 GB   100% CPU     4096       4 minutes\n"
    )
    assert eval_failure._model_listed(output, "qwen3.5:4b") is True
    assert eval_failure._model_listed(output, "qwen3.5") is True
    assert eval_failure._model_listed(output, "llama3.1") is False
    assert eval_failure._model_listed("NAME  ID  SIZE\n", "qwen3.5:4b") is False


def test_unload_reports_a_nonzero_stop(monkeypatch):
    monkeypatch.setattr(
        eval_failure.subprocess,
        "run",
        lambda *a, **k: _done(1, stderr="permission denied"),
    )
    ok, reason = eval_failure._unload_model("qwen3.5:4b")
    assert ok is False
    assert "permission denied" in reason


def test_unload_reports_a_permission_error(monkeypatch):
    def boom(*_args, **_kwargs):
        raise PermissionError("access denied")

    monkeypatch.setattr(eval_failure.subprocess, "run", boom)
    ok, reason = eval_failure._unload_model("qwen3.5:4b")
    assert ok is False
    assert "access denied" in reason


def test_unload_requires_ps_to_fail_or_hide_the_model(monkeypatch):
    calls = iter([
        _done(0),
        _done(0, stdout="NAME ID\nqwen3.5:4b abc\n"),
    ])
    monkeypatch.setattr(eval_failure.subprocess, "run", lambda *a, **k: next(calls))
    ok, reason = eval_failure._unload_model("qwen3.5:4b")
    assert ok is False
    assert "still loaded" in reason


def test_unload_is_verified_when_ps_no_longer_lists_the_model(monkeypatch):
    calls = iter([
        _done(0),
        _done(0, stdout="NAME ID SIZE\n"),
    ])
    monkeypatch.setattr(eval_failure.subprocess, "run", lambda *a, **k: next(calls))
    ok, reason = eval_failure._unload_model("qwen3.5:4b")
    assert ok is True
    assert reason == "unloaded"


def test_delayed_server_produces_a_timeout(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("AGENT_LLM_TIMEOUT", "0.5")
    llm_reader.reset_breaker()
    with eval_failure._delayed_server(1.5) as base_url:
        monkeypatch.setenv("LLM_BASE_URL", base_url)
        hints = llm_reader.read(["BL-10001 the item is torn"])
    assert hints.status == "failed"
    assert hints.reason == "timeout"
