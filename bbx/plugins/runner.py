"""Plugin discovery, metadata parsing, and safe execution (Section 12)."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bbx.config import get_bb_home


@dataclass
class PluginSpec:
    name: str
    path: Path
    mode: str = "oneshot"
    interval_s: float = 10.0
    timeout_s: float = 5.0
    enabled: bool = True


def parse_plugin_metadata(path: Path) -> PluginSpec:
    spec = PluginSpec(name=path.name, path=path)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:10]
    except OSError:
        return spec
    for line in lines:
        s = line.strip()
        if not s.startswith("#"):
            continue
        if "bb:mode=" in s:
            spec.mode = s.split("bb:mode=", 1)[1].split()[0]
        elif "bb:enabled=" in s:
            spec.enabled = s.split("bb:enabled=", 1)[1].split()[0].lower() == "true"
        elif "bb:timeout=" in s:
            raw = s.split("bb:timeout=", 1)[1].split()[0].rstrip("s")
            try:
                spec.timeout_s = float(raw)
            except ValueError:
                pass
        elif "bb:interval=" in s:
            raw = s.split("bb:interval=", 1)[1].split()[0].rstrip("s")
            try:
                spec.interval_s = float(raw)
            except ValueError:
                pass
    return spec


def discover_plugins(project_root: Path | None = None) -> list[PluginSpec]:
    dirs = [get_bb_home() / "plugins"]
    if project_root:
        dirs.append(project_root / ".bb" / "plugins")
    found: list[PluginSpec] = []
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.is_file() and os.access(p, os.X_OK):
                found.append(parse_plugin_metadata(p))
    return found


def run_plugin_oneshot(
    spec: PluginSpec,
    *,
    project_root: Path | None = None,
    extra_env_keys: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str], int]:
    """Run a oneshot plugin with minimal env allowlist. Returns (events, errors, malformed_count)."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", ""),
        "BB_PROJECT_ROOT": str(project_root or Path.cwd()),
    }
    for k in extra_env_keys or []:
        if k in os.environ:
            env[k] = os.environ[k]

    res = subprocess.run(
        [str(spec.path)],
        env=env,
        capture_output=True,
        text=True,
        timeout=spec.timeout_s,
        check=False,
    )
    events: list[dict[str, Any]] = []
    errors: list[str] = [ln for ln in res.stderr.splitlines() if ln.strip()]
    malformed = 0
    for line in res.stdout.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict) and ("msg" in obj or "anomaly" in obj):
                events.append(obj)
            else:
                malformed += 1
        except json.JSONDecodeError:
            malformed += 1
    return events, errors, malformed
