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


def _make_pdf_with_streams(path: Path, page_specs: list[dict]) -> Path:
    """Build a synthetic PDF from per-page {text, dark_rect, base_font, with_tounicode} specs."""
    from pypdf.generic import DecodedStreamObject

    writer = PdfWriter()
    for spec in page_specs:
        page = writer.add_blank_page(width=595, height=842)
        base_font = spec.get("base_font", "/Helvetica")
        font_dict = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject(base_font),
            }
        )
        if spec.get("with_tounicode", True):
            font_dict[NameObject("/ToUnicode")] = NameObject("/Identity-H")
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_dict})}
        )
        ops: list[str] = []
        txt = spec.get("text", "")
        if txt:
            esc = txt.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"BT /F1 12 Tf 40 760 Td ({esc}) Tj ET")
        if spec.get("dark_rect", False):
            ops.append("0 0 0 rg 50 50 400 600 re f")
        if ops:
            stream = DecodedStreamObject()
            stream.set_data("\n".join(ops).encode("latin-1", errors="replace"))
            page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as f:
        writer.write(f)
    return path


def test_analyze_page_pua_distinguishes_bullets_from_broken_glyphs() -> None:
    from pdf_parse_guard.probe import _analyze_page_pua

    ratio, deco, uniq = _analyze_page_pua("Summary \uf071 item one \uf071 item two")
    assert ratio > 0.001
    assert deco is True
    assert uniq == 1

    # Embedded inside a word -> NOT decorative
    _, deco_word, _ = _analyze_page_pua("booklet /b\ue03ak/ pronunciation")
    assert deco_word is False

    # Multiple distinct matrix-bracket PUA codepoints -> NOT decorative
    _, deco_multi, uniq_multi = _analyze_page_pua("A = \uf8ee \uf8ef \uf8f0 0 1")
    assert deco_multi is False
    assert uniq_multi == 3


def test_detect_pdf_profile_page_ratio_and_mixed_scan(tmp_path: Path) -> None:
    native_txt = "This is a clean native PDF page with plenty of readable English text for testing. " * 2

    # 1 of 5 pages has missing /ToUnicode math font (20% < 40%) -> native + ocr_candidate_pages=[2]
    localized = _make_pdf_with_streams(
        tmp_path / "localized.pdf",
        [
            {"text": native_txt},
            {"text": native_txt, "base_font": "/PearsonMATHPRO02", "with_tounicode": False},
            {"text": native_txt},
            {"text": native_txt},
            {"text": native_txt},
        ],
    )
    prof_loc = detect_pdf_profile(localized)
    assert prof_loc["layer"] == "native"
    assert prof_loc["broken_page_ratio"] == 0.2
    assert prof_loc["ocr_candidate_pages"] == [2]

    # 3 of 5 pages have missing /ToUnicode math font (60% >= 40%) -> broken
    widespread = _make_pdf_with_streams(
        tmp_path / "widespread.pdf",
        [
            {"text": native_txt, "base_font": "/PearsonMATHPRO02", "with_tounicode": False},
            {"text": native_txt, "base_font": "/PearsonMATHPRO02", "with_tounicode": False},
            {"text": native_txt, "base_font": "/PearsonMATHPRO02", "with_tounicode": False},
            {"text": native_txt},
            {"text": native_txt},
        ],
    )
    prof_wide = detect_pdf_profile(widespread)
    assert prof_wide["layer"] == "broken"
    assert prof_wide["broken_page_ratio"] == 0.6

    # 4 native text pages + 1 dark non-blank scanned page (no text) -> native + mixed_scan=True
    mixed = _make_pdf_with_streams(
        tmp_path / "mixed_scan.pdf",
        [
            {"text": native_txt},
            {"text": native_txt},
            {"text": "", "dark_rect": True},
            {"text": native_txt},
            {"text": ""},  # pure white blank page should NOT be flagged as scan
        ],
    )
    prof_mix = detect_pdf_profile(mixed)
    assert prof_mix["layer"] == "native"
    assert prof_mix["mixed_scan"] is True
    assert prof_mix["scan_pages_sampled"] == [3]
    assert prof_mix["ocr_candidate_pages"] == [3]


