"""Timestamp normalization across sources (Section 8.2)."""

from __future__ import annotations

import re
from datetime import datetime, timezone

_ISO_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\b"
)
_HMS_RE = re.compile(r"\[?(\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?)\]?")
_FIVE_SEC_NS = 5_000_000_000


def parse_source_timestamp_ns(line: str, capture_ns: int) -> int | None:
    """Try to parse a timestamp from `line` and validate it against `capture_ns`."""
    cap_dt = datetime.fromtimestamp(capture_ns / 1_000_000_000, tz=timezone.utc)
    candidate_ns: int | None = None

    m_iso = _ISO_RE.search(line)
    if m_iso:
        raw = m_iso.group(1).replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                local_dt = dt.astimezone()
                cand_local = int(local_dt.timestamp() * 1_000_000_000)
                if abs(cand_local - capture_ns) <= _FIVE_SEC_NS:
                    return cand_local
                dt_utc = dt.replace(tzinfo=timezone.utc)
                cand_utc = int(dt_utc.timestamp() * 1_000_000_000)
                if abs(cand_utc - capture_ns) <= _FIVE_SEC_NS:
                    return cand_utc
                return None
            candidate_ns = int(dt.timestamp() * 1_000_000_000)
        except ValueError:
            return None
    else:
        m_hms = _HMS_RE.search(line)
        if m_hms:
            hms = m_hms.group(1)
            fmt = "%H:%M:%S.%f" if "." in hms else "%H:%M:%S"
            try:
                t = datetime.strptime(hms, fmt).time()
                dt_local = datetime.combine(cap_dt.astimezone().date(), t).astimezone()
                cand_local = int(dt_local.timestamp() * 1_000_000_000)
                if abs(cand_local - capture_ns) <= _FIVE_SEC_NS:
                    return cand_local
                dt_utc = datetime.combine(cap_dt.date(), t, tzinfo=timezone.utc)
                cand_utc = int(dt_utc.timestamp() * 1_000_000_000)
                if abs(cand_utc - capture_ns) <= _FIVE_SEC_NS:
                    return cand_utc
                return None
            except ValueError:
                return None

    if candidate_ns is not None and abs(candidate_ns - capture_ns) <= _FIVE_SEC_NS:
        return candidate_ns
    return None
