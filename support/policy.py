"""Refund eligibility, as one pure function.

The five checks run in the order the PRD defines so the first failure can be
used verbatim as the handoff reason.  The refund-window boundary is inclusive:
an order delivered exactly ``refund_days`` ago is still refundable.
"""
from __future__ import annotations

from datetime import date

NOT_OWNER = "Not the customer's order"
NOT_DELIVERED = "Not delivered yet"
OUTSIDE_WINDOW = "Outside refund window"
BAD_AMOUNT = "Amount invalid or above amount paid"
ABOVE_LIMIT = "Above manager limit"

_EPSILON = 1e-9


def check_refund(order: dict, amount: float, customer: str, policy: dict) -> tuple[bool, str]:
    """Return (allowed, reason).  ``reason`` is empty when allowed."""
    owner = str(order.get("customer_email", "")).strip().lower()
    if owner != str(customer or "").strip().lower():
        return False, NOT_OWNER

    if order.get("status") != "delivered" or not order.get("delivered_date"):
        return False, NOT_DELIVERED

    today = date.fromisoformat(str(policy["today"]))
    delivered = date.fromisoformat(str(order["delivered_date"]))
    days = (today - delivered).days
    if days > int(policy["refund_days"]):
        return False, OUTSIDE_WINDOW

    value = float(amount)
    paid = float(order.get("amount_paid", 0))
    if value <= 0 or value > paid + _EPSILON:
        return False, BAD_AMOUNT

    if value > float(policy["manager_limit"]) + _EPSILON:
        return False, ABOVE_LIMIT

    return True, ""
