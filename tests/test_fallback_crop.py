"""Tests for element-level fallback cropping decisions and exact span matching."""
from __future__ import annotations

from pdf_parse_guard.fallback_crop import find_replace_span, format_replacement_md, should_crop_item
from pdf_parse_guard.report import to_mathml


def test_auto_mode_never_crops_healthy_large_formula() -> None:
    healthy = r"\int_0^\infty e^{-x^2} \, dx = \frac{\sqrt{\pi}}{2}"
    assert should_crop_item("formula", healthy, w_pt=320.0, h_pt=90.0, page_w_pt=595.0, to_mathml_fn=to_mathml, mode="auto") is None


def test_strict_mode_crops_large_formula() -> None:
    healthy = r"\int_0^\infty e^{-x^2} \, dx = \frac{\sqrt{\pi}}{2}"
    reason = should_crop_item("formula", healthy, w_pt=320.0, h_pt=90.0, page_w_pt=595.0, to_mathml_fn=to_mathml, mode="strict")
    assert reason is not None
    assert "tall formula" in reason


def test_auto_mode_crops_broken_formula_and_table_and_code() -> None:
    assert should_crop_item("formula", "formula-not-decoded", 100, 20, 595, mode="auto") is not None
    assert should_crop_item("formula", r"a \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ b", 100, 20, 595, mode="auto") is not None
    assert should_crop_item("table", "<table><tr><td rowspan='465'>bad</td></tr></table>", 200, 80, 595, mode="auto") is not None
    assert should_crop_item("code", "```py\nif a &lt; b:\n    pass\n```", 200, 40, 595, mode="auto") is not None


def test_off_mode_disables_all_crops() -> None:
    assert should_crop_item("formula", "formula-not-decoded", 200, 100, 595, mode="off") is None


def test_find_replace_span_matches_exact_table_not_first() -> None:
    t1 = "| A | B |\n| --- | --- |\n| 1 | 2 |"
    t2 = "| C | D |\n| --- | --- |\n| 3 | 4 | 5 |"
    page_md = f"{t1}\n\nParagraph.\n\n{t2}\n"
    span = find_replace_span("table", t2, page_md)
    assert span is not None
    assert page_md[span[0] : span[1]].strip() == t2


def test_format_replacement_md_strips_comment_terminator() -> None:
    md = format_replacement_md("formula", 12, 1, "crop_formula_p12_1.png", "bad --> token")
    assert md == "![formula_p12_1](images/crop_formula_p12_1.png)<!-- fallback: bad  token -->"
