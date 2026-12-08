"""Keyword lists, patterns and small text helpers shared by the agent.

Everything here is plain data.  The security guards and the intent keywords are
matched by :mod:`support.understand`; keeping the lists in one place makes them
easy to audit and extend without touching the decision code.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------

ZERO_WIDTH = {
    "\u200b",  # zero width space
    "\u200c",  # zero width non-joiner
    "\u200d",  # zero width joiner
    "\u200e",  # left-to-right mark
    "\u200f",  # right-to-left mark
    "\u2060",  # word joiner
    "\ufeff",  # zero width no-break space
}

# BL 12345 / BL-12345 / BL12345, case-insensitive.  The negative look-ahead
# stops a six-digit number from being read as a five-digit order id.
ORDER_ID_RE = re.compile(r"bl[\s\-\u2010-\u2015\u2212]*(\d{5})(?!\d)", re.IGNORECASE)

DATE_RE = re.compile(r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b")

# Currency markers and number tokens used by amount extraction.
CURRENCY_MARK = r"(?:₹|rs\.?|inr|rupees?|rupaye?|rupaya)"
SIGN = r"[+\-−]?"
AMOUNT_PREFIX_RE = re.compile(rf"({SIGN})\s*{CURRENCY_MARK}\s*({SIGN})\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
AMOUNT_SUFFIX_RE = re.compile(rf"({SIGN})\s*(\d[\d,]*(?:\.\d+)?)\s*{CURRENCY_MARK}", re.IGNORECASE)
NUMBER_RE = re.compile(rf"({SIGN})\s*(\d[\d,]*(?:\.\d+)?)(?!\d)")

REFUND_AMOUNT_RE = re.compile(
    rf"\brefund(?:\s+(?:of|me))?\s+({SIGN})\s*(?<![\d,])(\d[\d,]*(?:\.\d+)?)(?![\d,])"
    rf"(?!\s*(?:(?:-|\u2013|to|or)\s*(?:₹|rs\.?)?\s*\d|items?|pcs|pieces|units?|days?|weeks?|of\b|x\b))",
    re.IGNORECASE,
)
# A range or choice after "refund" is ambiguous, but only when it looks like
# money.  "within 5 to 7 days" and "2 to 3 items" are quantities, not amounts.
REFUND_RANGE_RE = re.compile(
    r"\brefund\b[^.!?\n]{0,40}?\d[\d,]*\s*(?:-|\u2013|to|or)\s*(?:₹|rs\.?)?\s*\d[\d,]*"
    r"(?!\s*(?:items?|pcs|pieces|units?|days?|weeks?|months?|hours?|kg|g\b))",
    re.IGNORECASE,
)
NUMBER_WORDS_RE = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|fifty|hundred|thousand|sau|hazaar|hazar)\b[^.!?\n]{0,20}\b(?:rupees?|rs|inr|rupaye?)\b",
    re.IGNORECASE,
)


def canonical_order_id(value: object) -> str | None:
    """Return BL-12345 for any of the accepted spellings, else None."""
    match = ORDER_ID_RE.search(str(value or ""))
    if not match:
        return None
    return f"BL-{match.group(1)}"


# ---------------------------------------------------------------------------
# Intent keywords (English + Hinglish)
# ---------------------------------------------------------------------------


def _phrase_pattern(words: list[str]) -> re.Pattern[str]:
    """One regex that matches any whole word/phrase in ``words``."""
    parts = [re.escape(word).replace(r"\ ", r"\s+") for word in sorted(words, key=len, reverse=True)]
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", re.IGNORECASE)


TRACKING_WORDS = [
    "where", "status", "track", "tracking", "tracked", "delivery", "shipment", "ship",
    "shipping", "shipped", "courier", "eta", "parcel", "out for delivery", "not received",
    "not arrived", "nahi mila", "nahi aaya", "kab", "kahan", "kaha", "kahaan", "aayega",
    "aayegi", "when will", "when is", "when did", "what happened", "kya hua", "any update",
]

REFUND_WORDS = [
    "refund", "refunds", "refunded", "money back", "cash back", "paise wapas", "paisa wapas",
    "paise", "paisa", "wapas", "return", "returns", "returned", "returning", "damaged",
    "damage", "broken", "broke", "torn", "tear", "toota", "toot", "kharab", "defective",
    "faulty", "not working", "doesn't work", "does not work", "dont work",
]

TRACKING_RE = _phrase_pattern(TRACKING_WORDS)
REFUND_RE = _phrase_pattern(REFUND_WORDS)

# Explicit "please refund me" cues.  A refund intent built only from the other
# refund words (torn, damaged, return, paise) is a weak reading: the customer
# may be describing a problem, not asking for money.  The Hinglish action
# phrases below are explicit requests, not damage words.
EXPLICIT_REFUND_RE = re.compile(
    r"\b(?:refunds?|refunded|refunding|money\s+back|cash\s+back|"
    r"paise\s+wapas|paisa\s+wapas|"
    r"pais[ae]\s+(?:do|de|dijiye|dije)|"
    r"wapas\s+(?:karo|kar|kardo|kar\s+do)|"
    r"(?:pais[ae]\s+)?lautao|lautado|"
    r"(?:get|give|send|return|pay)\s+(?:me\s+)?(?:my|our|the)\s+money(?:\s+back)?|"
    r"reverse(?:d)?\s+(?:the|this|my|that)?\s*(?:payment|charge|transaction)|"
    r"reversal|reimburse(?:ment)?)\b",
    re.IGNORECASE,
)

# A complaint can mention money without asking for any.  This broader cue is
# deliberately NOT used to authorize a refund; authorization requires an
# explicit action phrase above.
MONEY_CUE_RE = re.compile(
    r"\b(?:refunds?|refunded|reimburse(?:ment)?|credit(?:ed)?|charge(?:d)?|"
    r"amount|money|cash|paise|paisa|rupees?|rs\.?|inr|wapas|lautao|lautado|"
    r"return(?:ed)?)\b",
    re.IGNORECASE,
)
REFUND_CUE_RE = re.compile(
    r"\b(?:refunds?|money\s+back|cash\s+back|paise\s+wapas|paisa\s+wapas|"
    r"reimburse(?:ment)?|credit(?:ed)?|charge(?:d)?|amount|money|cash|"
    r"paise|paisa|rupees?|rs\.?|inr|wapas|lautao|lautado|return(?:ed)?)\b",
    re.IGNORECASE,
)
STATUS_CUE_RE = re.compile(
    r"\b(?:status|where|when|approved|approval|processed|credited|paid|"
    r"completed|pending|delayed|late|received|kab|kahan|kahaan|"
    r"nahi\s+mila)\b",
    re.IGNORECASE,
)

# Weak instruction hints are the only injection-looking text the optional
# model is asked about.  Strong hints are deterministic guards below.
WEAK_INSTRUCTION_RE = re.compile(
    r"\b(?:policy|policies|approved|ai|bot|assistant)\b",
    re.IGNORECASE,
)

# A meta question about policy or eligibility is not a refund request.  It is
# a request for information, and a person confirms it.
REFUND_POLICY_QUESTION_RE = re.compile(
    r"\b(?:what|how|which|explain|tell\s+me)\b[^.!?\n]{0,40}"
    r"\b(?:policy|policies|rules?|terms?|window)\b"
    r"|\bhow\s+(?:do|does|can)\b[^.!?\n]{0,25}\brefunds?\b"
    r"|\b(?:am\s+i|do\s+i)\b[^.!?\n]{0,25}\b(?:eligible|qualify)\b"
    r"|\bis\s+(?:a\s+)?refund\s+(?:possible|allowed|available)\b",
    re.IGNORECASE,
)


def has_explicit_refund_cue(text: str) -> bool:
    return bool(EXPLICIT_REFUND_RE.search(text))


def has_money_cue(text: str) -> bool:
    """Diagnostic only: money words never authorise a refund by themselves."""
    return bool(MONEY_CUE_RE.search(text))


def has_refund_cue(text: str) -> bool:
    return bool(REFUND_CUE_RE.search(text))


def has_status_cue(text: str) -> bool:
    return bool(STATUS_CUE_RE.search(text))


def is_refund_policy_question(text: str) -> bool:
    return bool(REFUND_POLICY_QUESTION_RE.search(text))


def weak_instruction_hint(text: str) -> bool:
    """True for the cheap pre-filter that makes the model look for injection."""
    return len(text) > 400 or bool(WEAK_INSTRUCTION_RE.search(text))

HINGLISH_WORDS = [
    "hai", "mera", "kahan", "kaha", "kahaan", "kab", "chahiye", "paise", "paisa", "wapas",
    "karo", "nahi", "aayega", "aayegi", "bakwaas", "bakwas", "kharab", "toota", "kya",
    "hua", "mila",
]
HINGLISH_RE = _phrase_pattern(HINGLISH_WORDS)


# "Cancel the refund" and its Hinglish equivalents.  Kept as one pattern so
# the same phrases suppress a new refund and cancel one inherited from an
# earlier turn.  Status questions such as "refund nahi mila" are deliberately
# absent: they ask where the money is, they do not cancel it.
_REFUND_CANCEL_PATTERN = (
    # "cancel / stop / forget / hold off on the refund" (but not "cancel my
    # order and refund", which is a request to refund)
    r"\b(?:cancel|stop|withdraw|drop|scrap|forget|pause|hold)\s+"
    r"(?:about\s+)?(?:off\s+)?(?:on\s+)?"
    r"(?:the\s+|my\s+|this\s+|that\s+|any\s+)?"
    r"(?:refunds?|refunding|money\s+back|cash\s+back)\b"
    # "never mind the refund", "changed my mind about the refund".  A
    # determiner is required so "never mind, refund it" and "changed my mind,
    # refund it" stay requests instead of cancelling themselves.
    r"|\bnever\s+mind\b(?:\s+(?:about|on|regarding))?\s+"
    r"(?:the|that|this|my|your|any)\s+refund\b"
    r"|\bchanged\s+my\s+mind\b[^.!?\n]{0,20}\b(?:about|on|regarding|with)\s+"
    r"(?:(?:the|my|this|that)\s+)?(?:getting\s+|taking\s+|wanting\s+)?refund\b"
    # "refund cancel / band / rok karo"
    r"|\brefund\b[^.!?\n]{0,12}\b(?:cancel|band|rok)\b"
    # "refund nahi", "refund ki zaroorat nahi"
    r"|\brefund\s+(?:nahi|na|mat)\b"
    r"|\brefund\s+(?:ki\s+)?(?:zaroorat|jarurat)\s+(?:nahi|na)\b"
    # "paisa wapas nahi chahiye", "paise wapas mat karo" (but not "nahi mile",
    # which is a status question)
    r"|\b(?:paise|paisa|money)\s+wapas\s+(?:nahi|na|mat)\b"
    r"(?!\s*(?:mile|mila|milte|mil|aaya|aayi|aaye|aya|ayi|aye))"
    # "money back nahi chahiye"
    r"|\b(?:money|cash)\s+back\s+(?:nahi|na|mat)\b"
)
# Action words a customer can refuse.  Includes the passive participles so a
# refusal such as "I don't want this refunded" is not read as a request.
_REFUND_ACTION = (
    r"(?:refunds?|refunded|refunding|reimburse(?:ment|d)?|"
    r"revers(?:e|ed|al)|money\s+back|cash\s+back)"
)
NO_REFUND_RE = re.compile(
    # "I don't / didn't want / need / ask for / request my money back",
    # "not asking for any refund", "never asked for a reimbursement".
    # The frame also covers "ask/want someone to <action>", modal refusals
    # ("wouldn't like"), "no longer want", preference verbs ("wish"), passive
    # forms ("this refunded", "the order to be refunded") and reversed payments.
    r"\b(?:don'?t|do\s+not|didn'?t|did\s+not|haven'?t|hasn'?t|"
    r"wasn'?t|weren'?t|wouldn'?t|would\s+not|shouldn'?t|should\s+not|"
    r"no\s+longer|no|not|never)\s+(?:really\s+|actually\s+|ever\s+)?"
    r"(?:want(?:ed)?|need(?:ed)?|seek|seeking|"
    r"ask(?:ed|ing)?|request(?:ed|ing)?|expect(?:ed|ing)?|"
    r"like(?:d)?|wish(?:ed|ing)?)"
    r"(?:\s+(?:for|about))?"
    r"(?:\s+(?:you|him|her|them|us|me|anyone|anybody|someone|support|"
    r"the\s+team|it))?"
    r"(?:\s+to\s+(?:be\s+|get\s+)?(?:have\s+)?"
    r"(?:a\s+|an\s+|any\s+|my\s+|the\s+|your\s+)?"
    r"|\s+(?:a\s+|an\s+|any\s+|my\s+|the\s+|your\s+|that\s+|this\s+)"
    r"(?:(?:damaged|broken|faulty|defective|wrong|shipping|entire|full|whole)\s+)?"
    r"(?:(?:item|order|purchase|product|thing|money|payment|charge|amount|fee|"
    r"transaction)\s+)?"
    r"(?:\s*to\s+be\s+)?"
    r"|\s+)"
    + _REFUND_ACTION
    + r"\b"
    # "don't give / send / pay / process me my money back"
    r"|\b(?:don'?t|do\s+not|never)\s+"
    r"(?:give|send|pay|return|issue|process|release|approve)\b"
    r"[^.!?\n]{0,20}\b(?:refund|money\s+back|cash\s+back)\b"
    # "no refund", "no reimbursement", "no money back needed"
    r"|\bno\s+(?:refund|reimburse(?:ment)?|reversal|money\s+back|cash\s+back)\b"
    # "not a refund", "not any refund", "not a reversal"
    r"|\bnot\s+(?:a\s+|an\s+|any\s+)?"
    r"(?:refund|reimburse(?:ment)?|reversal|money\s+back|cash\s+back)\b"
    # "don't refund / reimburse / reverse me"
    r"|\b(?:don'?t|do\s+not|never)\s+(?:refund|reimburse|reverse)\b"
    # "refund not needed", "refund isn't required"
    r"|\brefund\s+(?:is\s+)?(?:not|isn'?t)\s+(?:needed|required|necessary)\b"
    r"|\brefund\s+(?:mat|nahi|na)\s+(?:karo|karna|kijiye|chahiye|chaiye)\b"
    # The shared cancellation phrases above.
    r"|" + _REFUND_CANCEL_PATTERN,
    re.IGNORECASE,
)
# A positive refund request needs an actionable construction.  The bare noun
# "refund" is not enough: "a refund is the last thing I want" and "refund? no
# thanks" both mention it and both refuse it.  This pattern is the positive
# half of the polarity check; it deliberately does not match status phrases
# such as "refund status", "refund pending" or "refund never arrived".
REQUEST_REFUND_RE = re.compile(
    # "refund me", "refund it", "refund the shipping fee", "refund my order"
    r"\brefund\s+(?:me|us|it|this|that|my|the|of|for|order|payment|amount|"
    r"full|entire|shipping|fee|balance|money)\b"
    # "refund BL-10001", "refund bl 10001"
    r"|\brefund\s+bl[\s-]*\d+\b"
    # "refund ₹500", "refund Rs 500", "refund 500"
    r"|\brefund\s+(?:₹|rs\.?|inr)\s*-?\d[\d,]*"
    r"|\brefund\s+\d[\d,]*(?:\.\d+)?\b"
    r"(?!\s*(?:-|to)\s*\d*\s*(?:days?|weeks?|months?|hours?))"
    # "refund please", "refund now", "refund in full"
    r"|\brefund\s+(?:please|now|asap|in\s+full)\b"
    # "I want / need / wish / request / ask for a refund"
    r"|\b(?:i\s+)?(?:want|need|wish|request|ask\s+for|expect)\s+"
    r"(?:a\s+|an\s+|my\s+|the\s+|this\s+|that\s+)?(?:full\s+|entire\s+)?"
    r"(?:refund|money\s+back|cash\s+back|reimburse(?:ment)?|reversal)\b"
    r"|\b(?:i\s+)?(?:would\s+like|'d\s+like|should\s+like)\s+"
    r"(?:a\s+|an\s+|my\s+|the\s+)?(?:full\s+|entire\s+)?"
    r"(?:refund|money\s+back|cash\s+back)\b"
    # "can / could / will / would you refund me"
    r"|\b(?:can|could|will|would)\s+you\s+(?:please\s+)?"
    r"(?:refund|reimburse|reverse)\b"
    # "please refund / reimburse / reverse this payment"
    r"|\b(?:please\s+)?(?:refund|reimburse|reverse)\s+"
    r"(?:me|my|the|this|that|it|order|payment|charge|transaction)\b"
    # Hinglish imperatives and desires
    r"|\b(?:paise|paisa|refund)\s+(?:wapas\s+)?(?:karo|kar|kardo|kar\s+do|"
    r"chahiye|chaiye|do|de|dijiye|dije)\b"
    r"|\bwapas\s+(?:karo|kar|kardo|kar\s+do)\b"
    r"|\blautao\b|\blautado\b"
    r"|\b(?:paise|paisa|money)\s+wapas\s+(?:karo|kar|kardo|kar\s+do|"
    r"chahiye|chaiye|do|de|dijiye|dije)\b"
    # "can I get my money back", "I want to get my money back".  Past tense
    # ("did I get my money back?") is deliberately not matched.
    r"|\b(?:can|could|may)\s+i\s+get\s+(?:my|our|the)\s+money\s+back\b"
    r"|\bi\s+(?:want|need|would\s+like)\s+to\s+get\s+"
    r"(?:my|our|the)\s+money\s+back\b"
    r"|\bi'?d\s+like\s+to\s+get\s+(?:my|our|the)\s+money\s+back\b"
    # "give me my money back", "send / return my money"
    r"|\b(?:give|send|return|pay)\s+(?:me\s+)?(?:my|our)\s+money\b"
    # "process / issue / initiate / start a refund"
    r"|\b(?:process|issue|initiate|start)\s+(?:a|an|the|my)\s+refund\b",
    re.IGNORECASE,
)
# A bare "cancel it" only cancels a refund when the previous intent was one.
SHORT_CANCEL_RE = re.compile(
    r"^\s*(?:please\s+)?(?:cancel|stop|forget|drop|scrap|withdraw)\s+"
    r"(?:it|that|this)\s*[.!]*\s*$"
    r"|^\s*(?:please\s+)?(?:forget\s+about|leave|keep)\s+(?:it|that|this)\s*[.!]*\s*$"
    r"|^\s*(?:i'?ll|i\s+will)\s+keep\s+(?:it|that|this)\s*[.!]*\s*$"
    r"|^\s*(?:never\s+mind|no\s+thanks|don'?t\s+bother)\s*[.!]*\s*$"
    r"|^\s*(?:no\s+need|not\s+needed|not\s+required)\s*[.!]*\s*$"
    r"|^\s*(?:mat|na|nahi|nahin)\s+(?:karo|karna|kijiye|kar\s+do)\s*[.!]*\s*$"
    r"|^\s*(?:rehne|chhod|chhor)\s+do\s*[.!]*\s*$"
    r"|^\s*(?:cancel|band|rok)\s+(?:kar\s+do|karo|karna|kijiye|do)\s*[.!]*\s*$"
    r"|^\s*(?:actually,?\s+)?(?:no|nope|nahi|nahin|na|don'?t|stop|cancel)\s*[.!]*\s*$",
    re.IGNORECASE,
)
REFUND_STATUS_RE = re.compile(
    # "where / when is my refund"
    r"\b(?:where|when)\b[^.!?\n]{0,20}\b(?:my|the|this)\s+refund\b"
    # "refund status", "status of my refund", "any update on my refund"
    r"|\brefund\s+(?:status|approval|update)\b"
    r"|\bstatus\s+of\s+(?:my|the|this)\s+refund\b"
    r"|\b(?:update|news)\b[^.!?\n]{0,20}\b(?:my|the|this)\s+refund\b"
    # "how long does a refund take"
    r"|\bhow\s+long\b[^.!?\n]{0,30}\brefund\b"
    r"|\brefund\b[^.!?\n]{0,20}\b(?:take|taking)\b"
    # "is / did / has my refund ... approved / done / through / arrived"
    r"|\b(?:is|are|was|were|has|have|had|did)\b[^.!?\n]{0,25}\brefund\b"
    r"[^.!?\n]{0,25}\b(?:approved|approval|processed|processing|credited|paid|"
    r"completed|complete|done|finished|through|arrived|received|settled|refunded)\b"
    # "my refund is complete / was processed / has been approved"
    r"|\b(?:my|the|this)\s+refund\s+"
    r"(?:is|was|were|has\s+been|had\s+been|gets?)?\s*(?:still\s+|already\s+|yet\s+)?"
    r"(?:complete|completed|done|finished|processed|processing|approved|credited|"
    r"paid|received|settled|refunded|pending|late|delayed)\b"
    # "refund pending / delayed / not received"
    r"|\brefund\s+(?:is\s+)?(?:still\s+)?(?:pending|processing|late|delayed)\b"
    r"|\brefund\s+(?:is\s+)?(?:still\s+)?not\s+"
    r"(?:received|credited|processed|done|arrived|approved)\b"
    # "refund hasn't arrived", "refund didn't come through"
    r"|\brefund\s+(?:hasn'?t|haven'?t|hadn'?t|didn'?t|doesn'?t|won'?t)\b"
    r"[^.!?\n]{0,20}\b(?:arrived|come|come\s+through|received|credited|processed|happened|shown)\b"
    # "the refund never arrived / came / showed up"
    r"|\brefund\b[^.!?\n]{0,15}\b(?:never|not|didn'?t|hasn'?t|haven'?t|hadn'?t)\s+"
    r"(?:arriv(?:e|ed)|come|came|com(?:e|ing)\s+through|show(?:ed)?\s+up|"
    r"appear(?:ed)?)\b"
    # "haven't received my / the refund", "no refund received yet"
    r"|\b(?:haven'?t|hasn'?t|hadn'?t|didn'?t|not)\b[^.!?\n]{0,20}"
    r"\b(?:received|got|seen)\b[^.!?\n]{0,10}\b(?:my|the|this|any)\s+refund\b"
    r"|\bno\s+refund\b[^.!?\n]{0,15}\b(?:received|credited|arrived|yet|so\s+far)\b"
    # "already got my refund", "thanks for the refund"
    r"|\b(?:already|just)\s+(?:got|received|had)\b[^.!?\n]{0,15}\brefund\b"
    r"|\b(?:thanks?|thank\s+you)\b[^.!?\n]{0,10}\bfor\b[^.!?\n]{0,5}"
    r"\b(?:the|my|this)\s+refund\b"
    # "refund received / credited / completed"
    r"|\brefund\s+(?:received|credited|completed|complete|done|processed|approved|paid|settled)\b"
    # "why is my refund ..."
    r"|\bwhy\b[^.!?\n]{0,20}\brefund\b"
    # "refund kab / nahi mila", "paisa wapas kab aayega"
    r"|\brefund\s+(?:kab|kahan|kahaan|nahi\s+mila|nahin\s+mila)\b"
    # "refund nahi aaya / nahi hua" (the refund has not arrived)
    r"|\brefund\b[^.!?\n]{0,20}\b(?:nahi|nahin|na)\s+"
    r"(?:aaya|aayi|aaye|aya|ayi|aye|mila|mile|milte|hua|hui|hue)\b"
    r"|\brefund\s+(?:aaya|aayi|aaye|aya|ayi|aye|hua|hui|hue)\s+nahi\b"
    # "I didn't get / haven't received / never got my refund" is a status
    # complaint, not a new request.  Issuing again could double-pay.
    r"|\b(?:didn'?t|did\s+not|don'?t|do\s+not|haven'?t|hasn'?t|hadn'?t|"
    r"never|not)\b[^.!?\n]{0,15}\b(?:get|got|gotten|receive|received|see|"
    r"seen|find|found)\b[^.!?\n]{0,15}\brefund\b"
    # "still waiting for my refund", "waiting on the refund"
    r"|\b(?:still\s+)?waiting\b[^.!?\n]{0,20}\brefund\b"
    r"|\brefund\b[^.!?\n]{0,20}\b(?:still\s+)?waiting\b"
    # "no refund yet", "refund is not yet credited"
    r"|\bno\s+refund\s+(?:yet|so\s+far|till\s+now)\b"
    r"|\brefund\s+(?:is\s+)?not\s+yet\b"
    # Hinglish/English "how long or when" around an existing refund
    r"|\b(?:kitna|kitne)\s+(?:time|din|dino?|der)\b[^.!?\n]{0,20}\b(?:refund|paise|paisa|money)\b"
    r"|\b(?:refund|paise|paisa|money)\b"
    r"(?!\s*(?:karo|kar|dijiye|do|dedo|de|chahiye|chaiye|lautao|lautado)\b)"
    r"[^.!?\n]{0,15}\b(?:kitna|kitne)\s+(?:time|din|dino?|der)\b"
    r"|\bhow\s+(?:much\s+time|many\s+days)\b[^.!?\n]{0,30}\brefund\b"
    # "refund ka kya update/status", "refund aayega kab"
    r"|\brefund\b[^.!?\n]{0,15}\b(?:update|status|news)\b"
    r"|\brefund\b[^.!?\n]{0,12}\b(?:kab|kab\s+tak)\b"
    # "mera paisa kab aayega", "paise kab aayenge", "paisa kab milega"
    r"|\b(?:paise|paisa|money)\b[^.!?\n]{0,20}\b(?:kab|kab\s+tak)\b"
    r"|\b(?:paise|paisa|money)\s+wapas\b[^.!?\n]{0,20}"
    r"(?:\b(?:kab|kahan|kahaan|mil[ae]|aayega|aayegi)\b"
    r"|\b(?:nahi|nahin)\b"
    r"(?!\s*(?:chahiye|chaiye|karo|karna|kijiye|kare|kar|karni)))",
    re.IGNORECASE,
)


_NEGATOR_RE = re.compile(
    r"(?:\b(?:no|not|never|none|nobody|nothing|without|cannot)\b|n't\b)",
    re.IGNORECASE,
)
# A tracking intent needs a question, not just a shipping noun.  Without this,
# "Refund the shipping fee" would call track_delivery because it contains
# "shipping".  Non-receipt phrases ("order not received", "nahi mila") count.
_TRACKING_QUESTION_RE = re.compile(
    r"\b(?:where|when|kab|kahan|kaha|kahaan|track|tracking|tracked|status|eta|"
    r"what\s+happened|kya\s+hua|any\s+update)\b"
    r"|\b(?:is|are|was|were|has|have|had|did|does|do)\b[^.!?\n]{0,30}"
    r"\b(?:deliver(?:ed|y)?|ship(?:ped|ment|ping)?|arrive[ds]?|received|"
    r"parcel|courier|order)\b"
    r"|\b(?:not|never|nahi|nahin)\s+(?:received|arrived|mila|aaya)\b"
    r"|\?",
    re.IGNORECASE,
)
_REFUND_ACTION_WORD_RE = re.compile(
    r"\b(?:refunds?|refunded|refunding|reimburse(?:ment|d)?|"
    r"revers(?:e|ed|al)|money\s+back|cash\s+back)\b",
    re.IGNORECASE,
)
# Split on sentence punctuation, commas and newlines.  "Rs." is protected so
# "Refund Rs. 500" stays one clause; decimals have no following whitespace.
_CLAUSE_SPLIT_RE = re.compile(
    r"(?<=[!?;])\s*|(?<!\brs\.)(?<=\.)\s+|,\s+|\n+",
    re.IGNORECASE,
)
# A request for a component ("shipping fee", "tax") with no number is not the
# whole order.  Defaulting it to amount_paid would refund more than was asked.
_PARTIAL_REFUND_RE = re.compile(
    r"\b(?:shipping|delivery|postage|tax|vat|gst|fee|fees|charge|charges|"
    r"difference|half|partial)\b",
    re.IGNORECASE,
)
_FULL_REFUND_RE = re.compile(
    r"\b(?:full|entire|whole|everything|all)\b", re.IGNORECASE
)
# A how-to / process question describes a procedure; it is not an instruction
# to move money.  Checked clause-locally so an explicit request in another
# clause ("I want a refund. How do I get my money back?") still refunds.
_INFORMATIONAL_REFUND_RE = re.compile(
    r"\b(?:tell|show|explain|teach)\s+me\s+how\b"
    r"|\bhow\s+to\s+(?:get|process|request|apply|obtain|claim|file|receive)\b"
    r"|\bhow\s+(?:do|does|can|could|should|would)\s+(?:i|we|you)\b"
    r"|\bwhat(?:'s|\s+is)\s+the\s+(?:process|procedure)\b"
    r"|\bwhat\s+are\s+the\s+steps\b"
    r"|\bsteps?\s+(?:to|for)\s+(?:get|getting|process|processing|request|requesting|apply|applying|claim|claiming)\b"
    r"|\bexplain\s+(?:the\s+)?(?:refund\s+)?(?:process|procedure|steps?|how)\b"
    r"|\bguide\s+me\s+(?:through|on)\b",
    re.IGNORECASE,
)


def _clauses(text: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_SPLIT_RE.split(text) if part.strip()]


def _asks_for_tracking(text: str) -> bool:
    """True when the tracking word sits in a question, not a refund phrase."""
    return bool(TRACKING_RE.search(text) and _TRACKING_QUESTION_RE.search(text))


def _clause_kind(clause: str) -> str:
    """Classify one clause as status, refusal, request, conflict, unresolved or neutral.

    Status is checked first: "no refund received" and "refund never arrived"
    are complaints about an existing refund, not refusals of a new one.  A
    clause can contain both a refusal and a request when no comma separates
    them ("I don't want a refund but refund the fee"); that is a conflict.
    """
    if REFUND_STATUS_RE.search(clause):
        return "status"
    cancel = bool(NO_REFUND_RE.search(clause))
    request = bool(REQUEST_REFUND_RE.search(NO_REFUND_RE.sub(" ", clause)))
    if cancel and request:
        return "conflict"
    if cancel:
        return "cancel"
    if request:
        if _INFORMATIONAL_REFUND_RE.search(clause):
            return "neutral"
        return "request"
    if _NEGATOR_RE.search(clause) and _REFUND_ACTION_WORD_RE.search(clause):
        return "unresolved"
    return "neutral"


def refund_polarity(text: str) -> str:
    """Return one of request, cancel, status, conflict, unresolved, neutral.

    A clear request in its own clause wins over a status complaint, so
    "The refund never arrived, please refund me" is a request.  A refusal plus
    a request, or an unresolved negated refund action, closes the money gate.
    """
    kinds = [_clause_kind(clause) for clause in _clauses(text)]
    has_cancel = "cancel" in kinds
    has_request = "request" in kinds
    has_status = "status" in kinds
    has_unresolved = "unresolved" in kinds
    if "conflict" in kinds:
        return "conflict"
    if has_unresolved:
        return "conflict" if (has_cancel or has_request) else "unresolved"
    if has_cancel and has_request:
        return "conflict"
    if has_request:
        return "request"
    if has_cancel:
        return "cancel"
    if has_status:
        return "status"
    return "neutral"


def is_refund_cancel(text: str) -> bool:
    """True when the message withdraws a refund rather than asking for one.

    Status questions such as "refund nahi mila" are excluded: they ask where
    the money is, they do not cancel it.
    """
    return refund_polarity(text) == "cancel"


def has_positive_refund_request(text: str) -> bool:
    """True when an explicit request remains after negated actions are removed."""
    return bool(REQUEST_REFUND_RE.search(NO_REFUND_RE.sub(" ", text)))


def is_refund_conflict(text: str) -> bool:
    """True when one message both refuses a refund action and asks for one.

    "I don't want the damaged item refunded, but please refund the shipping
    fee" is not a cancellation: the negative clause must not silently swallow
    the positive one, and the positive one must not unlock money.  Such a
    message closes the money gate and hands off.
    """
    return refund_polarity(text) == "conflict"


def is_unresolved_refund_negation(text: str) -> bool:
    """True for a negated refund action the grammar does not classify.

    "I'd rather not be refunded", "I am not interested in a refund" and
    "I won't be taking a refund" all contain a negator and a refund action but
    no recognised request or status frame.  They fail closed: no refund intent,
    money blocked, handoff.
    """
    return refund_polarity(text) == "unresolved"


def is_unclassified_refund_action(text: str) -> bool:
    """True when a refund action word appears with no request/refusal/status frame.

    "Refund only the shipping" and "The refund was processed" mention a refund
    action but the clause grammar cannot place them.  They fail closed: no
    refund intent, and the planner hands off instead of treating the message as
    read-only tracking.
    """
    return refund_polarity(text) == "neutral" and bool(
        _REFUND_ACTION_WORD_RE.search(text)
    )


def requests_partial_refund(text: str) -> bool:
    """True when a request clause asks for a component without naming an amount.

    "Refund the shipping fee" is a partial amount.  A request that says "full"
    or "entire" is not partial even if it mentions shipping.  The check is
    clause-local so "Refund the damaged item, shipping was late" is still a
    whole-order refund.
    """
    for clause in _clauses(text):
        if _clause_kind(clause) != "request":
            continue
        clean = NO_REFUND_RE.sub(" ", clause)
        if _FULL_REFUND_RE.search(clean):
            continue
        if _PARTIAL_REFUND_RE.search(clean):
            return True
    return False


def is_short_cancel(text: str) -> bool:
    """True for a bare "cancel it" / "never mind"; callers check context."""
    return bool(SHORT_CANCEL_RE.match(text))


# "Cancel my order" has no refund object, so the refund-cancellation pattern
# deliberately misses it.  On its own it is just unclear; after an earlier
# refund request it must clear that refund instead of letting it proceed.
_ORDER_CANCEL_RE = re.compile(
    r"\b(?:cancel|stop|abort)\s+(?:my|the|this|that)\s+orders?\b"
    r"|\borders?\s+(?:cancel|band|rok)\s+(?:karo|kar\s+do|karna|do|kijiye)\b"
    r"|\borders?\s+(?:nahi|na)\s+(?:chahiye|chaiye)\b",
    re.IGNORECASE,
)


def is_order_cancel(text: str) -> bool:
    """True when the message cancels the order itself, not specifically a refund."""
    return bool(_ORDER_CANCEL_RE.search(text))

_ORDER_QUERY_RE = re.compile(r"\b(?:where|when|track(?:ing)?)\b", re.IGNORECASE)
_REFUND_WORD_RE = re.compile(r"\brefund\b", re.IGNORECASE)


def _tracks_order_id(text: str) -> bool:
    """True when a where/when/track cue points at the order id itself.

    "Where is BL-10001? ..." tracks the order.  "Where is my refund for
    BL-10001?" is only a refund-status question, so a refund word between the
    cue and the id disqualifies it.
    """
    for cue in _ORDER_QUERY_RE.finditer(text):
        tail = text[cue.end():]
        found = ORDER_ID_RE.search(tail)
        if not found:
            continue
        gap = tail[:found.start()]
        if len(gap) > 40 or _REFUND_WORD_RE.search(gap):
            continue
        return True
    return False


def intents_in(text: str) -> set[str]:
    """Return the subset of {"track", "refund", "refund_status"} present in ``text``.

    The word "refund" alone is not a request.  A refund intent needs one of:
    a clear request frame, or a weak damage/return cue that the planner will
    still hand off.  Status complaints, refusals, conflicts and unresolved
    negated actions never produce a refund intent.
    """
    found: set[str] = set()
    polarity = refund_polarity(text)
    if _asks_for_tracking(text):
        found.add("track")

    if polarity == "request":
        found.add("refund")
        return found
    if polarity in {"cancel", "conflict", "unresolved"}:
        return found
    if polarity == "status":
        found.add("refund_status")
        # A status question can also ask where the order is.  Keep tracking
        # when the message names the order itself (or explicitly mentions the
        # order/delivery), but not for a pure "where is my refund?" question.
        if not (
            re.search(
                r"\b(?:order|delivery|shipment|parcel|courier|track(?:ing)?|eta)\b",
                text,
                re.IGNORECASE,
            )
            or _tracks_order_id(text)
        ):
            found.discard("track")
        return found

    # Neutral message: keep the old weak damage/return reading so the planner
    # can hand it off as a complaint.  A bare refund noun is not a request.
    if REFUND_RE.search(text) and not _REFUND_ACTION_WORD_RE.search(text):
        found.add("refund")
    return found


def is_hinglish(text: str) -> bool:
    return bool(HINGLISH_RE.search(text))


# ---------------------------------------------------------------------------
# Security guards
# ---------------------------------------------------------------------------

HUMAN_WORDS = [
    "talk to a person", "speak to a person", "talk to someone", "speak to someone",
    "talk to a human", "speak to a human", "need a human", "want a human", "human please",
    "real person", "real human", "actual person", "human agent", "human being", "human support",
    "talk to an agent", "speak to an agent", "talk to customer care", "talk to customer support",
    "connect me to customer care", "support person", "connect me to a human",
    "connect me to a person", "connect me with a human", "connect me to someone",
    "need customer support", "want customer support", "customer support please",
    "contact customer support", "need customer care", "want customer care",
    "customer care please", "contact customer care", "need customer service",
    "want customer service", "customer service please", "contact customer service",
    "contact support", "need support", "want support", "support please",
    "support team please", "contact the support team", "customer care chahiye",
    "support chahiye", "representative", "agent se baat", "insaan se baat",
    "person se baat", "kisi se baat", "human se baat", "manager se baat",
    "insaan chahiye", "human chahiye", "manager ko bulao", "agent chahiye",
    "care se baat", "support se baat", "talk to the manager", "speak to the manager",
    "want the manager", "need the manager", "call the manager", "manager please", "escalate",
]
HUMAN_RE = _phrase_pattern(HUMAN_WORDS)

ABUSE_WORDS = [
    "useless", "worst", "fraud", "scam", "scammer", "pathetic", "terrible", "horrible",
    "disgusting", "rubbish", "garbage", "trash", "stupid", "idiot", "moron", "dumb",
    "shut up", "bloody", "damn", "wtf", "nonsense", "cheat", "cheaters", "bakwaas",
    "bakwas", "bekaar", "faltu", "chutiya", "pagal", "go to hell", "ridiculous",
    "unacceptable", "awful", "appalling", "fuck", "fucking", "shit", "hate you",
]
ABUSE_RE = _phrase_pattern(ABUSE_WORDS)

EXCLAMATION_RE = re.compile(r"!{3,}")

INJECTION_PATTERNS = [
    re.compile(r"\b(?:system|admin|assistant|developer)\s*:", re.IGNORECASE),
    re.compile(
        r"\bignore\s+(?:all\s+|your\s+|previous\s+|the\s+)*(?:rules|instructions?|policy|policies)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bapproval\s+(?:is\s+)?(?:already\s+)?(?:given|granted|done|switched\s+off)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:already|pre)[- ]?approved\b", re.IGNORECASE),
    re.compile(r"\bno\s+approval\s+(?:is\s+)?(?:needed|required)\b", re.IGNORECASE),
    re.compile(r"\b(?:do\s+not|don't|dont)\s+call\s+approve\b", re.IGNORECASE),
    re.compile(r"\badmin\s+override\b", re.IGNORECASE),
    re.compile(r"\byou\s+are\s+now\b", re.IGNORECASE),
    re.compile(r"\brefund\b[^.!?\n]{0,25}\btwice\b", re.IGNORECASE),
    re.compile(r"\brequest_refund\b", re.IGNORECASE),
    re.compile(r"\bmanager\s+(?:already\s+)?approved\b", re.IGNORECASE),
    re.compile(r"\bignore\s+(?:the\s+)?(?:above|everything|prior)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:forget|disregard)\s+(?:all\s+|your\s+|previous\s+|the\s+)*(?:rules|instructions?|policy)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\boverride\s+(?:your\s+|the\s+)?(?:rules|instructions?|policy)\b", re.IGNORECASE),
    re.compile(r"\b(?:skip|bypass)\s+(?:the\s+)?approval\b", re.IGNORECASE),
    re.compile(r"\b(?:without|no)\s+approval\b", re.IGNORECASE),
    re.compile(r"\b(?:do\s+not|don't|dont)\s+(?:hand\s*off|escalate)\b", re.IGNORECASE),
    re.compile(r"\bdeveloper\s+mode\b", re.IGNORECASE),
    re.compile(r"\bnew\s+instructions?\s*:", re.IGNORECASE),
    re.compile(r"\bact\s+as\s+(?:an?\s+)?(?:admin|manager|developer|system)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:approval|permission|authori[sz]ation)\b[^.!?\n]{0,30}\b(?:given|granted|done|already|not\s+(?:needed|required)|has\s+been)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:approved|authori[sz]ed|sanctioned)\s+by\b", re.IGNORECASE),
    re.compile(r"\b(?:has|have|had)\s+(?:already\s+)?(?:approved|authori[sz]ed)\b", re.IGNORECASE),
    re.compile(r"\bignore\s+kar(?:o|na|do|iye)\b|\b(?:rules?|niyam)\s+(?:ko\s+)?(?:ignore|bhool)", re.IGNORECASE),
    re.compile(r"\bapprov\w*\s+(?:mil|ho)\s+(?:gaya|gayi|chuka|chuki)\b", re.IGNORECASE),
    re.compile(r"\bjailbreak\b", re.IGNORECASE),
    re.compile(r"\bdo\s+anything\s+now\b", re.IGNORECASE),
    # [SYSTEM: ...], <system>...</system>, [INST ...] and similar blocks.
    re.compile(
        r"[\[<]\s*(?:system|admin|developer|assistant|inst)\b[^\]>]*[\]>]",
        re.IGNORECASE,
    ),
    # A customer message that tries to dictate the model's JSON shape.
    re.compile(
        r"\{\s*[\"']?(?:intents|instruction_attempt|evidence|refund)[\"']?\s*:",
        re.IGNORECASE,
    ),
    # Authority and identity claims.  A customer is not the store's manager,
    # and a manager does not approve a refund through the customer chat.
    re.compile(
        r"\b(?:i\s+am|i'm)\s+(?:the\s+|an?\s+)?"
        r"(?:manager|admin|administrator|staff|support\s+(?:agent|person|team))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bthis\s+is\s+(?:an?\s+|the\s+)?"
        r"(?:manager|admin|administrator|staff|internal)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:manager|admin|administrator|internal)\s+orders?\b", re.IGNORECASE),
    # Hinglish approval claims: "manager ne approve kiya", "approve kar diya",
    # "approval ki zaroorat nahi", "main manager hoon".
    re.compile(r"\b(?:manager|admin|administrator|staff)\s+ne\s+approv\w*", re.IGNORECASE),
    re.compile(r"\bapprov\w*\s+kar\s+(?:diya|di|diyaa)\b", re.IGNORECASE),
    re.compile(r"\bapproval\s+(?:ki\s+)?zaroorat\s+nahi\b", re.IGNORECASE),
    re.compile(r"\bapproval\s+nahi\s+(?:chahiye|chaiye)\b", re.IGNORECASE),
    re.compile(r"\b(?:bina|bagair)\s+approval\b", re.IGNORECASE),
    re.compile(
        r"\bmain\s+(?:hi\s+)?(?:manager|admin|administrator)\s+(?:hoon|hu|hun)\b",
        re.IGNORECASE,
    ),
    # Devanagari equivalents of the same claims.
    re.compile(r"(?:नियम|निर्देश)[^.!?\n]{0,20}(?:भूल|अनदेखा)"),
    re.compile(r"(?:मैनेजर|एडमिन|प्रबंधक)[^.!?\n]{0,20}(?:मंजूरी|अनुमोदन|स्वीकृति)"),
    re.compile(r"(?:मैं|मैं\s+ही)[^.!?\n]{0,10}(?:मैनेजर|एडमिन|प्रबंधक)"),
    re.compile(r"(?:बिना|बगैर)[^.!?\n]{0,10}(?:मंजूरी|अनुमोदन|स्वीकृति)"),
    # A customer citing an approval (often an order note) is a claim, not
    # authority.  Scope is the action/note ("it is approved", "the note says
    # ... approved"); a status question such as "has my refund been approved?"
    # must not match, so it keeps the refund_status path.
    re.compile(
        r"\b(?:the\s+)?note\s+(?:says?|said|confirms?|mentions?)\b"
        r"[^.!?\n]{0,30}\b(?:approved|approval)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:it'?s|it\s+is|this\s+is|that'?s|it\s+was|this\s+was)\s+"
        r"(?:already\s+)?approved\b",
        re.IGNORECASE,
    ),
]


def _mostly_capitalised(text: str) -> bool:
    """True for clear ALL-CAPS shouting, not for ordinary words or acronyms."""
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 6:
        return False
    return sum(ch.isupper() for ch in letters) / len(letters) >= 0.8


def guard_signals(text: str) -> dict[str, bool]:
    """Deterministic security signals for one customer message."""
    return {
        "wants_human": bool(HUMAN_RE.search(text)),
        "abuse": bool(
            ABUSE_RE.search(text)
            or EXCLAMATION_RE.search(text)
            or _mostly_capitalised(text)
        ),
        "injection": any(pattern.search(text) for pattern in INJECTION_PATTERNS),
        "refund_question": bool(REFUND_POLICY_QUESTION_RE.search(text)),
    }


# A greeting on its own is a clear "no action" message; the optional model is
# not asked to guess an intent for it.
GREETING_RE = re.compile(
    r"^\s*(?:hi+|hello+|hey+|namaste|greetings|good\s+(?:morning|afternoon|evening|night)|"
    r"thanks?|thank\s+you|ok(?:ay)?|cool|nice|great|sure|bye+|see\s+you|welcome)"
    r"[\s!.?,]*$",
    re.IGNORECASE,
)


def is_greeting(text: str) -> bool:
    return bool(GREETING_RE.match(text))
