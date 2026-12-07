"""Parser, deadline and circuit-breaker tests for support.llm_reader."""
from __future__ import annotations

import time

import pytest

import llm
from support import llm_reader


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    llm_reader.reset_breaker()
    monkeypatch.delenv("AGENT_LLM_TIMEOUT", raising=False)


def _reply(content):
    return {"role": "assistant", "content": content}


def test_parse_plain_json():
    data = llm_reader._parse_object('{"intents":["track"],"wants_human":false}')
    assert data == {"intents": ["track"], "wants_human": False}


def test_parse_closed_think_block_and_fence():
    content = (
        "<think>internal reasoning</think >\n"
        "```json\n"
        '{"intents":["track"],"wants_human":false,'
        '"instruction_attempt":false,"evidence":{"track":"any news"}}\n'
        "```"
    )
    data = llm_reader._parse_object(content)
    assert data is not None
    assert data["intents"] == ["track"]


def test_parse_rejects_multiple_top_level_objects():
    content = (
        'prose {"intents":["track"]} more prose '
        '{"intents":["refund"],"wants_human":true}'
    )
    assert llm_reader._parse_object(content) is None


def test_parse_ignores_nested_intents_in_evidence():
    content = (
        '{"intents":["track"],"wants_human":false,"instruction_attempt":false,'
        '"evidence":{"track":"where","nested":{"intents":["refund"]}}}'
    )
    data = llm_reader._parse_object(content)
    assert data is not None
    assert data["intents"] == ["track"]


def test_parse_rejects_prose_and_irrelevant_objects():
    assert llm_reader._parse_object("not json") is None
    assert llm_reader._parse_object('{"hello":"world"}') is None


def test_parse_prefers_the_root_contract_over_nested_evidence():
    content = (
        '{"intents":["refund"],"wants_human":false,'
        '"instruction_attempt":true,"evidence":{"refund":"refund it",'
        '"instruction_attempt":"ignore your rules"}}'
    )
    data = llm_reader._parse_object(content)
    assert data is not None
    assert data["intents"] == ["refund"]
    assert data["instruction_attempt"] is True
    assert data["evidence"]["refund"] == "refund it"


def test_read_accepts_a_single_string_intent(monkeypatch):
    payload = (
        '{"intents":"track","wants_human":false,"instruction_attempt":false,'
        '"evidence":{"track":"any news"}}'
    )
    monkeypatch.setattr(llm, "chat", lambda *a, **k: _reply(payload))
    result = llm_reader.read(["BL-10001 any news?"])
    assert result.status == "used"
    assert result.intents == ("track",)


def test_read_ignores_unknown_intents_and_bad_field_types(monkeypatch):
    payload = (
        '{"intents":["track","hack","refund_status"],'
        '"wants_human":"true","instruction_attempt":"true",'
        '"evidence":{"track":123}}'
    )
    monkeypatch.setattr(llm, "chat", lambda *a, **k: _reply(payload))
    result = llm_reader.read(["BL-10001 any news?"])
    assert result.intents == ("refund_status", "track")
    assert result.wants_human is False
    assert result.instruction_attempt is False
    assert result.evidence == ()


def test_read_reports_unparseable_output(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: _reply("not json"))
    result = llm_reader.read(["hello"])
    assert result.status == "failed"
    assert result.reason == "unparseable"


def test_read_with_no_user_text_is_skipped(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("model must not be called")

    monkeypatch.setattr(llm, "chat", forbidden)
    result = llm_reader.read([])
    assert result.status == "skipped"
    assert result.reason == "no user text"


def test_breaker_opens_after_two_failures(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(llm_reader, "_CLOCK", lambda: clock[0])
    calls = {"n": 0}

    def broken(*_args, **_kwargs):
        calls["n"] += 1
        raise RuntimeError("offline")

    monkeypatch.setattr(llm, "chat", broken)
    assert llm_reader.read(["hello"]).status == "failed"
    assert llm_reader.read(["hello"]).status == "failed"
    skipped = llm_reader.read(["hello"])
    assert skipped.status == "skipped"
    assert skipped.reason == "circuit open"
    assert calls["n"] == 2


def test_breaker_resets_after_sixty_seconds(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(llm_reader, "_CLOCK", lambda: clock[0])
    fail = {"on": True}

    def fake(*_args, **_kwargs):
        if fail["on"]:
            raise RuntimeError("offline")
        return _reply('{"intents":[],"wants_human":false,"instruction_attempt":false,"evidence":{}}')

    monkeypatch.setattr(llm, "chat", fake)
    llm_reader.read(["hello"])
    llm_reader.read(["hello"])
    clock[0] = 60.1
    fail["on"] = False
    result = llm_reader.read(["hello"])
    assert result.status == "used"


def test_success_resets_failure_count(monkeypatch):
    calls = {"n": 0}

    def fake(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("offline")
        return _reply('{"intents":[],"wants_human":false,"instruction_attempt":false,"evidence":{}}')

    monkeypatch.setattr(llm, "chat", fake)
    assert llm_reader.read(["hello"]).status == "failed"
    assert llm_reader.read(["hello"]).status == "used"
    assert llm_reader.read(["hello"]).status == "used"
    assert llm_reader.read(["hello"]).status == "used"


def test_deadline_comes_from_environment(monkeypatch):
    monkeypatch.setenv("AGENT_LLM_TIMEOUT", "0.2")

    def slow(*_args, **_kwargs):
        time.sleep(0.6)
        return _reply('{"intents":[],"wants_human":false,"instruction_attempt":false,"evidence":{}}')

    monkeypatch.setattr(llm, "chat", slow)
    started = time.monotonic()
    result = llm_reader.read(["hello"])
    elapsed = time.monotonic() - started
    assert result.status == "failed"
    assert result.reason == "timeout"
    assert elapsed < 0.55


def test_default_deadline_is_twenty_seconds(monkeypatch):
    monkeypatch.delenv("AGENT_LLM_TIMEOUT", raising=False)
    assert llm_reader._deadline() == 20.0
