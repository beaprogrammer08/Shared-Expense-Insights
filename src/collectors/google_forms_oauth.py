"""
Google Forms responses collector using OAuth 2.0 (user consent) + Google Forms API v1.

Why this exists:
- Google API keys (AIza...) are NOT accepted by the Forms API for reading responses
  (API returns 401: "API keys are not supported by this API").
- OAuth 2.0 with the form owner's consent can read responses directly from the Form ID,
  without needing to locate or share a linked Google Sheet.

Setup:
1. Google Cloud Console -> Enable "Google Forms API".
2. APIs & Services -> Credentials -> Create Credentials -> OAuth client ID -> Desktop app.
3. Download JSON -> save as credentials/oauth_client.json.
4. Run `python scripts/google_oauth_setup.py` to authorize and save credentials/forms_oauth_token.json.
5. Sync fetches all responses incrementally (dedupe by Google Forms responseId).
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from ..config import (
    BASE_DIR, GOOGLE_FORM_ID, GOOGLE_OAUTH_CLIENT_FILE, GOOGLE_FORMS_OAUTH_TOKEN_FILE,
)
from ..db import get_db, update_sync_state, upsert_record, count_records, utcnow
from ..utils import clean_text, json_dumps, safe_dt


# Only responses.readonly is required; form metadata (body.readonly) is optional
# because the known-form question map is bundled and label inference has a fallback.
SCOPES = [
    "https://www.googleapis.com/auth/forms.responses.readonly",
]


def _resolve_path(path: str) -> str:
    return str(path) if str(path).startswith("/") else str(BASE_DIR / path)


def get_oauth_credentials(interactive: bool = False) -> Credentials:
    token_path = _resolve_path(GOOGLE_FORMS_OAUTH_TOKEN_FILE)
    client_path = _resolve_path(GOOGLE_OAUTH_CLIENT_FILE)
    creds = None
    try:
        if token_path and __import__("os").path.exists(token_path):
            creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    except Exception:
        creds = None

    def _has_scopes(c: Credentials) -> bool:
        try:
            return set(SCOPES).issubset(set(c.scopes or []))
        except Exception:
            return False

    if creds and creds.valid and _has_scopes(creds):
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            if _has_scopes(creds):
                with open(token_path, "w") as f:
                    f.write(creds.to_json())
                return creds
        except Exception:
            creds = None
    if interactive:
        flow = InstalledAppFlow.from_client_secrets_file(client_path, SCOPES)
        creds = flow.run_local_server(port=0)
        with open(token_path, "w") as f:
            f.write(creds.to_json())
        return creds
    raise RuntimeError(
        "OAuth authorization required (needs Forms responses + form body read scope). "
        "Run: .venv/bin/python scripts/google_oauth_setup.py "
        "(after saving OAuth Desktop client JSON as credentials/oauth_client.json)."
    )


def _extract_form_id(link_or_id: str) -> str:
    import re
    s = (link_or_id or "").strip()
    m = re.search(r"/forms/d/(?:e/)?([a-zA-Z0-9-_]+)", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[a-zA-Z0-9-_]{20,}", s):
        return s
    return GOOGLE_FORM_ID


def _format_answer(answer: Dict[str, Any]) -> str:
    for key in ("textAnswers", "fileUploadAnswers"):
        block = answer.get(key) or {}
        vals = [a.get("value", "") for a in (block.get("answers") or [])]
        if vals:
            return ", ".join(str(v) for v in vals)
    for key in ("choiceAnswers", "scaleAnswers", "dateAnswers", "timeAnswers", "durationAnswers"):
        block = answer.get(key) or {}
        if block.get("answers"):
            return json_dumps(block["answers"])
    return ""


class GoogleFormsOAuthCollector:
    source = "google_form"

    def sync(self, manual: bool = False, form_link: str = "", interactive: bool = False) -> dict:
        inserted = 0
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            form_id = _extract_form_id(form_link or GOOGLE_FORM_ID)
            if not form_id:
                msg = "Google Form ID not configured."
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}
            try:
                creds = get_oauth_credentials(interactive=interactive)
                service = build("forms", "v1", credentials=creds, cache_discovery=False)
                # Question title map (qid -> human-readable question text)
                question_titles: Dict[str, str] = {}
                try:
                    form = service.forms().get(formId=form_id).execute()
                    for item in form.get("items", []):
                        title = item.get("title") or ""
                        # standard question
                        q = item.get("questionItem", {}).get("question", {})
                        qid = q.get("questionId")
                        if qid and title:
                            question_titles[qid] = title
                        # question group (grid etc.)
                        for q2 in (item.get("questionGroupItem", {}).get("questions") or []):
                            qid2 = q2.get("questionId")
                            t2 = q2.get("rowQuestion", {}).get("title") or title
                            if qid2 and t2:
                                question_titles[qid2] = t2
                except Exception:
                    pass  # metadata is optional (scope may be missing); fall back below

                # Fallback 1: bundled question-id -> title map for this known form
                # (avoids opaque hex IDs when Forms metadata scope is unavailable)
                try:
                    map_path = os.path.join(os.path.dirname(__file__), "google_form_question_map.json")
                    if os.path.exists(map_path):
                        with open(map_path) as _mf:
                            _saved = json.load(_mf)
                        for _k, _v in (_saved or {}).items():
                            question_titles.setdefault(_k, _v)
                except Exception:
                    pass

                # Fallback 2: infer question labels from the public form by matching answer values
                # to option choices. Works without forms.body scope.
                resp: Dict[str, Any] = {}
                needs_labels = False
                try:
                    for r in resp.get("responses", []):
                        for qid in (r.get("answers") or {}).keys():
                            if qid not in question_titles:
                                needs_labels = True
                                break
                        if needs_labels:
                            break
                except Exception:
                    needs_labels = not question_titles
                if needs_labels:
                    try:
                        import re as _re, requests as _requests
                        view_url = f"https://docs.google.com/forms/d/{form_id}/viewform"
                        rv = _requests.get(view_url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
                        m = _re.search(r'FB_PUBLIC_LOAD_DATA_ = (.*?);\s*</script>', rv.text, _re.S)
                        if m:
                            fdata = json.loads(m.group(1))
                            fitems = (((fdata or [None])[1] or [None, []])[1]) or []
                            numeric_options = {}
                            for item in fitems:
                                title = item[1] if len(item) > 1 else ""
                                try:
                                    for q in (item[4] or []):
                                        opts = [opt[0] for opt in (q[1] or []) if isinstance(opt, list) and opt]
                                        numeric_options[str(q[0])] = {"title": title, "options": opts}
                                except Exception:
                                    pass
                            qvals: Dict[str, set] = {}
                            for r in resp.get("responses", []):
                                for qid, ans in (r.get("answers") or {}).items():
                                    vals = set()
                                    for x in ((ans.get("textAnswers") or {}).get("answers") or []):
                                        v = (x.get("value") or "").strip()
                                        if v:
                                            vals.add(v)
                                    if vals:
                                        qvals.setdefault(qid, set()).update(vals)
                            for hexid, vals in qvals.items():
                                if hexid in question_titles:
                                    continue
                                best_title, best_score = None, 0
                                for info in numeric_options.values():
                                    opts = set([o for o in info["options"] if o])
                                    score = len(vals & opts)
                                    if not score:
                                        for v in vals:
                                            for o in opts:
                                                if v and o and (v in o or o in v or v.lower() == o.lower()):
                                                    score += 0.5
                                    if score > best_score:
                                        best_score, best_title = score, info["title"]
                                if best_title and best_score > 0:
                                    question_titles[hexid] = best_title
                    except Exception:
                        pass

                page_token = None
                while True:
                    kwargs = {"formId": form_id, "pageSize": 100}
                    if page_token:
                        kwargs["pageToken"] = page_token
                    resp = service.forms().responses().list(**kwargs).execute()
                    for r in resp.get("responses", []):
                        rid = str(r.get("responseId") or "")
                        if not rid:
                            continue
                        answers = r.get("answers") or {}
                        lines: List[str] = []
                        for qid, ans in answers.items():
                            q = question_titles.get(qid, qid)
                            val = _format_answer(ans)
                            if val:
                                lines.append(f"{clean_text(q, 300)}: {clean_text(val, 2000)}")
                        create_time = r.get("createTime")
                        # Preserve one question per line so Q10 status parsing is reliable.
                        content = ("\n".join(lines) if lines else clean_text(json_dumps(answers), limit=12000))[:12000]
                        raw = {"form_id": form_id, "responseId": rid, "response": r}
                        source_id = f"form_{rid}"
                        ok = upsert_record(
                            db, source=self.source, source_id=source_id,
                            source_url=f"https://docs.google.com/forms/d/{form_id}/edit#responses",
                            author="survey_respondent",
                            title=f"Survey response ({create_time or rid})",
                            content=content,
                            created_at_source=safe_dt(create_time),
                            raw_json=json_dumps(raw),
                        )
                        if ok:
                            inserted += 1
                        else:
                            # Backfill readable question labels for existing rows when titles become available
                            if question_titles:
                                from ..db import Record
                                existing = db.query(Record).filter_by(source=self.source, source_id=source_id).first()
                                if existing and existing.content != content:
                                    existing.content = content
                                    existing.title = f"Survey response ({create_time or rid})"
                                    existing.raw_json = json_dumps(raw)
                    page_token = resp.get("nextPageToken")
                    if not page_token:
                        break
                total = count_records(db, self.source)
                update_sync_state(
                    db, self.source, last_success_at=utcnow(), last_status="success",
                    last_error="", last_cursor={"form_id": form_id, "auth_mode": "oauth_forms_api"},
                    records_total=total, records_last_run=inserted,
                )
                return {"source": self.source, "inserted": inserted, "status": "success", "error": ""}
            except Exception as e:
                msg = str(e)
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}
