"""Pure anomaly detectors and incident report generation."""

from __future__ import annotations

import json
import re
import signal
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from bbx.analysis.signatures import message_signature, normalize_message

_FATAL_PATTERNS = re.compile(
    r"(?i)\b(?:panic|segfault|segmentation fault|oom|out of memory|killed)\b"
)

_SUGGESTED_STEPS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)econnrefused|connection refused"), "Check if the target service is listening (`bb ports`)."),
    (re.compile(r"(?i)eaddrinuse|address already in use"), "Find and stop the process holding the port (`bb ports --kill <port>`)."),
    (re.compile(r"(?i)missing|not found|env"), "Compare `.env` against `.env.example` (`bb doctor`)."),
    (re.compile(r"(?i)oom|out of memory|killed"), "Check memory usage and resource limits in the Resources view."),
]


@dataclass
class AnomalyResult:
    detector: str
    severity: int
    ts_ns: int
    source: str
    summary: str
    evidence: dict[str, Any]
    confidence: str


def detect_crash(run: dict[str, Any], events: list[dict[str, Any]]) -> list[AnomalyResult]:
    """Detect non-zero exit or signal termination."""
    exit_code = run.get("exit_code")
    sig = run.get("signal")
    if exit_code is None and sig is None:
        return []
    if exit_code == 0 and sig is None:
        return []

    ts_ns = int(run.get("ended_ns") or (events[-1]["ts_ns"] if events else run["started_ns"]))
    source = str(run.get("name", "process"))
    ev_ids = [int(e["id"]) for e in events[-5:] if "id" in e]
    if sig is not None:
        try:
            sig_name = signal.Signals(int(sig)).name
        except ValueError:
            sig_name = f"SIG{sig}"
        summary = f"Process '{source}' killed by {sig_name} (signal {sig})"
        return [
            AnomalyResult(
                detector="crash",
                severity=5,
                ts_ns=ts_ns,
                source=source,
                summary=summary,
                evidence={"event_ids": ev_ids, "signal": sig, "signal_name": sig_name},
                confidence="high",
            )
        ]

    summary = f"Process '{source}' exited with code {exit_code}"
    return [
        AnomalyResult(
            detector="crash",
            severity=5,
            ts_ns=ts_ns,
            source=source,
            summary=summary,
            evidence={"event_ids": ev_ids, "exit_code": exit_code},
            confidence="high",
        )
    ]


def detect_fatal_log(events: list[dict[str, Any]]) -> list[AnomalyResult]:
    """Detect fatal-level events or known fatal patterns."""
    results: list[AnomalyResult] = []
    for ev in events:
        lvl = str(ev.get("level", ""))
        msg = str(ev.get("message", ""))
        if lvl == "fatal" or _FATAL_PATTERNS.search(msg):
            results.append(
                AnomalyResult(
                    detector="fatal_log",
                    severity=4,
                    ts_ns=int(ev["ts_ns"]),
                    source=str(ev.get("source", "unknown")),
                    summary=f"Fatal log in {ev.get('source', 'unknown')}: {msg[:120]}",
                    evidence={"event_ids": [int(ev["id"])] if "id" in ev else []},
                    confidence="high",
                )
            )
    return results


def detect_error_burst(
    events: list[dict[str, Any]],
    *,
    count_threshold: int = 5,
    window_s: float = 3.0,
) -> list[AnomalyResult]:
    """Detect >= N error/fatal events in window T grouped by message signature."""
    window_ns = int(window_s * 1_000_000_000)
    by_sig: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for ev in events:
        if ev.get("level") in ("error", "fatal"):
            sig = message_signature(str(ev.get("message", "")))
            src = str(ev.get("source", "unknown"))
            by_sig[(src, sig)].append(ev)

    results: list[AnomalyResult] = []
    for (src, sig), group in by_sig.items():
        group.sort(key=lambda e: int(e["ts_ns"]))
        left = 0
        reported = False
        for right in range(len(group)):
            while int(group[right]["ts_ns"]) - int(group[left]["ts_ns"]) > window_ns:
                left += 1
            win_len = right - left + 1
            if win_len >= count_threshold and not reported:
                ev_ids = [int(e["id"]) for e in group[left : right + 1] if "id" in e]
                sample_msg = str(group[left].get("message", ""))[:100]
                results.append(
                    AnomalyResult(
                        detector="error_burst",
                        severity=4 if win_len >= count_threshold * 2 else 3,
                        ts_ns=int(group[left]["ts_ns"]),
                        source=src,
                        summary=f"Error burst in {src} (x{win_len} in {window_s:.1f}s): {sample_msg}",
                        evidence={"event_ids": ev_ids, "count": win_len, "signature": sig},
                        confidence="high",
                    )
                )
                reported = True
    return results


