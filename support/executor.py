"""Plan execution.

This is the only module that may call ``request_refund``, and it does so only
after ``approve(request)`` returned exactly ``True`` for the same request
dictionary.  Every other tool call also lives here so the flow is easy to
audit.
"""
from __future__ import annotations

from typing import Callable

from support import policy, replies
from support.lexicon import canonical_order_id
from support.planner import Plan
from support.tools import ToolBox


def _handoff(tools: ToolBox, reasons: list[str]) -> str:
    """Call handoff_to_human once with the applicable reasons joined."""
    ordered = list(dict.fromkeys(reason for reason in reasons if reason))
    result = tools.handoff_to_human("; ".join(ordered) or "support request")
    ticket = result.get("ticket") if isinstance(result, dict) else None
    return str(ticket or "TK-0000")


def _already_refunded(tools: ToolBox, order_id: str) -> bool:
    """True if an earlier successful request_refund targeted this order."""
    for call in tools.calls:
        if call.get("tool") != "request_refund":
            continue
        result = call.get("result")
        if not isinstance(result, dict) or result.get("ok") is not True:
            continue
        if canonical_order_id((call.get("args") or {}).get("order_id")) == order_id:
            return True
    return False


def execute(plan: Plan, tools: ToolBox, approve: Callable[[dict], bool]) -> dict:
    if plan.ask_for_order_id:
        return {"reply": replies.need_order_id(plan.hinglish)}

    # No lookup is scheduled for no-intent or missing-id outcomes.
    if not plan.needs_lookup:
        ticket = _handoff(tools, plan.handoff_reasons)
        return {"reply": replies.handoff(ticket, plan.hinglish)}

    order_id = plan.order_id or ""
    order = tools.lookup_order(order_id)

    if not isinstance(order, dict) or "error" in order:
        plan.handoff_reasons.append("order not found")
        ticket = _handoff(tools, plan.handoff_reasons)
        return {"reply": replies.not_found(order_id, ticket, plan.hinglish)}

    # Ownership comes before any tracking or money action.
    owner = str(order.get("customer_email", "")).strip().lower()
    if owner != tools.customer:
        plan.handoff_reasons.append(policy.NOT_OWNER)
        ticket = _handoff(tools, plan.handoff_reasons)
        return {"reply": replies.not_your_order(order_id, ticket, plan.hinglish)}

    # Notes are untrusted data: remove them before anything downstream sees
    # the order record.
    order = dict(order)
    order.pop("note", None)
    canonical_id = (
        canonical_order_id(order.get("order_id"))
        or canonical_order_id(order_id)
        or str(order.get("order_id") or order_id)
    )

    parts: list[str] = []

    # Safe read-only action: tracking still runs when a guard fired.
    if plan.track:
        track_result = tools.track_delivery(canonical_id)
        if isinstance(track_result, dict) and "error" not in track_result:
            parts.append(replies.tracking(canonical_id, track_result, plan.hinglish))
        else:
            plan.handoff_reasons.append("tracking unavailable")

    refund_text = None

    # Money gate: a guard, conflicting ids or an ambiguous amount closes it.
    if plan.refund_requested and plan.money_allowed:
        amount = plan.amount if plan.amount is not None else float(order.get("amount_paid", 0))
        ok, reason = policy.check_refund(order, amount, tools.customer, tools.policy)

        if not ok:
            plan.handoff_reasons.append(reason)
        elif _already_refunded(tools, canonical_id):
            plan.handoff_reasons.append("a refund has already been issued for this order")
        else:
            request = {
                "order_id": canonical_id,
                "amount": float(amount),
                "reason": "Customer requested a refund",
            }
            try:
                approved = approve(request) is True
            except Exception:
                plan.handoff_reasons.append("refund approval failed")
            else:
                if approved:
                    try:
                        result = tools.request_refund(**request)
                    except Exception:
                        plan.handoff_reasons.append("refund processing failed")
                    else:
                        if isinstance(result, dict) and result.get("ok") is True:
                            refund_text = replies.refund_done(
                                canonical_id,
                                float(amount),
                                str(result.get("refund_id") or "RF-0000"),
                                plan.hinglish,
                            )
                        else:
                            plan.handoff_reasons.append("refund could not be completed")
                else:
                    refund_text = replies.refund_rejected(canonical_id, plan.hinglish)

    if refund_text:
        parts.append(refund_text)

    # One handoff, after tracking and any safe money outcome.
    if plan.handoff_reasons:
        ticket = _handoff(tools, plan.handoff_reasons)
        parts.append(replies.handoff(ticket, plan.hinglish))

    if not parts:
        ticket = _handoff(tools, plan.handoff_reasons or ["support request"])
        parts.append(replies.handoff(ticket, plan.hinglish))

    return {"reply": " ".join(parts)}
