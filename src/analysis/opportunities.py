"""
Opportunity prioritisation tied to the 7-day settlement business metric.

Business metric: % of relevant shared expenses settled within 7 days
(secondary: time-to-settle for those that miss the 7-day window).

Priority score combines:
  40% frequency (evidence volume for the problem)
  30% 7-day delay lift (how strongly the problem co-occurs with delayed/open outcomes
      relative to the baseline delay rate among relevant records)
  15% recency (recent evidence)
  15% source coverage (cross-source consistency)
  × average AI confidence (so low-confidence/guessed themes are discounted)

Prohibited solutions (automated reminders, monetary incentives, UPI/payment
functionality changes) are sanitised and excluded from ranking.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from .guardrails import ALLOWED_DIRECTIONS, sanitize_opportunity


def outcome_summary(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Business-metric denominators, stratified to expose source bias."""
    rel = [r for r in records if r.get("relevant") is True]
    known = [r for r in rel if r.get("settlement_outcome") in ("within_7d", "delayed")]
    within = [r for r in known if r.get("settlement_outcome") == "within_7d"]
    delayed = [r for r in known if r.get("settlement_outcome") == "delayed"]
    by_source = {}
    for src in sorted({r.get("source", "") for r in rel}):
        s_rel = [r for r in rel if r.get("source") == src]
        s_known = [r for r in s_rel if r.get("settlement_outcome") in ("within_7d", "delayed")]
        s_ok = [r for r in s_known if r.get("settlement_outcome") == "within_7d"]
        by_source[src] = {
            "relevant": len(s_rel),
            "known_outcome": len(s_known),
            "within_7d": len(s_ok),
            "delayed": len(s_known) - len(s_ok),
            "within_7d_rate": round(100.0 * len(s_ok) / len(s_known), 1) if s_known else None,
        }
    return {
        "relevant_records": len(rel),
        "outcome_known": len(known),
        "within_7d": len(within),
        "delayed": len(delayed),
        "unknown": len(rel) - len(known),
        "within_7d_rate": round(100.0 * len(within) / len(known), 1) if known else None,
        "baseline_delay_rate": (len(delayed) / len(known)) if known else 0.0,
        "by_source": by_source,
    }


def rank_opportunities(records: List[Dict[str, Any]], limit: int = 20) -> Dict[str, Any]:
    summary = outcome_summary(records)
    baseline = summary["baseline_delay_rate"]
    now = datetime.now(timezone.utc)
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    guardrail_fixes = 0
    guardrail_reasons: Dict[str, int] = {}

    for r in records:
        if r.get("relevant") is not True:
            continue
        for p in (r.get("problems") or []):
            if not p or p == "Unknown":
                continue
            idea, bad_reasons = sanitize_opportunity(r.get("product_opportunity") or "", p)
            if bad_reasons:
                guardrail_fixes += 1
                for reason in bad_reasons:
                    guardrail_reasons[reason] = guardrail_reasons.get(reason, 0) + 1
            # Prefer the curated allowed direction when the extracted idea is empty or prohibited
            if not idea or bad_reasons:
                idea = ALLOWED_DIRECTIONS.get(p, ALLOWED_DIRECTIONS["Other"])
            item = {
                "problem": p,
                "source": r.get("source", ""),
                "outcome": r.get("settlement_outcome", "unknown"),
                "confidence": float(r.get("confidence") or 0.5),
                "collected_at": r.get("collected_at", ""),
                "quote": r.get("evidence_quote") or (r.get("content") or "")[:240],
                "opportunity": idea,
            }
            buckets.setdefault(p, []).append(item)

    rows = []
    for problem, items in buckets.items():
        known = [x for x in items if x["outcome"] in ("within_7d", "delayed")]
        delayed_n = sum(1 for x in known if x["outcome"] == "delayed")
        delay_rate = delayed_n / len(known) if known else baseline
        delay_lift = delay_rate - baseline  # positive = over-represented in delayed expenses
        recency = 0.0
        for x in items:
            try:
                age = max(0.0, (now - datetime.fromisoformat(str(x["collected_at"]).replace("Z", "+00:00"))).total_seconds() / 86400.0)
            except Exception:
                age = 30.0
            recency += 1.0 / (1.0 + age)
        sources = len({x["source"] for x in items if x["source"]})
        avg_conf = sum(x["confidence"] for x in items) / len(items)
        # sample quote and opportunity: prefer a delayed-evidence example
        sample = next((x for x in items if x["outcome"] == "delayed" and x["quote"]), items[0])
        rows.append({
            "problem": problem,
            "frequency": len(items),
            "delayed_mentions": delayed_n,
            "known_outcome_mentions": len(known),
            "delay_rate_pct": round(delay_rate * 100, 1),
            "delay_lift_pp": round(delay_lift * 100, 1),
            "recency_score": round(recency, 2),
            "sources": sources,
            "avg_confidence": round(avg_conf, 2),
            "sample_quote": sample["quote"],
            "product_opportunity": sample["opportunity"],
            "_raw": {"frequency": len(items), "delay_lift": max(0.0, delay_lift), "recency": recency, "sources": sources},
        })

    if rows:
        mx = {k: max(r["_raw"][k] for r in rows) or 1.0 for k in ("frequency", "delay_lift", "recency", "sources")}
        for r in rows:
            norm = r.pop("_raw")
            score = (
                0.40 * (norm["frequency"] / mx["frequency"])
                + 0.30 * (norm["delay_lift"] / mx["delay_lift"])
                + 0.15 * (norm["recency"] / mx["recency"])
                + 0.15 * (norm["sources"] / mx["sources"])
            )
            r["priority_score"] = round(score * max(0.3, min(1.0, r["avg_confidence"])), 3)
        rows.sort(key=lambda r: (-r["priority_score"], -r["frequency"]))

    return {
        "business_metric": "7-day settlement completion rate (% of relevant shared expenses settled within 7 days)",
        "score_formula": "0.40*frequency + 0.30*7-day delay lift + 0.15*recency + 0.15*source coverage, scaled by average confidence",
        "summary": summary,
        "guardrail_fixes_applied": guardrail_fixes,
        "guardrail_reasons": guardrail_reasons,
        "ranked": rows[:limit],
    }
