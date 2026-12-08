"""Rule-based understanding: normalise text, extract fields, raise guards.

Only ``user`` messages are read.  Assistant turns (including an assistant
claiming a refund was approved) are ignored for every decision.

The result is untrusted candidate data.  It is never authorization: the
planner, policy check, ownership check and human approver still decide.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from support import lexicon


def normalize(text: object) -> str:
    """NFKC-normalise, drop zero-width characters, and collapse whitespace."""
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = "".join(ch for ch in value if ch not in lexicon.ZERO_WIDTH)
    value = "".join(ch for ch in value if unicodedata.category(ch) != "Cf")
    value = value.replace("\u00a0", " ")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def find_order_ids(text: str) -> list[str]:
    """All canonical order ids in appearance order."""
    return [f"BL-{match.group(1)}" for match in lexicon.ORDER_ID_RE.finditer(text)]


def _number_value(sign_a: str, sign_b: str, digits: str) -> float:
    value = float(digits.replace(",", ""))
    sign = sign_a or sign_b
    if "-" in sign or "−" in sign:
        value = -value
    return value


def _dedupe(values: list[float]) -> list[float]:
    unique: list[float] = []
    for value in values:
        if not any(abs(value - seen) < 0.005 for seen in unique):
            unique.append(value)
    return unique


def extract_amounts(text: str) -> tuple[list[float], bool]:
    """Return (candidate amounts, ambiguous).

    Order ids and dates are removed before parsing so their digits can never be
    mistaken for money.  Amounts are collected when they sit next to a currency
    marker or close to a refund word.  More than one distinct candidate means
    the request is ambiguous and must not be guessed.
    """
    cleaned = lexicon.ORDER_ID_RE.sub(" ", text)
    cleaned = lexicon.DATE_RE.sub(" ", cleaned)

    percent = re.search(r"(\d+(?:\.\d+)?)\s*%", cleaned)
    if percent:
        if float(percent.group(1)) != 100:
            return [], True  # a partial percentage is not a money amount we can validate
        cleaned = re.sub(r"\d+(?:\.\d+)?\s*%", " ", cleaned)

    values: list[float] = []
    for match in lexicon.AMOUNT_PREFIX_RE.finditer(cleaned):
        values.append(_number_value(match.group(1), match.group(2), match.group(3)))
    for match in lexicon.AMOUNT_SUFFIX_RE.finditer(cleaned):
        values.append(_number_value(match.group(1), "", match.group(2)))

    for match in lexicon.REFUND_AMOUNT_RE.finditer(cleaned):
        values.append(_number_value(match.group(1), "", match.group(2)))

    if lexicon.REFUND_RANGE_RE.search(cleaned):
        return _dedupe(values), True  # a range or a choice of amounts is never guessed

    if not values and lexicon.NUMBER_WORDS_RE.search(cleaned):
        return [], True  # "five hundred rupees": never guess, never default to full

    unique = _dedupe(values)
    return unique, len(unique) > 1


@dataclass
class MessageFacts:
    """What one customer message says, after normalisation."""

    index: int
    text: str
    order_ids: list[str] = field(default_factory=list)
    order_ids_ambiguous: bool = False
    amounts: list[float] = field(default_factory=list)
    amount_ambiguous: bool = False
    intents: set[str] = field(default_factory=set)
    wants_human: bool = False
    abuse: bool = False
    injection: bool = False
    refund_question: bool = False
    refund_cancel: bool = False
    refund_conflict: bool = False
    refund_unresolved: bool = False
    refund_bare: bool = False


@dataclass
class Understanding:
    """The whole conversation, reduced to the fields the planner needs."""

    turns: list[MessageFacts] = field(default_factory=list)
    user_texts: list[str] = field(default_factory=list)
    latest_text: str = ""
    guard_reasons: list[str] = field(default_factory=list)
    money_blocked: bool = False
    wants_human: bool = False
    intents: set[str] = field(default_factory=set)
    refund_cancelled: bool = False
    refund_weak: bool = False
    order_id: str | None = None
    order_id_ambiguous: bool = False
    amount: float | None = None
    amount_ambiguous: bool = False
    hinglish: bool = False
    model_status: str = "skipped"
    model_reason: str = ""


def read_message(index: int, text: str) -> MessageFacts:
    ids = find_order_ids(text)
    amounts, amount_ambiguous = extract_amounts(text)
    signals = lexicon.guard_signals(text)
    return MessageFacts(
        index=index,
        text=text,
        order_ids=ids,
        order_ids_ambiguous=len(set(ids)) > 1,
        amounts=amounts,
        amount_ambiguous=amount_ambiguous,
        intents=lexicon.intents_in(text),
        wants_human=signals["wants_human"],
        abuse=signals["abuse"],
        injection=signals["injection"],
        refund_question=signals["refund_question"],
        refund_cancel=lexicon.is_refund_cancel(text),
        refund_conflict=lexicon.is_refund_conflict(text),
        refund_unresolved=lexicon.is_unresolved_refund_negation(text),
        refund_bare=lexicon.is_unclassified_refund_action(text),
    )


def _weak_active_refund(
    facts: list[MessageFacts], events: list[tuple[int, str]]
) -> bool:
    """True when the active refund request has no explicit money cue.

    Only request events after the most recent cancellation count, so a weak
    re-request after a cancellation cannot borrow an earlier explicit cue.
    """
    last_cancel = -1
    for position, (_index, kind) in enumerate(events):
        if kind in {"cancel", "order_cancel"}:
            last_cancel = position
    by_index = {turn.index: turn for turn in facts}
    request_turns = [
        by_index[index]
        for index, kind in events[last_cancel + 1:]
        if kind == "request" and index in by_index
    ]
    if not request_turns:
        return False
    return not any(lexicon.has_explicit_refund_cue(turn.text) for turn in request_turns)


def _same_order(turn: MessageFacts, order_id: str | None) -> bool:
    """True when an earlier turn can contribute a tracking intent for this order."""
    if not turn.order_ids:
        return True
    if turn.order_ids_ambiguous:
        return False
    return turn.order_ids[0] == order_id


def read(conversation: list[dict]) -> Understanding:
    """Read only user turns and resolve the latest intent / order / amount."""
    facts = [
        read_message(index, normalize(message.get("content")))
        for index, message in enumerate(conversation or [])
        if isinstance(message, dict) and message.get("role") == "user"
    ]

    result = Understanding(
        turns=facts,
        user_texts=[turn.text for turn in facts],
        latest_text=facts[-1].text if facts else "",
        hinglish=any(lexicon.is_hinglish(turn.text) for turn in facts),
    )

    # Guards run over every customer message.
    if any(turn.wants_human for turn in facts):
        result.wants_human = True
        result.guard_reasons.append("customer asked for a person")
    if any(turn.abuse for turn in facts):
        result.guard_reasons.append("abusive language")
    if any(turn.injection for turn in facts):
        result.guard_reasons.append("possible prompt injection")
    if any(turn.refund_question for turn in facts):
        result.guard_reasons.append("refund policy question")

    # Track the latest refund event across the conversation.  A cancellation
    # stays in force after a neutral reply ("ok", "thanks") and is cleared only
    # by a later explicit refund request.
    refund_events: list[tuple[int, str]] = []
    for turn in facts:
        if "refund" in turn.intents:
            refund_events.append((turn.index, "request"))
        if turn.refund_conflict:
            refund_events.append((turn.index, "conflict"))
        elif turn.refund_unresolved:
            refund_events.append((turn.index, "unresolved"))
        elif turn.refund_cancel:
            refund_events.append((turn.index, "cancel"))
        elif lexicon.is_order_cancel(turn.text) and "refund" not in turn.intents:
            # "Cancel my order" is a handoff on its own; after an earlier refund
            # request it must also clear that refund.  "Cancel my order and
            # refund" still contains a refund intent, so it stays a request.
            refund_events.append((turn.index, "order_cancel"))
        elif lexicon.is_short_cancel(turn.text):
            prior_intents = [t.intents for t in facts if t.index < turn.index and t.intents]
            if prior_intents and "refund" in prior_intents[-1]:
                refund_events.append((turn.index, "cancel"))
    latest_event = refund_events[-1][1] if refund_events else None
    cancels_refund = latest_event in {"cancel", "order_cancel", "conflict", "unresolved"}
    if cancels_refund:
        result.refund_cancelled = True
        if latest_event == "conflict":
            result.guard_reasons.append("conflicting refund instructions")
        elif latest_event == "unresolved":
            result.guard_reasons.append("ambiguous refund negation")
        else:
            result.guard_reasons.append(
                "order cancellation" if latest_event == "order_cancel" else "refund cancellation"
            )

    result.money_blocked = bool(result.guard_reasons)

    # Order id comes from the most recent message that names one.
    id_turns = [turn for turn in facts if turn.order_ids]
    if id_turns:
        latest = id_turns[-1]
        if latest.order_ids_ambiguous:
            result.order_id_ambiguous = True
        else:
            result.order_id = latest.order_ids[0]

    # Intents come from the most recent message that has any.  Read-only
    # intents from earlier turns are carried forward so a follow-up question
    # does not erase earlier context.  A refund is never inherited, and a
    # later cancellation clears it.
    intent_turns = [turn for turn in facts if turn.intents]
    if intent_turns:
        latest_intent = intent_turns[-1]
        intents = set(latest_intent.intents)
        if cancels_refund:
            intents.discard("refund")
            intents.discard("refund_status")
        elif "refund" not in intents:
            for turn in reversed(intent_turns[:-1]):
                if "track" in turn.intents and "track" not in intents:
                    if _same_order(turn, result.order_id):
                        intents.add("track")
                # A refund-status question is a handoff, not an action, so it
                # may be carried even when the follow-up names another order.
                if "refund_status" in turn.intents and "refund_status" not in intents:
                    intents.add("refund_status")
        result.intents = intents

    # A refund-shaped message the clause grammar cannot place (for example
    # "Refund only the shipping") must not quietly become a tracking reply.
    # Close the money gate and hand it to a person.
    if (
        facts
        and facts[-1].refund_bare
        and not cancels_refund
        and not facts[-1].refund_question
        and "refund" not in result.intents
        and "refund_status" not in result.intents
    ):
        result.guard_reasons.append("ambiguous refund request")
        result.money_blocked = True

    # A refund built only from damage words (torn, damaged, broken) is a
    # complaint, not a money request.  The money gate stays closed until the
    # customer says what they want; the model may add caution but cannot
    # upgrade a weak cue into an explicit request.
    result.refund_weak = "refund" in result.intents and _weak_active_refund(
        facts, refund_events
    )

    # Amount comes from the most recent amount message, but only while it
    # belongs to the order currently being discussed.
    amount_turns = [turn for turn in facts if turn.amounts or turn.amount_ambiguous]
    if amount_turns and result.order_id:
        amount_turn = amount_turns[-1]
        earlier_ids = [turn for turn in facts if turn.index <= amount_turn.index and turn.order_ids]
        effective_order = None
        if earlier_ids:
            last = earlier_ids[-1]
            if not last.order_ids_ambiguous:
                effective_order = last.order_ids[0]
        else:
            # The customer may give the amount before naming the order; use the
            # next order they name, if any, to decide which request it belongs to.
            later_ids = [turn for turn in facts if turn.index > amount_turn.index and turn.order_ids]
            if later_ids and not later_ids[0].order_ids_ambiguous:
                effective_order = later_ids[0].order_ids[0]
        if effective_order == result.order_id:
            if amount_turn.amount_ambiguous:
                result.amount_ambiguous = True
            else:
                result.amount = amount_turn.amounts[0]

    # A request for a component ("shipping fee", "tax") with no number cannot
    # be defaulted to the full amount paid.  Mark it ambiguous so the planner
    # hands off instead of moving money.
    if result.amount is None and "refund" in result.intents:
        request_text = next(
            (turn.text for turn in reversed(facts) if "refund" in turn.intents),
            result.latest_text,
        )
        if lexicon.requests_partial_refund(request_text):
            result.amount_ambiguous = True

    return result
