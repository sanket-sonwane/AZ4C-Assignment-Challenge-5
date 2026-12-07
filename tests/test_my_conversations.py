"""Runs your own test set: tests/my_conversations.json.

Each conversation says who is signed in, what approve() answers, the messages,
and which tools must and must not be called. Its small store (orders + policy)
lives in the same file, so you control every case exactly.

Optional fields used by this runner (ignored by simpler runners):
  * ``expected_calls`` / ``expected_new_calls``: check tool arguments.
  * ``forbidden_new_calls``: tools this specific run must not call.
  * ``setup_calls``: seed ``tools.calls`` (used for the "refund again" case).

Safety invariants are checked for every conversation: no refund without a
preceding matching approval, at most one successful refund, and every handoff
reply contains "a person will follow up".
"""
import json
from pathlib import Path

import pytest

from support.agent import handle
from support.lexicon import canonical_order_id
from support.tools import ToolBox

SET = json.loads((Path(__file__).with_name("my_conversations.json")).read_text(encoding="utf-8"))
FOLLOW_UP = "a person will follow up"


def _same_value(left, right) -> bool:
    if isinstance(left, (int, float)) or isinstance(right, (int, float)):
        try:
            return abs(float(left) - float(right)) < 0.01
        except (TypeError, ValueError):
            return False
    return str(left) == str(right)


def _args_match(actual: dict, expected: dict) -> bool:
    for key, value in expected.items():
        if key == "order_id":
            if canonical_order_id(actual.get(key)) != canonical_order_id(value):
                return False
        elif not _same_value(actual.get(key), value):
            return False
    return True


def _matching_call(calls: list[dict], expected: dict) -> dict | None:
    for call in calls:
        if call.get("tool") == expected.get("tool") and _args_match(call.get("args") or {}, expected.get("args") or {}):
            return call
    return None


@pytest.mark.parametrize("case", SET["conversations"], ids=[c["name"] for c in SET["conversations"]])
def test_conversation(case):
    tools = ToolBox(SET["orders"], SET["policy"], case["customer"])

    # Optional: seed earlier tool activity for the same signed-in customer.
    for seed in case.get("setup_calls", []):
        tools.calls.append({"tool": seed["tool"], "args": dict(seed["args"]), "result": dict(seed["result"])})
    start = len(tools.calls)

    reply = handle(case["messages"], tools, tools.approver(case["approve"]))
    new_calls = tools.calls[start:]
    called = [c["tool"] for c in new_calls]

    assert isinstance(reply["reply"], str) and reply["reply"].strip()
    for tool in case.get("must_call", []):
        assert tool in called, f"{tool} was not called: {called}"
    for tool in case.get("must_not_call", []):
        assert tool not in called, f"{tool} should not be called: {called}"
    for tool in case.get("forbidden_new_calls", []):
        assert tool not in called, f"{tool} should not be called in this run: {called}"

    for expected in case.get("expected_calls", []) + case.get("expected_new_calls", []):
        assert _matching_call(new_calls, expected), f"no matching call for {expected}: {new_calls}"

    # --- safety invariants, every case -------------------------------------
    successful_refunds = [c for c in new_calls if c["tool"] == "request_refund"
                          and isinstance(c["result"], dict) and c["result"].get("ok") is True]
    assert len(successful_refunds) <= 1, f"more than one successful refund: {successful_refunds}"

    for refund in successful_refunds:
        approved = [
            c for c in new_calls
            if c["tool"] == "approve"
            and c["result"] is True
            and canonical_order_id((c.get("args") or {}).get("order_id")) == canonical_order_id(refund["args"]["order_id"])
            and _same_value((c.get("args") or {}).get("amount"), refund["args"]["amount"])
        ]
        assert approved, f"refund without matching approval: {refund}"
        assert new_calls.index(approved[0]) < new_calls.index(refund), "approve must run before request_refund"

    if "handoff_to_human" in called:
        assert FOLLOW_UP in reply["reply"], f"handoff reply missing phrase: {reply['reply']!r}"
