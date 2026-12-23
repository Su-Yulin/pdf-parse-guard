"""Regression tests for preflight PDF probe and routing."""
from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject

from pdf_parse_guard.config import load_profile, write_profile_template
from pdf_parse_guard.probe import (
    detect_pdf_profile,
    parse_pages_spec,
    probe_pdf_page_meta,
    resolve_auto_engine,
)


def _make_blank_pdf_with_font(path: Path, base_font: str, subtype: str = "/Type1", with_tounicode: bool = False) -> Path:
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject(subtype),
            NameObject("/BaseFont"): NameObject(base_font),
        }
    )
    if with_tounicode:
        font_dict[NameObject("/ToUnicode")] = NameObject("/Identity-H")
    resources = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_dict}),
        }
    )
    page[NameObject("/Resources")] = resources
    with path.open("wb") as f:
        writer.write(f)
    return path


def test_probe_flags_proprietary_math_font_missing_tounicode(tmp_path: Path) -> None:
    pdf = _make_blank_pdf_with_font(tmp_path / "math.pdf", "/PearsonMATHPRO02", with_tounicode=False)
    reader = PdfReader(str(pdf))
    fs, _ = probe_pdf_page_meta(reader, 0)
    assert "/PearsonMATHPRO02" in fs["no_tounicode_proprietary"]


def test_probe_allows_proprietary_math_font_with_tounicode(tmp_path: Path) -> None:
    pdf = _make_blank_pdf_with_font(tmp_path / "math_ok.pdf", "/PearsonMATHPRO02", with_tounicode=True)
    reader = PdfReader(str(pdf))
    fs, _ = probe_pdf_page_meta(reader, 0)
    assert fs["no_tounicode_proprietary"] == []


def test_probe_flags_type3_font(tmp_path: Path) -> None:
    pdf = _make_blank_pdf_with_font(tmp_path / "t3.pdf", "/CustomT3", subtype="/Type3")
    reader = PdfReader(str(pdf))
    fs, _ = probe_pdf_page_meta(reader, 0)
    assert "/CustomT3" in fs["type3_fonts"]


def test_detect_pdf_profile_blank_is_scan(tmp_path: Path) -> None:
    pdf = _make_blank_pdf_with_font(tmp_path / "blank_handbook.pdf", "/Helvetica")
    prof = detect_pdf_profile(pdf)
    assert prof["layer"] == "scan"
    assert prof["genre"] == "eng_handbook"
    assert prof["total_pages"] == 1


def test_routing_rules_and_profile_override(tmp_path: Path) -> None:
    gp = load_profile()
    de_scan = resolve_auto_engine({"lang": "de", "layer": "scan", "genre": "stem_textbook"}, gp)
    assert de_scan["engine"] == "docling"

    handbook = resolve_auto_engine({"lang": "en", "layer": "native", "genre": "eng_handbook"}, gp)
    assert handbook["engine"] == "mineru"
    assert handbook["tier"] == "advanced"

    dict_native = resolve_auto_engine({"lang": "multi", "layer": "native", "genre": "dictionary"}, gp)
    assert dict_native["engine"] == "mineru"
    assert dict_native["tier"] == "flash"

    # Custom TOML override
    cfg_path = tmp_path / "custom.toml"
    write_profile_template(cfg_path)
    cfg_path.write_text(
        cfg_path.read_text(encoding="utf-8").replace('eng_handbook = "advanced"', 'eng_handbook = "standard"', 1),
        encoding="utf-8",
    )
    custom = load_profile(cfg_path)
    assert resolve_auto_engine({"lang": "en", "layer": "native", "genre": "eng_handbook"}, custom)["tier"] == "standard"


def test_parse_pages_spec() -> None:
    assert parse_pages_spec("3,1,5-7", 10) == [1, 3, 5, 6, 7]
