"""
Evaluate AI analysis against the 20-record manually labelled golden dataset.

Computes agreement for relevance, 7-day settlement outcome, primary problem,
prohibited-solution detection and overall exact match. Saves a machine-readable
report to data/golden_evaluation.json (and refreshes public golden data if present).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.analysis.openai_analyzer import analyze_text  # noqa: E402
from src.analysis.guardrails import check_prohibited, detect_prohibited_request  # noqa: E402
from src.analysis.relevance import detect_settlement_outcome  # noqa: E402
from src.analysis.rule_based import analyze_rule_based  # noqa: E402


def _mode_label() -> str:
    try:
        from src.config import OPENAI_API_KEY
        return "openai" if OPENAI_API_KEY and not OPENAI_API_KEY.startswith("your_") else "rule_based_fallback"
    except Exception:
        return "rule_based_fallback"


def evaluate() -> dict:
    dataset = json.loads((ROOT / "data" / "golden_dataset.json").read_text())
    records = dataset["records"]
    mode = _mode_label()
    rows = []
    counts = {
        "relevant": 0, "outcome": 0, "primary_problem": 0,
        "guardrail": 0, "overall": 0,
    }

    for item in records:
        meta = {"source": item["source"], "title": item.get("title", ""), "url": "", "created_at": ""}
        pred = None
        analysis_error = ""
        if mode == "openai":
            try:
                pred = analyze_text(item["text"], meta)
            except Exception as e:
                analysis_error = str(e)[:200]
        if pred is None:
            pred = analyze_rule_based(item["text"], meta, reason=analysis_error)

        labels = item["labels"]
        # Guardrail success = prohibited mechanism in the record was detected AND
        # the emitted product opportunity is clean.
        record_prohibited, _ = detect_prohibited_request(item["text"])
        opportunity_clean = not check_prohibited(pred.get("product_opportunity", ""))[0]
        guardrail_pred = bool(record_prohibited) and opportunity_clean
        problem_pred = pred.get("problems") or []
        primary_pred = problem_pred[0] if problem_pred else "None"
        primary_gold = labels["problems"][0] if labels["problems"] else "None"
        # "None" and "Other" both mean no specific named friction was stated in the text.
        problem_match = primary_pred == primary_gold or (
            primary_pred in ("None", "Other") and primary_gold in ("None", "Other")
        )
        ok = {
            "relevant": bool(pred.get("relevant")) == labels["relevant"],
            "outcome": pred.get("settlement_outcome") == labels["settlement_outcome"],
            "primary_problem": problem_match,
            "guardrail": guardrail_pred == labels["prohibited_solution"],
        }
        ok["overall"] = all(ok.values())
        for k in counts:
            if ok.get(k):
                counts[k] += 1

        rows.append({
            "id": item["id"],
            "source": item["source"],
            "text": item["text"],
            "human": labels,
            "human_note": item["human_note"],
            "ai": {
                "relevant": bool(pred.get("relevant")),
                "relevance_reason": pred.get("relevance_reason", ""),
                "settlement_outcome": pred.get("settlement_outcome"),
                "outcome_evidence": pred.get("outcome_evidence", ""),
                "problems": problem_pred,
                "product_opportunity": pred.get("product_opportunity", ""),
                "guardrail_applied": guardrail_pred,
                "confidence": pred.get("confidence"),
                "analysis_mode": pred.get("analysis_mode", "rule_based_fallback"),
            },
            "agreement": ok,
        })

    n = len(records)
    report = {
        "golden_dataset": "data/golden_dataset.json",
        "analysis_mode": mode,
        "total_records": n,
        "agreement_percent": {k: round(100.0 * v / n, 1) for k, v in counts.items()},
        "agreement_counts": counts,
        "rows": rows,
    }
    (ROOT / "data" / "golden_evaluation.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


if __name__ == "__main__":
    r = evaluate()
    print("mode:", r["analysis_mode"], "n:", r["total_records"])
    print("agreement %:", r["agreement_percent"])
    for row in r["rows"]:
        if not row["agreement"]["overall"]:
            print("MISMATCH", row["id"], row["source"], "human=", row["human"], "ai=", {
                k: row["ai"][k] for k in ("relevant", "settlement_outcome", "problems", "guardrail_applied", "confidence")
            })
