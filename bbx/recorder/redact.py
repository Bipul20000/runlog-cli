"""Secret redaction for log lines and snapshots."""

from __future__ import annotations

import re

DEFAULT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{20,}\b")),
    ("sk_token", re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b")),
    ("bearer", re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9\-._~+/]+=*")),
    (
        "private_key",
        re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----.*?-----END (?:[A-Z]+ )?PRIVATE KEY-----", re.S),
    ),
    (
        "password_kv",
        re.compile(r"(?i)(\b(?:password|passwd|pwd)\s*[=:]\s*)([^\s,;\"']+|\"[^\"]*\"|'[^']*')"),
    ),
    (
        "secret_kv",
        re.compile(
            r"(?i)(\b(?:api[_-]?key|token|secret|authorization|auth_token|access_token)\s*[=:]\s*)([A-Za-z0-9\-._~+/]{8,}=*)"
        ),
    ),
]


class Redactor:
    """Applies built-in and custom redaction patterns to text."""

    def __init__(self, extra_patterns: list[str] | None = None, enabled: bool = True) -> None:
        self.enabled = enabled
        self.patterns: list[tuple[str, re.Pattern[str]]] = list(DEFAULT_PATTERNS)
        for idx, pat in enumerate(extra_patterns or []):
            self.patterns.append((f"custom_{idx}", re.compile(pat)))

    def redact(self, text: str) -> str:
        if not self.enabled or not text:
            return text
        out = text
        for kind, pat in self.patterns:
            if kind in ("bearer", "password_kv", "secret_kv"):
                out = pat.sub(rf"\1[REDACTED:{kind}]", out)
            else:
                out = pat.sub(f"[REDACTED:{kind}]", out)
        return out


_DEFAULT_REDACTOR = Redactor()


def redact_line(text: str) -> str:
    """Redact secrets from a single line using default patterns."""
    return _DEFAULT_REDACTOR.redact(text)
