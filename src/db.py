import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import (
    Column, DateTime, Integer, String, Text, UniqueConstraint, create_engine, text
)
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DATABASE_URL, BASE_DIR

# Ensure sqlite directory exists
if DATABASE_URL.startswith("sqlite"):
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if db_path.startswith("./"):
        db_path = (BASE_DIR / db_path[2:]).as_posix()
    Pathish = __import__("pathlib").Path(db_path).parent
    Pathish.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=True, autocommit=False, future=True)
Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Record(Base):
    __tablename__ = "records"
    id = Column(Integer, primary_key=True)
    source = Column(String(50), index=True, nullable=False)  # google_form, reddit, youtube, play_store, app_store
    source_id = Column(String(255), nullable=False)  # unique id from source or hash
    source_url = Column(Text, default="")
    author = Column(String(255), default="")
    title = Column(Text, default="")
    content = Column(Text, default="")
    created_at_source = Column(DateTime, nullable=True)
    collected_at = Column(DateTime, default=utcnow, nullable=False)
    raw_json = Column(Text, default="{}")
    # analysis fields
    analyzed = Column(Integer, default=0)  # 0/1
    analysis_json = Column(Text, default="{}")
    analysis_error = Column(Text, default="")

    __table_args__ = (UniqueConstraint("source", "source_id", name="uq_source_source_id"),)


class SyncState(Base):
    __tablename__ = "sync_state"
    id = Column(Integer, primary_key=True)
    source = Column(String(50), unique=True, nullable=False)
    last_sync_at = Column(DateTime, nullable=True)
    last_success_at = Column(DateTime, nullable=True)
    next_sync_at = Column(DateTime, nullable=True)
    last_cursor = Column(Text, default="{}")  # JSON: timestamps/ids/checkpoints
    last_status = Column(String(30), default="never")  # never/running/success/failed
    last_error = Column(Text, default="")
    records_total = Column(Integer, default=0)
    records_last_run = Column(Integer, default=0)


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String(100), primary_key=True)
    value = Column(Text, default="")


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    # seed sync_state rows
    sources = ["google_form", "reddit", "youtube", "play_store", "app_store"]
    with SessionLocal() as db:
        existing = {r.source for r in db.query(SyncState).all()}
        for s in sources:
            if s not in existing:
                db.add(SyncState(source=s, last_status="never", last_cursor="{}"))
        db.commit()


@contextmanager
def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_setting(db, key: str, default: str = "") -> str:
    row = db.get(Setting, key)
    return row.value if row else default


def set_setting(db, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))


def get_cursor(db, source: str) -> dict:
    row = db.query(SyncState).filter_by(source=source).first()
    if not row or not row.last_cursor:
        return {}
    try:
        return json.loads(row.last_cursor)
    except Exception:
        return {}


def update_sync_state(db, source: str, **kwargs: Any) -> None:
    row = db.query(SyncState).filter_by(source=source).first()
    if not row:
        row = SyncState(source=source)
        db.add(row)
    for k, v in kwargs.items():
        if k == "last_cursor" and isinstance(v, dict):
            v = json.dumps(v)
        setattr(row, k, v)


def upsert_record(db, *, source: str, source_id: str, **fields: Any) -> bool:
    """Insert record if new. Returns True if inserted."""
    exists = db.query(Record.id).filter_by(source=source, source_id=str(source_id)).first()
    if exists:
        return False
    rec = Record(source=source, source_id=str(source_id), **fields)
    db.add(rec)
    return True


def mark_analyzed(db, record_id: int, analysis: dict, error: str = "") -> None:
    row = db.get(Record, record_id)
    if not row:
        return
    row.analyzed = 1 if not error else 0
    row.analysis_json = json.dumps(analysis, ensure_ascii=False)
    row.analysis_error = error


def count_records(db, source: Optional[str] = None) -> int:
    q = db.query(Record)
    if source:
        q = q.filter_by(source=source)
    return q.count()
