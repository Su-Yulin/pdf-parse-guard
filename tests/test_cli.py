"""CLI contract tests covering rules --json, init hint, check --pdf, and compare integration."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdf_parse_guard.adapters.mineru_cli import build_mineru_hint
from pdf_parse_guard.cli import main
from pdf_parse_guard.compare import load_summary_items
from pdf_parse_guard.probe import PROPRIETARY_MATH_FONT_RE


def _make_blank_pdf(path: Path) -> Path:
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with open(path, "wb") as f:
        w.write(f)
    return path


def test_rules_json_outputs_31_items(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["rules", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list)
    assert len(data) == 31
    assert {"rule_id", "scope", "default_severity", "engines", "description"} <= set(data[0].keys())


def test_init_hint_includes_engine(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out_cfg = tmp_path / "profile.toml"
    rc = main(["init", "-o", str(out_cfg)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "--engine docling" in out
    assert "--engine mineru" in out


def test_check_without_pdf_skips_scanned_page(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    md = tmp_path / "clean.md"
    md.write_text("# Clean\n\nAll good here with $x = 1$.\n", encoding="utf-8")
    rc = main(["check", str(md), "--engine", "docling", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    rule_ids = {f["rule_id"] for f in data["findings"]}
    assert "scanned_page" not in rule_ids
    assert "pages" in data and len(data["pages"]) == 1
    assert data["pages"][0]["text_len"] > 0


def test_check_with_blank_pdf_flags_scanned_page_and_renders_split_html(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf = _make_blank_pdf(tmp_path / "sample.pdf")
    md = tmp_path / "parsed.md"
    html_out = tmp_path / "report.html"
    md.write_text("# Page 1\n\nEquation: $a + b = c$.\n", encoding="utf-8")

    rc = main(["check", str(md), "--pdf", str(pdf), "--engine", "mineru", "--html", str(html_out), "--json"])
    assert rc == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    rule_ids = {f["rule_id"] for f in data["findings"]}
    assert "scanned_page" in rule_ids
    assert "Wrote HTML report:" in captured.err

    html_text = html_out.read_text(encoding="utf-8")
    assert 'class="split"' in html_text
    assert "data:image/" in html_text
    assert "zoom-modal" in html_text


def test_check_json_feeds_directly_into_compare(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    md_a = tmp_path / "a.md"
    md_b = tmp_path / "b.md"
    md_a.write_text("# Bad\n\nGlyph \ue001 here.\n", encoding="utf-8")
    md_b.write_text("# Good\n\nClean text here.\n", encoding="utf-8")

    main(["check", str(md_a), "--engine", "mineru", "--elapsed", "1.2", "--json"])
    sum_a = tmp_path / "a_summary.json"
    sum_a.write_text(capsys.readouterr().out, encoding="utf-8")

    main(["check", str(md_b), "--engine", "docling", "--elapsed", "2.3", "--json"])
    sum_b = tmp_path / "b_summary.json"
    sum_b.write_text(capsys.readouterr().out, encoding="utf-8")

    out_cmp = tmp_path / "compare.md"
    rc = main(["compare", str(sum_a), str(sum_b), "-o", str(out_cmp)])
    assert rc == 0
    report = out_cmp.read_text(encoding="utf-8")
    assert "replacementx1" in report
    assert "PASS_PRECHECK" in report
    assert "?" not in report


def test_check_json_out_writes_utf8_directly_for_compare(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    md_a = tmp_path / "a.md"
    md_b = tmp_path / "b.md"
    md_a.write_text("# Bad\n\nGlyph \ue001 here.\n", encoding="utf-8")
    md_b.write_text("# Good\n\nClean text here.\n", encoding="utf-8")

    sum_a = tmp_path / "a_summary.json"
    sum_b = tmp_path / "b_summary.json"
    assert main(["check", str(md_a), "--engine", "mineru", "--elapsed", "1.2", "-o", str(sum_a)]) == 0
    assert "Wrote JSON summary:" in capsys.readouterr().out
    assert main(["check", str(md_b), "--engine", "docling", "--elapsed", "2.3", "--json-out", str(sum_b), "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["engine"] == "docling"
    assert "Wrote JSON summary:" in captured.err

    # Ensure raw file starts as UTF-8 JSON (no UTF-16 BOM from shell redirection)
    assert sum_a.read_bytes().startswith(b"{")
    out_cmp = tmp_path / "compare.md"
    assert main(["compare", str(sum_a), str(sum_b), "-o", str(out_cmp)]) == 0
    assert "replacementx1" in out_cmp.read_text(encoding="utf-8")


def test_compare_rejects_invalid_json_schema(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"hello": "world"}', encoding="utf-8")
    with pytest.raises(SystemExit):
        load_summary_items([str(bad)])


def test_mineru_hint_uses_mineru_kit_parse() -> None:
    cmd = build_mineru_hint("book.pdf", {"tier": "advanced", "ocr_mode": "ocr", "format": "zip", "disable_image_analysis": True})
    assert cmd[1] == "parse"
    assert cmd[2] == "book.pdf"
    assert "-f" in cmd and "zip" in cmd
    assert "--tier" in cmd and "advanced" in cmd
    assert "--ocr-mode" in cmd and "ocr" in cmd
    assert "--disable-image-analysis" in cmd


def test_proprietary_math_font_regex_matches_mtsyn() -> None:
    assert PROPRIETARY_MATH_FONT_RE.search("/MTSYN")
    assert PROPRIETARY_MATH_FONT_RE.search("/ABCDEF+MTEX")
    assert not PROPRIETARY_MATH_FONT_RE.search("/Helvetica")
