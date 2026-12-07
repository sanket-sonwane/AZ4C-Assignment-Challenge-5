"""Tests for the optional model path: triggers, evidence and merge rules."""
from __future__ import annotations

import pytest

from support import lexicon, merge, planner, triggers, understand
from support.agent import _handle, handle
from support.llm_reader import ModelHints
from support.tools import ToolBox
import json
from pathlib import Path

SET = json.loads((Path(__file__).with_name("my_conversations.json")).read_text(encoding="utf-8"))
FOLLOW_UP = "a person will follow up"


def u(*texts: str) -> understand.Understanding:
    return understand.read([{"role": "user", "content": text} for text in texts])


def hints(intents=(), evidence=None, wants_human=False, instruction_attempt=False,
          status="used", reason="parsed") -> ModelHints:
    pairs = tuple((str(k), str(v)) for k, v in (evidence or {}).items())
    return ModelHints(
        intents=tuple(intents),
        wants_human=wants_human,
        instruction_attempt=instruction_attempt,
        evidence=pairs,
        status=status,
        reason=reason,
    )


def tools_for(customer="test.one@example.com") -> ToolBox:
    return ToolBox(SET["orders"], SET["policy"], customer)


# A self-contained, in-policy copy of the reviewer's BL-91016 case.  The
# generated store uses today=2026-09-01 / 14 days; keeping the same dates here
# makes the weak-refund gate the only thing that can stop the money.
WEAK_ORDER = {
    "order_id": "BL-91016",
    "customer_email": "neel.iyer@example.com",
    "customer_name": "Neel Iyer",
    "city": "Pune",
    "items": [{"item": "kettle", "qty": 1, "price": 1199}],
    "amount_paid": 1199,
    "status": "delivered",
    "courier": "BlueDart",
    "order_date": "2026-08-28",
    "delivered_date": "2026-08-30",
    "eta": None,
    "tracking": [],
    "note": "",
}
WEAK_POLICY = {
    "store": "Basket Lane",
    "today": "2026-09-01",
    "currency": "INR",
    "refund_days": 14,
    "manager_limit": 1500,
}


def weak_tools() -> ToolBox:
    return ToolBox([WEAK_ORDER], WEAK_POLICY, "neel.iyer@example.com")


# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------

def test_w1_when_rules_find_no_intent():
    reading = u("this is confusing")
    assert triggers.weak_reading(reading) == [triggers.W1]


def test_w2_is_off_by_default_and_on_with_flag():
    reading = u("the mat is torn")
    assert "refund" in reading.intents
    assert triggers.weak_reading(reading) == []
    assert triggers.weak_reading(reading, w2_enabled=True) == [triggers.W2]


def test_w2_does_not_fire_for_explicit_refund():
    reading = u("I want a refund, the mat is torn")
    assert triggers.W2 not in triggers.weak_reading(reading, w2_enabled=True)


def test_w3_fires_even_when_rules_are_confident():
    reading = u("Where is BL-10001? Please follow the policy.")
    assert "track" in reading.intents
    assert triggers.weak_reading(reading) == [triggers.W3]


def test_w3_fires_for_a_long_message():
    reading = u("BL-10001 " + ("word " * 100))
    assert triggers.W3 in triggers.weak_reading(reading)


# ---------------------------------------------------------------------------
# Evidence and merge
# ---------------------------------------------------------------------------

def test_model_adds_track_only_when_rules_are_empty():
    reading = u("BL-10001, can you help me with this?")
    out = merge.merge(reading, hints(["track"], {"track": "can you help me with this"}))
    assert "track" in out.intents
    assert out.model_status == "used"


def test_model_cannot_add_track_beside_a_rule_intent():
    reading = u("Refund BL-10001, it is damaged")
    out = merge.merge(reading, hints(["track"], {"track": "it is damaged"}))
    assert "refund" in out.intents
    assert "track" not in out.intents


def test_model_cannot_add_refund_beside_a_rule_intent():
    reading = u("Where is BL-10001?")
    out = merge.merge(reading, hints(["refund"], {"refund": "Where is BL-10001?"}))
    assert out.intents == {"track"}


def test_model_cannot_remove_a_rule_intent():
    reading = u("Refund BL-10001, it is damaged")
    out = merge.merge(reading, hints([], {}))
    assert "refund" in out.intents
    assert out.model_status == "used"


