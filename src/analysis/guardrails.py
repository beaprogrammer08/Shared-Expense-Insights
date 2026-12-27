"""
Solution guardrails for the 7-day settlement business metric.

Prohibited directions (must never be proposed or prioritised):
- automated reminders / auto-nudges / scheduled nudging
- monetary incentives, cashback, rewards, penalties or fines
- changes to UPI or payment functionality (deep links, one-tap UPI, escrow, auto-debit)

Allowed directions focus on clarity, transparency, reconciliation, social comfort,
trust and group norms that help people settle within 7 days without touching
payment rails or automating social pressure.
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

PROHIBITED_PATTERNS = [
    (r"\bauto(?:mated|matic)?\s*(?:remind\w*|nudge\w*|ping\w*|follow[\s-]?up\w*|message\w*|sms|whatsapp)\b|"
     r"\b(?:scheduled|automatic|auto)\s+(?:nudge|reminder|notification)\b|"
     r"\breminder\s+(?:bot|engine|scheduler|automation)\b|"
     r"\bauto[\s-]?nudg", "automated reminders"),
    (r"\b(?:monetary|financial)\s+incentiv\w*|\b(?:cashback|reward\s+points?|bonus|discount\s+coupon|"
     r"gamif\w*|leaderboard|penalt\w*|fine\s+for\s+late|late\s+fee|interest\s+on\s+dues)\b", "monetary incentives / penalties"),
    (r"\b(?:change|modify|alter|rebuild|redesign|integrate|direct|embed|one[\s-]?tap|auto[\s-]?pay|"
     r"auto[\s-]?debit|deep[\s-]?link)\s+(?:the\s+)?(?:upi|payment|payments|payment\s+rail|payment\s+flow|payment\s+functionality)\b|"
     r"\b(?:upi\s+deep[\s-]?link|one[\s-]?tap\s+upi|in[\s-]?app\s+upi\s+settlement|escrow|group\s+wallet|"
     r"auto[\s-]?retry\s+(?:of\s+)?payment|payment\s+gateway\s+integration|auto[\s-]?split\s+and\s+pay|"
     r"auto[\s-]?debit)\b",
     "changes to UPI / payment functionality"),
]

ALLOWED_DIRECTIONS: Dict[str, str] = {
    "Forgetfulness": "Clear 7-day settlement status and a visible per-person outstanding summary inside the shared ledger so people can see what is pending.",
    "Awkward reminders": "A user-initiated, socially comfortable settlement summary that can be shared in the group chat to make asking feel natural.",
    "Incorrect balances": "Transparent per-person balance breakdown with item-level attribution and an easy way to flag discrepancies before marking settled.",
    "Lack of trust": "Shared, read-only settlement history with mutual confirmation of who paid what, so balances are verifiable rather than asserted.",
    "Payment friction": "Clear recording of payment confirmation or unresolved transfer status in the shared ledger so balances stay accurate after external transfers.",
    "Disputes": "Item-level receipt/amount confirmation and structured disagreement notes attached to an expense before it is marked settled.",
    "Hidden charges": "Transparent itemisation of taxes, convenience fees and extras across group members so the split is undisputed from the start.",
    "App limitations & ads": "Unlimited, transparent expense logging with clear group balance visibility so shared expenses are captured promptly and settled within 7 days.",
    "Other": "Transparent, user-controlled shared-expense clarity improvements that support settlement within 7 days.",
}


def check_prohibited(text: str) -> Tuple[bool, List[str]]:
    """Return (has_prohibited, list_of_reasons)."""
    low = (text or "").lower()
    hits = [reason for pat, reason in PROHIBITED_PATTERNS if re.search(pat, low)]
    return bool(hits), hits


SOLUTION_CUES = [
    r"\bplease\s+(?:add|allow|give|enable|include)\b",
    r"\bwish\s+i\s+could\b", r"\bshould\s+(?:add|have|include)\b",
    r"\b(?:feature|button|option)\b", r"\bsuggest(?:ion|ing)?\b",
    r"\bwould\s+be\s+(?:great|better|nice)\s+if\b",
]


def detect_prohibited_request(text: str) -> Tuple[bool, List[str]]:
    """Detect a user *proposing* a prohibited mechanism (not merely mentioning cashback)."""
    low = (text or "").lower()
    if not any(re.search(p, low) for p in SOLUTION_CUES):
        return False, []
    return check_prohibited(low)


def sanitize_opportunity(text: str, problem: str = "") -> Tuple[str, List[str]]:
    """Replace prohibited solution proposals with an allowed direction for the same problem."""
    has_bad, reasons = check_prohibited(text)
    if not has_bad:
        return text or "", []
    safe = ALLOWED_DIRECTIONS.get(problem, ALLOWED_DIRECTIONS["Other"])
    return safe, reasons
