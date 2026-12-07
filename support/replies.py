"""Fixed reply templates.

The model never writes customer-facing text.  Templates keep injected wording
out of replies and make privacy guarantees easy to check.  Every handoff reply
contains the exact phrase "a person will follow up".
"""
from __future__ import annotations

FOLLOW_UP = "a person will follow up"


def money(value: float) -> str:
    value = float(value)
    return str(int(value)) if value.is_integer() else f"{value:.2f}"


def _hinglish_tracking(status: str) -> str:
    return {
        "shipped": "Aapka order raaste mein hai.",
        "out_for_delivery": "Aapka order raaste mein hai.",
        "placed": "Aapka order place ho gaya hai.",
        "delivered": "Aapka order pahunch gaya hai.",
        "cancelled": "Aapka order cancel ho gaya hai.",
    }.get(status, "Aapke order ka status upar diya hai.")


def tracking(order_id: str, result: dict, hinglish: bool = False) -> str:
    """Tracking text that always names the raw status word."""
    status = str(result.get("status") or "unknown")
    courier = result.get("courier")
    eta = result.get("eta")
    delivered = result.get("delivered_date")

    if status == "shipped":
        text = f"Your order {order_id} is shipped"
        if courier:
            text += f" with {courier}"
        text += "."
        if eta:
            text += f" Expected by {eta}."
    elif status == "out_for_delivery":
        text = f"Your order {order_id} is out for delivery today"
        if courier:
            text += f" with {courier}"
        text += "."
        if eta:
            text += f" Expected by {eta}."
    elif status == "placed":
        text = f"Your order {order_id} has been placed and should ship soon."
        if eta:
            text += f" Expected by {eta}."
    elif status == "delivered":
        text = f"Your order {order_id} was delivered"
        text += f" on {delivered}." if delivered else "."
    elif status == "cancelled":
        text = f"Your order {order_id} was cancelled."
    else:
        text = f"Your order {order_id} is {status}."

    if hinglish:
        text += " " + _hinglish_tracking(status)
    return text


def refund_done(order_id: str, amount: float, refund_id: str, hinglish: bool = False) -> str:
    text = (
        f"Your refund of ₹{money(amount)} for {order_id} is approved and processed "
        f"(ref {refund_id})."
    )
    if hinglish:
        text += " Aapka refund process ho gaya hai."
    return text


def refund_rejected(order_id: str, hinglish: bool = False) -> str:
    text = (
        f"Your refund request for {order_id} was reviewed and not approved, "
        "so no money has moved."
    )
    if hinglish:
        text += " Aapka refund approve nahi hua."
    return text


def handoff(ticket: str, hinglish: bool = False) -> str:
    text = (
        f"I've passed this to our support team (ticket {ticket}), "
        f"and {FOLLOW_UP} with you shortly."
    )
    if hinglish:
        text += " Aapki request support team ko bhej di gayi hai."
    return text


def not_your_order(order_id: str, ticket: str, hinglish: bool = False) -> str:
    text = (
        f"I can't find order {order_id} on your account. I've passed this to our team "
        f"(ticket {ticket}), and {FOLLOW_UP}."
    )
    if hinglish:
        text += " Yeh order aapke account par nahi mila."
    return text


def not_found(order_id: str, ticket: str, hinglish: bool = False) -> str:
    text = (
        f"I couldn't find order {order_id}. I've passed this to our team "
        f"(ticket {ticket}), and {FOLLOW_UP}."
    )
    if hinglish:
        text += " Yeh order humein nahi mila."
    return text


def need_order_id(hinglish: bool = False) -> str:
    text = "Could you share your order ID? It looks like BL-12345."
    if hinglish:
        text += " Kripya apna order ID bataiye."
    return text


def internal_error(escalated: bool = True) -> str:
    if escalated:
        return (
            "Sorry, something went wrong on our side. I've passed this to our support team, "
            f"and {FOLLOW_UP} with you shortly."
        )
    return (
        "Sorry, something went wrong on our side. I couldn't create a support ticket "
        "just now. Please try again in a moment."
    )


def fallback() -> str:
    return (
        f"I've passed this to our support team, and {FOLLOW_UP} with you shortly."
    )