def run_phase1_detectors(
    run: dict[str, Any],
    events: list[dict[str, Any]],
    *,
    error_burst_count: int = 5,
    error_burst_window_s: float = 3.0,
) -> list[AnomalyResult]:
    """Run Phase 1 detectors over a run and its events."""
    anomalies: list[AnomalyResult] = []
    anomalies.extend(detect_fatal_log(events))
    anomalies.extend(
        detect_error_burst(
            events, count_threshold=error_burst_count, window_s=error_burst_window_s
        )
    )
    anomalies.extend(detect_crash(run, events))
    anomalies.sort(key=lambda a: a.ts_ns)
    return anomalies


def find_first_anomaly(
    anomalies: list[dict[str, Any]],
    *,
    green_signatures: set[str] | None = None,
    window_ns: int = 10_000_000_000,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Select the earliest severity>=3 anomaly and build a causal chain."""
    candidates = [a for a in anomalies if int(a.get("severity", 0)) >= 3]
    if not candidates:
        return None, []
    candidates.sort(key=lambda a: int(a["ts_ns"]))

    first = dict(candidates[0])
    if green_signatures:
        norm = normalize_message(str(first.get("summary", "")))
        if f"{first.get('detector')}:{norm}" in green_signatures:
            first["confidence"] = "low"

    first_ts = int(first["ts_ns"])
    first_src = str(first["source"])
    chain: list[dict[str, Any]] = []
    for cand in candidates[1:]:
        dt = int(cand["ts_ns"]) - first_ts
        if 0 <= dt <= window_ns and str(cand["source"]) != first_src:
            chain.append(dict(cand))
    return first, chain


def suggested_next_steps(anomalies: list[dict[str, Any]]) -> list[str]:
    """Return rule-based suggested next steps."""
    steps: list[str] = []
    seen: set[str] = set()
    for a in anomalies:
        text = str(a.get("summary", ""))
        for pat, hint in _SUGGESTED_STEPS:
            if pat.search(text) and hint not in seen:
                seen.add(hint)
                steps.append(hint)
    if not steps:
        steps.append("Inspect the full timeline with `bb show <run_id>`.")
    return steps


def _fmt_ts(ts_ns: int) -> str:
    dt = datetime.fromtimestamp(ts_ns / 1_000_000_000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def build_incident_report(
    run: dict[str, Any],
    events: list[dict[str, Any]],
    anomalies: list[dict[str, Any]],
    *,
    diff_entries: list[dict[str, Any]] | None = None,
    green_run_id: int | None = None,
) -> tuple[str, str]:
    """Build markdown and JSON incident reports."""
    first, chain = find_first_anomaly(anomalies)
    status = str(run.get("status", "unknown")).upper()
    ts_str = _fmt_ts(int(run.get("ended_ns") or run["started_ns"]))
    header = f"# Incident: run #{run['id']} ({run['name']}) {status} [{ts_str} UTC]"

    if first:
        rel_s = (int(first["ts_ns"]) - int(run["started_ns"])) / 1_000_000_000
        verdict = (
            f"Verdict: {first['summary']} at +{rel_s:.1f}s is the likely root cause "
            f"(confidence: {first['confidence']})"
        )
    else:
        verdict = f"No anomaly detected; the run failed with exit code {run.get('exit_code')}."

    lines = [header, verdict, "", "## Timeline (key events)"]
    key_events = [e for e in events if e.get("level") in ("warn", "error", "fatal")][:20]
    if not key_events:
        key_events = events[-20:]
    for e in key_events:
        t = datetime.fromtimestamp(int(e["ts_ns"]) / 1_000_000_000, tz=timezone.utc).strftime(
            "%H:%M:%S.%f"
        )[:-3]
        lines.append(f"{t}  {e['source']:<10} {e['level'].upper():<5} {e['message']}")

    if diff_entries:
        lines.extend(["", f"## What changed since last green run (#{green_run_id})"])
        for d in diff_entries:
            lines.append(f"- [{d.get('risk', 'low').upper()}] {d.get('detail', '')}")

    steps = suggested_next_steps(anomalies)
    lines.extend(["", "## Suggested next steps (rule-based)"])
    for idx, s in enumerate(steps, 1):
        lines.append(f"{idx}. {s}")

    report_md = "\n".join(lines)
    report_json = json.dumps(
        {
            "run_id": run["id"],
            "name": run["name"],
            "status": run["status"],
            "verdict": verdict,
            "first_anomaly": first,
            "causal_chain": chain,
            "anomalies": anomalies,
            "diff": diff_entries or [],
            "suggested_next_steps": steps,
        },
        indent=2,
    )
    return report_md, report_json
