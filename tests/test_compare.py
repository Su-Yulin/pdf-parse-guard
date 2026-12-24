"""Tests for cross-engine comparison report generation."""
from __future__ import annotations

from pathlib import Path

from pdf_parse_guard.compare import build_comparison_report, load_summary_items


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


def test_load_summary_items_accepts_utf8_bom(tmp_path: Path) -> None:
    p = tmp_path / "bom_summary.json"
    p.write_text(
        '{"engine":"mineru","pdf":"book.pdf","pages":[{"page_no":1,"text_len":10,"findings":[]}]}',
        encoding="utf-8-sig",
    )
    items = load_summary_items([str(p)])
    assert len(items) == 1
    assert items[0][1]["pdf"] == "book.pdf"
