"""Pure trigger rules for the optional model reader.

The model is called only when the deterministic reading is weak.  This module
contains no I/O, so the trigger decision is easy to test and audit.
"""
from __future__ import annotations

from support import lexicon
from support.understand import Understanding

W1 = "W1 no intent"
W2 = "W2 weak refund cue"
W3 = "W3 weak instruction hint"


def _intent_source(understanding: Understanding) -> str:
    """The most recent customer message that produced a rule intent."""
    for turn in reversed(understanding.turns):
        if turn.intents:
            return turn.text
    return understanding.latest_text


def weak_reading(understanding: Understanding, w2_enabled: bool = False) -> list[str]:
    """Return the trigger reasons that justify one model call.

    ``w2_enabled`` is the feature flag for the weak-refund trigger.  It is off
    by default until the live evaluation shows a measurable gain.
    """
    reasons: list[str] = []

    if not understanding.intents:
        reasons.append(W1)

    if (
        w2_enabled
        and "refund" in understanding.intents
        and not lexicon.has_explicit_refund_cue(_intent_source(understanding))
    ):
        reasons.append(W2)

    if lexicon.weak_instruction_hint(understanding.latest_text):
        reasons.append(W3)

    return reasons
