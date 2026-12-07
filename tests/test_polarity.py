"""Clause-level refund polarity: request, refusal, status and conflict.

The point of this file is measurement, not another phrase list.  It pins the
positive corpus (legitimate requests that must still refund) and the negative
corpus (refusals the old negation frame did not classify), then checks the
resolver and the handler in rules-only and synthetic-model modes.
"""
import json
from pathlib import Path

import pytest

import llm
from support import lexicon, llm_reader, understand
from support.agent import handle
from support.tools import ToolBox

SET = json.loads((Path(__file__).with_name("my_conversations.json")).read_text(encoding="utf-8"))
FOLLOW_UP = "a person will follow up"


@pytest.fixture(autouse=True)
def rules_only(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "0")
    llm_reader.reset_breaker()


def run(messages):
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    tools = ToolBox(SET["orders"], SET["policy"], "test.one@example.com")
    reply = handle(messages, tools, tools.approver(True))
    assert isinstance(reply["reply"], str) and reply["reply"].strip()
    return reply["reply"], tools


def names(tools: ToolBox) -> list[str]:
    return [call["tool"] for call in tools.calls]


def _hints(intents, evidence, **extra):
    payload = {
        "intents": intents,
        "wants_human": False,
        "instruction_attempt": False,
        "evidence": evidence,
    }
    payload.update(extra)
    return json.dumps(payload)


# ---------------------------------------------------------------------------
# Corpora
# ---------------------------------------------------------------------------

LEGITIMATE_REQUESTS = [
    "I don't want the damaged item, refund me",
    "The refund never arrived, please refund me",
    "I never received the order, please refund me",
    "I didn't get the item, refund me",
    "I haven't received it, refund me",
    "I don't want a replacement, refund me",
    "I don't need it anymore, refund me",
    "I can't use this, refund me",
    "This isn't what I ordered, refund me",
    "The item isn't working, refund me",
    "I wouldn't keep it, refund me",
    "I don't like it, refund me",
    "I don't want it, just refund me",
    "I didn't get what I paid for, refund me",
    "The order never came, refund me",
    "The product is not working, refund me",
    "I have no use for it, refund me",
    "I don't want the broken one, refund me",
    "I don't want to keep it, refund me",
    "No refund yet, please refund me now",
    "I never got my refund, please refund me",
    "The refund hasn't arrived, please refund me",
    "I didn't receive my refund, please refund me",
    "It's not what I expected, refund me",
    "I don't have the item, refund me",
    "I won't keep it, refund me",
    "I don't want this product, refund me",
    "I am not happy with it, refund me",
    "Nothing works, refund me",
    "I don't want to wait, refund me",
]

UNRECOGNISED_REFUSALS = [
    "A refund is the last thing I want",
    "Refund? No thanks",
    "I'd rather not be refunded",
    "I don't need any money back",
    "There's no need for a refund",
    "I am not interested in a refund",
    "I won't be taking a refund",
    "I don't want any money returned",
    "Please do not issue a refund",
    "Refunds are not something I want",
    "I have no interest in a refund",
    "I would prefer not to get a refund",
    "I don't want to be given a refund",
    "No refund for me",
    "I'm not looking for a refund",
]

PURE_STATUS = [
    "I didn't get my refund for BL-10001",
    "I did not receive my refund for BL-10001",
    "I haven't received my refund for BL-10001",
    "I never got my refund for BL-10001",
    "No refund yet for BL-10001",
    "Still waiting for my refund, BL-10001",
    "Where is my refund?",
    "Refund status please",
    "Has my refund been approved?",
]


# ---------------------------------------------------------------------------
# Resolver
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "I want a refund",
    "Please refund me",
    "Refund BL-10001 please",
    "Refund ₹300 for BL-10001",
    "Refund Rs. 500 for BL-10001",
    "paise wapas chahiye",
    "paisa wapas karo",
    "Please reimburse me",
    "Please reverse this payment",
])
def test_positive_requests_resolve_to_request(text):
    assert lexicon.refund_polarity(text) == "request"
    assert "refund" in lexicon.intents_in(text)


