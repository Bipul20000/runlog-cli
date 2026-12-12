"""Unit tests for Phase 4: memory leak detection, flaky tests, JUnit XML."""

from __future__ import annotations

from pathlib import Path

from bbx.analysis.junit import parse_junit_xml
from bbx.analysis.stats import compute_flaky_tests, detect_memory_leak


def test_memory_leak_detection() -> None:
    # 10 samples over 120s growing at 10 MB/min
    base_ns = 1_700_000_000_000_000_000
    samples = [
        {"ts_ns": base_ns + i * 15_000_000_000, "rss_bytes": (50 + i * 2.5) * 1024 * 1024}
        for i in range(9)
    ]
    res = detect_memory_leak(samples)
    assert res is not None
    assert res.detector == "memory_leak"
    assert 8.0 <= res.evidence["slope_mb_per_min"] <= 12.0


def test_flaky_tests_and_insufficient_data() -> None:
    rows = [
        {"test_id": "t_few", "run_id": i, "status": "passed"} for i in range(3)
    ] + [
        {"test_id": "t_flaky", "run_id": i, "status": "passed" if i % 2 == 0 else "failed"}
        for i in range(6)
    ]
    res = compute_flaky_tests(rows)
    by_id = {r["test_id"]: r for r in res}
    assert by_id["t_few"]["status"] == "insufficient data"
    assert by_id["t_flaky"]["status"] == "flaky"
    assert by_id["t_flaky"]["flaky_score"] >= 0.2


def test_parse_junit_xml(tmp_path: Path) -> None:
    xml_path = tmp_path / "junit.xml"
    xml_path.write_text(
        '<testsuite><testcase classname="a" name="b" time="0.1"/>'
        '<testcase classname="a" name="c" time="0.2"><failure message="oops"/></testcase></testsuite>',
        encoding="utf-8",
    )
    parsed = parse_junit_xml(xml_path)
    assert len(parsed) == 2
    assert parsed[0]["status"] == "passed"
    assert parsed[1]["status"] == "failed"
    assert parsed[1]["message"] == "oops"
