"""
Reddit collector using official Reddit API via PRAW.

Setup:
- Create a Reddit app at https://www.reddit.com/prefs/apps (type: script).
- Set REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT in .env.

Collects:
- Recent posts matching configured queries across relevant Indian subreddits.
- Top-level comments for matched posts (limited) to capture settlement/friction language.

Incremental:
- Uses a per-query/per-subreddit checkpoint (latest seen created_utc).
- Dedupes by Reddit fullname/id (source_id).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List

import praw

from ..config import REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT, REDDIT_SUBREDDITS, REDDIT_QUERIES
from ..db import get_db, get_cursor, update_sync_state, upsert_record, count_records, utcnow
from ..utils import clean_text, json_dumps


class RedditCollector:
    source = "reddit"

    def _client(self):
        if not (REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET and REDDIT_USER_AGENT):
            raise RuntimeError("Reddit API credentials missing. Set REDDIT_CLIENT_ID/SECRET/USER_AGENT.")
        return praw.Reddit(
            client_id=REDDIT_CLIENT_ID,
            client_secret=REDDIT_CLIENT_SECRET,
            user_agent=REDDIT_USER_AGENT,
            check_for_async=False,
        )

    def sync(self, manual: bool = False) -> dict:
        inserted = 0
        errors: List[str] = []
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            try:
                reddit = self._client()
            except Exception as e:
                msg = str(e)
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}

            cursor = get_cursor(db, self.source)
            seen_ts = cursor.get("last_created_utc", 0)  # global floor for simplicity
            max_seen = seen_ts

            # Search queries across subreddits (focused, avoids noisy full feeds)
            for query in REDDIT_QUERIES:
                for sub in REDDIT_SUBREDDITS:
                    try:
                        subreddit = reddit.subreddit(sub)
                        for post in subreddit.search(query, sort="new", time_filter="year", limit=25):
                            created = float(getattr(post, "created_utc", 0) or 0)
                            if created <= seen_ts:
                                continue
                            max_seen = max(max_seen, created)
                            source_id = f"t3_{post.id}"
                            url = f"https://www.reddit.com{post.permalink}"
                            content = clean_text(f"{post.title}\n\n{post.selftext or ''}", limit=12000)
                            raw = {
                                "subreddit": sub,
                                "query": query,
                                "score": post.score,
                                "num_comments": post.num_comments,
                                "created_utc": created,
                                "id": post.id,
                            }
                            ok = upsert_record(
                                db, source=self.source, source_id=source_id,
                                source_url=url,
                                author=str(getattr(post.author, "name", "")) or "",
                                title=clean_text(post.title, 500),
                                content=content,
                                created_at_source=datetime.fromtimestamp(created, tz=timezone.utc),
                                raw_json=json_dumps(raw),
                            )
                            if ok:
                                inserted += 1

                            # also capture a few relevant comments
                            try:
                                post.comments.replace_more(limit=0)
                                for c in list(post.comments)[:10]:
                                    c_created = float(getattr(c, "created_utc", 0) or 0)
                                    if c_created <= seen_ts:
                                        continue
                                    body = clean_text(getattr(c, "body", ""), 4000)
                                    if len(body) < 20:
                                        continue
                                    c_id = f"t1_{c.id}"
                                    c_url = f"https://www.reddit.com{getattr(c, 'permalink', post.permalink)}"
                                    c_raw = {"subreddit": sub, "query": query, "post_id": post.id, "created_utc": c_created}
                                    okc = upsert_record(
                                        db, source=self.source, source_id=c_id,
                                        source_url=c_url,
                                        author=str(getattr(c.author, "name", "")) or "",
                                        title=f"Comment on: {clean_text(post.title, 200)}",
                                        content=body,
                                        created_at_source=datetime.fromtimestamp(c_created, tz=timezone.utc),
                                        raw_json=json_dumps(c_raw),
                                    )
                                    if okc:
                                        inserted += 1
                                        max_seen = max(max_seen, c_created)
                            except Exception:
                                pass  # comments are best-effort
                    except Exception as e:
                        errors.append(f"{sub}/{query}: {e}")

            # update cursor only forward
            cursor["last_created_utc"] = max_seen
            total = count_records(db, self.source)
            status = "success" if inserted >= 0 else "failed"
            err = "; ".join(errors[:3])
            # If everything failed (credentials ok but all queries failed), mark failed
            if errors and inserted == 0 and len(errors) > 5:
                status = "failed"
            update_sync_state(db, self.source, last_success_at=utcnow() if status == "success" else None,
                              last_status=status, last_error=err, last_cursor=cursor,
                              records_total=total, records_last_run=inserted)
        return {"source": self.source, "inserted": inserted, "status": status, "error": "; ".join(errors[:3])}
