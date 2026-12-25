"""
OpenAI analysis engine.

For each new record, produces a structured JSON analysis:
- classifications (group type, expense type, settlement stage, method, user role)
- problems
- extracted fields (what happened/expected/actual/delay/workaround/opportunity)
- evidence quote + confidence
- relevance flag (so we can filter noise)

The prompt is designed for India shared-expense / delayed settlement context.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List

from openai import OpenAI

from ..config import OPENAI_API_KEY, OPENAI_MODEL
from ..db import get_db, Record, mark_analyzed
from .rule_based import analyze_rule_based


SYSTEM_PROMPT = """You are a research analyst studying shared expenses and delayed settlements in India.
Analyze the given user-generated record (survey response, Reddit post/comment, YouTube comment, or app review).
Return ONLY valid JSON (no markdown) matching this schema:

{
  "relevant": boolean,
  "relevance_reason": string,
  "language": string,
  "group_type": ["Friends"|"Flatmates"|"Couples"|"Colleagues"|"Family"|"Travel"|"Other"],
  "expense_type": ["Rent"|"Food"|"Groceries"|"Travel"|"Utilities"|"Shopping"|"Entertainment"|"Other"],
  "settlement_stage": "Added"|"Requested"|"Promised"|"Initiated"|"Completed"|"Marked settled"|"Unknown",
  "settlement_method": ["UPI"|"Cash"|"In-app"|"Bank transfer"|"Card"|"Other"|"Unknown"],
  "user_role": ["Frequent payer"|"Delayed payer"|"Reminder sender"|"Balance tracker"|"Other"|"Unknown"],
  "problems": ["Forgetfulness"|"Awkward reminders"|"Lack of trust"|"Incorrect balances"|"Payment friction"|"Disputes"|"Hidden charges"|"Other"],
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

Rules:
- If record is not about shared expenses / money owed / splitting / settlements, set relevant=false and keep other fields minimal but valid.
- Use India context when applicable (UPI, WhatsApp reminders, Splitwise, GPay/PhonePe, rent splits, trips).
- evidence_quote must be a short direct quote copied from the record (<= 280 chars) when relevant.
- confidence is 0 to 1.
- Do not invent facts; use "Unknown" or empty string when unclear.
"""


def _client() -> OpenAI:
    if not OPENAI_API_KEY or OPENAI_API_KEY.startswith("your_"):
        raise RuntimeError("OpenAI API key not configured; using local rule-based analysis")
    return OpenAI(api_key=OPENAI_API_KEY)


def _fallback_analysis(text: str, error: str = "") -> Dict[str, Any]:
    # Minimal safe fallback when LLM unavailable
    return {
        "relevant": False,
        "relevance_reason": "Analysis unavailable" + (f": {error}" if error else ""),
        "language": "unknown",
        "group_type": [],
        "expense_type": [],
        "settlement_stage": "Unknown",
        "settlement_method": [],
        "user_role": [],
        "problems": [],
        "what_happened": "",
        "what_user_expected": "",
        "what_actually_happened": "",
        "why_settlement_delayed": "",
        "workaround_used": "",
        "product_opportunity": "",
        "india_context_notes": "",
        "sentiment": "neutral",
        "confidence": 0.0,
        "evidence_quote": (text or "")[:200],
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
    resp = client.chat.completions.create(
        model=OPENAI_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    content = resp.choices[0].message.content or "{}"
    data = json.loads(content)
    # minimal normalization
    data.setdefault("relevant", False)
    data.setdefault("evidence_quote", (text or "")[:200])
    data.setdefault("confidence", 0.5)
    data["analysis_mode"] = "openai"
    return data


def analyze_pending(limit: int = 50) -> dict:
    processed = 0
    failed = 0
    fallback_used = 0
    errors: List[str] = []
    with get_db() as db:
        rows = (
            db.query(Record)
            .filter(Record.analyzed == 0)
            .order_by(Record.collected_at.desc())
            .limit(limit)
            .all()
        )
        for r in rows:
            meta = {"source": r.source, "title": r.title, "url": r.source_url, "created_at": str(r.created_at_source)}
            text = r.content or r.title or ""
            try:
                analysis = analyze_text(text, meta)
                mark_analyzed(db, r.id, analysis, error="")
                processed += 1
            except Exception as e:
                err = str(e)
                if err not in errors:
                    errors.append(err)
                # Offline prototype fallback: deterministic classification so dashboard shows insights
                analysis = analyze_rule_based(text, meta, reason=err[:160])
                analysis["fallback_error"] = err[:300]
                mark_analyzed(db, r.id, analysis, error="")
                fallback_used += 1
                processed += 1
        return {
            "processed": processed,
            "failed": failed,
            "fallback_used": fallback_used,
            "errors": errors[:3],
        }
