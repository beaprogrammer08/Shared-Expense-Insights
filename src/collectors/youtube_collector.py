"""
YouTube public conversation collector using YouTube Data API v3 (official API).

Setup:
- Create an API key in Google Cloud Console and enable YouTube Data API v3.
- Set YOUTUBE_API_KEY in .env.

Collects:
- Recent videos matching expense-splitting/settlement queries (India context).
- Top-level comments on those videos.

Incremental:
- Tracks seen video/comment IDs via DB unique constraint.
- Uses publishedAfter cursor (ISO timestamp) per query to fetch only newer items.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List

from googleapiclient.discovery import build

from ..analysis.relevance import check_relevance
from ..config import YOUTUBE_API_KEY, YOUTUBE_EXCLUDED_TERMS, YOUTUBE_QUERIES
from ..db import get_db, get_cursor, update_sync_state, upsert_record, count_records, utcnow
from ..utils import clean_text, json_dumps, safe_dt


class YouTubeCollector:
    source = "youtube"

    def _client(self):
        if not YOUTUBE_API_KEY:
            raise RuntimeError("YOUTUBE_API_KEY missing. Set it in .env to collect YouTube data.")
        return build("youtube", "v3", developerKey=YOUTUBE_API_KEY, cache_discovery=False)

    def sync(self, manual: bool = False) -> dict:
        inserted = 0
        errors: List[str] = []
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            try:
                yt = self._client()
            except Exception as e:
                msg = str(e)
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}

            cursor = get_cursor(db, self.source)
            # default: look back 30 days on first run
            default_after = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat().replace("+00:00", "Z")
            published_after = cursor.get("published_after", default_after)
            new_after = published_after

            for query in YOUTUBE_QUERIES:
                try:
                    req = yt.search().list(
                        part="snippet", q=query, type="video", maxResults=10,
                        publishedAfter=published_after, order="date", relevanceLanguage="en", regionCode="IN"
                    )
                    res = req.execute()
                    for item in res.get("items", []):
                        vid = item.get("id", {}).get("videoId")
                        if not vid:
                            continue
                        snippet = item.get("snippet", {})
                        title = clean_text(snippet.get("title", ""), 500)
                        desc = clean_text(snippet.get("description", ""), 4000)
                        full = f"{title}\n\n{desc}"
                        blob = f"{title} {desc} {query}".lower()
                        if any(term in blob for term in YOUTUBE_EXCLUDED_TERMS):
                            continue
                        rel, rel_reason, _ = check_relevance(desc, self.source, title)
                        if not rel:
                            continue
                        published = snippet.get("publishedAt")
                        url = f"https://www.youtube.com/watch?v={vid}"
                        raw = {"query": query, "channel": snippet.get("channelTitle"),
                               "publishedAt": published, "relevance_reason": rel_reason}
                        ok = upsert_record(
                            db, source=self.source, source_id=f"video_{vid}",
                            source_url=url,
                            author=clean_text(snippet.get("channelTitle", ""), 200),
                            title=title,
                            content=full,
                            created_at_source=safe_dt(published),
                            raw_json=json_dumps(raw),
                        )
                        if ok:
                            inserted += 1
                        if published and published > new_after:
                            new_after = published

                        # fetch comments
                        try:
                            creq = yt.commentThreads().list(part="snippet", videoId=vid, maxResults=20, textFormat="plainText")
                            cres = creq.execute()
                            for ct in cres.get("items", []):
                                top = ct.get("snippet", {}).get("topLevelComment", {}).get("snippet", {})
                                cid = ct.get("snippet", {}).get("topLevelComment", {}).get("id")
                                if not cid:
                                    continue
                                text = clean_text(top.get("textDisplay", ""), 4000)
                                if len(text) < 15:
                                    continue
                                cpub = top.get("publishedAt")
                                c_ok = upsert_record(
                                    db, source=self.source, source_id=f"comment_{cid}",
                                    source_url=f"https://www.youtube.com/watch?v={vid}&lc={cid}",
                                    author=clean_text(top.get("authorDisplayName", ""), 200),
                                    title=f"Comment on: {title[:200]}",
                                    content=text,
                                    created_at_source=safe_dt(cpub),
                                    raw_json=json_dumps({"videoId": vid, "query": query, "likeCount": top.get("likeCount")}),
                                )
                                if c_ok:
                                    inserted += 1
                        except Exception as e:
                            # comments may be disabled; don't fail the whole sync
                            errors.append(f"comments {vid}: {e}")
                except Exception as e:
                    errors.append(f"query '{query}': {e}")

            cursor["published_after"] = new_after
            total = count_records(db, self.source)
            status = "success" if not (errors and inserted == 0) else "failed"
            update_sync_state(db, self.source, last_success_at=utcnow() if status == "success" else None,
                              last_status=status, last_error="; ".join(errors[:3]), last_cursor=cursor,
                              records_total=total, records_last_run=inserted)
        return {"source": self.source, "inserted": inserted, "status": status, "error": "; ".join(errors[:3])}
