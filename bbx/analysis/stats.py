"""Pandas/NumPy analytics and memory leak detection (Section 10)."""

from __future__ import annotations

from typing import Any

import numpy as np

from bbx.analysis.detectors import AnomalyResult


def detect_memory_leak(
    samples: list[dict[str, Any]],
    *,
    min_window_s: float = 60.0,
    slope_mb_per_min_threshold: float = 5.0,
    r2_threshold: float = 0.8,
) -> AnomalyResult | None:
    """Detect linear RSS growth using NumPy polyfit."""
    if len(samples) < 5:
        return None
    ts = np.array([float(s["ts_ns"]) / 1e9 for s in samples], dtype=float)
    rss_mb = np.array([float(s["rss_bytes"]) / (1024.0 * 1024.0) for s in samples], dtype=float)
    duration_s = float(ts[-1] - ts[0])
    if duration_s < min_window_s:
        return None

    t_min = (ts - ts[0]) / 60.0
    slope, intercept = np.polyfit(t_min, rss_mb, 1)
    pred = slope * t_min + intercept
    ss_res = float(np.sum((rss_mb - pred) ** 2))
    ss_tot = float(np.sum((rss_mb - np.mean(rss_mb)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

    if slope > slope_mb_per_min_threshold and r2 >= r2_threshold:
        return AnomalyResult(
            detector="memory_leak",
            severity=3,
            ts_ns=int(samples[-1]["ts_ns"]),
            source="process",
            summary=f"Memory leak suspected: +{slope:.1f} MB/min (R^2={r2:.2f})",
            evidence={"slope_mb_per_min": round(float(slope), 2), "r2": round(r2, 3)},
            confidence="high" if r2 >= 0.9 else "medium",
        )
    return None


def compute_flaky_tests(rows: list[dict[str, Any]], min_runs: int = 5) -> list[dict[str, Any]]:
    """Compute flakiness score per test_id."""
    by_test: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_test.setdefault(str(r["test_id"]), []).append(r)

    out: list[dict[str, Any]] = []
    for test_id, items in by_test.items():
        n = len(items)
        if n < min_runs:
            out.append({"test_id": test_id, "runs": n, "status": "insufficient data", "flaky_score": 0.0})
            continue
        statuses = [str(x["status"]) for x in items]
        flips = sum(1 for i in range(1, n) if statuses[i] != statuses[i - 1])
        distinct_fails = len({x["run_id"] for x in items if x["status"] in ("failed", "error")})
        score = flips / (n - 1)
        if score >= 0.2 and distinct_fails >= 2:
            out.append(
                {
                    "test_id": test_id,
                    "runs": n,
                    "flips": flips,
                    "flaky_score": round(score, 3),
                    "status": "flaky",
                }
            )
    out.sort(key=lambda x: float(x.get("flaky_score", 0.0)), reverse=True)
    return out


def compute_slow_tests(rows: list[dict[str, Any]], min_runs: int = 5) -> list[dict[str, Any]]:
    """Detect slow test regressions (last 3 median > 1.5x prior p95)."""
    by_test: dict[str, list[float]] = {}
    for r in rows:
        if r.get("duration_ms") is not None:
            by_test.setdefault(str(r["test_id"]), []).append(float(r["duration_ms"]))

    out: list[dict[str, Any]] = []
    for test_id, durs in by_test.items():
        if len(durs) < min_runs:
            continue
        recent = float(np.median(durs[-3:]))
        prior = durs[:-3] if len(durs) > 3 else durs
        p95 = float(np.percentile(prior, 95))
        if p95 > 0 and recent > 1.5 * p95:
            out.append(
                {
                    "test_id": test_id,
                    "runs": len(durs),
                    "recent_median_ms": round(recent, 2),
                    "prior_p95_ms": round(p95, 2),
                    "ratio": round(recent / p95, 2),
                }
            )
    return out