def _make_pdf_with_inline_images(path: Path, page_img_sizes: list[list[tuple[int, int]]]) -> Path:
    """Build a synthetic native-text PDF with per-page /XObject /Image dimensions."""
    from pypdf.generic import DecodedStreamObject, NumberObject

    writer = PdfWriter()
    native_txt = "This is a clean native PDF page with plenty of readable English text for testing. " * 2
    for idx, sizes in enumerate(page_img_sizes):
        page = writer.add_blank_page(width=595, height=842)
        font_dict = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
                NameObject("/ToUnicode"): NameObject("/Identity-H"),
            }
        )
        xobjs = DictionaryObject()
        for j, (w, h) in enumerate(sizes):
            img = DecodedStreamObject()
            img[NameObject("/Type")] = NameObject("/XObject")
            img[NameObject("/Subtype")] = NameObject("/Image")
            img[NameObject("/Width")] = NumberObject(w)
            img[NameObject("/Height")] = NumberObject(h)
            img[NameObject("/ColorSpace")] = NameObject("/DeviceGray")
            img[NameObject("/BitsPerComponent")] = NumberObject(8)
            img.set_data(b"\xff" * (w * h))
            xobjs[NameObject(f"/Im{idx}_{j}")] = writer._add_object(img)
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_dict}),
                NameObject("/XObject"): xobjs,
            }
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 40 760 Td ({native_txt}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as f:
        writer.write(f)
    return path


def test_detect_pdf_profile_flags_epub_style_tiny_inline_math_images(tmp_path: Path) -> None:
    # 3/5 pages have 4 tiny inline formula images (20x14, 30x16, ...) -> layer='broken'
    epub_pdf = _make_pdf_with_inline_images(
        tmp_path / "epub_math.pdf",
        [
            [(20, 14), (30, 16), (12, 12), (45, 18)],
            [(25, 15), (18, 12), (40, 14)],
            [(15, 12), (22, 14), (35, 16)],
            [(300, 200)],  # normal large figure
            [],
        ],
    )
    prof_epub = detect_pdf_profile(epub_pdf)
    assert prof_epub["layer"] == "broken"
    assert prof_epub["inline_img_math_pages_sampled"] == [1, 2, 3]
    assert any("inline_image_math(3/5)" in w for w in prof_epub["font_warnings"])

    # Normal book with large figures and at most 1 tiny image -> stays native
    normal_pdf = _make_pdf_with_inline_images(
        tmp_path / "normal_figs.pdf",
        [
            [(300, 200)],
            [(400, 250), (20, 14)],
            [(320, 180)],
            [],
            [(250, 150)],
        ],
    )
    prof_norm = detect_pdf_profile(normal_pdf)
    assert prof_norm["layer"] == "native"
    assert prof_norm["inline_img_math_pages_sampled"] == []


def _make_protocol_pdf(
    path: Path,
    *,
    base_font: str = "/ABCDEF+CustomSym",
    subtype: str = "/TrueType",
    flags: int = 4,
    encoding: str | None = "/WinAnsiEncoding",
    differences: list[object] | None = None,
    with_tounicode: bool = False,
    content_bytes: bytes = b"BT /F1 12 Tf 40 760 Td (Hello readable body text for native check " + b"x" * 60 + b") Tj /M1 12 Tf <02> Tj ET",
    ambiguous_duplicate: bool = False,
) -> Path:
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    f_helv = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            }
        )
    )
    fd = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/FontDescriptor"),
                NameObject("/FontName"): NameObject(base_font),
                NameObject("/Flags"): NumberObject(flags),
            }
        )
    )
    sym = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject(subtype),
            NameObject("/BaseFont"): NameObject(base_font),
            NameObject("/FontDescriptor"): fd,
        }
    )
    if differences is not None:
        enc_dict = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Encoding"),
                NameObject("/Differences"): ArrayObject(
                    [NumberObject(v) if isinstance(v, int) else NameObject(str(v)) for v in differences]
                ),
            }
        )
        if encoding:
            enc_dict[NameObject("/BaseEncoding")] = NameObject(encoding)
        sym[NameObject("/Encoding")] = writer._add_object(enc_dict)
    elif encoding:
        sym[NameObject("/Encoding")] = NameObject(encoding)
    if with_tounicode:
        tu = DecodedStreamObject()
        tu.set_data(b"begincmap\n<02> <2260>\nendcmap\n")
        sym[NameObject("/ToUnicode")] = writer._add_object(tu)

    font_res = {
        NameObject("/F1"): f_helv,
        NameObject("/M1"): writer._add_object(sym),
    }
    if ambiguous_duplicate:
        dup = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject(base_font),
                NameObject("/Encoding"): NameObject("/MacRomanEncoding"),
            }
        )
        font_res[NameObject("/M2")] = writer._add_object(dup)

    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject(font_res)})
    stream = DecodedStreamObject()
    stream.set_data(content_bytes)
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as f:
        writer.write(f)
    return path


