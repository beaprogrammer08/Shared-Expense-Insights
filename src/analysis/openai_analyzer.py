"""
OpenAI-powered analysis engine (primary when OPENAI_API_KEY is configured).

Produces validated structured JSON for every record, with explicit relevance
gating, 7-day settlement outcome detection, calibrated confidence, ambiguity
handling, evidence-quote verification and solution guardrails.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from openai import OpenAI

from ..config import OPENAI_API_KEY, OPENAI_MODEL
from ..db import get_db, Record, mark_analyzed
from .guardrails import ALLOWED_DIRECTIONS, sanitize_opportunity
from .relevance import check_relevance, detect_settlement_outcome
from .rule_based import analyze_rule_based

GROUP_TYPES = {"Friends", "Flatmates", "Couples", "Colleagues", "Family", "Travel", "Other", "Unknown"}
EXPENSE_TYPES = {"Rent", "Food", "Groceries", "Travel", "Utilities", "Shopping", "Entertainment", "Other", "Unknown"}
STAGES = {"Added", "Requested", "Promised", "Initiated", "Completed", "Marked settled", "Unknown"}
METHODS = {"UPI", "Cash", "In-app", "Bank transfer", "Card", "Other", "Unknown"}
ROLES = {"Frequent payer", "Delayed payer", "Reminder sender", "Balance tracker", "Other", "Unknown"}
PROBLEMS = {"Forgetfulness", "Awkward reminders", "Lack of trust", "Incorrect balances",
            "Payment friction", "Disputes", "Hidden charges", "Other"}
OUTCOMES = {"within_7d", "delayed", "unknown"}

SYSTEM_PROMPT = """You are a senior qualitative research analyst studying shared expenses and delayed settlements in India.

THE BUSINESS METRIC: increase the share of shared expenses settled within 7 days (reduce money stuck between friends, flatmates, roommates, travel groups, couples, colleagues and family).

SCOPE / RELEVANCE (be strict):
A record is RELEVANT only if it clearly concerns money shared between TWO OR MORE PEOPLE with an expectation of splitting, tracking, owes/owed balances, reimbursement, or settlement.
Examples of RELEVANT: roommate rent/grocery splits; trip expense splitting; "friend owes me money"; Splitwise balances or "settle up"; awkward reminders; who paid first / who settled last; balances marked settled vs pending; survey answers about shared expenses.
Examples of NOT RELEVANT (set relevant=false): generic UPI/payment transaction failures, refunds, cashback/offers/reward points, login/OTP/KYC issues, app crashes/bugs/ads, bank server downtime, transaction limits, bill recharges, or complaints with no shared/group/owed-money context. Merely mentioning GPay, PhonePe or Splitwise does NOT make a record relevant.

RULES FOR AMBIGUITY AND EVIDENCE:
- Never invent or assume facts. If the record is vague, short, or lacks evidence for a field, use "Unknown" / empty list / "" and set ambiguous=true with a short ambiguity_reason.
- For ambiguous or unclear relevance, set confidence <= 0.45 and relevant=false unless group/shared context is explicit.
- confidence must be calibrated 0..1: 0.85+ for explicit survey or detailed first-person shared-expense narrative; 0.6-0.8 for clear evidence; <=0.45 for ambiguous; ~0.05 for irrelevant.
- evidence_quote MUST be a short verbatim substring (<=280 chars) copied from the record, or "" if irrelevant. Do not paraphrase it inside evidence_quote.
- settlement_outcome is "within_7d" only when the text indicates settlement within 7 days / immediately / same day / a few days / "fully settled in 2-7 days"; "delayed" when unsettled, pending, forgotten, owed for weeks/months, or explicitly settled after 7 days; otherwise "unknown". Include the short outcome_evidence.
- Distinguish successful settlements from delayed ones carefully; do not treat a complaint about an app as evidence of a delayed shared expense.

SOLUTION GUARDRAILS (mandatory):
The product_opportunity field must describe an unmet need or direction that helps people settle within 7 days WITHOUT any of these prohibited solutions:
- automated reminders, auto-nudges, scheduled pings/messages, reminder bots
- monetary incentives, cashback, rewards, gamification, penalties or late fees
- any change to UPI or payment functionality (UPI deep links, one-tap/in-app UPI settlement, escrow, group wallets, auto-debit, changing payment rails)
Allowed directions: balance clarity, transparent per-person ledgers, auto-reconciliation, receipt/item-level attribution, mutual confirmation, trust verifiability, user-initiated shareable settlement summaries, structured dispute notes. If a user explicitly asks for a prohibited solution, describe the underlying unmet need instead and do NOT propose the prohibited mechanism.

