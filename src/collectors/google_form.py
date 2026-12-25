"""
Google Form (linked Google Sheet) collector.

Setup (recommended - service account):
1. Create a Google Cloud project and enable Google Sheets API.
2. Create a Service Account and download JSON key.
3. Save it as credentials/service_account.json (or path in GOOGLE_SERVICE_ACCOUNT_FILE).
4. Share the linked Google Sheet with the service account email (Viewer is enough).
5. Set GOOGLE_SHEET_ID in .env or paste the Sheet/Form link in the dashboard.

The collector reads all rows and inserts rows not seen before.
Deduplication uses a stable hash of (timestamp + all column values) as source_id.
This prevents duplicates across syncs while preserving historical responses.
"""
from __future__ import annotations

import json
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

from ..config import (
    GOOGLE_SERVICE_ACCOUNT_FILE, GOOGLE_SHEET_ID, GOOGLE_SHEET_WORKSHEET,
    GOOGLE_OAUTH_CLIENT_FILE, GOOGLE_FORMS_OAUTH_TOKEN_FILE, BASE_DIR,
)
from ..db import get_db, get_cursor, update_sync_state, upsert_record, get_setting, count_records, utcnow
from ..utils import extract_google_sheet_id, make_hash, safe_dt, clean_text, json_dumps
from .google_forms_oauth import GoogleFormsOAuthCollector, _resolve_path


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


class GoogleFormCollector:
    source = "google_form"

    def _client(self):
        cred_path = (BASE_DIR / GOOGLE_SERVICE_ACCOUNT_FILE) if not str(GOOGLE_SERVICE_ACCOUNT_FILE).startswith("/") else GOOGLE_SERVICE_ACCOUNT_FILE
        creds = Credentials.from_service_account_file(str(cred_path), scopes=SCOPES)
        return gspread.authorize(creds)

    def _resolve_sheet_id(self, db) -> str:
        # priority: dashboard setting > env
        link = get_setting(db, "google_form_link", "")
        sid = extract_google_sheet_id(link) or extract_google_sheet_id(GOOGLE_SHEET_ID)
        return sid

    def sync(self, manual: bool = False) -> dict:
        # Prefer OAuth Forms API if OAuth client/token is available (works directly with Form ID)
        import os
        has_oauth_client = os.path.exists(_resolve_path(GOOGLE_OAUTH_CLIENT_FILE))
        has_oauth_token = os.path.exists(_resolve_path(GOOGLE_FORMS_OAUTH_TOKEN_FILE))
        if has_oauth_client or has_oauth_token:
            with get_db() as db:
                link = get_setting(db, "google_form_link", "")
            return GoogleFormsOAuthCollector().sync(form_link=link)

        inserted = 0
        errors = []
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            sheet_id = self._resolve_sheet_id(db)
            link = get_setting(db, "google_form_link", "")
            if link.strip().startswith("AIza") or GOOGLE_SHEET_ID.strip().startswith("AIza"):
                msg = (
                    "A Google API key (AIza...) was entered. API keys are NOT accepted by Google Forms/Sheets "
                    "for reading private survey responses (API returns 401). Use OAuth 2.0 (Desktop client JSON) "
                    "or a service account JSON + shared linked Sheet instead."
                )
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}
            if not sheet_id:
                if "docs.google.com/forms" in (link or ""):
                    msg = (
                        "A Google Form link was provided, but reading responses requires OAuth 2.0 authorization "
                        "(run scripts/google_oauth_setup.py with OAuth Desktop client JSON) OR a service account JSON "
                        "+ linked Google Sheet shared with it (Form > Responses > Link to Sheets)."
                    )
                else:
                    msg = "Google credentials not configured. Set up OAuth client or service account JSON + linked Sheet."
                update_sync_state(db, self.source, last_status="failed", last_error=msg, last_success_at=None)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}

            try:
                client = self._client()
                sh = client.open_by_key(sheet_id)
                ws = sh.worksheet(GOOGLE_SHEET_WORKSHEET) if GOOGLE_SHEET_WORKSHEET else sh.sheet1
                rows = ws.get_all_records()  # list of dicts
                headers = ws.row_values(1) if rows else []
            except Exception as e:
                msg = f"Google Sheets error: {e}"
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}

            # detect timestamp column
            ts_key = None
            for h in headers:
                hl = h.strip().lower()
                if hl in ("timestamp", "time stamp", "submitted at", "date"):
                    ts_key = h
                    break
            if not ts_key and headers:
                ts_key = headers[0]

            for row in rows:
                try:
                    # stable dedupe key: timestamp + normalized values
                    values = [str(row.get(h, "")).strip() for h in headers] if headers else [json.dumps(row, ensure_ascii=False)]
                    ts_val = row.get(ts_key, "") if ts_key else ""
                    source_id = make_hash("google_form", ts_val, *values)
                    # Build content
                    parts = []
                    for k, v in row.items():
                        if str(v).strip():
                            parts.append(f"{k}: {v}")
                    content = clean_text("\n".join(parts), limit=12000)
                    title = f"Survey response ({ts_val})" if ts_val else "Survey response"
                    created_at = safe_dt(ts_val)
                    raw = {
                        "sheet_id": sheet_id,
                        "worksheet": ws.title,
                        "row": row,
                    }
                    ok = upsert_record(
                        db,
                        source=self.source,
                        source_id=source_id,
                        source_url=f"https://docs.google.com/spreadsheets/d/{sheet_id}",
                        author="survey_respondent",
                        title=title,
                        content=content,
                        created_at_source=created_at,
                        raw_json=json_dumps(raw),
                    )
                    if ok:
                        inserted += 1
                except Exception as e:
                    errors.append(str(e))

            total = count_records(db, self.source)
            cursor = {"sheet_id": sheet_id, "rows_seen": len(rows)}
            status = "success" if not errors else "success"  # row-level errors shouldn't fail whole sync
            err = "; ".join(errors[:3])
            update_sync_state(db, self.source, last_success_at=utcnow(), last_status=status,
                              last_error=err, last_cursor=cursor, records_total=total, records_last_run=inserted)
        return {"source": self.source, "inserted": inserted, "status": "success", "error": "; ".join(errors[:3])}
