"""Configuration management for Blackbox."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore[import-not-found,no-redef]


def get_bb_home() -> Path:
    """Return the Blackbox data directory (~/.bb or $BB_HOME)."""
    env_home = os.environ.get("BB_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return Path.home() / ".bb"


def get_db_path() -> Path:
    """Return the SQLite database path."""
    return get_bb_home() / "bb.db"


def get_logs_dir() -> Path:
    """Return the logs directory."""
    return get_bb_home() / "logs"


def get_config_path() -> Path:
    """Return the global config file path."""
    return get_bb_home() / "config.toml"


def ensure_bb_home() -> Path:
    """Ensure ~/.bb and subdirectories exist."""
    home = get_bb_home()
    home.mkdir(parents=True, exist_ok=True)
    (home / "logs").mkdir(exist_ok=True)
    (home / "plugins").mkdir(exist_ok=True)
    return home


def get_or_create_secret_key() -> bytes:
    """Return the per-install HMAC secret key (0600 permissions)."""
    ensure_bb_home()
    key_path = get_bb_home() / "secret.key"
    if key_path.exists():
        return key_path.read_bytes()
    key = secrets.token_bytes(32)
    fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    return key


@dataclass
class AnalysisConfig:
    silent_gap_floor_s: float = 10.0
    error_burst_count: int = 5
    error_burst_window_s: float = 3.0
    snapshot_globs: list[str] = field(default_factory=list)


@dataclass
class ProcessConfig:
    name: str
    cmd: str
    depends_on: list[str] = field(default_factory=list)
    health: dict[str, Any] = field(default_factory=dict)
    quiet: bool = False


@dataclass
class BlackboxConfig:
    project_name: str = ""
    processes: list[ProcessConfig] = field(default_factory=list)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    retention_days: int = 30
    max_db_size_mb: int = 2048
    redact_enabled: bool = True
    extra_redact_patterns: list[str] = field(default_factory=list)
    plugin_env_allowlist: list[str] = field(default_factory=list)


def _parse_duration_s(val: Any, default: float) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s.endswith("ms"):
            return float(s[:-2]) / 1000.0
        if s.endswith("s"):
            return float(s[:-1])
        if s.endswith("m"):
            return float(s[:-1]) * 60.0
        return float(s)
    return default


def load_config(project_root: Path | None = None) -> BlackboxConfig:
    """Load global ~/.bb/config.toml and optional project bb.toml."""
    cfg = BlackboxConfig()
    global_path = get_config_path()
    if global_path.exists():
        with global_path.open("rb") as f:
            data = tomllib.load(f)
        _apply_toml(cfg, data)

    if project_root is not None:
        proj_path = project_root / "bb.toml"
        if proj_path.exists():
            with proj_path.open("rb") as f:
                data = tomllib.load(f)
            _apply_toml(cfg, data)
    return cfg


def _apply_toml(cfg: BlackboxConfig, data: dict[str, Any]) -> None:
    proj = data.get("project", {})
    if isinstance(proj, dict) and "name" in proj:
        cfg.project_name = str(proj["name"])

    procs = data.get("process", [])
    if isinstance(procs, list):
        cfg.processes = []
        for p in procs:
            if isinstance(p, dict) and "name" in p and "cmd" in p:
                cfg.processes.append(
                    ProcessConfig(
                        name=str(p["name"]),
                        cmd=str(p["cmd"]),
                        depends_on=[str(x) for x in p.get("depends_on", [])],
                        health=dict(p.get("health", {})),
                        quiet=bool(p.get("quiet", False)),
                    )
                )

    ana = data.get("analysis", {})
    if isinstance(ana, dict):
        if "silent_gap_floor" in ana:
            cfg.analysis.silent_gap_floor_s = _parse_duration_s(
                ana["silent_gap_floor"], cfg.analysis.silent_gap_floor_s
            )
        eb = ana.get("error_burst", {})
        if isinstance(eb, dict):
            if "count" in eb:
                cfg.analysis.error_burst_count = int(eb["count"])
            if "window" in eb:
                cfg.analysis.error_burst_window_s = _parse_duration_s(
                    eb["window"], cfg.analysis.error_burst_window_s
                )
        if "snapshot_globs" in ana and isinstance(ana["snapshot_globs"], list):
            cfg.analysis.snapshot_globs = [str(x) for x in ana["snapshot_globs"]]

    ret = data.get("retention", {})
    if isinstance(ret, dict):
        if "days" in ret:
            cfg.retention_days = int(ret["days"])
        if "max_size_mb" in ret:
            cfg.max_db_size_mb = int(ret["max_size_mb"])

    rec = data.get("recorder", {})
    if isinstance(rec, dict):
        if "redact" in rec:
            cfg.redact_enabled = bool(rec["redact"])
        if "redact_patterns" in rec and isinstance(rec["redact_patterns"], list):
            cfg.extra_redact_patterns = [str(x) for x in rec["redact_patterns"]]

    plg = data.get("plugins", {})
    if isinstance(plg, dict) and "env_allowlist" in plg:
        cfg.plugin_env_allowlist = [str(x) for x in plg["env_allowlist"]]