def test_probe_detects_iso_symbolic_latin_contradiction_and_controls(tmp_path: Path) -> None:
    # Positive: Symbolic + !Nonsymbolic + WinAnsi + no /Differences + no /ToUnicode + drawn -> broken
    bad = _make_protocol_pdf(tmp_path / "sym_winansi_no_tu.pdf", flags=4, encoding="/WinAnsiEncoding", with_tounicode=False)
    prof_bad = detect_pdf_profile(bad)
    assert prof_bad["layer"] == "broken"
    assert prof_bad["symbolic_latin_no_tounicode_fonts"] == ["CustomSym"]
    assert any("symbolic_latin_no_tounicode(1)" in w for w in prof_bad["font_warnings"])

    # Counterfactual control: restoring /ToUnicode flips back to native & 0 warnings
    ctrl = _make_protocol_pdf(tmp_path / "sym_winansi_with_tu.pdf", flags=4, encoding="/WinAnsiEncoding", with_tounicode=True)
    prof_ctrl = detect_pdf_profile(ctrl)
    assert prof_ctrl["layer"] == "native"
    assert prof_ctrl["symbolic_latin_no_tounicode_fonts"] == []

    # Zombie font (in /Resources/Font but never drawn) -> not flagged
    zombie = _make_protocol_pdf(
        tmp_path / "zombie.pdf",
        flags=4,
        encoding="/WinAnsiEncoding",
        content_bytes=b"BT /F1 12 Tf 40 760 Td (Hello readable body text for native check " + b"x" * 60 + b") Tj ET",
    )
    assert detect_pdf_profile(zombie)["symbolic_latin_no_tounicode_fonts"] == []

    # Space-only draw -> not flagged
    space_only = _make_protocol_pdf(
        tmp_path / "space_only.pdf",
        flags=4,
        encoding="/WinAnsiEncoding",
        content_bytes=b"BT /F1 12 Tf 40 760 Td (Hello readable body text for native check " + b"x" * 60 + b") Tj /M1 12 Tf (   ) Tj ET",
    )
    assert detect_pdf_profile(space_only)["symbolic_latin_no_tounicode_fonts"] == []

    # Hard boundary (Nonsymbolic Flags=34 like /Grk / ArialMT) -> NOT flagged
    nonsym = _make_protocol_pdf(tmp_path / "grk_nonsym.pdf", flags=34, encoding="/WinAnsiEncoding")
    prof_nonsym = detect_pdf_profile(nonsym)
    assert prof_nonsym["layer"] == "native"
    assert prof_nonsym["symbolic_latin_no_tounicode_fonts"] == []

    # Standard 14 font -> NOT flagged
    std14 = _make_protocol_pdf(tmp_path / "std14.pdf", base_font="/Helvetica", subtype="/Type1", flags=4, encoding="/WinAnsiEncoding")
    assert detect_pdf_profile(std14)["symbolic_latin_no_tounicode_fonts"] == []

    # Ambiguous duplicate /BaseFont -> fail closed (NOT flagged)
    ambig = _make_protocol_pdf(tmp_path / "ambig.pdf", flags=4, encoding="/WinAnsiEncoding", ambiguous_duplicate=True)
    assert detect_pdf_profile(ambig)["symbolic_latin_no_tounicode_fonts"] == []


def test_probe_flags_coded_differences_without_forcing_full_book_ocr(tmp_path: Path) -> None:
    # Unmapped /Differences with coded legacy glyphs -> warn + sample hazard, stays native
    bad = _make_protocol_pdf(
        tmp_path / "diff_coded.pdf",
        base_font="/ABCDEF+SyntheticLegacySym",
        flags=4,
        encoding=None,
        differences=[2, "/HS11005", "/H17039"],
        with_tounicode=False,
    )
    prof = detect_pdf_profile(bad)
    assert prof["layer"] == "native"
    assert prof["legacy_diff_coded_fonts"] == ["SyntheticLegacySym"]
    assert prof["legacy_diff_coded_glyphs"] == ["H17039", "HS11005"]
    assert any("legacy_diff_glyphs_no_tounicode(1)" in w for w in prof["font_warnings"])

    # Counterfactual control: restoring /ToUnicode clears everything
    ctrl = _make_protocol_pdf(
        tmp_path / "diff_coded_with_tu.pdf",
        base_font="/ABCDEF+SyntheticLegacySym",
        flags=4,
        encoding=None,
        differences=[2, "/HS11005", "/H17039"],
        with_tounicode=True,
    )
    prof_ctrl = detect_pdf_profile(ctrl)
    assert prof_ctrl["legacy_diff_coded_fonts"] == []
    assert prof_ctrl["legacy_diff_coded_glyphs"] == []