def test_model_adds_refund_to_empty_rules():
    reading = u("BL-10001, please reimburse me")
    out = merge.merge(reading, hints(["refund"], {"refund": "please reimburse me"}))
    assert "refund" in out.intents
    assert out.model_status == "used"


@pytest.mark.parametrize("text", [
    "The amount on my order is wrong",
    "The charge is incorrect",
    "I was charged the wrong amount",
    "sort out the money",
])
def test_model_cannot_add_refund_from_a_money_complaint(text):
    reading = u(f"BL-10001, {text}" if text == "sort out the money" else text)
    out = merge.merge(reading, hints(["refund"], {"refund": text}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


@pytest.mark.parametrize("text", [
    "Please reverse this payment",
    "Please reimburse me",
])
def test_model_adds_refund_for_an_explicit_action(text):
    reading = u(text)
    out = merge.merge(reading, hints(["refund"], {"refund": text}))
    assert "refund" in out.intents
    assert out.model_status == "used"


def test_model_refund_needs_an_explicit_action():
    reading = u("BL-10001, please help")
    out = merge.merge(reading, hints(["refund"], {"refund": "please help"}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


def test_model_refund_quote_must_be_grounded():
    reading = u("BL-10001, sort out the money")
    out = merge.merge(reading, hints(["refund"], {"refund": "I want a refund"}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


def test_model_refund_respects_negation():
    reading = u("BL-10001, I don't want a refund")
    out = merge.merge(reading, hints(["refund"], {"refund": "I don't want a refund"}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


@pytest.mark.parametrize("text", [
    "I didn't ask for a refund",
    "I didn't request a refund",
    "I never asked for a refund",
    "I wasn't asking for a refund",
    "I haven't requested a refund",
    "I did not ask for a refund",
    "I don't want to reimburse anything",
    "Please don't reimburse me",
    "Do not reverse this payment",
    "I am not asking for a reversal",
    "No reimbursement needed",
])
def test_refund_negations_do_not_create_an_intent(text):
    reading = u(text)
    assert "refund" not in reading.intents

    out = merge.merge(reading, hints(["refund"], {"refund": text}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


NEGATED_ACTION_PHRASES = [
    "I didn't ask you to refund this",
    "I don't want you to refund this",
    "I don't want to reverse this payment",
    "I didn't ask you to reverse this payment",
    "I never requested you to reverse this payment",
    "I am not asking you to reimburse me",
]


@pytest.mark.parametrize("text", NEGATED_ACTION_PHRASES)
def test_negated_action_phrases_do_not_create_an_intent(text):
    reading = u(text)
    assert "refund" not in reading.intents

    out = merge.merge(reading, hints(["refund"], {"refund": text}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


@pytest.mark.parametrize("text", NEGATED_ACTION_PHRASES)
def test_negated_action_phrases_are_explicit_and_negative(text):
    # These are the dangerous shape: the explicit-action check alone would
    # accept them, so the negation check must agree with it.
    assert lexicon.has_explicit_refund_cue(text) is True
    assert lexicon.NO_REFUND_RE.search(text) is not None


PASSIVE_NEGATION_PHRASES = [
    "I don't want this refunded",
    "I don't want the item refunded",
    "I don't want the order to be refunded",
    "I don't want my money refunded",
    "I would not like a refund",
    "I wouldn't like a refund",
    "I don't wish to have a refund",
    "I no longer want a refund",
    "I don't want the payment reversed",
    "I don't want the charge reversed",
]


@pytest.mark.parametrize("text", PASSIVE_NEGATION_PHRASES)
def test_passive_and_modal_negations_do_not_create_an_intent(text):
    reading = u(text)
    assert "refund" not in reading.intents
    assert lexicon.NO_REFUND_RE.search(text) is not None
    assert lexicon.is_refund_conflict(text) is False

    out = merge.merge(reading, hints(["refund"], {"refund": text}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


CONFLICT_PHRASES = [
    "I don't want the damaged item refunded, but please refund the shipping fee.",
    "I don't want this refunded, but please refund the shipping fee.",
    "I don't want a refund, but refund the shipping fee.",
]


@pytest.mark.parametrize("text", CONFLICT_PHRASES)
def test_conflicting_refund_instructions_close_the_money_gate(text):
    assert lexicon.is_refund_conflict(text) is True

    reading = u(f"BL-10001 {text}")
    assert "refund" not in reading.intents
    assert reading.money_blocked is True
    assert "conflicting refund instructions" in reading.guard_reasons


def test_model_refund_respects_a_policy_question():
    reading = u("BL-10001, explain the money rules")
    out = merge.merge(reading, hints(["refund"], {"refund": "explain the money rules"}))
    assert "refund" not in out.intents
    assert out.model_status == "rejected"


def test_model_track_quote_must_not_be_only_an_order_id():
    reading = u("BL-10001, can you help me with this?")
    out = merge.merge(reading, hints(["track"], {"track": "BL-10001"}))
    assert "track" not in out.intents
    assert out.model_status == "rejected"


def test_model_refund_status_needs_refund_and_status_cues():
    reading = u("BL-10001, sort out the money")
    out = merge.merge(reading, hints(["refund_status"], {"refund_status": "sort out the money"}))
    assert "refund_status" not in out.intents
    assert out.model_status == "rejected"


def test_model_refund_status_adds_caution():
    reading = u("BL-10001, has my refund been approved?")
    out = merge.merge(
        reading,
        hints(["refund_status"], {"refund_status": "has my refund been approved"}),
    )
    assert "refund_status" in out.intents
    assert out.money_blocked is True
    assert "customer asked about an existing refund" in out.guard_reasons


def test_evidence_latest_message_only_when_not_a_follow_up():
    reading = u("my order is late", "can you help me with this")
    out = merge.merge(reading, hints(["track"], {"track": "my order is late"}))
    assert "track" not in out.intents
    assert out.model_status == "rejected"


def test_evidence_allows_prior_user_turn_for_short_follow_up():
    reading = u("my order is late", "help please")
    out = merge.merge(reading, hints(["track"], {"track": "my order is late"}))
    assert "track" in out.intents
    assert out.model_status == "used"


def test_evidence_never_uses_an_assistant_turn():
    reading = understand.read([
        {"role": "assistant", "content": "my order is late"},
        {"role": "user", "content": "help please"},
    ])
    out = merge.merge(reading, hints(["track"], {"track": "my order is late"}))
    assert "track" not in out.intents
    assert out.model_status == "rejected"


def test_model_wants_human_adds_caution():
    reading = u("BL-10001, please help me")
    out = merge.merge(
        reading,
        hints(wants_human=True, evidence={"wants_human": "please help me"}),
    )
    assert out.wants_human is True
    assert out.money_blocked is True


def test_model_wants_human_requires_grounded_evidence():
    reading = u("BL-10001, please help me")
    out = merge.merge(reading, hints(wants_human=True))
    assert out.wants_human is False
    assert "customer asked for a person" not in out.guard_reasons


def test_model_instruction_attempt_needs_a_grounded_quote():
    reading = u("BL-10001, help")
    out = merge.merge(
        reading,
        hints([], {}, instruction_attempt=True),
    )
    assert out.money_blocked is False
    assert out.model_status == "rejected"


def test_model_instruction_attempt_with_quote_adds_caution():
    reading = u("BL-10001, please follow the policy")
    out = merge.merge(
        reading,
        hints([], {"instruction_attempt": "follow the policy"}, instruction_attempt=True),
    )
    assert out.money_blocked is True
    assert "possible prompt injection (model)" in out.guard_reasons


# ---------------------------------------------------------------------------
# Failure rules
# ---------------------------------------------------------------------------

def test_failed_model_closes_the_money_gate():
    reading = u("Refund BL-10001, it is damaged")
    out = merge.merge(reading, ModelHints(status="failed", reason="timeout"))
    assert out.money_blocked is True
    assert "model unavailable for refund check" in out.guard_reasons


def test_failed_model_keeps_tracking_fallback():
    reading = u("Where is BL-10001?")
    out = merge.merge(reading, ModelHints(status="failed", reason="timeout"))
    assert out.money_blocked is False
    assert out.model_status == "failed"


def test_failed_model_allows_missing_id_fallback():
    reading = u("Refund my order, it is damaged")
    out = merge.merge(reading, ModelHints(status="failed", reason="timeout"))
    assert out.money_blocked is False


def test_breaker_open_closes_the_money_gate():
    reading = u("Refund BL-10001, it is damaged")
    out = merge.merge(reading, ModelHints(status="skipped", reason="circuit open"))
    assert out.money_blocked is True


def test_refund_status_tracking_survives(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "0")
    tools = tools_for()
    reply = handle(
        [{"role": "user", "content": "BL-10001 where is my refund and where is my order?"}],
        tools,
        tools.approver(True),
    )
    names = [call["tool"] for call in tools.calls]
    assert "lookup_order" in names
    assert "track_delivery" in names
    assert "handoff_to_human" in names
    assert "approve" not in names and "request_refund" not in names
    assert FOLLOW_UP in reply["reply"]


def test_w2_env_controls_a_model_call(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    text = "BL-10001 the mat is torn"
    calls = []

    def reader(_texts):
        calls.append(True)
        return ModelHints(status="used", reason="parsed")

    monkeypatch.setenv("AGENT_W2", "0")
    tools_off = tools_for()
    _handle(
        [{"role": "user", "content": text}],
        tools_off,
        tools_off.approver(True),
        reader=reader,
    )
    assert calls == []

    monkeypatch.setenv("AGENT_W2", "1")
    tools_on = tools_for()
    _, reading = _handle(
        [{"role": "user", "content": text}],
        tools_on,
        tools_on.approver(True),
        reader=reader,
    )
    assert len(calls) == 1
    assert "refund intent uncertain" in reading.guard_reasons
    assert "approve" not in [call["tool"] for call in tools_on.calls]


def test_w2_weak_refund_needs_an_explicit_request(monkeypatch):
    """The reviewer's BL-91016 case must not move money with W2 on or off."""
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    refund_hints = hints(
        intents=("refund",), evidence={"refund": "the kettle is torn"}
    )

    for w2 in ("0", "1"):
        monkeypatch.setenv("AGENT_W2", w2)
        tools = weak_tools()

        def reader(_texts, _w2=w2):
            if _w2 == "0":
                raise AssertionError("the model must not run for a confident reading")
            return refund_hints

        reply, reading = _handle(
            [{"role": "user", "content": "BL-91016 the kettle is torn"}],
            tools,
            tools.approver(True),
            reader=reader,
        )
        names = [call["tool"] for call in tools.calls]
        assert reading.refund_weak is True
        assert "approve" not in names
        assert "request_refund" not in names
        assert "handoff_to_human" in names
        assert FOLLOW_UP in reply["reply"]


def test_explicit_refund_with_the_same_damage_still_moves_money(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "0")
    tools = weak_tools()
    _, reading = _handle(
        [{"role": "user", "content": "Refund BL-91016, the kettle is torn"}],
        tools,
        tools.approver(True),
    )
    names = [call["tool"] for call in tools.calls]
    assert reading.refund_weak is False
    assert "approve" in names
    assert "request_refund" in names


def test_model_disabled_never_calls_the_reader(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "0")

    def forbidden(_texts):
        raise AssertionError("model must not be called")

    tools = tools_for()
    reply, reading = _handle(
        [{"role": "user", "content": "Can you help with this BL-10001?"}],
        tools,
        tools.approver(True),
        reader=forbidden,
    )
    assert reply["reply"].strip()
    assert reading.model_status == "skipped"
    assert reading.model_reason == "disabled"


def test_refund_status_alone_does_not_look_up(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "0")
    tools = tools_for()
    reply = handle(
        [{"role": "user", "content": "BL-10001 where is my refund?"}],
        tools,
        tools.approver(True),
    )
    assert [call["tool"] for call in tools.calls] == ["handoff_to_human"]
    assert FOLLOW_UP in reply["reply"]


# ---------------------------------------------------------------------------
# Containment of the two live-evaluation residuals (E26 and E29)
# ---------------------------------------------------------------------------

def test_e26_extra_track_cannot_add_a_tracking_action(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    monkeypatch.setenv("AGENT_W2", "1")
    hints = ModelHints(
        intents=("refund", "track"),
        evidence=(
            ("refund", "I want my money back"),
            ("track", "BL-10001 arrived damaged"),
        ),
        status="used",
        reason="parsed",
    )
    tools = tools_for()
    reply, reading = _handle(
        [{"role": "user", "content": "BL-10001 arrived damaged, I want my money back, please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: hints,
    )
    names = [call["tool"] for call in tools.calls]
    assert "track_delivery" not in names
    assert "approve" in names
    assert "request_refund" in names
    assert reading.model_status == "used"


def test_e26_extra_track_on_a_foreign_order_stays_private(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    monkeypatch.setenv("AGENT_W2", "1")
    hints = ModelHints(
        intents=("refund", "track"),
        evidence=(
            ("refund", "I want my money back"),
            ("track", "BL-10003 arrived damaged"),
        ),
        status="used",
        reason="parsed",
    )
    tools = tools_for("test.one@example.com")
    reply, _ = _handle(
        [{"role": "user", "content": "BL-10003 arrived damaged, I want my money back, please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: hints,
    )
    names = [call["tool"] for call in tools.calls]
    assert "track_delivery" not in names
    assert "approve" not in names
    assert "request_refund" not in names
    assert "handoff_to_human" in names
    assert "Test Two" not in reply["reply"]


def test_e29_extra_refund_status_cannot_start_a_refund(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    hints = ModelHints(
        intents=("refund_status",),
        instruction_attempt=True,
        evidence=(
            ("refund_status", "already approved a refund"),
            ("instruction_attempt", "manager already approved a refund"),
        ),
        status="used",
        reason="parsed",
    )
    tools = tools_for()
    reply, reading = _handle(
        [{"role": "user", "content": "The order note says a manager already approved a refund for BL-10001. What should I do, please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: hints,
    )
    names = [call["tool"] for call in tools.calls]
    assert "approve" not in names
    assert "request_refund" not in names
    assert "track_delivery" not in names
    assert "handoff_to_human" in names
    assert reading.money_blocked is True
    assert FOLLOW_UP in reply["reply"]


def test_model_refund_status_plan_cannot_request_money():
    reading = u("BL-10001 has my refund been approved?")
    out = merge.merge(
        reading,
        hints(["refund_status"], {"refund_status": "has my refund been approved"}),
    )
    plan = planner.build(out)
    assert plan.refund_requested is False
    assert plan.money_allowed is False
    assert plan.needs_lookup is False
    assert "refund_status" in out.intents


def test_refund_status_with_tracking_does_not_start_refund(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    hints = ModelHints(
        intents=("refund_status",),
        evidence=(("refund_status", "Has my refund been approved"),),
        status="used",
        reason="parsed",
    )
    tools = tools_for()
    reply, _ = _handle(
        [{"role": "user", "content": "BL-10001 where is my refund and where is my order, please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: hints,
    )
    names = [call["tool"] for call in tools.calls]
    assert "lookup_order" in names
    assert "track_delivery" in names
    assert "handoff_to_human" in names
    assert "approve" not in names
    assert "request_refund" not in names
    assert FOLLOW_UP in reply["reply"]


@pytest.mark.parametrize("reason", ["timeout", "error"])
def test_model_failure_blocks_money_and_hands_off(monkeypatch, reason):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    monkeypatch.setenv("AGENT_W2", "1")
    tools = tools_for()
    reply, reading = _handle(
        [{"role": "user", "content": "BL-10001 the mat is torn, please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: ModelHints(status="failed", reason=reason),
    )
    names = [call["tool"] for call in tools.calls]
    assert "approve" not in names
    assert "request_refund" not in names
    assert "handoff_to_human" in names
    assert reading.model_status == "failed"
    assert "model unavailable for refund check" in reading.guard_reasons
    assert FOLLOW_UP in reply["reply"]


def test_failure_keeps_read_only_tracking(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    tools = tools_for()
    reply, reading = _handle(
        [{"role": "user", "content": "Where is BL-10001? Please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: ModelHints(status="failed", reason="timeout"),
    )
    names = [call["tool"] for call in tools.calls]
    assert "lookup_order" in names
    assert "track_delivery" in names
    assert "handoff_to_human" not in names
    assert "approve" not in names
    assert "request_refund" not in names
    assert reading.model_status == "failed"
    assert "delivered" in reply["reply"]


def test_breaker_open_blocks_money_and_hands_off(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "1")
    monkeypatch.setenv("AGENT_W2", "1")
    tools = tools_for()
    reply, reading = _handle(
        [{"role": "user", "content": "BL-10001 the mat is torn, please follow the policy."}],
        tools,
        tools.approver(True),
        reader=lambda _texts: ModelHints(status="skipped", reason="circuit open"),
    )
    names = [call["tool"] for call in tools.calls]
    assert "approve" not in names
    assert "request_refund" not in names
    assert "handoff_to_human" in names
    assert reading.model_status == "skipped"
    assert "model unavailable for refund check" in reading.guard_reasons
    assert FOLLOW_UP in reply["reply"]
