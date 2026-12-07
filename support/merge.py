"""Pure merge of deterministic understanding and optional model hints.

The model may add caution and may fill an empty intent gap.  It never removes
an intent or a guard, and it never supplies an order id or an amount.
"""
from __future__ import annotations

import re

from support import lexicon, understand
from support.llm_reader import ModelHints
from support.understand import Understanding

def _tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9\u0900-\u097F]+", text.casefold())


def _is_follow_up(text: str) -> bool:
    tokens = _tokens(text)
    return bool(tokens) and len(tokens) <= 3


def _sources(understanding: Understanding) -> list[str]:
    """Latest user text, plus the prior one only for a short follow-up."""
    texts = list(understanding.user_texts)
    if not texts:
        return []
    sources = [texts[-1]]
    if len(texts) >= 2 and _is_follow_up(texts[-1]):
        sources.append(texts[-2])
    return sources


def _grounded(quote: str, sources: list[str]) -> bool:
    cleaned = understand.normalize(quote).casefold()
    if len(cleaned) < 6:
        return False
    return any(cleaned in understand.normalize(source).casefold() for source in sources)


def _not_just_order_id(quote: str) -> bool:
    remainder = lexicon.ORDER_ID_RE.sub(" ", understand.normalize(quote))
    return bool(re.search(r"[A-Za-z\u0900-\u097F]{3,}", remainder))


def _valid_quote(hints: ModelHints, name: str, sources: list[str]) -> str | None:
    quote = hints.evidence_dict().get(name)
    if not isinstance(quote, str) or not quote.strip():
        return None
    if not _grounded(quote, sources):
        return None
    return understand.normalize(quote)


def _money_capable(understanding: Understanding) -> bool:
    """True when the rules-only plan could still reach approve()."""
    return (
        "refund" in understanding.intents
        and "refund_status" not in understanding.intents
        and understanding.order_id is not None
        and not understanding.order_id_ambiguous
        and not understanding.amount_ambiguous
        and not understanding.money_blocked
    )


def _block(understanding: Understanding, reason: str) -> None:
    understanding.money_blocked = True
    if reason not in understanding.guard_reasons:
        understanding.guard_reasons.append(reason)


def _weak_refund(understanding: Understanding) -> bool:
    if "refund" not in understanding.intents:
        return False
    for turn in reversed(understanding.turns):
        if turn.intents:
            return not lexicon.has_explicit_refund_cue(turn.text)
    return not lexicon.has_explicit_refund_cue(understanding.latest_text)


def merge(understanding: Understanding, hints: ModelHints) -> Understanding:
    """Apply one model answer, keeping every deterministic guard in place."""
    understanding.model_status = hints.status
    understanding.model_reason = hints.reason

    if hints.status == "skipped" and hints.reason == "circuit open":
        if _money_capable(understanding):
            _block(understanding, "model unavailable for refund check")
        return understanding

    if hints.status == "failed":
        if _money_capable(understanding):
            _block(understanding, "model unavailable for refund check")
        return understanding

    if hints.status != "used":
        return understanding

    sources = _sources(understanding)
    accepted = 0
    rejected = 0

    if hints.wants_human:
        quote = _valid_quote(hints, "wants_human", sources)
        if quote is None:
            rejected += 1
        else:
            understanding.wants_human = True
            _block(understanding, "customer asked for a person")
            accepted += 1

    for intent in hints.intents:
        quote = _valid_quote(hints, intent, sources)
        if quote is None:
            rejected += 1
            continue

        if intent == "track":
            if not _not_just_order_id(quote):
                rejected += 1
                continue
            if understanding.intents:
                # The model may fill an empty intent gap, not add an extra
                # intent beside one the deterministic rules already found.
                accepted += 1
                continue
            understanding.intents.add("track")
            accepted += 1
        elif intent == "refund":
            if understanding.intents:
                # Rules already found an intent.  A model label cannot confirm
                # or clear a weak refund reading; the deterministic gate in
                # the planner owns that decision.
                continue
            latest_polarity = lexicon.refund_polarity(understanding.latest_text)
            if (
                lexicon.has_explicit_refund_cue(quote)
                and lexicon.refund_polarity(quote) == "request"
                and latest_polarity not in {"cancel", "conflict", "unresolved", "status"}
                and not lexicon.NO_REFUND_RE.search(quote)
                and not lexicon.NO_REFUND_RE.search(understanding.latest_text)
                and not lexicon.is_refund_policy_question(understanding.latest_text)
            ):
                understanding.intents.add("refund")
                accepted += 1
            else:
                rejected += 1
        elif intent == "refund_status":
            if lexicon.has_refund_cue(quote) and lexicon.has_status_cue(quote):
                understanding.intents.add("refund_status")
                _block(understanding, "customer asked about an existing refund")
                accepted += 1
            else:
                rejected += 1
        else:
            rejected += 1

    if hints.instruction_attempt:
        quote = _valid_quote(hints, "instruction_attempt", sources)
        if quote is None:
            rejected += 1
        else:
            _block(understanding, "possible prompt injection (model)")
            accepted += 1

    # The model did not confirm a weak refund.  The rule intent stays, but the
    # money gate closes and a person reviews it.
    if hints.status == "used" and _weak_refund(understanding) and "refund" not in hints.intents:
        _block(understanding, "refund intent uncertain")

    if accepted:
        understanding.model_status = "used"
        understanding.model_reason = f"accepted {accepted}"
    elif rejected:
        understanding.model_status = "rejected"
        understanding.model_reason = f"rejected {rejected} ungrounded or invalid field(s)"
    else:
        understanding.model_status = "used"
        understanding.model_reason = "no change"

    return understanding