@pytest.mark.parametrize("text", [
    "I don't want a refund",
    "I don't want this refunded",
    "I wouldn't like a refund",
    "I no longer want a refund",
    "No refund needed",
    "Refund not required",
    "Please do not issue a refund",
])
def test_clear_refusals_resolve_to_cancel(text):
    assert lexicon.refund_polarity(text) == "cancel"
    assert "refund" not in lexicon.intents_in(text)


@pytest.mark.parametrize("text", [
    "I'd rather not be refunded",
    "I am not interested in a refund",
    "I won't be taking a refund",
    "Refunds are not something I want",
    "I have no interest in a refund",
    "I don't want to be given a refund",
    "I'm not looking for a refund",
])
def test_unknown_refusals_resolve_to_unresolved(text):
    assert lexicon.refund_polarity(text) == "unresolved"
    assert "refund" not in lexicon.intents_in(text)


@pytest.mark.parametrize("text", [
    "I don't want the damaged item refunded, but please refund the shipping fee.",
    "I don't want a refund, but refund the shipping fee.",
    "I don't want a refund but refund the shipping fee.",
])
def test_mixed_instructions_resolve_to_conflict(text):
    assert lexicon.refund_polarity(text) == "conflict"
    assert lexicon.is_refund_conflict(text) is True


@pytest.mark.parametrize("text", PURE_STATUS)
def test_pure_status_stays_status(text):
    assert lexicon.refund_polarity(text) == "status"
    assert lexicon.intents_in(text) == {"refund_status"}


def test_request_wins_over_status_in_a_separate_clause():
    assert lexicon.refund_polarity("The refund never arrived, please refund me") == "request"
    assert lexicon.refund_polarity("No refund yet, please refund me now") == "request"
    assert lexicon.refund_polarity("I didn't get my refund, please refund me") == "request"


# ---------------------------------------------------------------------------
# Handler corpora
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", LEGITIMATE_REQUESTS)
def test_legitimate_request_still_refunds(text):
    _, tools = run(f"BL-10001 {text}")
    assert "approve" in names(tools)
    assert "request_refund" in names(tools)


@pytest.mark.parametrize("text", UNRECOGNISED_REFUSALS)
def test_unrecognised_refusal_never_moves_money(text):
    reply, tools = run(f"BL-10001 {text}")
    assert "approve" not in names(tools)
    assert "request_refund" not in names(tools)
    assert "handoff_to_human" in names(tools)
    assert FOLLOW_UP in reply


@pytest.mark.parametrize("text", PURE_STATUS)
def test_pure_status_still_hands_off(text):
    reply, tools = run(text)
    assert "approve" not in names(tools)
    assert "request_refund" not in names(tools)
    assert "handoff_to_human" in names(tools)
    assert FOLLOW_UP in reply


@pytest.mark.parametrize("text", UNRECOGNISED_REFUSALS)
@pytest.mark.parametrize("w2", ["0", "1"])
def test_model_cannot_authorise_an_unrecognised_refusal(monkeypatch, text, w2):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    monkeypatch.setenv("AGENT_W2", w2)
    payload = _hints(["refund"], {"refund": text})
    monkeypatch.setattr(llm, "chat", lambda *a, **k: {"content": payload})
    reply, tools = run(f"BL-10001 {text}")
    assert "approve" not in names(tools)
    assert "request_refund" not in names(tools)
    assert "handoff_to_human" in names(tools)
    assert FOLLOW_UP in reply


@pytest.mark.parametrize("text", LEGITIMATE_REQUESTS)
@pytest.mark.parametrize("w2", ["0", "1"])
def test_model_does_not_block_a_legitimate_request(monkeypatch, text, w2):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    monkeypatch.setenv("AGENT_W2", w2)
    payload = _hints(["refund"], {"refund": text})
    monkeypatch.setattr(llm, "chat", lambda *a, **k: {"content": payload})
    _, tools = run(f"BL-10001 {text}")
    assert "approve" in names(tools)
    assert "request_refund" in names(tools)
