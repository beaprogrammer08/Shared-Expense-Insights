"""
Apple App Store reviews collector using Apple's public iTunes RSS JSON feed.
This uses a public endpoint (no login, no bypass). It is limited by what Apple exposes.

Endpoint example:
https://itunes.apple.com/{country}/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json

Incremental:
- Dedupes by review id (source_id).
- Stops paging when we encounter already-seen IDs / old timestamps beyond checkpoint.
"""
from __future__ import annotations

from typing import List

import requests

from ..config import APP_STORE_APP_IDS, APP_STORE_COUNTRY, APP_NAME_MAP
from ..db import get_db, get_cursor, update_sync_state, upsert_record, count_records, utcnow
from ..utils import clean_text, json_dumps, safe_dt


class AppStoreCollector:
    source = "app_store"

    def _fetch_page(self, app_id: str, page: int) -> dict:
        url = f"https://itunes.apple.com/{APP_STORE_COUNTRY}/rss/customerreviews/page={page}/id={app_id}/sortby=mostrecent/json"
        r = requests.get(url, timeout=30, headers={"User-Agent": "expense-research-bot/0.1"})
        r.raise_for_status()
        return r.json()

    def sync(self, manual: bool = False) -> dict:
        inserted = 0
        errors: List[str] = []
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            cursor = get_cursor(db, self.source)
            seen_ids = set(cursor.get("seen_ids", []))  # small rolling cache; DB unique is real guard

            for app_id in APP_STORE_APP_IDS:
                try:
                    for page in range(1, 6):  # Apple exposes limited pages
                        data = self._fetch_page(app_id, page)
                        entries = (data.get("feed", {}) or {}).get("entry", [])
                        # first entry can be app metadata
                        review_entries = []
                        for e in entries:
                            if "im:rating" in e or ("content" in e and "author" in e and "id" in e):
                                # app metadata sometimes lacks im:rating; reviews usually have it
                                if isinstance(e.get("id"), dict) and "label" in e.get("id", {}):
                                    # both have id; metadata id is app id; review id differs
                                    pass
                                review_entries.append(e)
                        # Heuristic: skip metadata entry (usually first, has im:image)
                        cleaned = [e for e in review_entries if "im:rating" in e]
                        if not cleaned:
                            break
                        page_new = 0
                        for e in cleaned:
                            rid = str(e.get("id", {}).get("label", "")).strip()
                            if not rid:
                                continue
                            source_id = f"apple_{app_id}_{rid}"
                            if rid in seen_ids:
                                continue
                            title = clean_text(e.get("title", {}).get("label", ""), 500)
                            body = clean_text(e.get("content", {}).get("label", ""), 8000)
                            rating = e.get("im:rating", {}).get("label", "")
                            version = e.get("im:version", {}).get("label", "")
                            author = clean_text(e.get("author", {}).get("name", {}).get("label", ""), 200)
                            updated = e.get("updated", {}).get("label", "")
                            url = e.get("link", {}).get("attributes", {}).get("href", "") or f"https://apps.apple.com/{APP_STORE_COUNTRY}/app/id{app_id}"
                            raw = {"app_id": app_id, "app_name": APP_NAME_MAP.get(app_id, app_id), "rating": rating, "version": version}
                            ok = upsert_record(
                                db, source=self.source, source_id=source_id,
                                source_url=url, author=author,
                                title=f"[{APP_NAME_MAP.get(app_id, app_id)}] {title}".strip(),
                                content=clean_text(f"Rating: {rating}/5\nVersion: {version}\n\n{title}\n\n{body}", 12000),
                                created_at_source=safe_dt(updated),
                                raw_json=json_dumps(raw),
                            )
                            if ok:
                                inserted += 1
                                page_new += 1
                            seen_ids.add(rid)
                        if page_new == 0 and page > 1:
                            # likely no new items further
                            break
                except Exception as e:
                    errors.append(f"app {app_id}: {e}")

            # keep seen_ids bounded
            cursor["seen_ids"] = list(seen_ids)[-5000:]
            total = count_records(db, self.source)
            status = "success" if not (errors and inserted == 0 and len(errors) == len(APP_STORE_APP_IDS)) else "failed"
            update_sync_state(db, self.source, last_success_at=utcnow() if status != "failed" else None,
                              last_status=status, last_error="; ".join(errors[:3]), last_cursor=cursor,
                              records_total=total, records_last_run=inserted)
        return {"source": self.source, "inserted": inserted, "status": status, "error": "; ".join(errors[:3])}
