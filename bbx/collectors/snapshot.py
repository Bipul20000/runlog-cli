"""Environment snapshot collector (Section 9.1)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from bbx.config import get_or_create_secret_key

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"

DEFAULT_LOCKFILES = [
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "requirements.txt",
    "Pipfile.lock",
    "Cargo.lock",
    "go.sum",
    "Gemfile.lock",
]


def run_bash_collector(rel_path: str, args: list[str] | None = None) -> list[dict[str, Any]]:
    """Run a Bash collector script and parse JSON lines."""
    script = SCRIPTS_DIR / rel_path
    if not script.exists():
        return []
    res = subprocess.run(
        ["bash", str(script), *(args or [])],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    out: list[dict[str, Any]] = []
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except json.JSONDecodeError:
            continue
    return out


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_snapshot(project_root: Path, extra_globs: list[str] | None = None) -> dict[str, Any]:
    """Collect a full environment snapshot without storing raw secret values."""
    git_rows = run_bash_collector("collect/git_state.sh", [str(project_root)])
    git_info = git_rows[0] if git_rows else {"in_git": False}

    sys_rows = run_bash_collector("collect/sysinfo.sh")
    sys_info = sys_rows[0] if sys_rows else {}

    ports = run_bash_collector("collect/ports.sh")

    lockfiles: dict[str, str] = {}
    for name in DEFAULT_LOCKFILES:
        p = project_root / name
        if p.is_file():
            lockfiles[name] = _sha256_file(p)

    files: dict[str, str] = {}
    for pattern in [".env.example", "docker-compose*.yml", "Dockerfile", *(extra_globs or [])]:
        for p in project_root.glob(pattern):
            if p.is_file():
                files[str(p.relative_to(project_root))] = _sha256_file(p)

    key = get_or_create_secret_key()
    env_names = sorted(os.environ.keys())
    value_hashes: dict[str, str] = {}
    for k in env_names:
        val = os.environ[k].encode("utf-8", errors="replace")
        value_hashes[k] = hmac.new(key, val, hashlib.sha256).hexdigest()

    missing_vs_example: list[str] = []
    env_example = project_root / ".env.example"
    if env_example.is_file():
        for line in env_example.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            var_name = s.split("=", 1)[0].strip()
            if var_name and var_name not in os.environ:
                missing_vs_example.append(var_name)

    return {
        "git": git_info,
        "lockfiles": lockfiles,
        "env": {
            "names": env_names,
            "value_hashes": value_hashes,
            "missing_vs_example": missing_vs_example,
        },
        "ports": ports,
        "files": files,
        "system": sys_info,
    }
