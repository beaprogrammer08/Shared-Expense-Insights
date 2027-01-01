import json
from datetime import datetime
import pandas as pd
from sqlalchemy import select

from ..db import get_db, Record, SyncState, get_setting, set_setting


def load_records() -> pd.DataFrame:
    with get_db() as db:
        rows = db.query(Record).order_by(Record.collected_at.desc()).all()
        data = []
        for r in rows:
            try:
                analysis = json.loads(r.analysis_json) if r.analysis_json else {}
            except Exception:
                analysis = {}
            try:
                raw_meta = json.loads(r.raw_json) if r.raw_json else {}
            except Exception:
                raw_meta = {}
            data.append({
                "id": r.id,
                "source": r.source,
                "source_id": r.source_id,
                "source_url": r.source_url,
                "provenance": raw_meta.get("provenance", "collector_api") if isinstance(raw_meta, dict) else "collector_api",
                "subreddit": raw_meta.get("subreddit", "") if isinstance(raw_meta, dict) else "",
                "url_kind": raw_meta.get("url_kind", "") if isinstance(raw_meta, dict) else "",
                "author": r.author,
                "title": r.title,
                "content": r.content,
                "created_at_source": r.created_at_source,
                "collected_at": r.collected_at,
                "analyzed": bool(r.analyzed),
                "analysis_error": r.analysis_error,
                "analysis": analysis,
            })
    df = pd.DataFrame(data)
    if df.empty:
        return df
    # flatten common analysis fields
    a = pd.json_normalize(df["analysis"]) if "analysis" in df else pd.DataFrame()
    for col in ["relevant", "group_type", "expense_type", "settlement_stage", "settlement_method",
                "user_role", "problems", "what_happened", "what_user_expected", "what_actually_happened",
                "why_settlement_delayed", "workaround_used", "product_opportunity", "sentiment",
                "confidence", "evidence_quote", "india_context_notes", "relevance_reason", "analysis_mode",
                "relevance_confidence", "ambiguous", "ambiguity_reason", "settlement_outcome",
                "outcome_evidence", "guardrail_applied", "guardrail_reasons"]:
        if col in a.columns:
            df[col] = a[col]
        else:
            df[col] = None
    # normalize list-like columns
    for col in ["group_type", "expense_type", "settlement_method", "user_role", "problems"]:
        df[col] = df[col].apply(lambda v: v if isinstance(v, list) else ([] if pd.isna(v) or v is None else [v]))
    return df


def load_sync_state() -> pd.DataFrame:
    with get_db() as db:
        rows = db.query(SyncState).order_by(SyncState.source.asc()).all()
        return pd.DataFrame([{
            "source": r.source,
            "last_sync_at": r.last_sync_at,
            "last_success_at": r.last_success_at,
            "next_sync_at": r.next_sync_at,
            "last_status": r.last_status,
            "last_error": r.last_error,
            "records_total": r.records_total,
            "records_last_run": r.records_last_run,
            "last_cursor": r.last_cursor,
        } for r in rows])


def get_form_link() -> str:
    with get_db() as db:
        return get_setting(db, "google_form_link", "")


def save_form_link(link: str) -> None:
    with get_db() as db:
        set_setting(db, "google_form_link", link.strip())


def get_last_refresh() -> str:
    with get_db() as db:
        return get_setting(db, "last_refresh_at", "")


def save_last_refresh(value: str) -> None:
    with get_db() as db:
        set_setting(db, "last_refresh_at", value)
