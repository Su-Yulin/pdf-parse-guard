"""Fast PDF preflight probe: font health, text layer, language, genre, and engine routing."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from pypdf import PdfReader

from .config import GuardProfile, load_profile

# Generic proprietary/legacy math fonts commonly shipped without /ToUnicode CMaps.
PROPRIETARY_MATH_FONT_RE = re.compile(
    r"(?i)(mathematicalpi|pearsonmathpro|mathtime|mtextra|mt\s*extra|advps|advpi|euclid|lucidanewmath)"
)

_DE_STOPWORDS_RE = re.compile(
    r"\b(der|die|das|und|für|mit|von|ist|nicht|Gleichung|Kapitel|Abschnitt|Bild|Tabelle)\b"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_DE_UMLAUT_RE = re.compile(r"[äöüßÄÖÜ]")
_BAD_TEXT_RE = re.compile(r"\ufffd|\(cid:\d+\)")


def probe_pdf_page_meta(reader: PdfReader, page_idx: int) -> tuple[dict[str, Any], dict[str, int]]:
    """Inspect a single PDF page's font table (missing /ToUnicode, Type3, PUA) and annotations."""
    no_tu_prop: list[str] = []
    type3: list[str] = []
    annots: dict[str, int] = {}
    pua_chars = 0
    raw_chars = 0
    try:
        page = reader.pages[page_idx]
        txt = page.extract_text() or ""
        raw_chars = len(txt)
        pua_chars = sum(1 for ch in txt if unicodedata.category(ch) == "Co")
        res = page.get("/Resources")
        if res:
            fonts = res.get_object().get("/Font")
            if fonts:
                for _, fref in fonts.get_object().items():
                    try:
                        fobj = fref.get_object()
                    except Exception:
                        continue
                    base = str(fobj.get("/BaseFont", ""))
                    subtype = str(fobj.get("/Subtype", ""))
                    if subtype == "/Type3":
                        type3.append(base or "<Type3>")
                    if "/ToUnicode" not in fobj and PROPRIETARY_MATH_FONT_RE.search(base):
                        no_tu_prop.append(base)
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
        "type3_fonts": sorted(set(type3)),
        "pua_ratio": round(pua_chars / max(1, raw_chars), 5),
    }
    return font_stats, annots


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
    landscape_thresh = float(cfg.get("landscape_ratio_threshold", 0.6))

    path = Path(pdf_path).expanduser().resolve()
    owns_doc = pdf_doc is None
    doc = pdfium.PdfDocument(str(path)) if owns_doc else pdf_doc
    try:
        total = len(doc)
        step = max(1, total // max(1, sample_limit))
        sample_indices = list(range(0, total, step))[:sample_limit]

        reader = PdfReader(str(path))
        texts: list[str] = []
        landscape_cnt = 0
        prop_fonts_all: set[str] = set()
        type3_all: set[str] = set()
        annots_all: dict[str, int] = {}
        max_pua_ratio = 0.0

        for idx in sample_indices:
            page = doc[idx]
            w, h = page.get_size()
            if w > h * 1.1:
                landscape_cnt += 1
            try:
                t = page.get_textpage().get_text_range() or ""
            except Exception:
                t = ""
            texts.append(t)
            fs, ann = probe_pdf_page_meta(reader, idx)
            prop_fonts_all.update(fs["no_tounicode_proprietary"])
            type3_all.update(fs["type3_fonts"])
            max_pua_ratio = max(max_pua_ratio, fs["pua_ratio"])
            for k, v in ann.items():
                annots_all[k] = annots_all.get(k, 0) + v
    finally:
        if owns_doc:
            doc.close()

    joined = "\n".join(texts)
    non_ws = re.sub(r"\s+", "", joined)
    avg_chars = len(non_ws) / max(1, len(sample_indices))

    bad_chars = len(_BAD_TEXT_RE.findall(joined))
    bad_ratio = bad_chars / max(1, len(non_ws))
    font_warnings: list[str] = []
    if prop_fonts_all:
        font_warnings.append(f"proprietary_math_font_no_tounicode({len(prop_fonts_all)})")
    if type3_all:
        font_warnings.append(f"type3_fonts({len(type3_all)})")
    if max_pua_ratio > pua_thresh:
        font_warnings.append(f"pua_chars({max_pua_ratio:.2%})")

    if avg_chars < min_avg_chars:
        layer = "scan"
    elif bad_ratio > bad_ratio_thresh or prop_fonts_all or max_pua_ratio > pua_thresh:
        layer = "broken"
    else:
        layer = "native"

    # Generic filename + content-based language and genre heuristics (overridable via CLI/profile).
    name_low = path.name.lower()
    zh_cnt = len(_CJK_RE.findall(non_ws))
    de_cnt = len(_DE_UMLAUT_RE.findall(non_ws))
    de_words = len(_DE_STOPWORDS_RE.findall(joined))

    if any(k in name_low for k in ("dictionary", "wörterbuch", "glossary", "词典")) and (zh_cnt > 20 or de_cnt > 5):
        lang = "multi"
    elif zh_cnt >= max(40, int(len(non_ws) * 0.08)):
        lang = "zh"
    elif de_cnt >= 5 or de_words >= 4:
        lang = "de"
    else:
        lang = "en"

    if any(k in name_low for k in ("dictionary", "wörterbuch", "vocabulary", "词典")):
        genre = "dictionary"
    elif any(k in name_low for k in ("handbook", "handbuch", "taschenbuch", "manual", "datasheet", "手册")):
        genre = "eng_handbook"
    elif landscape_cnt / max(1, len(sample_indices)) >= landscape_thresh or any(k in name_low for k in ("slides", "slide", "deck", "课件")):
        genre = "slides"
    elif any(k in name_low for k in ("python", "rust", "java", "javascript", "programming", "algorithm", "编程", "算法")):
        genre = "code_book"
    else:
        genre = "stem_textbook"

    return {
        "file": path.name,
        "lang": lang,
        "layer": layer,
        "genre": genre,
        "total_pages": total,
        "sampled_pages": len(sample_indices),
        "avg_chars_per_page": round(avg_chars, 1),
        "bad_char_ratio": round(bad_ratio, 5),
        "font_warnings": font_warnings,
        "proprietary_math_fonts": sorted(prop_fonts_all),
        "type3_fonts": sorted(type3_all),
        "max_pua_ratio": round(max_pua_ratio, 5),
        "annotations": annots_all,
    }


def resolve_auto_engine(pdf_profile: dict[str, Any], guard_profile: GuardProfile | None = None) -> dict[str, Any]:
    """Recommend a deterministic whole-book primary engine (no bidirectional cross-routing)."""
    gp = guard_profile or load_profile()
    routing = gp.routing
    tiers = routing.get("mineru_tiers") or {}
    scan_tiers = routing.get("mineru_scan_tiers") or {}

    lang = pdf_profile.get("lang", "en")
    layer = pdf_profile.get("layer", "native")
    genre = pdf_profile.get("genre", "stem_textbook")

    if routing.get("prefer_docling_for_de_ocr", True) and lang in ("de", "multi") and layer in ("scan", "broken"):
        return {
            "engine": "docling",
            "tier": None,
            "ocr_mode": "full_page",
            "label": "docling",
            "reason": "German/multilingual OCR route prefers Docling to avoid umlaut drop-offs.",
            "alt": "Use element-level fallback_crop or single-page high-accuracy OCR if isolated equations fail.",
        }

    ocr_mode = "ocr" if layer in ("scan", "broken") else "txt"
    if genre == "eng_handbook":
        tier = str((scan_tiers if layer == "scan" else tiers).get(genre, "advanced"))
        return {
            "engine": "mineru",
            "tier": tier,
            "ocr_mode": ocr_mode,
            "label": f"mineru({tier}/{ocr_mode})",
            "reason": "Engineering handbooks often contain dense nested fractions inside tables.",
            "alt": None,
        }
    if genre in ("stem_textbook", "slides"):
        tier = str((scan_tiers if layer == "scan" else tiers).get(genre, "advanced" if layer == "scan" else "standard"))
        reason = (
            "Scanned STEM textbook/slides route to a higher-accuracy tier with OCR enabled."
            if layer == "scan"
            else "Balanced default tier: stable outline/TOC extraction with strong math accuracy."
        )
        return {
            "engine": "mineru",
            "tier": tier,
            "ocr_mode": ocr_mode,
            "label": f"mineru({tier}/{ocr_mode})",
            "reason": reason,
            "alt": "Promote isolated difficult pages manually if needed.",
        }
    if genre == "code_book":
        tier = str((scan_tiers if layer == "scan" else tiers).get(genre, "basic"))
        return {
            "engine": "mineru",
            "tier": tier,
            "ocr_mode": ocr_mode,
            "label": f"mineru({tier}/{ocr_mode})",
            "reason": "Preserves fenced code blocks and indentation cleanly with lower overhead.",
            "alt": "Choose Docling if you prefer stricter language tags on code fences.",
        }
    if genre == "dictionary":
        tier = str((scan_tiers if layer == "scan" else tiers).get(genre, "advanced" if layer in ("scan", "broken") else "flash"))
        reason = (
            "Scanned/broken dictionary prefers advanced tier with OCR to reduce single-column table collapse."
            if layer in ("scan", "broken")
            else "Healthy native dictionary runs cleanly and much faster on the lightweight tier."
        )
        return {
            "engine": "mineru",
            "tier": tier,
            "ocr_mode": ocr_mode,
            "label": f"mineru({tier}/{ocr_mode})",
            "reason": reason,
            "alt": None,
        }
    if routing.get("prefer_docling_for_general", True):
        return {
            "engine": "docling",
            "tier": None,
            "ocr_mode": "default" if layer == "native" else "full_page",
            "label": "docling",
            "reason": "General documents default to Docling (preserves headers/footers and exposes native confidence scores).",
            "alt": "Use MinerU if parsing throughput is prioritized.",
        }
    tier = str(tiers.get("general", "basic"))
    return {
        "engine": "mineru",
        "tier": tier,
        "ocr_mode": ocr_mode,
        "label": f"mineru({tier}/{ocr_mode})",
        "reason": "Profile disabled Docling preference for general documents.",
        "alt": None,
    }


def auto_pick_pages(pdf_doc: pdfium.PdfDocument, limit: int = 6) -> list[int]:
    """Select representative 1-based page numbers covering TOC, early, dense math/table, and late pages."""
    total = len(pdf_doc)
    if total <= limit:
        return list(range(1, total + 1))

    picked: list[int] = []
    for i in range(1, min(15, total)):
        try:
            t = pdf_doc[i].get_textpage().get_text_range() or ""
        except Exception:
            t = ""
        if re.search(r"(?i)(contents|inhalt|table of contents|目录)", t[:400]) or t.count("...") >= 3:
            picked.append(i + 1)
            break
    if not picked:
        picked.append(min(3, total))

    for frac in (0.12, 0.28, 0.48, 0.68, 0.85):
        if len(picked) >= limit:
            break
        base = max(1, min(total, int(total * frac)))
        best = base
        best_score = -1
        for offset in range(-3, 4):
            cand = base + offset
            if cand < 1 or cand > total or cand in picked:
                continue
            try:
                t = pdf_doc[cand - 1].get_textpage().get_text_range() or ""
            except Exception:
                t = ""
            score = min(len(t), 1500) + 20 * len(re.findall(r"[=+\-*/∑∫∂λ]|\\|\d+\.\d+", t))
            if score > best_score:
                best_score = score
                best = cand
        if best not in picked:
            picked.append(best)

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
