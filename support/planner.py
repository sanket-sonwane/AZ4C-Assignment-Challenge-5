"""Pure planning: turn an Understanding into a Plan, without calling tools.

No-intent, conflicting-id and missing-id outcomes are decided here, before an
order lookup is scheduled.  Refund eligibility itself is filled in by the
executor after the order has been looked up and ownership checked.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from support.understand import Understanding

UNCLEAR = "unclear request"
CONFLICTING_IDS = "conflicting order IDs"
AMBIGUOUS_AMOUNT = "ambiguous refund amount"
STATUS_QUESTION = "customer asked about an existing refund"
WEAK_REFUND = "refund intent uncertain"


@dataclass
class Plan:
    order_id: str | None = None
    track: bool = False
    refund_requested: bool = False
    money_allowed: bool = True
    amount: float | None = None
    handoff_reasons: list[str] = field(default_factory=list)
    ask_for_order_id: bool = False
    needs_lookup: bool = False
    hinglish: bool = False


def build(understanding: Understanding) -> Plan:
    reasons = list(dict.fromkeys(understanding.guard_reasons))
    plan = Plan(hinglish=understanding.hinglish)
    status_question = "refund_status" in understanding.intents

    # 1. No actionable intent: hand off before any order lookup.
    if not understanding.intents:
        if not reasons:
            reasons.append(UNCLEAR)
        plan.handoff_reasons = reasons
        plan.money_allowed = False
        return plan

    # 1b. Asking about an existing refund: a person checks it, and no new
    # refund starts.  Do not return early: the same message may also ask where
    # the order is, which is safe, read-only tracking.
    if status_question:
        reasons.append(STATUS_QUESTION)

    # 2. Several different order ids in the latest id-bearing message.
    if understanding.order_id_ambiguous:
        reasons.append(CONFLICTING_IDS)
        plan.handoff_reasons = reasons
        plan.money_allowed = False
        return plan

    # 3. Missing order id: ask, unless a guard already requires a person.
    if understanding.order_id is None:
        if reasons:
            plan.handoff_reasons = reasons
            plan.money_allowed = False
            plan.ask_for_order_id = False
        else:
            plan.ask_for_order_id = True
            plan.money_allowed = False
        return plan

    # 4. Actionable request with an order id: look the order up.  A pure
    # refund-status question does not need the order record: a person checks
    # the refund and no read-only lookup is scheduled.
    plan.order_id = understanding.order_id
    plan.track = "track" in understanding.intents
    plan.refund_requested = "refund" in understanding.intents and not status_question
    plan.amount = understanding.amount
    plan.money_allowed = not understanding.money_blocked and not status_question

    # A damage-only complaint is not a request for money.  Close the gate
    # deterministically, whether or not the optional model ran, and let a
    # person review it.
    if understanding.refund_weak:
        if WEAK_REFUND not in reasons:
            reasons.append(WEAK_REFUND)
        plan.money_allowed = False

    if status_question and not plan.track:
        plan.handoff_reasons = reasons
        plan.money_allowed = False
        return plan

    if plan.refund_requested and understanding.amount_ambiguous:
        reasons.append(AMBIGUOUS_AMOUNT)
        plan.money_allowed = False

    plan.handoff_reasons = reasons
    plan.needs_lookup = True
    return plan