Return ONLY valid JSON matching this exact schema:
{
  "relevant": boolean,
  "relevance_reason": string,
  "relevance_confidence": number,
  "ambiguous": boolean,
  "ambiguity_reason": string,
  "language": string,
  "group_type": array of ["Friends","Flatmates","Couples","Colleagues","Family","Travel","Other"],
  "expense_type": array of ["Rent","Food","Groceries","Travel","Utilities","Shopping","Entertainment","Other"],
  "settlement_stage": "Added"|"Requested"|"Promised"|"Initiated"|"Completed"|"Marked settled"|"Unknown",
  "settlement_method": array of ["UPI","Cash","In-app","Bank transfer","Card","Other","Unknown"],
  "user_role": array of ["Frequent payer","Delayed payer","Reminder sender","Balance tracker","Other","Unknown"],
  "problems": array of ["Forgetfulness","Awkward reminders","Lack of trust","Incorrect balances","Payment friction","Disputes","Hidden charges","Other"],
  "settlement_outcome": "within_7d"|"delayed"|"unknown",
  "outcome_evidence": string,
  "what_happened": string,
  "what_user_expected": string,
  "what_actually_happened": string,
  "why_settlement_delayed": string,
  "workaround_used": string,
  "product_opportunity": string,
  "india_context_notes": string,
  "sentiment": "negative"|"neutral"|"positive",
  "confidence": number,
  "evidence_quote": string
}
"""


def _client() -> OpenAI:
    if not OPENAI_API_KEY or OPENAI_API_KEY.startswith("your_"):
        raise RuntimeError("OpenAI API key not configured")
    return OpenAI(api_key=OPENAI_API_KEY)


def _enum_list(v, allowed: set) -> List[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    return [str(x) for x in v if str(x) in allowed and str(x) != "Unknown"]


def _clean_str(v, limit: int = 1200) -> str:
    if v is None:
        return ""
    return str(v).strip()[:limit]


def validate_analysis(data: Dict[str, Any], text: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize, gate and validate an LLM JSON response."""
    if not isinstance(data, dict):
        raise ValueError("LLM response is not a JSON object")

    gate_ok, gate_reason, gate_details = check_relevance(
        text, meta.get("source", ""), meta.get("title", "")
    )
    llm_rel = bool(data.get("relevant", False))
    relevant = llm_rel and gate_ok
    if gate_ok and not llm_rel:
        # LLM is authoritative on scope when the gate found candidate shared context
        relevant = False
        gate_reason = "LLM judged out of scope: " + _clean_str(data.get("relevance_reason"), 160)
    elif not gate_ok and llm_rel:
        gate_reason = "Overridden by strict relevance gate: " + gate_reason

    stage = _clean_str(data.get("settlement_stage"), 40)
    if stage not in STAGES:
        stage = "Unknown"
    outcome = _clean_str(data.get("settlement_outcome"), 20)
    if outcome not in OUTCOMES:
        outcome = "unknown"
    # Align outcome with explicit text signals (prevents optimistic LLM misreads)
    _, text_outcome, text_ev = detect_settlement_outcome(f"{meta.get('title','')}\n{text}", stage)
    if outcome == "unknown" and text_outcome != "unknown":
        outcome, text_ev_used = text_outcome, text_ev
    else:
        text_ev_used = text_ev

    confidence = float(data.get("confidence") if isinstance(data.get("confidence"), (int, float)) else 0.5)
    confidence = max(0.0, min(1.0, confidence))
    ambiguous = bool(relevant and (data.get("ambiguous", False) or gate_details.get("ambiguous", False)))
    if not relevant:
        confidence = min(confidence, 0.2)
        ambiguous = False
    elif ambiguous:
        confidence = min(confidence, 0.45)

    quote = _clean_str(data.get("evidence_quote"), 280)
    # Verify verbatim quote; if not found, pick a verbatim sentence from the source text
    if relevant and quote and quote not in (text or ""):
        sentences = re.split(r"(?<=[.!?])\s+|\n", (text or "").strip())
        quote = next((s.strip()[:280] for s in sentences if len(s.strip()) > 25), (text or "")[:280])
        confidence = min(confidence, 0.6)
    if not relevant:
        quote = ""

    idea = _clean_str(data.get("product_opportunity"), 400)
    problems = _enum_list(data.get("problems"), PROBLEMS)
    idea, guardrail_reasons = sanitize_opportunity(idea, problems[0] if problems else "")
    if relevant and guardrail_reasons:
        idea = ALLOWED_DIRECTIONS.get(problems[0] if problems else "Other", ALLOWED_DIRECTIONS["Other"])

    return {
        "relevant": relevant,
        "relevance_reason": gate_reason or _clean_str(data.get("relevance_reason"), 300),
        "relevance_confidence": round(confidence, 2),
        "ambiguous": ambiguous,
        "ambiguity_reason": _clean_str(data.get("ambiguity_reason"), 300) if ambiguous else "",
        "language": _clean_str(data.get("language"), 20) or "en",
        "analysis_mode": "openai",
        "group_type": _enum_list(data.get("group_type"), GROUP_TYPES),
        "expense_type": _enum_list(data.get("expense_type"), EXPENSE_TYPES),
        "settlement_stage": stage if relevant else "Unknown",
        "settlement_method": _enum_list(data.get("settlement_method"), METHODS) if relevant else [],
        "user_role": _enum_list(data.get("user_role"), ROLES) if relevant else [],
        "problems": problems if relevant else [],
        "settlement_outcome": outcome if relevant else "unknown",
        "outcome_evidence": _clean_str(data.get("outcome_evidence") or text_ev_used, 240) if relevant else "",
        "what_happened": _clean_str(data.get("what_happened"), 600) if relevant else "",
        "what_user_expected": _clean_str(data.get("what_user_expected"), 400) if relevant else "",
        "what_actually_happened": _clean_str(data.get("what_actually_happened"), 600) if relevant else "",
        "why_settlement_delayed": _clean_str(data.get("why_settlement_delayed"), 400) if relevant else "",
        "workaround_used": _clean_str(data.get("workaround_used"), 400) if relevant else "",
        "product_opportunity": idea if relevant else "",
        "guardrail_applied": bool(guardrail_reasons),
        "guardrail_reasons": guardrail_reasons,
        "india_context_notes": _clean_str(data.get("india_context_notes"), 400) if relevant else "",
        "sentiment": _clean_str(data.get("sentiment"), 20) if _clean_str(data.get("sentiment"), 20) in {"negative", "neutral", "positive"} else "neutral",
        "confidence": round(confidence, 2),
        "evidence_quote": quote,
    }


