"""
Deterministic keyword-based fallback analyzer (offline prototype mode).

Used ONLY when OpenAI API is unavailable or returns an error, so the local
prototype still demonstrates classifications, insights, and evidence extraction.
When a valid OPENAI_API_KEY is configured, the OpenAI engine always takes priority.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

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
        "Forgetfulness": ["forgot", "forget", "slipped my mind", "missed", "remember later", "forgot to pay"],
        "Awkward reminders": ["awkward", "embarrassing", " hesitate", "hesitate", "don't want to ask", "shy", "uncomfortable", "reminding feels", "guilt"],
        "Lack of trust": ["trust", "doubt", "suspicious", "dishonest", "not returning", "ghosting", "avoiding"],
        "Incorrect balances": ["wrong amount", "incorrect", "calculate", "calculation", "miscalculat", "math", "balance mismatch", "extra", "less"],
        "Payment friction": ["upi failed", "transaction failed", "pending", "bounced", "failed", "unable to pay", "bank", "limit", "qr", "declined"],
        "Disputes": ["argued", "argument", "dispute", "fight", "disagree", "confused about", "who paid", "receipt"],
        "Hidden charges": ["hidden", "extra charge", "service fee", "convenience fee", "gst"],
    },
}

RELEVANCE_TERMS = [
    "split", "expense", "settle", "owed", "owe", "dues", "due", "money back", "paid back",
    "reimburse", "bill", "upi", "splitwise", "gpay", "phonepe", "rent", "balanced", "balance",
    "remind", "payer", "trip fund", "collect money", "shared", "roommate", "flatmate",
]


def _detect(text_l: str, mapping: Dict[str, List[str]]) -> List[str]:
    out = []
    for label, terms in mapping.items():
        if any(term in text_l for term in terms):
            out.append(label)
    return out


def analyze_rule_based(text: str, meta: Dict[str, Any], reason: str = "") -> Dict[str, Any]:
    full = f"{meta.get('title', '')} {text or ''}"
    low = full.lower()
    relevant = any(t in low for t in RELEVANCE_TERMS)

    group_types = _detect(low, KEYWORDS["group_type"])
    expense_types = _detect(low, KEYWORDS["expense_type"])
    methods = _detect(low, KEYWORDS["settlement_method"])
    roles = _detect(low, KEYWORDS["user_role"])
    problems = _detect(low, KEYWORDS["problems"])

    if "settled" in low or "paid back" in low or "cleared" in low or "completed" in low:
        stage = "Completed"
    elif "marked as settled" in low or "marked settled" in low:
        stage = "Marked settled"
    elif "initiated" in low or "sent money" in low or "transferred" in low:
        stage = "Initiated"
    elif "promised" in low or "will pay" in low or "tomorrow" in low or "next week" in low:
        stage = "Promised"
    elif "remind" in low or "request" in low or "ask" in low or "due" in low:
        stage = "Requested"
    elif "added" in low or "split" in low:
        stage = "Added"
    else:
        stage = "Unknown"

    if "failed" in low or "pending" in low or "owed" in low or "frustrat" in low or "annoy" in low or "1 star" in low or "2 star" in low:
        sentiment = "negative"
    elif "settled" in low or "easy" in low or "smooth" in low or "great" in low or "5 star" in low or "love" in low:
        sentiment = "positive"
    else:
        sentiment = "neutral"

    # Pull first meaningful sentence as evidence quote
    sentences = re.split(r"(?<=[.!?])\s+|\n", (text or "").strip())
    quote = next((s.strip()[:280] for s in sentences if len(s.strip()) > 25), (text or "")[:280])

    delay_causes = []
    if "Forgetfulness" in problems:
        delay_causes.append("people forgot to pay")
    if "Awkward reminders" in problems:
        delay_causes.append("reluctance to send awkward reminders")
    if "Payment friction" in problems:
        delay_causes.append("UPI/payment failure or friction")
    if "Incorrect balances" in problems:
        delay_causes.append("unclear or incorrect balance calculations")
    if "Lack of trust" in problems:
        delay_causes.append("trust/avoidance issues")
    if "Disputes" in problems:
        delay_causes.append("disagreement over who paid what")

    opportunity = ""
    if relevant:
        if "Awkward reminders" in problems or "Forgetfulness" in problems:
            opportunity = "Automated, socially comfortable nudges with UPI deep-link settlement and due-date tracking"
        elif "Payment friction" in problems:
            opportunity = "One-tap UPI settlement with automatic retry/failure recovery and payment status confirmation"
        elif "Incorrect balances" in problems or "Disputes" in problems:
            opportunity = "Auto-reconciled shared ledger with receipt/bill OCR and transparent per-person breakdown"
        elif "Lack of trust" in problems:
            opportunity = "Escrow-style trip/group wallet or verified settlement commitments with gentle accountability"
        else:
            opportunity = "Shared expense tracker tailored to Indian group settlement habits (UPI-first, WhatsApp-friendly)"

    return {
        "relevant": relevant,
        "relevance_reason": "Local rule-based classification" + (f" ({reason})" if reason else ""),
        "language": "en",
        "analysis_mode": "rule_based",
        "group_type": group_types,
        "expense_type": expense_types,
        "settlement_stage": stage,
        "settlement_method": methods,
        "user_role": roles,
        "problems": problems,
        "what_happened": quote if relevant else "",
        "what_user_expected": "Expenses to be tracked and settled smoothly" if relevant else "",
        "what_actually_happened": "Settlement friction or delay reported" if (relevant and problems) else "",
        "why_settlement_delayed": "; ".join(delay_causes),
        "workaround_used": "WhatsApp reminders / manual tracking / Splitwise" if relevant else "",
        "product_opportunity": opportunity,
        "india_context_notes": "UPI-first settlement context (GPay/PhonePe); informal group reminders" if relevant else "",
        "sentiment": sentiment,
        "confidence": 0.55 if relevant else 0.2,
        "evidence_quote": quote,
    }
