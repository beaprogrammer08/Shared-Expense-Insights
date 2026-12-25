"""
Background scheduler for continuous ingestion + analysis.

Runs inside the Streamlit process (safe for a local/demo deployment).
For production, run as a separate worker process.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import traceback

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from .config import SYNC_FORM_MINUTES, SYNC_REDDIT_HOURS, SYNC_SOCIAL_HOURS, SYNC_REVIEWS_HOURS, TIMEZONE
from .db import get_db, update_sync_state, utcnow
from .collectors.google_form import GoogleFormCollector
from .collectors.reddit_collector import RedditCollector
from .collectors.youtube_collector import YouTubeCollector
from .collectors.play_store_collector import PlayStoreCollector
from .collectors.app_store_collector import AppStoreCollector
from .analysis.openai_analyzer import analyze_pending


_scheduler: BackgroundScheduler | None = None


def _run_job(name: str, fn):
    def wrapper():
        try:
            result = fn()
            # after any ingestion, analyze pending
            try:
                analyze_pending(limit=40)
            except Exception:
                pass
            try:
                _update_next_runs()
            except Exception:
                pass
            return result
        except Exception as e:
            with get_db() as db:
                update_sync_state(db, name, last_status="failed", last_error=f"{e}\n{traceback.format_exc()[:1000]}", last_sync_at=utcnow())
            try:
                _update_next_runs()
            except Exception:
                pass
    return wrapper


def sync_google_form():
    return GoogleFormCollector().sync()

def sync_reddit():
    return RedditCollector().sync()

def sync_youtube():
    return YouTubeCollector().sync()

def sync_play_store():
    return PlayStoreCollector().sync()

def sync_app_store():
    return AppStoreCollector().sync()


def get_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler
    _scheduler = BackgroundScheduler(timezone=TIMEZONE)
    # jobs
    _scheduler.add_job(_run_job("google_form", sync_google_form), IntervalTrigger(minutes=SYNC_FORM_MINUTES),
                       id="sync_google_form", replace_existing=True, next_run_time=datetime.now())
    _scheduler.add_job(_run_job("reddit", sync_reddit), IntervalTrigger(hours=SYNC_REDDIT_HOURS),
                       id="sync_reddit", replace_existing=True, next_run_time=datetime.now() + timedelta(minutes=1))
    _scheduler.add_job(_run_job("youtube", sync_youtube), IntervalTrigger(hours=SYNC_SOCIAL_HOURS),
                       id="sync_youtube", replace_existing=True, next_run_time=datetime.now() + timedelta(minutes=2))
    _scheduler.add_job(_run_job("play_store", sync_play_store), IntervalTrigger(hours=SYNC_REVIEWS_HOURS),
                       id="sync_play_store", replace_existing=True, next_run_time=datetime.now() + timedelta(minutes=3))
    _scheduler.add_job(_run_job("app_store", sync_app_store), IntervalTrigger(hours=SYNC_REVIEWS_HOURS),
                       id="sync_app_store", replace_existing=True, next_run_time=datetime.now() + timedelta(minutes=4))
    # periodic analysis sweep (in case some records remain)
    _scheduler.add_job(lambda: analyze_pending(limit=60), IntervalTrigger(minutes=15),
                       id="analyze_pending", replace_existing=True, next_run_time=datetime.now() + timedelta(minutes=5))
    _scheduler.start()
    _update_next_runs()
    return _scheduler


def _update_next_runs():
    if not _scheduler:
        return
    mapping = {
        "sync_google_form": "google_form",
        "sync_reddit": "reddit",
        "sync_youtube": "youtube",
        "sync_play_store": "play_store",
        "sync_app_store": "app_store",
    }
    with get_db() as db:
        for job_id, source in mapping.items():
            job = _scheduler.get_job(job_id)
            if job and job.next_run_time:
                update_sync_state(db, source, next_sync_at=job.next_run_time.astimezone().astimezone())


def trigger_sync(source: str) -> dict:
    mapping = {
        "google_form": sync_google_form,
        "reddit": sync_reddit,
        "youtube": sync_youtube,
        "play_store": sync_play_store,
        "app_store": sync_app_store,
    }
    if source not in mapping:
        return {"source": source, "status": "failed", "error": "Unknown source"}
    result = mapping[source]()
    # run analysis after manual sync
    try:
        analyze_pending(limit=100)
    except Exception:
        pass
    _update_next_runs()
    return result


def scheduler_status() -> list[dict]:
    if not _scheduler:
        return []
    out = []
    for job in _scheduler.get_jobs():
        out.append({
            "id": job.id,
            "next_run_time": str(job.next_run_time) if job.next_run_time else None,
        })
    return out
