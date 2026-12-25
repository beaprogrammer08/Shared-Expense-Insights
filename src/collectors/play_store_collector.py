"""
Google Play Store review collector using google-play-scraper (public app reviews).

Notes:
- Uses a public interface to read public reviews; no login or private data access.
- If Google changes the interface, this fails visibly in the dashboard.

Incremental:
- Always fetches the newest public reviews for each configured app.
- Deduplicates on reviewId via DB unique constraint (source = 'play_store', source_id).
- Stores a per-app latest review timestamp checkpoint in cursor for observability.
"""
from __future__ import annotations

from typing import List

from google_play_scraper import Sort, reviews

from ..config import PLAY_STORE_APP_IDS, APP_NAME_MAP
from ..db import get_db, get_cursor, update_sync_state, upsert_record, count_records, utcnow
from ..utils import clean_text, json_dumps, safe_dt


class PlayStoreCollector:
    source = "play_store"

    def sync(self, manual: bool = False) -> dict:
        inserted = 0
        errors: List[str] = []
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            cursor = get_cursor(db, self.source)
            checkpoints = cursor.get("last_review_at", {}) or {}

            for app_id in PLAY_STORE_APP_IDS:
                try:
                    result, _cont = reviews(
                        app_id,
                        lang="en",
                        country="in",
                        sort=Sort.NEWEST,
                        count=200,
                    )
                    latest_seen = checkpoints.get(app_id, "")
                    for r in result:
                        rid = str(r.get("reviewId") or "").strip()
                        if not rid:
                            continue
                        source_id = f"play_{app_id}_{rid}"
                        content = clean_text(r.get("content", ""), 8000)
                        if not content:
                            continue
                        score = r.get("score")
                        thumbs = r.get("thumbsUpCount")
                        version = r.get("reviewCreatedVersion")
                        author = clean_text(r.get("userName", ""), 200)
                        at = r.get("at")
                        dt = safe_dt(at)
                        if dt:
                            iso = dt.isoformat()
                            if iso > str(latest_seen):
                                latest_seen = iso
                        url = f"https://play.google.com/store/apps/details?id={app_id}&hl=en&gl=IN"
                        raw = {
                            "app_id": app_id,
                            "app_name": APP_NAME_MAP.get(app_id, app_id),
                            "score": score,
                            "thumbsUpCount": thumbs,
                            "reviewCreatedVersion": version,
                            "replyContent": r.get("replyContent"),
                            "repliedAt": str(r.get("repliedAt")) if r.get("repliedAt") else None,
                        }
                        ok = upsert_record(
                            db, source=self.source, source_id=source_id,
                            source_url=url, author=author,
                            title=f"[{APP_NAME_MAP.get(app_id, app_id)}] {score}★ review",
                            content=clean_text(
                                f"Rating: {score}/5\nThumbs up: {thumbs}\nVersion: {version}\n\n{content}",
                                12000,
                            ),
                            created_at_source=dt,
                            raw_json=json_dumps(raw),
                        )
                        if ok:
                            inserted += 1
                    if latest_seen:
                        checkpoints[app_id] = latest_seen
                except Exception as e:
                    errors.append(f"app {app_id}: {e}")

            cursor["last_review_at"] = checkpoints
            total = count_records(db, self.source)
            status = "success" if not errors else "failed"
            update_sync_state(
                db, self.source,
                last_success_at=utcnow() if status == "success" else None,
                last_status=status,
                last_error="; ".join(errors[:3]),
                last_cursor=cursor,
                records_total=total,
                records_last_run=inserted,
            )
        return {"source": self.source, "inserted": inserted, "status": status, "error": "; ".join(errors[:3])}
