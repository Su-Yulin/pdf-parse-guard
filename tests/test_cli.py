"""CLI contract tests covering rules --json, init hint, check --pdf, and compare integration."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdf_parse_guard.adapters.docling_cli import build_docling_hint
from pdf_parse_guard.adapters.mineru_cli import build_mineru_hint
from pdf_parse_guard.cli import detect_ui_lang, main
from pdf_parse_guard.compare import load_summary_items
from pdf_parse_guard.probe import PROPRIETARY_MATH_FONT_RE


def _make_blank_pdf(path: Path) -> Path:
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with open(path, "wb") as f:
        w.write(f)
    return path


def test_rules_json_outputs_32_items(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["rules", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list)
    assert len(data) == 35
    assert {"rule_id", "scope", "default_severity", "library", "action_class", "engines", "description"} <= set(data[0].keys())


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
    assert "-o" in cmd and "book_mineru.zip" in cmd
    assert "-f" in cmd and "zip" in cmd
    assert "--tier" in cmd and "advanced" in cmd
    assert "--ocr-mode" in cmd and "ocr" in cmd
    assert "--disable-image-analysis" in cmd


def test_docling_hint_uses_convert_subcommand() -> None:
    cmd_native = build_docling_hint("book.pdf", {"do_ocr": False, "do_table_structure": True, "table_mode": "accurate"})
    assert cmd_native[1] == "convert"
    assert cmd_native[2] == "book.pdf"
    assert "--image-export-mode" in cmd_native and cmd_native[cmd_native.index("--image-export-mode") + 1] == "referenced"
    assert "--no-ocr" in cmd_native
    assert "--table-mode" in cmd_native and "accurate" in cmd_native

    cmd_ocr = build_docling_hint(
        "book.pdf",
        {
            "do_ocr": True,
            "ocr_lang": ["en"],
            "ocr_mode": "full_page",
            "replace_broken_text_layer": True,
            "do_table_structure": False,
            "do_formula_enrichment": True,
        },
    )
    assert cmd_ocr[1] == "convert"
    assert "--ocr" in cmd_ocr
    ocr_engine_idx = cmd_ocr.index("--ocr-engine")
    assert cmd_ocr[ocr_engine_idx + 1] == "rapidocr"
    assert "--ocr-lang" in cmd_ocr and "en" in cmd_ocr
    ocr_mode_idx = cmd_ocr.index("--ocr-mode")
    assert cmd_ocr[ocr_mode_idx + 1] == "full_page"
    assert "--force-ocr" not in cmd_ocr
    assert "--replace-broken-text-layer" in cmd_ocr
    assert "--no-tables" in cmd_ocr
    assert "--enrich-formula" in cmd_ocr


def test_detect_ui_lang_env_and_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PDF_PARSE_GUARD_LANG", raising=False)
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(k, raising=False)

    assert detect_ui_lang("zh") == "zh"
    assert detect_ui_lang("en") == "en"

    monkeypatch.setenv("PDF_PARSE_GUARD_LANG", "zh_CN")
    assert detect_ui_lang("auto") == "zh"
    monkeypatch.setenv("PDF_PARSE_GUARD_LANG", "en_US")
    assert detect_ui_lang("auto") == "en"

    monkeypatch.delenv("PDF_PARSE_GUARD_LANG", raising=False)
    monkeypatch.setenv("LANG", "zh_CN.UTF-8")
    assert detect_ui_lang("auto") == "zh"


def test_probe_directory_emits_stderr_progress_without_breaking_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _make_blank_pdf(tmp_path / "a.pdf")
    _make_blank_pdf(tmp_path / "b.pdf")

    assert main(["probe", str(tmp_path), "--engine", "mineru", "--ui-lang", "en", "--json"]) == 0
    cap_en = capsys.readouterr()
    assert "[1/2] Probing a.pdf" in cap_en.err
    assert "[2/2] Probing b.pdf" in cap_en.err
    payload_en = json.loads(cap_en.out)
    assert isinstance(payload_en, list) and len(payload_en) == 2

    assert main(["probe", str(tmp_path), "--engine", "mineru", "--ui-lang", "zh", "--json"]) == 0
    cap_zh = capsys.readouterr()
    assert "[1/2] 正在体检 a.pdf" in cap_zh.err
    assert "[2/2] 正在体检 b.pdf" in cap_zh.err
    payload_zh = json.loads(cap_zh.out)
    assert isinstance(payload_zh, list) and len(payload_zh) == 2


def test_iterate_record_and_status_print_progress_and_deferred_bank(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf = tmp_path / "book.pdf"
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    w.add_blank_page(width=612, height=792)
    with open(pdf, "wb") as f:
        w.write(f)

    state_path = tmp_path / "state.json"
    bank_path = tmp_path / "mineru_bank.json"
    sum_p1 = tmp_path / "sum_p1.json"
    sum_p2 = tmp_path / "sum_p2.json"
    sum_p1.write_text(
        json.dumps({"engine": "mineru", "pages": [{"page_no": 1, "findings": []}]}),
        encoding="utf-8",
    )
    sum_p2.write_text(
        json.dumps({"engine": "mineru", "pages": [{"page_no": 2, "findings": []}]}),
        encoding="utf-8",
    )

    assert main(["iterate", "init", str(pdf), "--engine", "mineru", "--state", str(state_path)]) == 0
    capsys.readouterr()

    # Round 1 (en): CONTINUE, bank deferred
    assert (
        main(
            [
                "iterate",
                "record",
                "--state",
                str(state_path),
                "--summary",
                str(sum_p1),
                "--mode",
                "explore",
                "--bank",
                str(bank_path),
                "--ui-lang",
                "en",
            ]
        )
        == 0
    )
    out_r1 = capsys.readouterr().out
    assert "status=CONTINUE" in out_r1
    assert "progress: coverage=1/2 pages | clean_streak=1/2 rounds | explore_rounds=1/6" in out_r1
    assert "bank: deferred" in out_r1
    assert not bank_path.exists()

    # Status command in zh
    assert main(["iterate", "status", "--state", str(state_path), "--ui-lang", "zh"]) == 0
    out_stat = capsys.readouterr().out
    assert "进度: 覆盖 1/2 页 | 连续达标 1/2 轮 | 探索轮次 1/6" in out_stat

    # Round 2 (zh): CONVERGED, bank updated
    assert (
        main(
            [
                "iterate",
                "record",
                "--state",
                str(state_path),
                "--summary",
                str(sum_p2),
                "--mode",
                "explore",
                "--bank",
                str(bank_path),
                "--ui-lang",
                "zh",
            ]
        )
        == 0
    )
    out_r2 = capsys.readouterr().out
    assert "status=CONVERGED" in out_r2
    assert "进度: 覆盖 2/2 页 | 连续达标 2/2 轮 | 探索轮次 2/6" in out_r2
    assert "回归库: 已更新" in out_r2
    assert bank_path.is_file()


def test_proprietary_math_font_regex_matches_mtsyn() -> None:
    assert PROPRIETARY_MATH_FONT_RE.search("/MTSYN")
    assert PROPRIETARY_MATH_FONT_RE.search("/ABCDEF+MTEX")
    assert not PROPRIETARY_MATH_FONT_RE.search("/Helvetica")


def _make_diff_glyph_pdf(path: Path, *, with_tounicode: bool) -> Path:
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    fd = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/FontDescriptor"),
                NameObject("/FontName"): NameObject("/ABCDEF+SyntheticLegacy"),
                NameObject("/Flags"): NumberObject(4),
            }
        )
    )
    enc = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Encoding"),
                NameObject("/Differences"): ArrayObject([NumberObject(2), NameObject("/HS11005"), NameObject("/H17039")]),
            }
        )
    )
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/TrueType"),
            NameObject("/BaseFont"): NameObject("/ABCDEF+SyntheticLegacy"),
            NameObject("/Encoding"): enc,
            NameObject("/FontDescriptor"): fd,
        }
    )
    if with_tounicode:
        tu = DecodedStreamObject()
        tu.set_data(b"begincmap\n<02> <2260>\n<03> <00D7>\nendcmap\n")
        font[NameObject("/ToUnicode")] = writer._add_object(tu)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/M1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /M1 12 Tf 60 700 Td <0203> Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    with open(path, "wb") as f:
        writer.write(f)
    return path


def test_check_with_pdf_wires_font_stats_and_detects_legacy_glyph_leak(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad_pdf = _make_diff_glyph_pdf(tmp_path / "legacy_no_tu.pdf", with_tounicode=False)
    ctrl_pdf = _make_diff_glyph_pdf(tmp_path / "legacy_with_tu.pdf", with_tounicode=True)
    leaked_md = tmp_path / "leaked.md"
    clean_md = tmp_path / "clean.md"
    leaked_md.write_text("Matrix size n H17039 n and bn HS11005 0.\n", encoding="utf-8")
    clean_md.write_text("Matrix size n × n and bn ≠ 0.\n", encoding="utf-8")

    # Positive: unmapped /Differences font + literal leaked glyph IDs -> postcheck hard_page (ocr_page)
    assert main(["check", str(leaked_md), "--pdf", str(bad_pdf), "--engine", "docling", "--json"]) == 0
    d_bad = json.loads(capsys.readouterr().out)
    findings_bad = {f["rule_id"]: f for f in d_bad["findings"]}
    assert "legacy_glyph_leak" in findings_bad
    assert findings_bad["legacy_glyph_leak"]["severity"] == "warn"
    assert findings_bad["legacy_glyph_leak"]["library"] == "postcheck"
    assert findings_bad["legacy_glyph_leak"]["action_class"] == "hard_page"
    assert set(findings_bad["legacy_glyph_leak"]["snippets"]) == {"H17039", "HS11005"}
    assert "font_health" in findings_bad and findings_bad["font_health"]["severity"] == "info"
    assert d_bad["page_actions"][0]["action"] == "ocr_page"
    assert d_bad["grade"]["grade"] != "PASS_PRECHECK"

    # Negative 1: unmapped /Differences font, but NO literal leak -> review_hint only (no OCR)
    assert main(["check", str(clean_md), "--pdf", str(bad_pdf), "--engine", "docling", "--json"]) == 0
    d_clean = json.loads(capsys.readouterr().out)
    ids_clean = {f["rule_id"]: f["severity"] for f in d_clean["findings"]}
    assert "legacy_glyph_leak" not in ids_clean
    assert ids_clean.get("font_health") == "info"
    assert d_clean["page_actions"][0]["action"] == "review_hint"
    assert d_clean["grade"]["grade"] == "PASS_PRECHECK"

    # Negative 2 (single-variable control): /ToUnicode restored -> 0 font/leak findings even if text has HS11005
    assert main(["check", str(leaked_md), "--pdf", str(ctrl_pdf), "--engine", "docling", "--json"]) == 0
    d_ctrl = json.loads(capsys.readouterr().out)
    ids_ctrl = {f["rule_id"] for f in d_ctrl["findings"]}
    assert "legacy_glyph_leak" not in ids_ctrl
    assert "font_health" not in ids_ctrl
    assert d_ctrl["page_actions"][0]["action"] != "ocr_page"
    assert d_ctrl["grade"]["grade"] == "PASS_PRECHECK"