def analyze_text(text: str, meta: Dict[str, Any]) -> Dict[str, Any]:
    client = _client()
    user = (
        f"Source: {meta.get('source')}\n"
        f"Title: {meta.get('title','')}\n"
        f"URL: {meta.get('url','')}\n"
        f"Created: {meta.get('created_at','')}\n\n"
        f"Record:\n{text[:12000]}"
    )
    last_err = ""
    for attempt in range(2):
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]
        if attempt == 1:
            messages.append({"role": "user", "content": "Your previous response failed schema validation. Return ONLY valid JSON with all required keys, no markdown."})
        resp = client.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        content = resp.choices[0].message.content or "{}"
        try:
            data = json.loads(content)
            return validate_analysis(data, text, meta)
        except (ValueError, TypeError) as e:
            last_err = str(e)
    raise RuntimeError(f"OpenAI structured output invalid after retry: {last_err}")


def analyze_pending(limit: int = 50, force: bool = False) -> dict:
    processed = 0
    openai_used = 0
    fallback_used = 0
    excluded_irrelevant = 0
    ambiguous_count = 0
    errors: List[str] = []
    with get_db() as db:
        q = db.query(Record)
        if not force:
            q = q.filter(Record.analyzed == 0)
        rows = q.order_by(Record.collected_at.desc()).limit(limit).all()
        for r in rows:
            meta = {"source": r.source, "title": r.title, "url": r.source_url, "created_at": str(r.created_at_source)}
            text = r.content or r.title or ""
            try:
                analysis = analyze_text(text, meta)
                openai_used += 1
                mark_analyzed(db, r.id, analysis, error="")
            except Exception as e:
                err = str(e)
                if err not in errors:
                    errors.append(err)
                analysis = analyze_rule_based(text, meta, reason=err[:160])
                analysis["fallback_error"] = err[:300]
                fallback_used += 1
                mark_analyzed(db, r.id, analysis, error="")
            processed += 1
            if analysis.get("relevant") is False:
                excluded_irrelevant += 1
            if analysis.get("ambiguous"):
                ambiguous_count += 1
        return {
            "processed": processed,
            "openai_used": openai_used,
            "fallback_used": fallback_used,
            "excluded_irrelevant": excluded_irrelevant,
            "ambiguous": ambiguous_count,
            "errors": errors[:3],
        }
