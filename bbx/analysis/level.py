"""Level inference and multi-line stack trace grouping."""

from __future__ import annotations

import json
import re
from typing import Any

_LEVEL_MAP = {
    "trace": "debug",
    "debug": "debug",
    "info": "info",
    "warn": "warn",
    "warning": "warn",
    "err": "error",
    "error": "error",
    "fatal": "fatal",
    "crit": "fatal",
    "critical": "fatal",
    "panic": "fatal",
}

_LOGFMT_LEVEL_RE = re.compile(r"(?:^|\s)level=([A-Za-z]+)(?:\s|$)")

_FATAL_PREFIXES = (
    "FATAL",
    "CRITICAL",
    "panic:",
    "Segmentation fault",
    "Killed",
    "Out of memory",
)

_ERROR_PREFIXES = (
    "ERROR",
    "ERR",
    "Traceback (most recent call last)",
    "Exception in thread",
    "UnhandledPromiseRejection",
    "npm ERR!",
)

_WARN_PREFIXES = ("WARN", "WARNING")

_CONTINUATION_RE = re.compile(r"^(?:\s+|at\s+|File\s+\"|Caused by:|\.\.\.\s+\d+\s+more)")


def infer_level(message: str, stream: str = "stdout") -> tuple[str, dict[str, Any]]:
    """Infer log level and extract any structured fields from a line."""
    stripped = message.strip()
    fields: dict[str, Any] = {}

    # 1. Structured JSON line
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                fields.update(obj)
                raw_lvl = obj.get("level") or obj.get("severity") or obj.get("lvl")
                if isinstance(raw_lvl, str):
                    mapped = _LEVEL_MAP.get(raw_lvl.lower())
                    if mapped:
                        return mapped, fields
        except json.JSONDecodeError:
            pass

    # 1b. Logfmt level=
    m = _LOGFMT_LEVEL_RE.search(stripped)
    if m:
        mapped = _LEVEL_MAP.get(m.group(1).lower())
        if mapped:
            return mapped, fields

    # 2. Known prefixes
    for p in _FATAL_PREFIXES:
        if stripped.startswith(p) or f" {p} " in stripped:
            return "fatal", fields
    for p in _ERROR_PREFIXES:
        if stripped.startswith(p) or f" {p} " in stripped:
            return "error", fields
    for p in _WARN_PREFIXES:
        if stripped.startswith(p) or f" {p} " in stripped:
            return "warn", fields

    # 3. Stream fallback
    if stream == "stderr":
        return "warn", fields

    # 4. Default
    return "info", fields


def is_stack_continuation(line: str, prev_level: str) -> bool:
    """Return True if line looks like a stack trace continuation of an error/fatal event."""
    if prev_level not in ("error", "fatal"):
        return False
    return bool(_CONTINUATION_RE.match(line))
