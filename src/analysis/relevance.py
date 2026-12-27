"""
Strict relevance gating and 7-day settlement outcome detection.

Purpose: prevent generic payment/app complaints (UPI failures, cashback, refunds,
login bugs, offers) from being misclassified as shared-expense problems, and to
separate successful settlements from delayed ones for the 7-day business metric.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Tuple

# App-business complaints (monetisation, limits, ads) that are not settlement friction
# even when they mention "split" / "expenses" / "trip".
APP_BUSINESS = [
    r"\b(?:subscription|subscrib\w*|paywall|premium\s+(?:price|plan|membership|version)|"
    r"pro\s+version|too\s+expensive|expansive|greed|predatory|asking\s+for\s+money|"
    r"charge\s+for\s+(?:using|basic)|ads?\s+for\s+premium|bombarded\s+with\s+ads|"
    r"unskiplable\s+ad|push\s+notifications?\s+that\s+wouldn'?t\s+stop)\b",
    r"\b(?:daily|monthly|free\s+tier|free\s+version|entry|expenses?|transaction|add)\s+limit\w*|"
    r"limit\w*\s+(?:on|to|the|everything|number\s+of|of\s+adding)|reached\s+the\s+limit|rate\s+limit\w*|"
    r"waiting\s+(?:time|period)\s+(?:to|after|until)|wait\s+\d+\s+seconds?|"
    r"can'?t\s+(?:even\s+)?add\s+(?:more\s+than\s+\d+|a\s+single)|"
    r"(?:only|max(?:imum)?)\s+\d+\s+(?:expenses?|entries?|transactions?)\s+per\s+(?:day|month)\b",
]

# High-precision signals that the text is about money shared between >= 2 people.
GROUP_CONTEXT = [
    r"\bsplit(?:ting|wise)?\b", r"\bsplit\s+(?:the\s+)?(?:bill|bills|expense|expenses|cost|costs|rent|money|payment)\b",
    r"\bshared\s+(?:expense|expenses|bill|bills|cost|costs|money|rent|room|flat|trip|wallet|fund|kitty|account)\b",
    r"\b(?:roommate|room-mate|flatmate|flat-mate|roomie|house-mate|housemate|pg\s+mate)s?\b",
    r"\b(?:who\s+owes|who\s+paid|owes?\s+me|owe\s+him|owe\s+her|owed\s+(?:to\s+)?(?:me|him|her|us|them))\b",
    r"\b(?:settle\s+up|settling\s+up|settlement|settled\s+(?:with|between|among))\b",
    r"\b(?:reimburse|reimbursement|pay\s+(?:me|him|her|them)\s+back|paid\s+(?:me|him|her|them)\s+back|money\s+back)\b",
    r"\b(?:group\s+(?:expense|expenses|bill|bills|payment|payments|trip|fund|dues)|trip\s+(?:expenses|fund|kitty|dues)|common\s+expenses|house\s+expenses)\b",
    r"\b(?:each\s+(?:one|person|of\s+us)|per\s+person|per\s+head|divided\s+(?:by|among|between)|share\s+of\s+the\s+bill)\b",
    r"\b(?:splitwise|settle\s+up\s+app|group\s+split)\b",
    r"\b(?:dues?\s+from|pending\s+(?:from|amount|balance)\s+(?:friend|roommate|flatmate|them|him|her))\b",
    r"\b(?:trip\s+friends|friends\s+trip|college\s+group|office\s+team\s+lunch)\b",
    # Hinglish / Indian-language transliterations common in YouTube & Reddit
    r"\b(?:hisaab|hisab|hisāb|udhaar|udhar|baaki|bakaya|paise|paisa|rupaye|"
    r"dost|doston|roommate|flatmate|group\s+me|logon\s+ka|lapata|atak\s+gaya|latak)\b",
]

# Generic payment / app complaints that must NOT count as shared-expense problems
# unless strong group/shared context is also present.
GENERIC_PAYMENT = [
    r"\b(?:upi|payment|transaction)\s+(?:failed|declined|bounced|rejected|stuck|pending)\b",
    r"\b(?:money|amount|rs\.?\s*\d+|₹\s*\d+)\s+(?:debited|deducted|not\s+credited|not\s+received|missing)\b",
    r"\brefund\b", r"\bcashback\b", r"\breward\s+points?\b", r"\boffer\b", r"\bcoupon\b",
    r"\b(?:otp|login|log\s*in|sign\s*in|kyc|account\s+blocked|account\s+frozen|bank\s+server|server\s+down|gateway\s+down)\b",
    r"\b(?:app\s+crash|crashing|not\s+opening|won'?t\s+open|force\s+close|bug|glitch|ads?|advertisements?|update\s+broke)\b",
    r"\b(?:customer\s+(?:care|support)|helpline|complaint\s+against\s+bank|grievance)\b",
    r"\b(?:daily\s+limit|upi\s+limit|transaction\s+limit|per\s+transaction\s+limit)\b",
    r"\b(?:recharge|mobile\s+bill|electricity\s+bill|broadband\s+bill|dth|gas\s+booking|flight\s+booking\s+failure)\b",
    r"\b(?:wrong\s+pin|incorrect\s+pin|forgot\s+pin|biometric|fingerprint)\b",
    # Political / news "split" and non-expense contexts (YouTube search noise)
    r"\b(?:india\s+bloc|delimitation\s+bill|congress(?:-rjd)?|rjd|bjp|rahul\s+gandhi|nitish\s+kumar|"
    r"lok\s+sabha|constitution\s+amendment|alliance|election|politics|political)\b",
    # App monetisation / subscription complaints (even on Splitwise)
    r"\b(?:subscription|subscrib\w*|paywall|premium\s+(?:price|plan|membership|version)|too\s+expensive|"
    r"expansive|app\s+(?:keeps?|keep)\s+asking\s+for\s+money|charge\s+for\s+using|ads?\s+for\s+premium|"
    r"daily\s+(?:entry|expense|transaction|add)\s+limit|limit\w*\s+(?:on|to|the)\s+(?:number\s+of\s+)?"
    r"(?:daily\s+)?(?:entr\w*|expens\w*|transaction\w*|add\w*)|rate\s+limit\w*|"
    r"unskiplable\s+ad|waiting\s+(?:time|period)\s+(?:to|after|until)|"
    r"(?:corporate\s+greed|predatory\s+(?:practice|behaviour|behavior))|"
    r"bombarded\s+with\s+ads|push\s+notifications?\s+that\s+wouldn'?t\s+stop)\b",
]

# Survey is designed specifically for shared-expense research.
SURVEY_SOURCES = {"google_form"}

WITHIN_7D = [
    r"\b(?:fully\s+)?settled\s+(?:in|within)\s+(?:0|1|2|3|4|5|6|7|immediately|same\s+day|a\s+few\s+days|2[–-]7|1[–-]7)\b",
    r"\bsettled\s+(?:within\s+)?7\s+days\b", r"\bpaid\s+back\s+(?:in|within)\s+\d+\s+days\b",
    r"\bsettled\s+(?:immediately|same\s+day|quickly|on\s+time)\b",
    r"\bsettled\s+[^.]{0,50}\bthe\s+same\s+(?:evening|day|week)\b",
    r"\b(?:paid|settled|cleared)\s+(?:it\s+)?right\s+away\b",
    r"\b[1-7]\s+days?\b.{0,40}\bsettled\b",
    r"\b(?:fully\s+)?settled\s+(?:in|within)\s+\d+\s+hours?\b",
    r"\bsettled\s+in\s+real\s+life\b",  # survey Q10: settled outside app, timing unknown but treated as success signal only when no pending
]

DELAYED = [
    r"\bnot\s+settled\b", r"\bstill\s+(?:owes?|pending|unpaid|due|shows\s+pending)\b",
    r"\b(?:weeks?|months?|years?)\s+(?:later|to\s+settle|pending|unpaid|passed)\b",
    r"\b[1-9]\s+weeks?\s+of\s+(?:math|chasing|follow[\s-]?ups?)\b",
    r"\b(?:hisaab|hisab)\s+(?:atak|latak|pakka|pending)\b",
    r"\bsettled\s+(?:after|in)\s+(?:8|9|1[0-9]|[2-9][0-9])\s+days\b",
    r"\b(?:delay|delayed|delaying|late\s+payment|overdue|pending\s+payment|never\s+paid|ghosted|defaulted)\b",
    r"\bwaiting\s+to\s+(?:settle|pay|adjust|club)\b",
    r"\b(?:i'?m\s+waiting|still\s+waiting|will\s+pay\s+later|we'?ll\s+settle\s+later)\b",
    r"\b(?:forgot\s+to\s+pay|kept\s+forgetting|buried)\b",
    r"\b(?:awkward\s+to\s+ask|hesitant\s+to\s+remind|scared\s+to\s+ask)\b",
]


def _hits(text: str, patterns) -> list:
    return [p for p in patterns if re.search(p, text, re.I)]


def check_relevance(text: str, source: str = "", title: str = "") -> Tuple[bool, str, Dict[str, Any]]:
    """Return (relevant, reason, details)."""
    full = f"{title or ''}\n{text or ''}"
    low = full.lower().strip()
    if not low:
        return False, "Empty record", {"group_hits": [], "generic_hits": [], "ambiguous": False}

    group_hits = _hits(low, GROUP_CONTEXT)
    generic_hits = _hits(low, GENERIC_PAYMENT)
    app_hits = _hits(low, APP_BUSINESS)

    # App monetisation / daily-entry-limit complaints are out of scope for
    # shared-expense settlement friction, even on a bill-splitting app.
    if app_hits and not any(p in low for p in (
        "owes", "owed", "pending from", "not settled", "settle up", "pay me back",
        "paid back", "forgot to pay", "remind", "still due", "hisaab atak",
    )):
        return False, "App subscription/ads/entry-limit complaint (not settlement friction)", {
            "group_hits": group_hits[:5], "generic_hits": (generic_hits + app_hits)[:5], "ambiguous": False,
        }
    generic_hits = generic_hits + app_hits

    if source in SURVEY_SOURCES:
        return True, "User-consented shared-expense survey response", {
            "group_hits": group_hits, "generic_hits": generic_hits, "ambiguous": False,
        }

    if group_hits and not generic_hits:
        return True, "Shared-expense / group settlement context detected", {
            "group_hits": group_hits[:5], "generic_hits": [], "ambiguous": False,
        }
    if group_hits and generic_hits:
        # Shared context wins only if the shared-expense signal is strong (2+ independent group signals
        # or a core split/owed/settle phrase alongside the payment complaint).
        core = [p for p in group_hits if any(k in p for k in ("split", "owe", "settle", "reimburse", "shared", "roommate", "flatmate"))]
        if len(group_hits) >= 2 and core:
            return True, "Shared-expense context present alongside payment issue", {
                "group_hits": group_hits[:5], "generic_hits": generic_hits[:5], "ambiguous": False,
            }
        return False, "Generic payment/app complaint with incidental group wording", {
            "group_hits": group_hits[:5], "generic_hits": generic_hits[:5], "ambiguous": True,
        }
    if generic_hits:
        return False, "Generic payment/app complaint without shared-expense context", {
            "group_hits": [], "generic_hits": generic_hits[:5], "ambiguous": False,
        }
    return False, "No shared-expense or settlement context (ambiguous)", {
        "group_hits": [], "generic_hits": [], "ambiguous": True,
    }


def detect_settlement_outcome(text: str, stage: str = "") -> Tuple[str, str]:
    """Return (outcome, evidence) where outcome is within_7d | delayed | unknown.

    For survey responses, Q10 ("Current status of this expense for everyone involved")
    is authoritative; other questions contain normative expectations ("People should
    settle immediately") or conditional options that must not contaminate the metric.
    """
    raw = text or ""
    low = raw.lower()
    q10 = None
    for line in raw.splitlines():
        if "q10." in line.lower() or "current status of this expense" in line.lower():
            q10 = line.strip()
            break
    if q10:
        # Isolate only the Q10 answer (stop at the next question code).
        m = re.search(r"\bQ10\..*?(?=\s+Q\d{2}\.|$)", q10, re.I)
        if m:
            q10 = m.group(0)
        q = q10.lower()
        answer = q10.split("?:", 1)[-1].strip()[:180]
        if "settled in real life" in q and "still shows pending" in q:
            return "unknown", "Settled offline but still shows pending in the app; 7-day timing not stated"
        if "fully settled after 7 days" in q:
            return "delayed", answer
        if re.search(r"fully\s+settled\s+(?:in|within)\s+(?:[0-7]\b|2[–-]7|1[–-]7|a\s+few\s+days|immediately|same\s+day|\d+\s+hours)", q) or \
           re.search(r"settled\s+(?:in|within)\s+7\s+days", q):
            return "within_7d", answer
        if any(term in q for term in ("partially settled", "not settled",
                                      "still owe", "still shows pending", "pending", "delay", "weeks", "months")):
            return "delayed", answer
        return "unknown", "Survey status does not state 7-day settlement timing"

    # Strip normative / conditional sentences before general detection
    filtered = "\n".join(line for line in raw.splitlines()
                         if not re.search(r"people\s+should\s+settle|when\s+do\s+you\s+think|if\s+not\s+fully\s+settled|"
                                          r"main\s+reason\?|should\s+settle", line, re.I))
    low = filtered.lower()
    d_hits = _hits(low, DELAYED)
    w_hits = _hits(low, WITHIN_7D)

    if "settled in real life" in low and "still shows pending" in low:
        return "unknown", "Settled offline but still shows pending in the app; 7-day timing not stated"
    if d_hits and not w_hits:
        return "delayed", f"Delayed/open settlement signals: {', '.join(d_hits[:2])}"
    if w_hits and not d_hits:
        return "within_7d", f"Successful/quick settlement signals: {', '.join(w_hits[:2])}"
    if d_hits and w_hits:
        if re.search(r"settled\s+(?:in|within)\s+(?:[1-7]|a\s+few)", low):
            return "within_7d", "Explicit settlement within 7 days despite other wording"
        return "delayed", "Mixed signals with explicit delay/open status"
    if stage in ("Completed", "Marked settled"):
        return "unknown", "Stage indicates settled, but 7-day timing not stated"
    return "unknown", "No explicit 7-day settlement timing or delay signal"
