"""
Deterministic fallback analyzer (used ONLY when OpenAI is unavailable or errors).

Now gated by strict shared-expense relevance, 7-day outcome detection and
solution guardrails so fallback outputs match the quality rules of the LLM path.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .guardrails import ALLOWED_DIRECTIONS, sanitize_opportunity
from .relevance import check_relevance, detect_settlement_outcome

KEYWORDS: Dict[str, List[str]] = {
    "group_type": {
        "Flatmates": ["flatmate", "flat mate", "roommate", "roomie", "rent", "pg ", "paying guest"],
        "Friends": ["friend", "friends", "group of friends", "buddies", "college group"],
        "Couples": ["girlfriend", "boyfriend", "partner", "wife", "husband", "couple", "spouse"],
        "Colleagues": ["colleague", "office", "team lunch", "coworker", "work trip"],
        "Family": ["family", "siblings", "parents", "mom", "dad", "brother", "sister"],
        "Travel": ["trip", "travel", "goa", "manali", "ladakh", "hotel", "flight", "trip split", "backpack"],
    },
    "expense_type": {
        "Rent": ["rent", "deposit", "lease", "flat", "pg"],
        "Food": ["food", "restaurant", "dinner", "lunch", "cafe", "swiggy", "zomato", "ubereats"],
        "Groceries": ["grocery", "groceries", "vegetables", "milk", "supermarket", "bigbasket"],
        "Travel": ["trip", "hotel", "flight", "train", "taxi", "uber", "ola", "petrol", "fuel", "toll"],
        "Utilities": ["electricity", "water bill", "wifi", "internet", "gas", "maintenance", "broadband"],
        "Shopping": ["shopping", "amazon", "flipkart", "gifts"],
        "Entertainment": ["movie", "concert", "game", "netflix", "party", "drinks", "bar"],
    },
    "settlement_method": {
        "UPI": ["upi", "gpay", "google pay", "phonepe", "paytm", "cred", "bhimbharosa", "bhim", "scan", "qr"],
        "Cash": ["cash", "notes", "currency"],
        "In-app": ["splitwise", "in-app", "app", "settle up", "splitwise balance"],
        "Bank transfer": ["bank transfer", "neft", "imps", "rtgs", "account transfer"],
        "Card": ["credit card", "debit card", "card"],
    },
    "user_role": {
        "Frequent payer": ["i paid", "i covered", "i booked", "i fronted", "i paid for", "paid everyone"],
        "Delayed payer": ["haven't paid", "still owe", "pending from", "not paid", "delay", "late", "bounced", "defaulted"],
        "Reminder sender": ["remind", "reminder", "nudge", "follow up", "chasing", "ask for money"],
        "Balance tracker": ["balance", "track", "splitwise", "ledger", "excel", "sheet", "who owes"],
    },
    "problems": {
        "App limitations & ads": ["paywall", "subscription", "daily limit", "entry limit", "ads", "limited free", "rate limit", "asking for money"],
        "Forgetfulness": ["forgot", "forget", "slipped my mind", "missed", "remember later", "forgot to pay", "it got buried",
                          "waiting to adjust", "settle later", "didn’t follow up", "didn't follow up", "follow up"],
        "Awkward reminders": ["awkward", "embarrassing", "hesitate", "don't want to ask", "shy", "uncomfortable", "reminding feels", "guilt", "akward"],
        "Lack of trust": ["trust", "doubt", "suspicious", "dishonest", "not returning", "ghosting", "avoiding"],
        "Incorrect balances": ["wrong amount", "incorrect", "calculate", "calculation", "miscalculat", "math", "balance mismatch", "wrong balance", "shows pending", "lose track"],
        "Payment friction": ["upi failed", "transaction failed", "payment pending", "bounced", "failed", "unable to pay", "declined", "hisaab atak", "atak gaya"],
        "Disputes": ["argued", "argument", "dispute", "fight", "disagree", "confused about", "who paid what"],
        "Hidden charges": ["hidden", "extra charge", "service fee", "convenience fee", "gst"],
    },
}


def _detect(text_l: str, mapping: Dict[str, List[str]]) -> List[str]:
    return [label for label, terms in mapping.items() if any(term in text_l for term in terms)]


def analyze_rule_based(text: str, meta: Dict[str, Any], reason: str = "") -> Dict[str, Any]:
    full = f"{meta.get('title', '')} {text or ''}"
    low = full.lower()
    relevant, rel_reason, rel_details = check_relevance(text, meta.get("source", ""), meta.get("title", ""))

    group_types = _detect(low, KEYWORDS["group_type"]) if relevant else []
    expense_types = _detect(low, KEYWORDS["expense_type"]) if relevant else []
    methods = _detect(low, KEYWORDS["settlement_method"]) if relevant else []
    roles = _detect(low, KEYWORDS["user_role"]) if relevant else []
    problems = _detect(low, KEYWORDS["problems"]) if relevant else (
        ["App limitations & ads"] if "App subscription/ads/entry-limit complaint" in rel_reason else []
    )

    stage = "Unknown"
    if relevant:
        if "marked as settled" in low or "marked settled" in low:
            stage = "Marked settled"
        elif "settled" in low or "paid back" in low or "cleared" in low or "completed" in low:
            stage = "Completed"
        elif "initiated" in low or "sent money" in low or "transferred" in low:
            stage = "Initiated"
        elif "promised" in low or "will pay" in low or "tomorrow" in low or "next week" in low:
            stage = "Promised"
        elif "remind" in low or "request" in low or "ask" in low or "due" in low:
            stage = "Requested"
        elif "added" in low or "split" in low:
            stage = "Added"

    outcome, outcome_ev = detect_settlement_outcome(full, stage) if relevant else ("unknown", "")

    if not relevant:
        sentiment = "neutral"
    elif "failed" in low or "pending" in low or "owed" in low or "frustrat" in low or "annoy" in low or "1 star" in low or "2 star" in low:
        sentiment = "negative"
    elif "settled" in low or "easy" in low or "smooth" in low or "great" in low or "5 star" in low or "love" in low:
        sentiment = "positive"
    else:
        sentiment = "neutral"

    sentences = re.split(r"(?<=[.!?])\s+|\n", (text or "").strip())
    quote = next((s.strip()[:280] for s in sentences if len(s.strip()) > 25), (text or "")[:280])

    delay_causes = []
    if relevant:
        if "Forgetfulness" in problems:
            delay_causes.append("people forgot to pay")
        if "Awkward reminders" in problems:
            delay_causes.append("reluctance to send awkward reminders")
        if "Payment friction" in problems:
            delay_causes.append("payment failure or friction recorded against the shared balance")
        if "Incorrect balances" in problems:
            delay_causes.append("unclear or incorrect balance calculations")
        if "Lack of trust" in problems:
            delay_causes.append("trust/avoidance issues")
        if "Disputes" in problems:
            delay_causes.append("disagreement over who paid what")

    opportunity = ""
    guardrail_reasons: List[str] = []
    if relevant:
        primary = problems[0] if problems else "Other"
        raw_idea = ALLOWED_DIRECTIONS.get(primary, ALLOWED_DIRECTIONS["Other"])
        opportunity, guardrail_reasons = sanitize_opportunity(raw_idea, primary)

    ambiguous = bool(relevant and (rel_details.get("ambiguous", False) or (not problems and stage == "Unknown")))
    confidence = 0.0 if not relevant else (0.42 if ambiguous else (0.78 if meta.get("source") == "google_form" else 0.62))

    return {
        "relevant": relevant,
        "relevance_reason": rel_reason + (f" | fallback: {reason[:120]}" if reason else ""),
        "relevance_confidence": confidence,
        "ambiguous": ambiguous,
        "ambiguity_reason": "Insufficient or conflicting shared-expense evidence" if ambiguous else "",
        "language": "en",
        "analysis_mode": "rule_based_fallback",
        "group_type": group_types,
        "expense_type": expense_types,
        "settlement_stage": stage,
        "settlement_method": methods,
        "user_role": roles,
        "problems": problems,
        "settlement_outcome": outcome,
        "outcome_evidence": outcome_ev,
        "what_happened": quote if relevant else "",
        "what_user_expected": "Shared expenses tracked and settled within 7 days" if relevant else "",
        "what_actually_happened": ("Settlement completed within 7 days" if outcome == "within_7d" else
                                   "Settlement delayed or still open" if outcome == "delayed" else
                                   "Settlement friction reported" if (relevant and problems) else "") if relevant else "",
        "why_settlement_delayed": "; ".join(delay_causes) if outcome == "delayed" or delay_causes else "",
        "workaround_used": "WhatsApp/group chat reminders or manual tracking" if relevant and problems else "",
        "product_opportunity": opportunity,
        "guardrail_applied": bool(guardrail_reasons),
        "guardrail_reasons": guardrail_reasons,
        "india_context_notes": "UPI-first settlement context (GPay/PhonePe); informal group reminders" if relevant else "",
        "sentiment": sentiment,
        "confidence": round(confidence, 2),
        "evidence_quote": quote if relevant else "",
    }
