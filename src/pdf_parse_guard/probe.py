"""Fast PDF preflight probe: font health, text layer, language, genre, and engine routing."""
from __future__ import annotations

import random
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

import pypdfium2 as pdfium
from pypdf import PdfReader
from pypdf.generic import ContentStream, NameObject

from .config import GuardProfile, load_profile
from .taxonomy import detect_genre_from_taxonomy, resolve_inherited_section

# Generic proprietary/legacy math fonts commonly shipped without /ToUnicode CMaps.
PROPRIETARY_MATH_FONT_RE = re.compile(
    r"(?i)(mathematicalpi|pearsonmathpro|mathtime|mtsyn|mtex|mtmi|rmtmi|mtsy|mtextra|mt\s*extra|advps|advpi|euclid|lucidanewmath)"
)

# ISO 32000-1 Table 111 Standard 14 fonts and simple-font protocol constants.
STANDARD_14_FONTS: frozenset[str] = frozenset(
    {
        "Times-Roman",
        "Times-Bold",
        "Times-Italic",
        "Times-BoldItalic",
        "Helvetica",
        "Helvetica-Bold",
        "Helvetica-Oblique",
        "Helvetica-BoldOblique",
        "Courier",
        "Courier-Bold",
        "Courier-Oblique",
        "Courier-BoldOblique",
        "Symbol",
        "ZapfDingbats",
    }
)
SIMPLE_FONT_SUBTYPES: frozenset[str] = frozenset({"/Type1", "/TrueType", "/MMType1"})
PREDEFINED_LATIN_ENCODINGS: frozenset[str] = frozenset({"/WinAnsiEncoding", "/MacRomanEncoding"})
_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
# Legacy/internal coded glyph names (e.g. HS11005, H17039, C212, a105, g86, afii9838, DC2).
_CODED_LEGACY_GLYPH_RE = re.compile(
    r"^(?:[A-Za-z]{1,4}\d{2,}|(?:glyph|cid|index|sym|math|char|gl|afii)_?\d+|[A-Z]{1,2}\d+|g\d+)$",
    re.IGNORECASE,
)

_DE_STOPWORDS_RE = re.compile(
    r"\b(der|die|das|und|für|mit|von|ist|nicht|Gleichung|Kapitel|Abschnitt|Bild|Tabelle)\b"
)
_DE_FILENAME_HINTS_RE = re.compile(
    r"(?i)(?:handbuch|taschenbuch|grundlagen|mechanik|übungsbuch|wörterbuch|lehrbuch|einführung|konstruktion|formelsammlung)"
)
_DICT_FILENAME_HINTS = ("dictionary", "wörterbuch", "glossary", "词典")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DE_UMLAUT_RE = re.compile(r"[äöüßÄÖÜ]")
_WORD_RE = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_BAD_TEXT_RE = re.compile(r"\ufffd|\(cid:\d+\)")


def _detect_language(name_low: str, joined: str, non_ws: str, *, is_scan: bool) -> str:
    """Classify PDF language using text density (ratio + floor) with filename fallback for scans."""
    zh_cnt = len(_CJK_RE.findall(non_ws))
    de_cnt = len(_DE_UMLAUT_RE.findall(non_ws))
    de_words = len(_DE_STOPWORDS_RE.findall(joined))
    word_cnt = len(_WORD_RE.findall(joined))
    is_dict = any(k in name_low for k in _DICT_FILENAME_HINTS)

    if is_scan or len(non_ws) < 20:
        name_zh = len(_CJK_RE.findall(name_low))
        name_de = bool(_DE_UMLAUT_RE.search(name_low) or _DE_FILENAME_HINTS_RE.search(name_low))
        if is_dict and (name_zh >= 1 or name_de):
            return "multi"
        if name_zh >= 2:
            return "zh"
        if name_de:
            return "de"
        return "en"

    if is_dict and (zh_cnt > 20 or de_cnt > 5):
        return "multi"
    if zh_cnt >= max(40, int(len(non_ws) * 0.08)):
        return "zh"
    # Scale German thresholds by sample size so stray citations/author names
    # (e.g. "van der", "von", "Müller", "die roll") in long English PDFs do not trigger "de".
    de_word_thresh = max(4, int(word_cnt * 0.015))
    de_char_thresh = max(5, int(len(non_ws) * 0.002))
    if de_cnt >= de_char_thresh or de_words >= de_word_thresh:
        return "de"
    return "en"


def is_pdf_page_blank(
    page: Any,
    *,
    scale: float = 0.15,
    dark_threshold: int = 245,
    max_dark_ratio: float = 0.0005,
) -> bool:
    """Return True when a rendered PDF page is effectively pure white/blank."""
    try:
        bm = page.render(scale=scale, grayscale=True)
        raw = bytes(bm.buffer)
        if not raw:
            return False
        dark = sum(1 for b in raw if b < dark_threshold)
        return (dark / len(raw)) < max_dark_ratio
    except Exception:
        return False


def _analyze_page_pua(text: str, max_bullet_unique: int = 2) -> tuple[float, bool, int]:
    """Return (pua_ratio, is_decorative_bullet_only, unique_pua_count).

    A page is treated as decorative-bullet-only when it contains at most
    `max_bullet_unique` distinct PUA codepoints and every occurrence stands
    alone between whitespace/line boundaries (e.g. Wingdings checkbox bullets
    like U+F071), not embedded inside words or math bracket runs.
    """
    if not text:
        return 0.0, False, 0
    positions = [i for i, ch in enumerate(text) if unicodedata.category(ch) == "Co"]
    if not positions:
        return 0.0, False, 0
    ratio = len(positions) / max(1, len(text))
    unique_codes = {text[i] for i in positions}
    if len(unique_codes) > max_bullet_unique:
        return ratio, False, len(unique_codes)
    standalone = True
    n = len(text)
    for i in positions:
        prev_ok = i == 0 or text[i - 1].isspace()
        next_ok = i + 1 >= n or text[i + 1].isspace()
        if not (prev_ok and next_ok):
            standalone = False
            break
    return ratio, standalone, len(unique_codes)


