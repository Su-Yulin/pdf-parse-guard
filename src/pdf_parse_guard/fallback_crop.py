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
from pathlib import Path
from typing import Any, Callable

from .rules.defects import (
    DEFAULT_RUNAWAY_LEFT_DOT_REPEATS,
    DEFAULT_RUNAWAY_SLASH_REPEATS,
    code_defect_reason,
    formula_defect_reason,
    has_pua_or_replacement as _has_pua_or_replacement,
    strip_math_meta as _strip_math_meta,
    table_defect_reason,
)
from .rules.html_table import HTML_TABLE_RE

_TABLE_BLOCK_RE = re.compile(r"(?:^\s*\|.*\|\s*(?:\n|$)){2,}", re.M)
_CODE_BLOCK_RE = re.compile(r"```[^\n]*\n[\s\S]*?```")

VALID_MODES = ("auto", "strict", "off")


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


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
        return formula_defect_reason(
            t,
            to_mathml_fn=to_mathml_fn,
            min_slash_repeats=int(c.get("min_slash_repeats", DEFAULT_RUNAWAY_SLASH_REPEATS)),
            min_left_dot_repeats=int(c.get("min_left_dot_repeats", DEFAULT_RUNAWAY_LEFT_DOT_REPEATS)),
        )

    if label == "table":
        return table_defect_reason(
            t,
            max_span=int(c.get("max_span", 50)),
            single_col_min_rows=int(c.get("single_col_min_rows", 3)),
            single_col_min_avg_chars=float(c.get("single_col_min_avg_chars", 35.0)),
        )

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
