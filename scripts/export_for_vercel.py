"""Export the local SQLite research snapshot to public/data/insights.json for the static Vercel site.

Uses only the Python standard library so it runs on Vercel without installing packages.
If no local database is present (e.g., on Vercel), the committed snapshot is kept as-is.
"""
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "research.db"
OUT_DIR = ROOT / "public" / "data"
OUT_PATH = OUT_DIR / "insights.json"

SOURCE_LABELS = {
    "google_form": "Survey (Google Form)",
    "reddit": "Reddit",
    "youtube": "YouTube",
    "play_store": "Google Play Store",
    "app_store": "Apple App Store",
}
LIST_FIELDS = ["group_type", "expense_type", "settlement_method", "user_role", "problems"]

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def redact(text):
    if not text:
        return ""
    return EMAIL_RE.sub("[email redacted]", str(text))


def as_list(v):
    if isinstance(v, list):
        return [str(x) for x in v if x]
    if v is None or v == "":
        return []
    return [str(v)]


def iso(dt):
    if not dt:
        return None
    s = str(dt)
    if "T" in s:
        return s.replace("Z", "+00:00")
    return s.replace(" ", "T") + ("+00:00" if "+" not in s else "")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists():
        print(f"No local DB at {DB_PATH}; keeping committed snapshot at {OUT_PATH}")
        return

    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    records = []
    for row in con.execute("SELECT * FROM records ORDER BY collected_at DESC"):
        try:
            a = json.loads(row["analysis_json"] or "{}")
        except Exception:
            a = {}
        if not isinstance(a, dict):
            a = {}
        rec = {
            "id": row["id"],
            "source": row["source"],
            "source_label": SOURCE_LABELS.get(row["source"], row["source"]),
            "source_url": row["source_url"] or "",
            "author": redact(row["author"]),
            "title": redact(row["title"]),
            "content": redact(row["content"]),
            "created_at_source": iso(row["created_at_source"]),
            "collected_at": iso(row["collected_at"]),
            "analyzed": bool(row["analyzed"]),
            "analysis_error": redact(row["analysis_error"]),
        }
        for field in LIST_FIELDS:
            rec[field] = as_list(a.get(field))
        for field in [
            "settlement_stage", "what_happened", "what_user_expected",
            "what_actually_happened", "why_settlement_delayed", "workaround_used",
            "product_opportunity", "sentiment", "confidence", "evidence_quote",
            "analysis_mode", "india_context_notes", "relevance_reason",
        ]:
            val = a.get(field)
            rec[field] = redact(val) if isinstance(val, str) else val
        records.append(rec)

    sync_state = []
    for row in con.execute("SELECT * FROM sync_state ORDER BY source"):
        sync_state.append({
            "source": row["source"],
            "source_label": SOURCE_LABELS.get(row["source"], row["source"]),
            "last_sync_at": iso(row["last_sync_at"]),
            "last_success_at": iso(row["last_success_at"]),
            "next_sync_at": iso(row["next_sync_at"]),
            "last_status": row["last_status"],
            "last_error": redact(row["last_error"]),
            "records_total": row["records_total"],
            "records_last_run": row["records_last_run"],
        })
    con.close()

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "description": "Snapshot of analyzed public/survey evidence on shared expenses and delayed settlements in India.",
        "source_labels": SOURCE_LABELS,
        "records": records,
        "sync_state": sync_state,
    }
    tmp = OUT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(OUT_PATH)
    print(f"Exported {len(records)} records to {OUT_PATH} ({OUT_PATH.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
