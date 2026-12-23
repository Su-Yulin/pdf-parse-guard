"""Element-level visual fallback cropping (auto / strict / off).

Modes:
- auto (default): Strictly post-hoc element-level defect detection; replaces only
  verifiably broken formula / table / code blocks with high-resolution PNG crops.
- strict: Adds geometric complexity thresholds for large display equations.
- off: Disabled.

Replacement format:
    ![<label>_p<N>_<i>](images/<fname>)<!-- fallback: <reason> -->
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any, Callable

from .rules.html_table import HTML_TABLE_RE, HtmlTableGridParser

_FORMULA_RUNAWAY_RE = re.compile(r"(?:\\\\[ \t]*(?:\n[ \t]*)?){10,}|(?:\\left\.[ \t]*){3,}")
_FORMULA_SPACED_PROSE_RE = re.compile(r"(?<![A-Za-z\\])(?:[a-z]\s+){4,}[a-z](?![A-Za-z])")
_TABLE_BLOCK_RE = re.compile(r"(?:^\s*\|.*\|\s*(?:\n|$)){2,}", re.M)
_CODE_BLOCK_RE = re.compile(r"```[^\n]*\n[\s\S]*?```")
_CODE_ENTITY_RE = re.compile(r"&lt;|&gt;|&amp;|\ufffd")
_MATH_META_RE = re.compile(r"\\tag\{[^}]*\}|\\label\{[^}]*\}|\\nonumber")

VALID_MODES = ("auto", "strict", "off")


def _has_pua_or_replacement(text: str) -> bool:
    return any(ch == "\ufffd" or unicodedata.category(ch) == "Co" for ch in text)


def _strip_math_meta(tex: str) -> str:
    return _MATH_META_RE.sub("", tex).strip()


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def table_defect_reason(text: str, *, max_span: int = 50) -> str | None:
    """Element-level table health check for HTML <table> and Markdown pipe tables."""
    t = (text or "").strip()
    if not t:
        return None
    if _has_pua_or_replacement(t):
        return "table contains PUA/replacement chars"

    if "<table" in t.lower():
        parser = HtmlTableGridParser(max_span=max_span)
        try:
            parser.feed(t)
            parser.close()
        except Exception:
            return "malformed HTML table"
        if parser.span_overflow:
            return f"HTML table span overflow (>{max_span})"
        widths = parser.col_count_per_row
        if len(widths) >= 2:
            common = max(set(widths), key=widths.count)
            if any(w != common for w in widths):
                return f"HTML table column mismatch (dominant={common})"
            if all(w == 1 for w in widths) and len(parser.rows) >= 3:
                avg_len = sum(len(re.sub(r"\s+", "", r[0])) for r in parser.rows) / len(parser.rows)
                if avg_len >= 35:
                    return "prose collapsed into single-column HTML table"
        return None

    rows = [ln.strip() for ln in t.splitlines() if re.match(r"^\s*\|.*\|\s*$", ln)]
    data_rows = [r for r in rows if not re.match(r"^\|?\s*:?-{2,}", r)]
    if len(data_rows) < 2:
        return None
    widths = [len(re.split(r"(?<!\\)\|", r.strip().strip("|"))) for r in data_rows]
    common = max(set(widths), key=widths.count)
    if any(w != common for w in widths):
        return f"Markdown table column mismatch (dominant={common})"
    if all(w == 1 for w in widths) and len(data_rows) >= 3:
        avg_len = sum(len(re.sub(r"\s+", "", r.strip().strip("|"))) for r in data_rows) / len(data_rows)
        if avg_len >= 35:
            return "prose collapsed into single-column Markdown table"
    return None


def code_defect_reason(text: str) -> str | None:
    """Element-level code block check for HTML entities or replacement characters."""
    t = text or ""
    if not t.strip():
        return None
    m = _CODE_ENTITY_RE.search(t)
    if m:
        return f"code block contains corrupted token ({m.group(0)})"
    return None


def should_crop_item(
    label: str,
    text: str,
    w_pt: float,
    h_pt: float,
    page_w_pt: float,
    *,
    to_mathml_fn: Callable[[str, bool], str | None] | None = None,
    mode: str = "auto",
    cfg: dict[str, Any] | None = None,
) -> str | None:
    """Determine whether a single parsed element should fall back to an image crop."""
    if mode == "off":
        return None
    c = cfg or {}
    t = (text or "").strip()

    if label == "formula":
        if mode == "strict":
            min_h = float(c.get("strict_min_height_pt", 60.0))
            combo_h = float(c.get("strict_combo_height_pt", 42.0))
            combo_w_ratio = float(c.get("strict_combo_width_ratio", 0.40))
            if h_pt >= min_h:
                return f"tall formula (h={h_pt:.0f}pt)"
            if h_pt >= combo_h and page_w_pt > 0 and w_pt >= combo_w_ratio * page_w_pt:
                return f"large complex formula ({w_pt:.0f}x{h_pt:.0f}pt)"
        if not t:
            return None
        if "formula-not-decoded" in t:
            return "formula-not-decoded"
        if _has_pua_or_replacement(t):
            return "formula contains PUA/replacement chars"
        if "\\intertext" in t:
            return "formula contains \\intertext"
        if _FORMULA_RUNAWAY_RE.search(t):
            return "runaway repetition loop"
        cleaned = re.sub(r"\\begin\{[^}]+\}(?:\s*\{[^}]*\})?|\\end\{[^}]+\}|\\[A-Za-z]+", " ", t)
        if _FORMULA_SPACED_PROSE_RE.search(cleaned):
            return "spaced letters inside formula"
        if to_mathml_fn is not None:
            stripped = _strip_math_meta(t)
            if stripped and to_mathml_fn(stripped, True) is None:
                return "MathML compilation failed"
        return None

    if label == "table":
        return table_defect_reason(t, max_span=int(c.get("max_span", 50)))

    if label == "code":
        return code_defect_reason(t)

    return None


def _token_sig(text: str) -> str:
    s = re.sub(r"<[^>]+>", " ", text or "")
    s = re.sub(r"[|`]", " ", s)
    s = re.sub(r"(?:^|\s):?-{3,}:?(?=\s|$)", " ", s)
    return _norm_ws(s)


def _match_candidate_span(pattern: re.Pattern[str], target_text: str, page_md: str) -> tuple[int, int] | None:
    """Match target block by content fingerprint; return None rather than replacing blindly."""
    target_norm = _norm_ws(target_text)
    target_sig = _token_sig(target_text)
    if not target_norm and not target_sig:
        return None
    target_head = target_sig[:60]

    for m in pattern.finditer(page_md):
        cand_raw = m.group(0)
        if _norm_ws(cand_raw) == target_norm:
            return m.span()
        cand_sig = _token_sig(cand_raw)
        if target_sig and cand_sig == target_sig:
            return m.span()
        if len(target_head) >= 18 and cand_sig.startswith(target_head):
            return m.span()
    return None


def find_replace_span(label: str, tex_or_text: str, page_md: str) -> tuple[int, int] | None:
    """Locate the exact character span of a formula, table, or code block inside Markdown."""
    if label == "formula":
        norm = _norm_ws(tex_or_text)
        if not norm:
            return None
        for m in re.finditer(r"\$\$([\s\S]*?)\$\$", page_md):
            if _norm_ws(m.group(1)) == norm:
                return m.span()
        return None
    if label == "table":
        if "<table" in (tex_or_text or "").lower():
            span = _match_candidate_span(HTML_TABLE_RE, tex_or_text, page_md)
            if span is not None:
                return span
        return _match_candidate_span(_TABLE_BLOCK_RE, tex_or_text, page_md)
    if label == "code":
        return _match_candidate_span(_CODE_BLOCK_RE, tex_or_text, page_md)
    return None


def format_replacement_md(label: str, page_no: int, idx: int, fname: str, reason: str) -> str:
    safe_reason = reason.replace("-->", "").strip()
    return f"![{label}_p{page_no}_{idx}](images/{fname})<!-- fallback: {safe_reason} -->"


def crop_norm_bbox_to_png(rendered_pil, norm_bbox: list[float] | tuple[float, ...], out_path: Path, pad_px: int = 10) -> bool:
    """Crop a normalized [x0, y0, x1, y1] (top-left origin) region to PNG."""
    rw, rh = rendered_pil.size
    x0, y0, x1, y1 = (float(v) for v in norm_bbox[:4])
    box = (
        max(0, int(x0 * rw) - pad_px),
        max(0, int(y0 * rh) - pad_px),
        min(rw, int(x1 * rw) + pad_px),
        min(rh, int(y1 * rh) + pad_px),
    )
    if box[2] <= box[0] + 4 or box[3] <= box[1] + 4:
        return False
    rendered_pil.crop(box).save(out_path, format="PNG")
    return True
