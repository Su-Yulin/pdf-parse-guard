"""Tests for cross-engine comparison report generation."""
from __future__ import annotations

from pdf_parse_guard.compare import build_comparison_report


def test_build_comparison_report_renders_table() -> None:
    items = [
        (
            "mineru(standard/txt)",
            {
                "pdf": "sample.pdf",
                "parse_sec": 12.3,
                "composite_grade": {"grade": "PASS_PRECHECK"},
                "pages": [{"page_no": 1, "text_len": 1200, "findings": []}],
            },
        ),
        (
            "docling(native)",
            {
                "pdf": "sample.pdf",
                "parse_sec": 20.1,
                "composite_grade": {"grade": "GOOD"},
                "pages": [
                    {
                        "page_no": 1,
                        "text_len": 1150,
                        "findings": [{"rule_id": "replacement", "severity": "warn"}],
                    }
                ],
            },
        ),
    ]
    report = build_comparison_report(items)
    assert "## Comparison: sample.pdf" in report
    assert "mineru(standard/txt)" in report
    assert "replacementx1" in report
    assert "| P.1 |" in report
