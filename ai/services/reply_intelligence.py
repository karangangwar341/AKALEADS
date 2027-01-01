from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel, Field


class ReplyClassification(BaseModel):
    category: Literal[
        "interested",
        "pricing_question",
        "information_request",
        "referral",
        "not_interested",
        "out_of_office",
        "unsubscribe",
        "complaint",
        "unknown",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    requires_human_review: bool
    suggested_next_action: str
    suggested_reply: str = ""
    deterministic_trigger: bool = False


UNSUBSCRIBE_PATTERNS = [
    r"\bunsubscribe\b",
    r"\bremove me\b",
    r"\bstop emailing\b",
    r"\bdo not contact\b",
    r"\bopt[\s-]?out\b",
    r"\bno more emails\b",
    r"\btake me off\b",
]
COMPLAINT_PATTERNS = [
    r"\bspam\b",
    r"\bharass",
    r"\breport you\b",
    r"\blegal\b",
    r"\bunsolicited\b",
    r"\bstop messaging\b",
]
OOO_PATTERNS = [r"\bout of office\b", r"\bauto[\s-]?reply\b", r"\bon vacation\b", r"\bcurrently away\b"]
INTERESTED_PATTERNS = [r"\binterested\b", r"\blet'?s talk\b", r"\bschedule a call\b", r"\bbook a call\b", r"\bsounds good\b", r"\bhappy to discuss\b"]
PRICING_PATTERNS = [r"\bprice\b", r"\bpricing\b", r"\bcost\b", r"\bquote\b", r"\bbudget\b", r"\bhow much\b"]
INFO_PATTERNS = [r"\bmore info\b", r"\bmore details\b", r"\bportfolio\b", r"\bsamples\b", r"\bcase stud", r"\bshare details\b"]
REFERRAL_PATTERNS = [r"\bspeak to\b", r"\breach out to\b", r"\bforward(ed)? this to\b", r"\bmanager handles\b"]
NOT_INTERESTED_PATTERNS = [r"\bnot interested\b", r"\bno thanks\b", r"\bno thank you\b", r"\bwe'?re all set\b", r"\balready have\b"]


def _matches(text: str, patterns: list[str]) -> bool:
    return any(re.search(pat, text, flags=re.IGNORECASE) for pat in patterns)


def classify_reply(body: str, subject: str = "") -> ReplyClassification:
    """
    Deterministic-first reply classification prioritizing opt-out & complaint recall
    as required in Part 5.8 and Part 11.3.
    """
    combined = f"{subject}\n{body}".strip()

    if _matches(combined, UNSUBSCRIBE_PATTERNS):
        return ReplyClassification(
            category="unsubscribe",
            confidence=0.99,
            requires_human_review=False,
            suggested_next_action="Suppress contact immediately and cancel all pending outbound messages.",
            suggested_reply="",
            deterministic_trigger=True,
        )
    if _matches(combined, COMPLAINT_PATTERNS):
        return ReplyClassification(
            category="complaint",
            confidence=0.97,
            requires_human_review=True,
            suggested_next_action="Suppress contact immediately and escalate to owner/admin for review.",
            suggested_reply="",
            deterministic_trigger=True,
        )
    if _matches(combined, OOO_PATTERNS):
        return ReplyClassification(
            category="out_of_office",
            confidence=0.95,
            requires_human_review=False,
            suggested_next_action="Pause follow-up until sender returns.",
            suggested_reply="",
            deterministic_trigger=True,
        )
    if _matches(combined, PRICING_PATTERNS):
        return ReplyClassification(
            category="pricing_question",
            confidence=0.90,
            requires_human_review=True,
            suggested_next_action="Escalate to human sales reviewer — autonomous pricing negotiation is disallowed.",
            suggested_reply=(
                "Thank you for your reply. Website development pricing depends on the clinic's specific pages, "
                "appointment flow, and content needs. I'd be glad to share a tailored estimate after a brief 15-minute call."
            ),
        )
    if _matches(combined, INTERESTED_PATTERNS):
        return ReplyClassification(
            category="interested",
            confidence=0.91,
            requires_human_review=True,
            suggested_next_action="Create CRM opportunity draft and confirm meeting time with the prospect.",
            suggested_reply=(
                "Thank you for getting back to us. Could we schedule a brief 15-minute call this week to walk "
                "through the specific website observations we noted for your clinic?"
            ),
        )
    if _matches(combined, INFO_PATTERNS):
        return ReplyClassification(
            category="information_request",
            confidence=0.86,
            requires_human_review=True,
            suggested_next_action="Share the reviewed website audit summary and relevant healthcare examples.",
            suggested_reply=(
                "Certainly — I can share a concise summary of the observations from your website along with "
                "a couple of relevant clinic website examples. Would you prefer that here via email?"
            ),
        )
    if _matches(combined, REFERRAL_PATTERNS):
        return ReplyClassification(
            category="referral",
            confidence=0.84,
            requires_human_review=True,
            suggested_next_action="Record referred contact and verify business email before any outreach.",
            suggested_reply="Thank you for pointing us in the right direction. We will reach out to the appropriate contact.",
        )
    if _matches(combined, NOT_INTERESTED_PATTERNS):
        return ReplyClassification(
            category="not_interested",
            confidence=0.88,
            requires_human_review=False,
            suggested_next_action="Close sequence respectfully and mark lead as lost/archived.",
            suggested_reply="Understood — thank you for letting us know. We won't follow up further on this.",
        )
    return ReplyClassification(
        category="unknown",
        confidence=0.45,
        requires_human_review=True,
        suggested_next_action="Route to human operator in Communication Hub for manual classification.",
        suggested_reply="",
    )
