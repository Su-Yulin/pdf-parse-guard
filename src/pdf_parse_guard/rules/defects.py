"""Shared pure defect-detection helpers used by both postcheck rules and fallback_crop.

Centralizing these predicates prevents regex/threshold drift between QA rules
(``rules/``) and element-level visual fallback cropping (``fallback_crop.py``).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Callable

DEFAULT_RUNAWAY_SLASH_REPEATS = 10
DEFAULT_RUNAWAY_LEFT_DOT_REPEATS = 3

FORMULA_SPACED_PROSE_RE = re.compile(r"(?<![A-Za-z\\])(?:[a-z]\s+){4,}[a-z](?![A-Za-z])")
CODE_HARD_DAMAGE_RE = re.compile(r"&lt;|&gt;|&amp;|\ufffd")
CODE_SMART_QUOTE_RE = re.compile(r"[“”‘’]")
_CODE_DIAGRAM_LANGS = frozenset({"mermaid", "dot", "graphviz", "plantuml", "d2"})
_CODE_STRICT_NOISE = frozenset("#|%{}[]^`;")
_CODE_STRONG_GARBLE_MARKS = frozenset("#|%`^")
_CODE_SANDWICH_RE = re.compile(r"[#|%\[\]{}=^;][A-Za-z0-9#|%\[\]{}=^;](?=[#|%\[\]{}=^;])")
_CODE_HASH_GARBLE_TOK_RE = re.compile(r"#[=|\[\]%]{1,3}[A-Za-z0-9\[\]{}|=`%]{0,4}[|\]`]")
_CODE_ANSI_FRAG_RE = re.compile(r"\[[A-Z]\d?;[A-Z0-9;\[{]{2,}")
_CODE_PURE_DIVIDER_RE = re.compile(r"[-_=+*/\\|.#:~<>^]+")
MATH_META_RE = re.compile(r"\\tag\{[^}]*\}|\\label\{[^}]*\}|\\nonumber")
MD_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
MD_SEP_ROW_RE = re.compile(r"^\|?\s*:?-{2,}")


def build_runaway_re(
    min_slash_repeats: int = DEFAULT_RUNAWAY_SLASH_REPEATS,
    min_left_dot_repeats: int = DEFAULT_RUNAWAY_LEFT_DOT_REPEATS,
) -> re.Pattern[str]:
    """Build compiled regex matching repeated ``\\\\`` or ``\\left.`` decoder loops."""
    sr = max(2, int(min_slash_repeats))
    lr = max(2, int(min_left_dot_repeats))
    return re.compile(rf"(?:\\\\[ \t]*(?:\n[ \t]*)?){{{sr},}}|(?:\\left\.[ \t]*){{{lr},}}")


RUNAWAY_RE = build_runaway_re()


def has_pua_or_replacement(text: str) -> bool:
    """Return True when ``text`` contains U+FFFD or Unicode Private Use Area chars."""
    return any(ch == "\ufffd" or unicodedata.category(ch) == "Co" for ch in (text or ""))


def strip_math_meta(tex: str) -> str:
    """Remove LaTeX numbering/label commands before MathML compilation checks."""
    return MATH_META_RE.sub("", tex or "").strip()


def clean_latex_commands(tex: str) -> str:
    """Strip environment wrappers and macro names before spaced-prose scanning."""
    return re.sub(r"\\begin\{[^}]+\}(?:\s*\{[^}]*\})?|\\end\{[^}]+\}|\\[A-Za-z]+", " ", tex or "")


def formula_defect_reason(
    text: str,
    *,
    to_mathml_fn: Callable[[str, bool], str | None] | None = None,
    min_slash_repeats: int = DEFAULT_RUNAWAY_SLASH_REPEATS,
    min_left_dot_repeats: int = DEFAULT_RUNAWAY_LEFT_DOT_REPEATS,
) -> str | None:
    """Return a concise defect reason when a single formula block is verifiably broken."""
    t = (text or "").strip()
    if not t:
        return None
    if "formula-not-decoded" in t:
        return "formula-not-decoded"
    if has_pua_or_replacement(t):
        return "formula contains PUA/replacement chars"
    if "\\intertext" in t:
        return "formula contains \\intertext"
    runaway_pat = (
        RUNAWAY_RE
        if (
            min_slash_repeats == DEFAULT_RUNAWAY_SLASH_REPEATS
            and min_left_dot_repeats == DEFAULT_RUNAWAY_LEFT_DOT_REPEATS
        )
        else build_runaway_re(min_slash_repeats, min_left_dot_repeats)
    )
    if runaway_pat.search(t):
        return "runaway repetition loop"
    if FORMULA_SPACED_PROSE_RE.search(clean_latex_commands(t)):
        return "spaced letters inside formula"
    if to_mathml_fn is not None:
        stripped = strip_math_meta(t)
        if stripped and to_mathml_fn(stripped, True) is None:
            return "MathML compilation failed"
    return None


def table_defect_reason(
    text: str,
    *,
    max_span: int = 50,
    single_col_min_rows: int = 3,
    single_col_min_avg_chars: float = 35.0,
    giant_single_col_min_chars: int = 300,
) -> str | None:
    """Element-level table health check for HTML ``<table>`` and Markdown pipe tables."""
    t = (text or "").strip()
    if not t:
        return None
    if has_pua_or_replacement(t):
        return "table contains PUA/replacement chars"

    if "<table" in t.lower():
        from .html_table import HtmlTableGridParser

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
            if all(w == 1 for w in widths) and len(parser.rows) >= single_col_min_rows:
                avg_len = sum(len(re.sub(r"\s+", "", r[0])) for r in parser.rows) / len(parser.rows)
                if avg_len >= single_col_min_avg_chars:
                    return "prose collapsed into single-column HTML table"
        return None

    rows = [ln.strip() for ln in t.splitlines() if MD_TABLE_ROW_RE.match(ln)]
    data_rows = [r for r in rows if not MD_SEP_ROW_RE.match(r)]
    if not data_rows:
        return None
    widths = [len(re.split(r"(?<!\\)\|", r.strip().strip("|"))) for r in data_rows]
    common = max(set(widths), key=widths.count)
    if any(w != common for w in widths):
        return f"Markdown table column mismatch (dominant={common})"
    if all(w == 1 for w in widths):
        total_chars = sum(len(re.sub(r"\s+", "", r.strip().strip("|"))) for r in data_rows)
        avg_len = total_chars / len(data_rows)
        if (len(data_rows) >= single_col_min_rows and avg_len >= single_col_min_avg_chars) or (
            len(data_rows) < single_col_min_rows and total_chars >= giant_single_col_min_chars
        ):
            return "prose collapsed into single-column Markdown table"
    return None


def code_garble_reason(text: str, *, lang: str = "") -> str | None:
    """Detect structural garble collapse inside a code block (e.g. CJK comments destroyed into ASCII noise).

    Skips diagram DSL fences (e.g. Mermaid) and requires strong noise markers so normal
    array indexing (``a[i][j]``) and format strings (``'{!r:{w}}'``) stay clean.
    """
    if (lang or "").strip().lower() in _CODE_DIAGRAM_LANGS:
        return None
    for raw_ln in (text or "").splitlines():
        compact = re.sub(r"\s+", "", raw_ln)
        if len(compact) < 12 or len(set(compact)) <= 2:
            continue
        if _CODE_PURE_DIVIDER_RE.fullmatch(compact):
            continue
        noise_chars = [ch for ch in compact if ch in _CODE_STRICT_NOISE]
        sn = len(noise_chars)
        distinct = len(set(noise_chars))
        has_strong = any(ch in _CODE_STRONG_GARBLE_MARKS for ch in noise_chars)
        ratio = sn / len(compact)
        if _CODE_ANSI_FRAG_RE.search(compact):
            return f"garbled code line (ANSI-like fragment): {raw_ln.strip()[:60]}"
        if distinct >= 2 and _CODE_HASH_GARBLE_TOK_RE.search(compact):
            return f"garbled code line (hash/symbol collapse): {raw_ln.strip()[:60]}"
        if has_strong and distinct >= 2 and len(compact) >= 15 and ratio >= 0.32:
            return f"garbled code line (symbol ratio={ratio:.2f}): {raw_ln.strip()[:60]}"
        if has_strong and distinct >= 2 and ratio >= 0.22 and len(_CODE_SANDWICH_RE.findall(compact)) >= 4:
            return f"garbled code line (alternating noise symbols): {raw_ln.strip()[:60]}"
    return None


def code_defect_reason(text: str, *, lang: str = "") -> str | None:
    """Element-level code block check for hard corruption (HTML entities, U+FFFD, or garble collapse)."""
    t = text or ""
    if not t.strip():
        return None
    m = CODE_HARD_DAMAGE_RE.search(t)
    if m:
        return f"code block contains corrupted token ({m.group(0)})"
    return code_garble_reason(t, lang=lang)


__all__ = [
    "CODE_HARD_DAMAGE_RE",
    "CODE_SMART_QUOTE_RE",
    "DEFAULT_RUNAWAY_LEFT_DOT_REPEATS",
    "DEFAULT_RUNAWAY_SLASH_REPEATS",
    "FORMULA_SPACED_PROSE_RE",
    "MATH_META_RE",
    "RUNAWAY_RE",
    "build_runaway_re",
    "clean_latex_commands",
    "code_defect_reason",
    "code_garble_reason",
    "formula_defect_reason",
    "has_pua_or_replacement",
    "strip_math_meta",
    "table_defect_reason",
]