def _count_tiny_inline_images(
    page: Any,
    *,
    min_px: int = 4,
    max_height_px: int = 48,
    max_width_px: int = 400,
) -> int:
    """Count small inline raster /Image XObjects typical of EPUB/HTML-converted inline math."""
    cnt = 0
    try:
        res = page.get("/Resources")
        if not res:
            return 0
        xobjects = res.get_object().get("/XObject")
        if not xobjects:
            return 0
        for _, xref in xobjects.get_object().items():
            try:
                obj = xref.get_object()
                if str(obj.get("/Subtype", "")) != "/Image":
                    continue
                w = int(obj.get("/Width", 0))
                h = int(obj.get("/Height", 0))
                if min_px <= h <= max_height_px and min_px <= w <= max_width_px:
                    cnt += 1
            except Exception:
                continue
    except Exception:
        pass
    return cnt


def _strip_subset_prefix(base_font: str) -> str:
    return _SUBSET_PREFIX_RE.sub("", base_font.lstrip("/").strip())


def _extract_encoding_info(fobj: Any) -> dict[str, Any]:
    """Safely inspect a simple font's /Encoding dictionary or predefined encoding name."""
    enc_kind = "omitted"
    base_enc = ""
    diffs: list[str] = []
    parse_err = False
    if "/Encoding" not in fobj:
        return {
            "enc_kind": enc_kind,
            "base_enc": base_enc,
            "differences": diffs,
            "has_nonempty_diff": False,
            "parse_err": False,
        }
    try:
        enc_raw = fobj.get("/Encoding")
        enc_obj = enc_raw.get_object() if hasattr(enc_raw, "get_object") else enc_raw
        if isinstance(enc_obj, (NameObject, str)):
            enc_kind = str(enc_obj)
            base_enc = enc_kind
        elif hasattr(enc_obj, "get"):
            enc_kind = "dict"
            be = enc_obj.get("/BaseEncoding")
            base_enc = str(be) if be is not None else ""
            raw_diff = enc_obj.get("/Differences")
            if raw_diff is not None:
                diff_arr = raw_diff.get_object() if hasattr(raw_diff, "get_object") else raw_diff
                for entry in diff_arr:
                    val = entry.get_object() if hasattr(entry, "get_object") else entry
                    if isinstance(val, int) and not isinstance(val, bool):
                        continue
                    gname = str(val).lstrip("/")
                    if gname:
                        diffs.append(gname)
        else:
            parse_err = True
    except Exception:
        parse_err = True
    return {
        "enc_kind": enc_kind,
        "base_enc": base_enc,
        "differences": diffs,
        "has_nonempty_diff": bool(diffs),
        "parse_err": parse_err,
    }


def _string_operand_has_visible(operand: Any) -> bool:
    """Return True if a PDF string operand contains a non-whitespace byte (0x01..0x08 count as visible)."""
    try:
        if isinstance(operand, (bytes, bytearray)):
            raw = bytes(operand)
        elif hasattr(operand, "original_bytes"):
            raw = bytes(operand.original_bytes)
        else:
            raw = str(operand).encode("latin-1", errors="ignore")
    except Exception:
        return False
    return any(b not in (0x20, 0x09, 0x0A, 0x0D, 0x0C, 0x00) for b in raw)


def _find_drawn_font_keys(page: Any, reader: PdfReader) -> tuple[set[str], bool]:
    """Return (font_keys_drawing_visible_chars, fail_closed) from a page's content stream."""
    drawn: set[str] = set()
    try:
        if "/Contents" not in page:
            return drawn, False
        contents = page.get_contents()
        if contents is None:
            return drawn, False
        cs = ContentStream(contents, reader)
        cur_font: str | None = None
        stack: list[str | None] = []
        for operands, operator in cs.operations:
            op = operator if isinstance(operator, bytes) else bytes(operator)
            if op == b"q":
                stack.append(cur_font)
            elif op == b"Q":
                cur_font = stack.pop() if stack else None
            elif op == b"Tf" and operands:
                cur_font = str(operands[0])
            elif op in (b"Tj", b"'", b'"') and operands and cur_font:
                target = operands[-1] if op == b'"' else operands[0]
                if _string_operand_has_visible(target):
                    drawn.add(cur_font)
            elif op == b"TJ" and operands and cur_font:
                arr = operands[0]
                if isinstance(arr, list):
                    for item in arr:
                        if not isinstance(item, (int, float)) and _string_operand_has_visible(item):
                            drawn.add(cur_font)
                            break
        return drawn, False
    except Exception:
        return set(), True


