"""Green-vs-red environment diff engine with risk ranking (Section 9.3)."""

from __future__ import annotations

from typing import Any


def diff_snapshots(green: dict[str, Any], red: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare a green snapshot against a red snapshot and rank changes by risk."""
    changes: list[dict[str, Any]] = []

    # High: env vars missing or value changed
    g_env = green.get("env", {}).get("value_hashes", {})
    r_env = red.get("env", {}).get("value_hashes", {})
    for k in sorted(set(g_env) | set(r_env)):
        if k in g_env and k not in r_env:
            changes.append({"risk": "high", "category": "env", "detail": f"env var removed: {k}"})
        elif k not in g_env and k in r_env:
            changes.append({"risk": "medium", "category": "env", "detail": f"env var added: {k}"})
        elif g_env[k] != r_env[k]:
            changes.append({"risk": "high", "category": "env", "detail": f"env var changed: {k}"})

    # High: lockfiles changed
    g_lock = green.get("lockfiles", {})
    r_lock = red.get("lockfiles", {})
    for k in sorted(set(g_lock) | set(r_lock)):
        if g_lock.get(k) != r_lock.get(k):
            changes.append({"risk": "high", "category": "lockfile", "detail": f"lockfile changed: {k}"})

    # High: config files changed
    g_files = green.get("files", {})
    r_files = red.get("files", {})
    for k in sorted(set(g_files) | set(r_files)):
        if g_files.get(k) != r_files.get(k):
            changes.append({"risk": "high", "category": "file", "detail": f"config file changed: {k}"})

    # High: previously listening port missing
    g_ports = {int(p["port"]) for p in green.get("ports", []) if "port" in p}
    r_ports = {int(p["port"]) for p in red.get("ports", []) if "port" in p}
    for p in sorted(g_ports - r_ports):
        changes.append({"risk": "high", "category": "port", "detail": f"port {p} no longer listening"})

    # Medium: git head changed
    g_head = green.get("git", {}).get("head")
    r_head = red.get("git", {}).get("head")
    if g_head and r_head and g_head != r_head:
        changes.append(
            {"risk": "medium", "category": "git", "detail": f"git HEAD changed: {g_head[:8]} -> {r_head[:8]}"}
        )

    # Low: system differences
    g_disk = green.get("system", {}).get("disk_free_gb")
    r_disk = red.get("system", {}).get("disk_free_gb")
    if g_disk is not None and r_disk is not None and g_disk != r_disk:
        changes.append(
            {"risk": "low", "category": "system", "detail": f"disk_free_gb: {g_disk} -> {r_disk}"}
        )

    order = {"high": 0, "medium": 1, "low": 2}
    changes.sort(key=lambda c: order.get(str(c["risk"]), 3))
    return changes
