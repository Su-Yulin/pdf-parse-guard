"""Regression tests for preflight PDF probe, separated engine presets, and page sampling."""
from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject

from pdf_parse_guard.config import load_profile, write_profile_template
from pdf_parse_guard.probe import (
    _score_page_for_category,
    detect_pdf_profile,
    export_sample_pdf,
    parse_pages_spec,
    pick_sample_pages,
    probe_pdf_page_meta,
    resolve_docling_preset,
    resolve_mineru_preset,
)


def _make_blank_pdf_with_font(path: Path, base_font: str, subtype: str = "/Type1", with_tounicode: bool = False, pages: int = 1) -> Path:
    writer = PdfWriter()
    for _ in range(pages):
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


def test_docling_preset_matrix_is_independent(tmp_path: Path) -> None:
    gp = load_profile()
    de_broken = resolve_docling_preset({"lang": "de", "layer": "broken", "genre": "stem_textbook"}, gp)
    assert de_broken["engine"] == "docling"
    assert de_broken["do_ocr"] is True
    assert de_broken["ocr_mode"] == "full_page"
    assert de_broken["replace_broken_text_layer"] is True
    assert de_broken["ocr_lang"] == ["iso:de"]
    assert de_broken["do_formula_enrichment"] is True

    en_native = resolve_docling_preset({"lang": "en", "layer": "native", "genre": "dictionary"}, gp)
    assert en_native["do_ocr"] is False
    assert en_native["do_table_structure"] is False
    assert en_native["do_formula_enrichment"] is False

    code_native = resolve_docling_preset({"lang": "en", "layer": "native", "genre": "code_book"}, gp)
    assert code_native["do_code_enrichment"] is True

    # Custom TOML override inside [docling]
    cfg_path = tmp_path / "custom_docling.toml"
    write_profile_template(cfg_path)
    cfg_path.write_text(
        cfg_path.read_text(encoding="utf-8").replace('table_mode = "accurate"', 'table_mode = "fast"', 1),
        encoding="utf-8",
    )
    custom = load_profile(cfg_path)
    assert resolve_docling_preset({"lang": "en", "layer": "native", "genre": "stem_textbook"}, custom)["table_mode"] == "fast"


def test_mineru_preset_matrix_is_independent(tmp_path: Path) -> None:
    gp = load_profile()
    handbook = resolve_mineru_preset({"lang": "en", "layer": "native", "genre": "eng_handbook"}, gp)
    assert handbook["engine"] == "mineru"
    assert handbook["tier"] == "advanced"
    assert handbook["ocr_mode"] == "txt"

    dict_native = resolve_mineru_preset({"lang": "multi", "layer": "native", "genre": "dictionary"}, gp)
    assert dict_native["tier"] == "flash"
    assert dict_native["disable_image_analysis"] is True

    dict_broken = resolve_mineru_preset({"lang": "en", "layer": "broken", "genre": "dictionary"}, gp)
    assert dict_broken["tier"] == "standard"
    assert dict_broken["ocr_mode"] == "ocr"
    assert dict_broken["disable_image_analysis"] is False

    code_broken = resolve_mineru_preset({"lang": "zh", "layer": "broken", "genre": "code_book"}, gp)
    assert code_broken["tier"] == "standard"
    assert code_broken["ocr_mode"] == "ocr"
    assert code_broken["disable_image_analysis"] is False

    dict_scan = resolve_mineru_preset({"lang": "multi", "layer": "scan", "genre": "dictionary"}, gp)
    assert dict_scan["tier"] == "advanced"
    assert dict_scan["ocr_mode"] == "ocr"
    assert dict_scan["disable_image_analysis"] is False

    stem_scan = resolve_mineru_preset({"lang": "en", "layer": "scan", "genre": "stem_textbook"}, gp)
    assert stem_scan["tier"] == "advanced"
    assert stem_scan["ocr_mode"] == "ocr"

    # Custom TOML override inside [mineru.genres.eng_handbook]
    cfg_path = tmp_path / "custom_mineru.toml"
    write_profile_template(cfg_path)
    cfg_path.write_text(
        cfg_path.read_text(encoding="utf-8").replace('tier = "advanced"', 'tier = "standard"', 1),
        encoding="utf-8",
    )
    custom = load_profile(cfg_path)
    assert resolve_mineru_preset({"lang": "en", "layer": "native", "genre": "eng_handbook"}, custom)["tier"] == "standard"


def test_pick_sample_pages_and_export_mini_pdf(tmp_path: Path) -> None:
    pdf = _make_blank_pdf_with_font(tmp_path / "multi_math.pdf", "/PearsonMATHPRO02", with_tounicode=False, pages=10)
    picks = pick_sample_pages(pdf, limit=4)
    assert len(picks) == 4
    assert all("page_no" in p and "reasons" in p for p in picks)
    assert any("no_tounicode_math_font" in ",".join(p["reasons"]) for p in picks)

    mini = export_sample_pdf(pdf, [p["page_no"] for p in picks], tmp_path / "mini.pdf")
    assert mini.is_file()
    assert len(PdfReader(str(mini)).pages) == 4


def test_parse_pages_spec() -> None:
    assert parse_pages_spec("3,1,5-7", 10) == [1, 3, 5, 6, 7]


def test_sampling_genre_priority_config_and_scorers() -> None:
    gp = load_profile()
    prio = gp.sampling["genre_priority"]
    assert prio["code_book"][0] == "code"
    assert prio["dictionary"][0] == "entry"
    assert prio["eng_handbook"][:3] == ["toc", "table", "formula"]

    code_txt = "def solve(x):\n    return x + 1;\nclass Model:\n    pass\nimport math\n"
    assert _score_page_for_category("code", code_txt, 5, 50, False) > 0
    assert _score_page_for_category("entry", code_txt, 5, 50, False) == 0

    dict_txt = "Ab·bruch\nAuf·gabe\nBe·griff\n"
    assert _score_page_for_category("entry", dict_txt, 5, 50, False) >= 3

    toc_txt = "Contents\nChapter 1 ... 1\nChapter 2 ... 15\nChapter 3 ... 30\n"
    assert _score_page_for_category("toc", toc_txt, 2, 100, False) >= 50
    assert _score_page_for_category("toc", toc_txt, 90, 100, False) == 0


def test_detect_language_scans_and_long_english_with_stray_german_words() -> None:
    from pdf_parse_guard.probe import _detect_language

    # Scan fallback from filename
    assert _detect_language("组合最优化理论与算法.pdf", "", "", is_scan=True) == "zh"
    assert _detect_language("technische mechanik übungsbuch.pdf", "", "", is_scan=True) == "de"
    assert _detect_language("de-zh 词典.pdf", "", "", is_scan=True) == "multi"
    assert _detect_language("intro_operations_research.pdf", "", "", is_scan=True) == "en"

    # Long English book with stray citations ("van der", "die roll", "Müller", "Schrödinger", "von")
    en_body = ("This regression analysis estimates conditional expectations across samples. " * 120)
    en_body += "See van der Vaart, von Neumann, Müller, Schrödinger, and roll a die twice."
    en_non_ws = "".join(en_body.split())
    assert _detect_language("regression_handbook.pdf", en_body, en_non_ws, is_scan=False) == "en"

    # Genuine German text still detected as German
    de_body = "Die Gleichung für das Moment ist nicht gleich null und wird in Kapitel 3 für Balken hergeleitet. " * 10
    de_non_ws = "".join(de_body.split())
    assert _detect_language("mechanics.pdf", de_body, de_non_ws, is_scan=False) == "de"
