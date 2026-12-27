"""
Reddit collector using the official Reddit API via PRAW.

Setup:
- Create a Reddit "script" app at https://www.reddit.com/prefs/apps
- Set REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT in .env

Design:
- Multi-subreddit search (one API call per query across Indian travel, flatmate,
  personal-finance and city communities) to avoid rate limits.
- Strict relevance gating so generic financial advice / payment complaints are not
  collected as shared-expense evidence.
- Collects relevant top-level comments from matched posts (user-initiated narratives).
- Per-query incremental cursor (published after last seen timestamp) plus DB unique
  constraint on (source, source_id) for dedupe; history is never overwritten.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import List

import praw
from prawcore.exceptions import Forbidden, NotFound, RequestException, TooManyRequests

from ..analysis.relevance import check_relevance
from ..config import (
    REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT,
    REDDIT_SUBREDDITS, REDDIT_QUERIES,
)
from ..db import get_db, get_cursor, update_sync_state, upsert_record, count_records, utcnow
from ..utils import clean_text, json_dumps


class RedditCollector:
    source = "reddit"

    def _client(self):
        if not (REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET and REDDIT_USER_AGENT):
            raise RuntimeError(
                "Reddit API credentials missing. Set REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET / "
                "REDDIT_USER_AGENT in .env (official Reddit API script app)."
            )
        return praw.Reddit(
            client_id=REDDIT_CLIENT_ID,
            client_secret=REDDIT_CLIENT_SECRET,
            user_agent=REDDIT_USER_AGENT,
            check_for_async=False,
        )

    def sync(self, manual: bool = False) -> dict:
        inserted = 0
        screened = 0
        errors: List[str] = []
        with get_db() as db:
            update_sync_state(db, self.source, last_sync_at=utcnow(), last_status="running", last_error="")
            try:
                reddit = self._client()
                # Validate credentials before starting the sync
                reddit.user.me()
            except Exception as e:
                msg = f"Reddit API authentication failed: {e}"
                update_sync_state(db, self.source, last_status="failed", last_error=msg)
                return {"source": self.source, "inserted": 0, "status": "failed", "error": msg}

            cursor = get_cursor(db, self.source)
            checkpoints = cursor.get("query_after", {}) or {}
            multi = reddit.subreddit("+".join(REDDIT_SUBREDDITS[:20]))

            for query in REDDIT_QUERIES:
                # Per-query cursor so older comments on newly matched posts are not lost
                after = float(checkpoints.get(query, 0) or 0)
                max_seen = after
                try:
                    posts = list(multi.search(query, sort="new", time_filter="year", limit=40))
                except TooManyRequests:
                    errors.append(f"Rate limited on query '{query}'")
                    time.sleep(2)
                    continue
                except (Forbidden, NotFound, RequestException) as e:
                    errors.append(f"query '{query}': {e}")
                    continue
                except Exception as e:
                    errors.append(f"query '{query}': {e}")
                    continue

                for post in posts:
                    try:
                        created = float(getattr(post, "created_utc", 0) or 0)
                        max_seen = max(max_seen, created)
                        title = clean_text(getattr(post, "title", ""), 500)
                        body = clean_text(getattr(post, "selftext", "") or "", 12000)
                        relevant, rel_reason, _ = check_relevance(body, "reddit", title)
                        screened += 1
                        if not relevant or created <= after:
                            continue
                        sub = str(getattr(post, "subreddit", "") or "")
                        source_id = f"t3_{post.id}"
                        url = f"https://www.reddit.com{post.permalink}"
                        raw = {
                            "subreddit": sub, "query": query, "score": getattr(post, "score", 0),
                            "num_comments": getattr(post, "num_comments", 0),
                            "created_utc": created, "id": post.id, "relevance_reason": rel_reason,
                        }
                        ok = upsert_record(
                            db, source=self.source, source_id=source_id,
                            source_url=url,
                            author=str(getattr(getattr(post, "author", None), "name", "")) or "",
                            title=title,
                            content=clean_text(f"{title}\n\n{body}", 12000),
                            created_at_source=datetime.fromtimestamp(created, tz=timezone.utc),
                            raw_json=json_dumps(raw),
                        )
                        if ok:
                            inserted += 1

                        # Top-level comments that themselves describe shared-expense behaviour
                        try:
                            post.comments.replace_more(limit=0)
                            for c in list(post.comments)[:15]:
                                c_body = clean_text(getattr(c, "body", "") or "", 4000)
                                c_rel, c_reason, _ = check_relevance(c_body, "reddit", title)
                                screened += 1
                                if not c_rel or len(c_body) < 40:
                                    continue
                                c_created = float(getattr(c, "created_utc", 0) or 0)
                                if c_created <= after:
                                    continue
                                c_id = f"t1_{c.id}"
                                c_url = f"https://www.reddit.com{getattr(c, 'permalink', post.permalink)}"
                                c_raw = {
                                    "subreddit": sub, "query": query, "post_id": post.id,
                                    "created_utc": c_created, "relevance_reason": c_reason,
                                }
                                okc = upsert_record(
                                    db, source=self.source, source_id=c_id,
                                    source_url=c_url,
                                    author=str(getattr(getattr(c, "author", None), "name", "")) or "",
                                    title=f"Comment on: {title[:200]}",
                                    content=c_body,
                                    created_at_source=datetime.fromtimestamp(c_created, tz=timezone.utc),
                                    raw_json=json_dumps(c_raw),
                                )
                                if okc:
                                    inserted += 1
                                    max_seen = max(max_seen, c_created)
                        except Exception:
                            pass  # comment loading is best-effort
                    except Exception as e:
                        errors.append(f"post {getattr(post, 'id', '?')}: {e}")
                if max_seen > after:
                    checkpoints[query] = max_seen
                time.sleep(0.4)  # polite API pacing

            cursor["query_after"] = checkpoints
            total = count_records(db, self.source)
            status = "success" if not errors else ("failed" if inserted == 0 else "partial")
            update_sync_state(
                db, self.source,
                last_success_at=utcnow() if status in ("success", "partial") else None,
                last_status=status,
                last_error="; ".join(errors[:3]),
                last_cursor=cursor,
                records_total=total,
                records_last_run=inserted,
            )
        return {
            "source": self.source, "inserted": inserted, "screened": screened,
            "status": status, "error": "; ".join(errors[:3]),
        }