def probe_pdf_page_meta(
    reader: PdfReader,
    page_idx: int,
    *,
    pua_bullet_max_unique: int = 2,
    inline_img_min_px: int = 4,
    inline_img_max_height_px: int = 48,
    inline_img_max_width_px: int = 400,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Inspect a single PDF page's font table (legacy math fonts, ISO protocol checks, Type3, PUA), inline images, and annotations."""
    no_tu_prop: list[str] = []
    no_tu_sym_latin: list[str] = []
    no_tu_diff_coded_fonts: list[str] = []
    no_tu_diff_coded_glyphs: list[str] = []
    type3: list[str] = []
    annots: dict[str, int] = {}
    pua_ratio = 0.0
    pua_deco_only = False
    pua_unique = 0
    tiny_inline_imgs = 0
    try:
        page = reader.pages[page_idx]
        txt = page.extract_text() or ""
        pua_ratio, pua_deco_only, pua_unique = _analyze_page_pua(txt, pua_bullet_max_unique)
        tiny_inline_imgs = _count_tiny_inline_images(
            page,
            min_px=inline_img_min_px,
            max_height_px=inline_img_max_height_px,
            max_width_px=inline_img_max_width_px,
        )
        res = page.get("/Resources")
        if res:
            fonts = res.get_object().get("/Font")
            if fonts:
                fonts_obj = fonts.get_object()
                parsed_fonts: list[dict[str, Any]] = []
                base_sigs: dict[str, set[tuple[str, bool, str]]] = {}
                for fkey, fref in fonts_obj.items():
                    try:
                        fobj = fref.get_object()
                    except Exception:
                        continue
                    base = str(fobj.get("/BaseFont", ""))
                    subtype = str(fobj.get("/Subtype", ""))
                    has_tu = "/ToUnicode" in fobj
                    if subtype == "/Type3":
                        type3.append(base or "<Type3>")
                    if not has_tu and PROPRIETARY_MATH_FONT_RE.search(base):
                        no_tu_prop.append(base)

                    flags: int | None = None
                    try:
                        fd_ref = fobj.get("/FontDescriptor")
                        if fd_ref is not None:
                            raw_flags = fd_ref.get_object().get("/Flags")
                            if raw_flags is not None:
                                flags = int(raw_flags)
                    except Exception:
                        flags = None

                    enc = _extract_encoding_info(fobj)
                    base_sigs.setdefault(base, set()).add((subtype, has_tu, enc["enc_kind"]))
                    parsed_fonts.append(
                        {
                            "key": str(fkey),
                            "base": base,
                            "base_clean": _strip_subset_prefix(base),
                            "subtype": subtype,
                            "has_tu": has_tu,
                            "flags": flags,
                            "enc": enc,
                        }
                    )

                ambig_bases = {b for b, sigs in base_sigs.items() if len(sigs) > 1}
                # Only parse the content stream when at least one simple non-Std14 font lacks /ToUnicode.
                candidates = [
                    fi
                    for fi in parsed_fonts
                    if not fi["has_tu"]
                    and fi["subtype"] in SIMPLE_FONT_SUBTYPES
                    and fi["base_clean"] not in STANDARD_14_FONTS
                    and fi["base"] not in ambig_bases
                    and not fi["enc"]["parse_err"]
                ]
                if candidates:
                    drawn_keys, stream_err = _find_drawn_font_keys(page, reader)
                    if not stream_err:
                        for fi in candidates:
                            if fi["key"] not in drawn_keys:
                                continue
                            enc = fi["enc"]
                            label = fi["base_clean"] or fi["base"]
                            flags = fi["flags"]
                            # S1: ISO 32000-1 contradiction (Symbolic && !Nonsymbolic + predefined Latin encoding, no /Differences).
                            if (
                                flags is not None
                                and (flags & 4) != 0
                                and (flags & 32) == 0
                                and enc["base_enc"] in PREDEFINED_LATIN_ENCODINGS
                                and not enc["has_nonempty_diff"]
                            ):
                                no_tu_sym_latin.append(label)
                            # S2_coded: unmapped non-empty /Differences carrying coded legacy glyph names.
                            if enc["has_nonempty_diff"]:
                                coded = [g for g in enc["differences"] if _CODED_LEGACY_GLYPH_RE.match(g)]
                                if coded:
                                    no_tu_diff_coded_fonts.append(label)
                                    no_tu_diff_coded_glyphs.extend(coded)
        ann = page.get("/Annots")
        if ann:
            for aref in ann.get_object():
                try:
                    st = str(aref.get_object().get("/Subtype", ""))
                    if st and st not in ("/Link", "/Widget"):
                        annots[st] = annots.get(st, 0) + 1
                except Exception:
                    continue
    except Exception:
        pass
    font_stats = {
        "no_tounicode_proprietary": sorted(set(no_tu_prop)),
        "no_tounicode_symbolic_latin": sorted(set(no_tu_sym_latin)),
        "no_tounicode_diff_coded_fonts": sorted(set(no_tu_diff_coded_fonts)),
        "no_tounicode_diff_coded_glyphs": sorted(set(no_tu_diff_coded_glyphs)),
        "type3_fonts": sorted(set(type3)),
        "pua_ratio": round(pua_ratio, 5),
        "pua_decorative_only": pua_deco_only,
        "pua_unique": pua_unique,
        "tiny_inline_images": tiny_inline_imgs,
    }
    return font_stats, annots


def aggregate_pdf_page_meta(
    pdf_path: str | Path,
    *,
    max_pages: int = 12,
    pua_bullet_max_unique: int = 2,
) -> tuple[dict[str, Any], dict[str, int]]:
    """Aggregate font_stats and annot_stats across up to `max_pages` pages (for `check --pdf`)."""
    prop_all: set[str] = set()
    sym_latin_all: set[str] = set()
    diff_coded_fonts_all: set[str] = set()
    diff_coded_glyphs_all: set[str] = set()
    type3_all: set[str] = set()
    annots_all: dict[str, int] = {}
    max_pua_ratio = 0.0
    max_pua_unique = 0
    saw_non_deco = False
    saw_deco = False
    max_inline_imgs = 0
    try:
        reader = PdfReader(str(Path(pdf_path).expanduser().resolve()))
        count = min(len(reader.pages), max(1, max_pages))
        for idx in range(count):
            fs, ann = probe_pdf_page_meta(reader, idx, pua_bullet_max_unique=pua_bullet_max_unique)
            prop_all.update(fs["no_tounicode_proprietary"])
            sym_latin_all.update(fs["no_tounicode_symbolic_latin"])
            diff_coded_fonts_all.update(fs["no_tounicode_diff_coded_fonts"])
            diff_coded_glyphs_all.update(fs["no_tounicode_diff_coded_glyphs"])
            type3_all.update(fs["type3_fonts"])
            p_pua = float(fs["pua_ratio"])
            if p_pua >= max_pua_ratio:
                max_pua_ratio = p_pua
            max_pua_unique = max(max_pua_unique, int(fs["pua_unique"]))
            if p_pua > 0:
                if fs["pua_decorative_only"]:
                    saw_deco = True
                else:
                    saw_non_deco = True
            max_inline_imgs = max(max_inline_imgs, int(fs["tiny_inline_images"]))
            for k, v in ann.items():
                annots_all[k] = annots_all.get(k, 0) + v
    except Exception:
        pass
    return {
        "no_tounicode_proprietary": sorted(prop_all),
        "no_tounicode_symbolic_latin": sorted(sym_latin_all),
        "no_tounicode_diff_coded_fonts": sorted(diff_coded_fonts_all),
        "no_tounicode_diff_coded_glyphs": sorted(diff_coded_glyphs_all),
        "type3_fonts": sorted(type3_all),
        "pua_ratio": round(max_pua_ratio, 5),
        "pua_decorative_only": saw_deco and not saw_non_deco,
        "pua_unique": max_pua_unique,
        "tiny_inline_images": max_inline_imgs,
    }, annots_all


def detect_pdf_profile(
    pdf_path: str | Path,
    profile: GuardProfile | None = None,
    pdf_doc: pdfium.PdfDocument | None = None,
) -> dict[str, Any]:
    """Run lightweight sampling probe on a PDF to classify lang, layer, genre, and font health."""
    cfg = (profile or load_profile()).probe
    sample_limit = int(cfg.get("sample_pages", 15))
    min_avg_chars = float(cfg.get("min_avg_chars_native", 40))
    bad_ratio_thresh = float(cfg.get("bad_char_ratio_threshold", 0.02))
    pua_thresh = float(cfg.get("pua_ratio_threshold", 0.001))
    broken_page_ratio_thresh = float(cfg.get("broken_page_ratio_threshold", 0.40))
    pua_bullet_max_unique = int(cfg.get("pua_bullet_max_unique", 2))
    inline_img_min_px = int(cfg.get("inline_img_min_px", 4))
    inline_img_max_h = int(cfg.get("inline_img_max_height_px", 48))
    inline_img_max_w = int(cfg.get("inline_img_max_width_px", 400))
    inline_img_page_thresh = int(cfg.get("inline_img_page_threshold", 3))
    landscape_thresh = float(cfg.get("landscape_ratio_threshold", 0.6))

    path = Path(pdf_path).expanduser().resolve()
    owns_doc = pdf_doc is None
    doc = pdfium.PdfDocument(str(path)) if owns_doc else pdf_doc
    try:
        total = len(doc)
        step = max(1, total // max(1, sample_limit))
        sample_indices = list(range(0, total, step))[:sample_limit]

        reader = PdfReader(str(path))
        producer = str((reader.metadata or {}).get("/Producer", "")) if reader.metadata else ""
        texts: list[str] = []
        landscape_cnt = 0
        prop_fonts_all: set[str] = set()
        sym_latin_fonts_all: set[str] = set()
        diff_coded_fonts_all: set[str] = set()
        diff_coded_glyphs_all: set[str] = set()
        type3_all: set[str] = set()
        annots_all: dict[str, int] = {}
        max_pua_ratio = 0.0
        broken_pages_sampled: list[int] = []
        scan_pages_sampled: list[int] = []
        inline_img_pages_sampled: list[int] = []
        ocr_candidate_pages: set[int] = set()
        saw_pua_non_deco = False
        saw_pua_deco = False

        for idx in sample_indices:
            pno = idx + 1
            page = doc[idx]
            w, h = page.get_size()
            if w > h * 1.1:
                landscape_cnt += 1
            try:
                t = page.get_textpage().get_text_range() or ""
            except Exception:
                t = ""
            texts.append(t)
            p_non_ws = re.sub(r"\s+", "", t)
            p_bad = len(_BAD_TEXT_RE.findall(t))
            p_bad_ratio = p_bad / max(1, len(p_non_ws))

            fs, ann = probe_pdf_page_meta(
                reader,
                idx,
                pua_bullet_max_unique=pua_bullet_max_unique,
                inline_img_min_px=inline_img_min_px,
                inline_img_max_height_px=inline_img_max_h,
                inline_img_max_width_px=inline_img_max_w,
            )
            prop_fonts_all.update(fs["no_tounicode_proprietary"])
            sym_latin_fonts_all.update(fs["no_tounicode_symbolic_latin"])
            diff_coded_fonts_all.update(fs["no_tounicode_diff_coded_fonts"])
            diff_coded_glyphs_all.update(fs["no_tounicode_diff_coded_glyphs"])
            type3_all.update(fs["type3_fonts"])
            p_pua = fs["pua_ratio"]
            max_pua_ratio = max(max_pua_ratio, p_pua)
            if p_pua > pua_thresh:
                if fs["pua_decorative_only"]:
                    saw_pua_deco = True
                else:
                    saw_pua_non_deco = True
            for k, v in ann.items():
                annots_all[k] = annots_all.get(k, 0) + v

            p_is_scan = len(p_non_ws) < min_avg_chars and not is_pdf_page_blank(page)
            if p_is_scan:
                scan_pages_sampled.append(pno)
                ocr_candidate_pages.add(pno)

            p_has_inline_img_math = fs["tiny_inline_images"] >= inline_img_page_thresh
            if p_has_inline_img_math:
                inline_img_pages_sampled.append(pno)

            p_is_broken = (
                p_bad_ratio > bad_ratio_thresh
                or bool(fs["no_tounicode_proprietary"])
                or bool(fs["no_tounicode_symbolic_latin"])
                or (p_pua > pua_thresh and not fs["pua_decorative_only"])
                or p_has_inline_img_math
            )
            if p_is_broken:
                broken_pages_sampled.append(pno)
                ocr_candidate_pages.add(pno)
    finally:
        if owns_doc:
            doc.close()

    joined = "\n".join(texts)
    non_ws = re.sub(r"\s+", "", joined)
    avg_chars = len(non_ws) / max(1, len(sample_indices))
    broken_page_ratio = len(broken_pages_sampled) / max(1, len(sample_indices))
    decorative_pua_only = saw_pua_deco and not saw_pua_non_deco

    bad_chars = len(_BAD_TEXT_RE.findall(joined))
    bad_ratio = bad_chars / max(1, len(non_ws))
    font_warnings: list[str] = []
    if prop_fonts_all:
        font_warnings.append(f"proprietary_math_font_no_tounicode({len(prop_fonts_all)})")
    if sym_latin_fonts_all:
        font_warnings.append(f"symbolic_latin_no_tounicode({len(sym_latin_fonts_all)})")
    if diff_coded_fonts_all:
        font_warnings.append(f"legacy_diff_glyphs_no_tounicode({len(diff_coded_fonts_all)})")
    if type3_all:
        font_warnings.append(f"type3_fonts({len(type3_all)})")
    if max_pua_ratio > pua_thresh:
        suffix = ",decorative_bullet_only" if decorative_pua_only else ""
        font_warnings.append(f"pua_chars({max_pua_ratio:.2%}{suffix})")
    if inline_img_pages_sampled:
        font_warnings.append(f"inline_image_math({len(inline_img_pages_sampled)}/{len(sample_indices)})")

    if avg_chars < min_avg_chars:
        layer = "scan"
    elif bad_ratio > bad_ratio_thresh or broken_page_ratio >= broken_page_ratio_thresh:
        layer = "broken"
    else:
        layer = "native"

    # Generic filename + content-based language and genre heuristics (overridable via CLI/profile).
    name_low = path.name.lower()
    lang = _detect_language(name_low, joined, non_ws, is_scan=(layer == "scan"))

    is_landscape = (landscape_cnt / max(1, len(sample_indices))) >= landscape_thresh
    gp_obj = profile or load_profile()
    genre = detect_genre_from_taxonomy(name_low, lang, is_landscape, gp_obj.genres)

    return {
        "file": path.name,
        "lang": lang,
        "layer": layer,
        "genre": genre,
        "producer": producer,
        "total_pages": total,
        "sampled_pages": len(sample_indices),
        "avg_chars_per_page": round(avg_chars, 1),
        "bad_char_ratio": round(bad_ratio, 5),
        "broken_page_ratio": round(broken_page_ratio, 3),
        "decorative_pua_only": decorative_pua_only,
        "mixed_scan": bool(layer == "native" and scan_pages_sampled),
        "scan_pages_sampled": sorted(scan_pages_sampled),
        "inline_img_math_pages_sampled": sorted(inline_img_pages_sampled),
        "ocr_candidate_pages": sorted(ocr_candidate_pages),
        "font_warnings": font_warnings,
        "proprietary_math_fonts": sorted(prop_fonts_all),
        "symbolic_latin_no_tounicode_fonts": sorted(sym_latin_fonts_all),
        "legacy_diff_coded_fonts": sorted(diff_coded_fonts_all),
        "legacy_diff_coded_glyphs": sorted(diff_coded_glyphs_all),
        "type3_fonts": sorted(type3_all),
        "max_pua_ratio": round(max_pua_ratio, 5),
        "annotations": annots_all,
    }


def resolve_docling_preset(pdf_profile: dict[str, Any], guard_profile: GuardProfile | None = None) -> dict[str, Any]:
    """Resolve Docling-only preset options (languages x layers x genres). No cross-engine routing."""
    gp = guard_profile or load_profile()
    cfg = gp.docling
    common = cfg.get("common") or {}
    lang = str(pdf_profile.get("lang", "en"))
    layer = str(pdf_profile.get("layer", "native"))
    genre = str(pdf_profile.get("genre", "stem_textbook"))

    lang_cfg = (cfg.get("languages") or {}).get(lang) or (cfg.get("languages") or {}).get("en") or {}
    layer_cfg = (cfg.get("layers") or {}).get(layer) or (cfg.get("layers") or {}).get("native") or {}
    genre_cfg = resolve_inherited_section(
        cfg.get("genres") or {},
        gp.genres,
        genre,
        fallback="stem_textbook",
    )

    do_ocr = bool(layer_cfg.get("do_ocr", layer != "native"))
    ocr_mode = str(layer_cfg.get("ocr_mode", "full_page" if layer != "native" else "default"))
    replace_broken = bool(layer_cfg.get("replace_broken_text_layer", layer == "broken")) if do_ocr else False
    ocr_lang = list(lang_cfg.get("ocr_lang", ["en"])) if do_ocr else []

    reason_parts = [f"lang={lang}", f"layer={layer}", f"genre={genre}"]
    if layer == "broken":
        note = "Broken/legacy font layer detected: constructor-level OcrMode.FULL_PAGE + replace_broken_text_layer=True (avoids Docling #4082)."
    elif layer == "scan":
        note = "Scanned PDF: full-page OCR enabled with language-specific RapidOCR pack."
    else:
        note = "Healthy native text layer: keep do_ocr=False to avoid unnecessary slowdown and score drops."

    return {
        "engine": "docling",
        "label": f"docling({lang}/{layer}/{genre})",
        "lang": lang,
        "layer": layer,
        "genre": genre,
        "pipeline": str(common.get("pipeline", "standard")),
        "pdf_backend": str(common.get("pdf_backend", "docling_parse")),
        "table_mode": str(common.get("table_mode", "accurate")),
        "images_scale": float(common.get("images_scale", 2.0)),
        "heading_hierarchy": bool(common.get("heading_hierarchy", True)),
        "do_ocr": do_ocr,
        "ocr_engine": str(lang_cfg.get("ocr_engine", "rapidocr")) if do_ocr else None,
        "ocr_lang": ocr_lang,
        "ocr_mode": ocr_mode,
        "replace_broken_text_layer": replace_broken,
        "do_table_structure": bool(genre_cfg.get("do_table_structure", True)),
        "do_formula_enrichment": bool(genre_cfg.get("do_formula_enrichment", False)),
        "do_code_enrichment": bool(genre_cfg.get("do_code_enrichment", False)),
        "reason": f"{', '.join(reason_parts)} — {note}",
    }


def resolve_mineru_preset(pdf_profile: dict[str, Any], guard_profile: GuardProfile | None = None) -> dict[str, Any]:
    """Resolve MinerU-only preset options (layers x genres, with broken/scan overrides). No cross-engine routing."""
    gp = guard_profile or load_profile()
    cfg = gp.mineru
    common = cfg.get("common") or {}
    lang = str(pdf_profile.get("lang", "en"))
    layer = str(pdf_profile.get("layer", "native"))
    genre = str(pdf_profile.get("genre", "stem_textbook"))

    layer_cfg = (cfg.get("layers") or {}).get(layer) or {}
    genre_cfg = resolve_inherited_section(
        cfg.get("genres") or {},
        gp.genres,
        genre,
        fallback="stem_textbook",
    )
    if layer == "broken":
        broken_override = resolve_inherited_section(
            cfg.get("broken_genres") or {},
            gp.genres,
            genre,
            fallback="",
        )
        if broken_override:
            genre_cfg = {**genre_cfg, **broken_override}
    elif layer == "scan":
        scan_override = resolve_inherited_section(
            cfg.get("scan_genres") or {},
            gp.genres,
            genre,
            fallback="",
        )
        if scan_override:
            genre_cfg = {**genre_cfg, **scan_override}

    tier = str(genre_cfg.get("tier", "standard"))
    ocr_mode = str(layer_cfg.get("ocr_mode", "ocr" if layer in ("scan", "broken") else "txt"))
    disable_img = bool(genre_cfg.get("disable_image_analysis", common.get("disable_image_analysis", False)))

    if genre == "eng_handbook":
        note = "Engineering handbooks often contain dense nested fractions inside tables; advanced tier preserves denominators better."
    elif genre == "code_book":
        note = "Basic tier preserves code fences and indentation cleanly with lower overhead."
    elif genre == "dictionary" and layer == "native":
        note = "Healthy native dictionary runs cleanly and much faster on flash tier with image analysis disabled."
    elif genre == "dictionary":
        note = f"{layer.capitalize()} dictionary escalates to {tier} + ocr to avoid single-column collapse and inline math defects."
    elif layer == "scan" and genre in ("stem_textbook", "general"):
        note = f"Scanned {genre} escalates tier to {tier} with ocr_mode=ocr."
    elif layer == "broken":
        note = "Broken/legacy font layer detected: force ocr_mode=ocr to bypass missing /ToUnicode mappings."
    else:
        note = "Balanced quality-first default (native text uses txt mode to preserve math symbols)."

    return {
        "engine": "mineru",
        "label": f"mineru({tier}/{ocr_mode})",
        "lang": lang,
        "layer": layer,
        "genre": genre,
        "tier": tier,
        "ocr_mode": ocr_mode,
        "disable_image_analysis": disable_img,
        "format": str(common.get("format", "zip")),
        "remote": bool(common.get("remote", False)),
        "reason": note,
    }


_DEFAULT_GENRE_PRIORITY: dict[str, list[str]] = {
    "stem_textbook": ["toc", "formula", "table", "figure", "exercise", "text"],
    "eng_handbook": ["toc", "table", "formula", "figure", "index", "text"],
    "code_book": ["code", "formula", "table", "figure", "text"],
    "slides": ["slide", "formula", "figure", "table", "text"],
    "dictionary": ["entry", "toc", "index", "text"],
    "general": ["toc", "figure", "table", "text"],
}
_TOC_RE = re.compile(r"(?i)\b(contents|inhalt|inhaltsverzeichnis|table of contents)\b|目录")
_EXERCISE_RE = re.compile(r"(?i)\b(exercises?|problems?|aufgaben|übungen|solutions?)\b|习题|练习")
_FIGURE_RE = re.compile(r"(?i)\b(fig\.|figure|abb\.|abbildung)\s*\d|图\s*\d")
_INDEX_RE = re.compile(r"(?i)\b(index|stichwortverzeichnis|sachverzeichnis)\b|索引")
_HEADWORD_DOT_RE = re.compile(r"[A-ZÄÖÜ][a-zäöüßA-ZÄÖÜ]+(?:·[a-zäöüß]+)+")
_CODE_LINE_RE = re.compile(r"(^\s{4,}\S|\b(def|class|import|from|return|async|await|const|let|fn|pub|struct|impl)\b|=>|::|;\s*$)")
_MATH_SYM_RE = re.compile(r"[=+\-*/∑∫∂λ≠≤≥√∏∇\\]")
_TABLE_LINE_RE = re.compile(r"(\t|\S[ ]{3,}\S|\b\d+\.\d+\b.*\b\d+\.\d+\b)")


def _score_page_for_category(category: str, text: str, page_no: int, total: int, is_landscape: bool) -> float:
    """Lightweight zero-heavy-dep scorer matching a PDF page to a genre priority slot."""
    if category == "toc":
        if page_no > max(20, int(total * 0.15)):
            return 0.0
        has_kw = bool(_TOC_RE.search(text[:500]))
        dots = text.count("...")
        return (50.0 if has_kw else 0.0) + min(dots, 15) * 4.0 if (has_kw or dots >= 3) else 0.0
    if category == "formula":
        hits = len(_MATH_SYM_RE.findall(text))
        return float(hits) if hits >= 4 else 0.0
    if category == "table":
        lines = text.splitlines()
        hits = sum(1 for ln in lines if _TABLE_LINE_RE.search(ln))
        nums = len(re.findall(r"\b\d+[.,]\d+\b", text))
        return hits * 4.0 + min(nums, 30) * 1.5 if (hits >= 3 or nums >= 10) else 0.0
    if category == "code":
        lines = text.splitlines()
        hits = sum(1 for ln in lines if _CODE_LINE_RE.search(ln))
        return float(hits) if hits >= 3 else 0.0
    if category == "entry":
        hits = len(_HEADWORD_DOT_RE.findall(text))
        return float(hits) if hits >= 2 else 0.0
    if category == "exercise":
        return 10.0 + min(len(text), 1500) / 300.0 if _EXERCISE_RE.search(text[:800]) else 0.0
    if category == "figure":
        hits = len(_FIGURE_RE.findall(text))
        return float(hits) if hits >= 1 else 0.0
    if category == "index":
        if page_no < int(total * 0.7):
            return 0.0
        has_kw = bool(_INDEX_RE.search(text[:400]))
        page_refs = len(re.findall(r",\s*\d{1,4}\b", text))
        return (40.0 if has_kw else 0.0) + min(page_refs, 40) if (has_kw or page_refs >= 12) else 0.0
    if category == "slide":
        return float(min(len(text), 1200)) if is_landscape and len(text.strip()) >= 20 else 0.0
    if category == "text":
        non_ws = len(re.sub(r"\s+", "", text))
        return float(min(non_ws, 2500)) if non_ws >= 200 else 0.0
    return 0.0


def pick_sample_pages(
    pdf_path: str | Path,
    profile: GuardProfile | None = None,
    limit: int = 6,
    genre_override: str | None = None,
    exclude_pages: Iterable[int] | None = None,
    round_num: int = 1,
    random_slots: int = 0,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """Select the riskiest & most representative 1-based pages for spot-checking.

    Supports stateful multi-round sampling with zero heavy model deps:
      1. Strictly excludes any page in `exclude_pages` (seen set).
      2. Shifts the evenly-spaced candidate window deterministically when `round_num >= 2`.
      3. Prioritizes font-hazard pages, then [sampling.genre_priority] (inherited across taxonomy).
      4. Optionally reserves deterministic `random_slots` from unseen pages for exploration.
      5. Backfills with span coverage if fewer than `limit` pages matched.
    """
    gp = profile or load_profile()
    probe_cfg = gp.probe
    sample_cfg = gp.sampling
    pua_thresh = float(probe_cfg.get("pua_ratio_threshold", 0.001))
    max_hazards = int(sample_cfg.get("max_font_hazard_pages", 2))
    scan_samples = int(sample_cfg.get("scan_samples", 40))

    path = Path(pdf_path).expanduser().resolve()
    pdf_profile = detect_pdf_profile(path, profile=gp)
    genre = genre_override or str(pdf_profile.get("genre", "stem_textbook"))
    priorities = gp.sampling_priority_for(genre) or list(_DEFAULT_GENRE_PRIORITY.get(genre) or ["toc", "text"])
    r_num = max(1, int(round_num))

    doc = pdfium.PdfDocument(str(path))
    reader = PdfReader(str(path))
    try:
        total = len(doc)
        excluded = {int(p) for p in (exclude_pages or ()) if 1 <= int(p) <= total}
        remaining = [p for p in range(1, total + 1) if p not in excluded]
        if not remaining or limit <= 0:
            return []
        if len(remaining) <= limit:
            tag = "short_document_all_pages" if not excluded else "remaining_unseen_pages"
            src = "short_document" if not excluded else "remaining_unseen"
            return [
                {"page_no": pno, "reasons": [tag], "primary_category": "all", "source": src}
                for pno in remaining
            ]

        selected: dict[int, list[str]] = {}
        selected_meta: dict[int, tuple[str, str]] = {}

        def _add(page_no: int, reason: str, primary_category: str, source: str, *, cap: int = limit) -> None:
            if page_no in excluded:
                return
            if page_no in selected:
                if reason not in selected[page_no]:
                    selected[page_no].append(reason)
            elif len(selected) < cap:
                selected[page_no] = [reason]
                selected_meta[page_no] = (primary_category, source)

        # Build candidate pool (0-based indices), excluding already-seen pages.
        step = max(1, total // max(1, scan_samples))
        if r_num == 1 and not excluded:
            cand_indices = sorted(set(list(range(0, min(15, total))) + list(range(0, total, step))))
        else:
            if r_num > 1 and step > 1:
                base_shift = max(1, (step * 3) // 7)
                offset = ((r_num - 1) * base_shift) % step
                if offset == 0:
                    offset = 1
            else:
                offset = 0
            shifted_raw = list(range(offset, total, step))
            if r_num == 1:
                shifted_raw = list(range(0, min(15, total))) + shifted_raw
            cand_set = {idx for idx in shifted_raw if (idx + 1) not in excluded}
            target_cand = min(scan_samples, len(remaining))
            if len(cand_set) < target_cand:
                rem_indices = [p - 1 for p in remaining if (p - 1) not in cand_set]
                need = target_cand - len(cand_set)
                fill_step = max(1, len(rem_indices) // max(1, need))
                for idx in rem_indices[::fill_step]:
                    cand_set.add(idx)
                    if len(cand_set) >= target_cand:
                        break
            cand_indices = sorted(cand_set)

        font_hazard_pages: list[tuple[float, int, list[str]]] = []
        page_cache: dict[int, tuple[str, bool]] = {}

        for idx in cand_indices:
            page_no = idx + 1
            if page_no in excluded:
                continue
            fs, _ = probe_pdf_page_meta(reader, idx)
            reasons: list[str] = []
            risk = 0.0
            if fs["no_tounicode_proprietary"]:
                reasons.append(f"no_tounicode_math_font({len(fs['no_tounicode_proprietary'])})")
                risk += 100.0 + 10.0 * len(fs["no_tounicode_proprietary"])
            if fs["no_tounicode_symbolic_latin"]:
                reasons.append(f"symbolic_latin_no_tounicode({len(fs['no_tounicode_symbolic_latin'])})")
                risk += 100.0 + 10.0 * len(fs["no_tounicode_symbolic_latin"])
            if fs["no_tounicode_diff_coded_fonts"]:
                reasons.append(f"legacy_diff_glyphs_no_tounicode({len(fs['no_tounicode_diff_coded_fonts'])})")
                risk += 80.0 + 5.0 * len(fs["no_tounicode_diff_coded_fonts"])
            if fs["type3_fonts"]:
                reasons.append(f"type3_font({len(fs['type3_fonts'])})")
                risk += 60.0
            if fs["pua_ratio"] > pua_thresh:
                reasons.append(f"pua_ratio({fs['pua_ratio']:.2%})")
                risk += 50.0 + fs["pua_ratio"] * 1000.0
            if risk > 0:
                font_hazard_pages.append((risk, page_no, reasons))

            page = doc[idx]
            w, h = page.get_size()
            is_land = w > h * 1.1
            try:
                t = page.get_textpage().get_text_range() or ""
            except Exception:
                t = ""
            page_cache[page_no] = (t, is_land)

        # Reserve optional random exploration quota from unseen pages.
        r_quota = max(0, int(random_slots))
        if limit == 1:
            r_quota = min(r_quota, 1)
        else:
            r_quota = min(r_quota, max(0, limit - 1))
        risk_cap = limit - r_quota

        # 1. Put top font-hazard pages first (highest silent-error risk across all genres)
        for _, pno, rs in sorted(font_hazard_pages, key=lambda x: (-x[0], x[1]))[:max_hazards]:
            if len(selected) >= risk_cap:
                break
            for r in rs:
                _add(pno, r, "font_hazard", "font_hazard", cap=risk_cap)

        # 2. Fill remaining risk slots by genre priority order
        for cat in priorities:
            if len(selected) >= risk_cap:
                break
            best_pno = None
            best_score = 0.0
            for pno, (txt, is_land) in page_cache.items():
                if pno in selected or pno in excluded:
                    continue
                sc = _score_page_for_category(cat, txt, pno, total, is_land)
                if sc > best_score:
                    best_score = sc
                    best_pno = pno
            if best_pno is not None:
                _add(best_pno, f"genre_priority:{genre}:{cat}", cat, "genre_priority", cap=risk_cap)

        # 3. Backfill risk slots with balanced span coverage if still under risk_cap
        if len(selected) < risk_cap:
            for pno in auto_pick_pages(doc, limit=limit, exclude_pages=excluded | set(selected)):
                if len(selected) >= risk_cap:
                    break
                _add(pno, "span_coverage", "span", "span_coverage", cap=risk_cap)

        # 4. Deterministic random exploration slots from unseen, unselected pages
        if len(selected) < limit and r_quota > 0:
            rng_seed = seed if seed is not None else (r_num * 1009 + total)
            rng = random.Random(rng_seed)
            unselected = [p for p in remaining if p not in selected]
            rng.shuffle(unselected)
            for pno in unselected[: (limit - len(selected))]:
                _add(pno, f"random_explore:r{r_num}", "random", "random_explore", cap=limit)

        # 5. Final span backfill if still under limit (e.g. if random pool was empty)
        if len(selected) < limit:
            for pno in auto_pick_pages(doc, limit=limit, exclude_pages=excluded | set(selected)):
                if len(selected) >= limit:
                    break
                _add(pno, "span_coverage", "span", "span_coverage", cap=limit)

        return [
            {
                "page_no": pno,
                "reasons": selected[pno],
                "primary_category": selected_meta[pno][0],
                "source": selected_meta[pno][1],
            }
            for pno in sorted(selected)
        ]
    finally:
        doc.close()


def export_sample_pdf(pdf_path: str | Path, page_nos: list[int], out_pdf: str | Path) -> Path:
    """Slice selected 1-based page numbers into a lightweight mini-PDF for fast spot-checking."""
    src = Path(pdf_path).expanduser().resolve()
    dst = Path(out_pdf).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(src))
    sub = pdfium.PdfDocument.new()
    try:
        sub.import_pages(doc, pages=[p - 1 for p in page_nos])
        sub.save(str(dst))
    finally:
        sub.close()
        doc.close()
    return dst


def auto_pick_pages(
    pdf_doc: pdfium.PdfDocument,
    limit: int = 6,
    exclude_pages: Iterable[int] | None = None,
) -> list[int]:
    """Select representative 1-based page numbers covering TOC, early, dense math/table, and late pages."""
    total = len(pdf_doc)
    excluded = {int(p) for p in (exclude_pages or ()) if 1 <= int(p) <= total}
    remaining = [p for p in range(1, total + 1) if p not in excluded]
    if not remaining or limit <= 0:
        return []
    if len(remaining) <= limit:
        return remaining

    picked: list[int] = []
    for i in range(1, min(15, total)):
        pno = i + 1
        if pno in excluded:
            continue
        try:
            t = pdf_doc[i].get_textpage().get_text_range() or ""
        except Exception:
            t = ""
        if re.search(r"(?i)(contents|inhalt|table of contents|目录)", t[:400]) or t.count("...") >= 3:
            picked.append(pno)
            break
    if not picked:
        fb = min(3, total)
        picked.append(fb if fb not in excluded else remaining[0])

    for frac in (0.12, 0.28, 0.48, 0.68, 0.85):
        if len(picked) >= limit:
            break
        base = max(1, min(total, int(total * frac)))
        best = None
        best_score = -1
        for offset in range(-3, 4):
            cand = base + offset
            if cand < 1 or cand > total or cand in picked or cand in excluded:
                continue
            try:
                t = pdf_doc[cand - 1].get_textpage().get_text_range() or ""
            except Exception:
                t = ""
            score = min(len(t), 1500) + 20 * len(re.findall(r"[=+\-*/∑∫∂λ]|\\|\d+\.\d+", t))
            if score > best_score:
                best_score = score
                best = cand
        if best is not None and best not in picked:
            picked.append(best)

    # Top up evenly from remaining unseen pages if anchors were mostly excluded.
    if len(picked) < limit:
        leftover = [p for p in remaining if p not in picked]
        need = limit - len(picked)
        step = max(1, len(leftover) // max(1, need))
        for p in leftover[::step]:
            picked.append(p)
            if len(picked) >= limit:
                break

    return sorted(picked[:limit])


def parse_pages_spec(spec: str, total: int) -> list[int]:
    """Parse page specification such as '11,31,60-62' into sorted 1-based indices."""
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            lo, hi = int(a), int(b)
            if lo > hi:
                lo, hi = hi, lo
            pages.extend(range(lo, hi + 1))
        else:
            pages.append(int(part))
    bad = [p for p in pages if p < 1 or p > total]
    if bad:
        raise ValueError(f"Page numbers out of range (1..{total}): {bad}")
    return sorted(dict.fromkeys(pages))
