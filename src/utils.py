import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def safe_dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        # unix timestamp (sec or ms)
        v = float(value)
        if v > 1e12:
            v = v / 1000.0
        try:
            return datetime.fromtimestamp(v, tz=timezone.utc)
        except Exception:
            return None
    s = str(value).strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y/%m/%d %H:%M:%S",
        "%m/%d/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%d/%m/%Y %H:%M",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except Exception:
            continue
    try:
        # ISO-ish fallback
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def make_hash(*parts: Any) -> str:
    raw = "||".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def extract_google_sheet_id(link_or_id: str) -> str:
    """Accept a sheet URL, form URL (if it contains sheet id), or raw ID."""
    s = (link_or_id or "").strip()
    if not s:
        return ""
    # /spreadsheets/d/<id>/
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", s)
    if m:
        return m.group(1)
    # id=...
    qs = parse_qs(urlparse(s).query)
    if "id" in qs and qs["id"]:
        return qs["id"][0]
    # raw id-ish
    if re.fullmatch(r"[a-zA-Z0-9-_]{20,}", s):
        return s
    return ""


def json_dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def clean_text(text: Any, limit: int = 8000) -> str:
    s = str(text or "").strip()
    s = re.sub(r"\s+", " ", s)
    return s[:limit]


def truncate(s: str, n: int = 280) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[: n - 3] + "..."
