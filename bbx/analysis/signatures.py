"""Message signature normalization (Section 8.5)."""

from __future__ import annotations

import hashlib
import re

_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_TS_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:z|[+-]\d{2}:?\d{2})?\b")
_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
_PATH_RE = re.compile(r"(?:/[\w.\-]+)+")
_QUOTED_RE = re.compile(r"\"[^\"]*\"|'[^']*'")
_HEX_RE = re.compile(r"\b(?:0x)?[0-9a-f]{8,}\b")
_NUM_RE = re.compile(r"\b\d+\b")
_WS_RE = re.compile(r"\s+")


def normalize_message(message: str) -> str:
    """Normalize a log message for grouping and signature hashing."""
    s = message.lower()
    s = _UUID_RE.sub("<uuid>", s)
    s = _TS_RE.sub("<ts>", s)
    s = _IP_RE.sub("<ip>", s)
    s = _PATH_RE.sub("<path>", s)
    s = _QUOTED_RE.sub("<str>", s)
    s = _HEX_RE.sub("<hex>", s)
    s = _NUM_RE.sub("<num>", s)
    s = _WS_RE.sub(" ", s).strip()
    return s[:200]


def message_signature(message: str) -> str:
    """Return an 8-byte hex blake2b signature for a normalized message."""
    norm = normalize_message(message)
    return hashlib.blake2b(norm.encode("utf-8"), digest_size=8).hexdigest()
