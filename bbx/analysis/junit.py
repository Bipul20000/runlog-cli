"""JUnit XML test result ingestion (Section 10.1)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def parse_junit_xml(path: Path) -> list[dict[str, Any]]:
    """Parse a JUnit XML file into test_results rows."""
    if not path.exists():
        return []
    tree = ET.parse(path)
    root = tree.getroot()
    results: list[dict[str, Any]] = []
    for tc in root.iter("testcase"):
        classname = tc.attrib.get("classname", "")
        name = tc.attrib.get("name", "unknown")
        test_id = f"{classname}::{name}" if classname else name
        duration_ms = float(tc.attrib.get("time", "0") or 0) * 1000.0
        status = "passed"
        message = ""
        if tc.find("failure") is not None:
            status = "failed"
            el = tc.find("failure")
            message = (el.attrib.get("message", "") if el is not None else "") or ""
        elif tc.find("error") is not None:
            status = "error"
            el = tc.find("error")
            message = (el.attrib.get("message", "") if el is not None else "") or ""
        elif tc.find("skipped") is not None:
            status = "skipped"
        results.append(
            {
                "test_id": test_id,
                "status": status,
                "duration_ms": duration_ms,
                "message": message[:500],
            }
        )
    return results
