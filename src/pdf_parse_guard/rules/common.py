"""Cross-engine generalized invariant rules."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from .base import (
    ACTION_HARD_BLOCK,
    ACTION_HARD_PAGE,
    ACTION_REVIEW_HINT,
    INFO,
    LIBRARY_POSTCHECK,
    LIBRARY_PRECHECK,
    WARN,
    Finding,
    Rule,
    RuleRegistry,
)
from .context import PageContext
from .defects import (
    CODE_HARD_DAMAGE_RE,
    CODE_SMART_QUOTE_RE,
    DEFAULT_RUNAWAY_LEFT_DOT_REPEATS,
    DEFAULT_RUNAWAY_SLASH_REPEATS,
    FORMULA_SPACED_PROSE_RE,
    RUNAWAY_RE,
    build_runaway_re,
    clean_latex_commands,
    code_garble_reason,
)

_REPLACEMENT_RE = re.compile(r"\ufffd")
_HEADING_LETTER_SPACE_RE = re.compile(
    r"^#{1,6}\s+.*?(?:\b[A-Z]\s+[A-Z](?:\s+[A-Z])*\b|E\s+XAMP\s+L\s+E)",
    re.M,
)
_INTERTEXT_RE = re.compile(r"\\intertext\s*\{")
_INLINE_SLOT_GAP_RE = re.compile(
    r"\b(?:with|of|for|to|from)\s+(?:(?!\.{2,})[.,;:)])"
    r"|\b(?:where|let)\s+(?:and|or|is|are|=)\b"
    r"|\b(?:if|then|when|with)\s+(?:is|are)\b"
)
_UNICODE_MATH_PROSE_RE = re.compile(r"[∫∑∏√∂∇]")
# Mask lookalike '∫' used in place of IPA 'ʃ' inside slash-delimited pronunciations
# (e.g. /'bla:nt∫/ or /,ka:(r)t 'bla:nt∫/) without touching real math prose.
_IPA_PHONETIC_SLASH_RE = re.compile(r"/(?!\s)[^/\n=+<>^_\\0-9]{1,36}(?<!\s)/")
_MOJIBAKE_RE = re.compile(r"Ã[¤¶¼Ÿ]|â€[“”œ™]|ï¿½|ÃŸ|Ã¤|Ã¶|Ã¼")
_UMLAUT_GAP_RE = re.compile(r"\b[A-Za-zÄÖÜ]{2,}\s+[äöüß][a-zäöüß]{2,}\b")
_ISOLATED_UMLAUT_RE = re.compile(r"\b[A-Za-zÄÖÜäöüß]+\s+[äöüßÄÖÜ]\s+[A-Za-zÄÖÜäöüß]+\b")
_HYPHEN_BREAK_RE = re.compile(r"\b[A-Za-zÄÖÜäöüß]{3,}-\s+[a-zäöüß]{2,}\b")
_SOFT_HYPHEN_RE = re.compile(r"\u00ad")
_SPACED_LETTERS_RE = re.compile(r"(?<![A-Za-zÄÖÜäöüß])[a-zäöüß] [a-zäöüß] [a-zäöüß](?![A-Za-zÄÖÜäöüß])")
_ZH_SPACED_RE = re.compile(r"(?:[\u4e00-\u9fff]\s+){4,}[\u4e00-\u9fff]")
_LIGATURE_GARBLE_RE = re.compile(r"ﬃ|ﬄ|ﬁ|ﬂ|ffiffi|ffiff|∕")
_SHORT_WORD_RUN_RE = re.compile(r"(?:\b[A-Za-zÄÖÜäöüß]{1,2}\b[ \t]+){7,}\b[A-Za-zÄÖÜäöüß]{1,2}\b")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_MATH_SPLIT_RE = re.compile(r"\$\$\s*\n?\s*[+=]")
_TOC_RE = re.compile(r"(?i)\b(Inhaltsverzeichnis|Inhalt|Contents|Table of Contents)\b|目录")


def snippets(pattern: re.Pattern[str], text: str, limit: int = 3, radius: int = 18) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for m in pattern.finditer(text):
        val = m.group(0)
        if val in seen:
            continue
        seen.add(val)
        s = max(0, m.start() - radius)
        e = min(len(text), m.end() + radius)
        out.append(re.sub(r"\s+", " ", text[s:e]).strip())
        if len(out) >= limit:
            break
    return out


def math_scope(md: str) -> str:
    blocks = re.findall(r"\$\$[\s\S]*?\$\$", md)
    inlines = re.findall(r"(?<!\$)\$[^$\n]+\$(?!\$)", md)
    return "\n".join(blocks + inlines)


def prose_scope(md: str) -> str:
    text = re.sub(r"\$\$[\s\S]*?\$\$", " ", md)
    text = re.sub(r"(?<!\$)\$[^$\n]+\$(?!\$)", " ", text)
    return re.sub(r"```[\s\S]*?```", " ", text)


def prose_scope_masked(md: str) -> str:
    """Mask math and code spans with placeholders instead of blank spaces to prevent false slot-gap alerts."""
    text = re.sub(r"\$\$[\s\S]*?\$\$", " \u27e60\u27e7 ", md)
    text = re.sub(r"(?<!\$)\$[^$\n]+\$(?!\$)", " \u27e60\u27e7 ", text)
    return re.sub(r"```[\s\S]*?```", " \u27e61\u27e7 ", text)


def _word_trigrams(text: str) -> set[tuple[str, str, str]]:
    words = [w.lower() for w in re.findall(r"[A-Za-zÄÖÜäöüß]{2,}", text)]
    if len(words) < 3:
        return set()
    return {(words[i], words[i + 1], words[i + 2]) for i in range(len(words) - 2)}


def _rule_font_health(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    fs = ctx.font_stats or {}
    if not fs:
        return []
    pua_thresh = float(params.get("pua_ratio_threshold", 0.001))
    prop_fonts = fs.get("no_tounicode_proprietary") or []
    sym_latin_fonts = fs.get("no_tounicode_symbolic_latin") or []
    diff_coded_fonts = fs.get("no_tounicode_diff_coded_fonts") or []
    type3_fonts = fs.get("type3_fonts") or []
    pua_ratio = float(fs.get("pua_ratio", 0.0) or 0.0)
    pua_deco_only = bool(fs.get("pua_decorative_only", False))
    warn_parts: list[str] = []
    info_parts: list[str] = []
    snips: list[str] = []
    if prop_fonts:
        warn_parts.append(f"{len(prop_fonts)} proprietary math font(s) missing /ToUnicode")
        snips.extend(prop_fonts[:3])
    if sym_latin_fonts:
        warn_parts.append(f"{len(sym_latin_fonts)} symbolic font(s) with predefined Latin encoding missing /ToUnicode")
        snips.extend(sym_latin_fonts[:3])
    if type3_fonts:
        warn_parts.append(f"{len(type3_fonts)} /Type3 font(s)")
        snips.extend(type3_fonts[:2])
    if pua_ratio > pua_thresh and not pua_deco_only:
        warn_parts.append(f"native text layer has {pua_ratio:.2%} PUA characters")
    if diff_coded_fonts:
        info_parts.append(f"{len(diff_coded_fonts)} font(s) with coded /Differences missing /ToUnicode")
        snips.extend(diff_coded_fonts[:2])
    if not warn_parts and not info_parts:
        return []
    all_parts = warn_parts + info_parts
    if ctx.layer in ("scan", "broken"):
        return [
            Finding(
                "font_health",
                "Unhealthy source font table (bypassed via OCR)",
                INFO,
                "; ".join(all_parts) + f"; routed to {ctx.layer} OCR mode — spot-check digits and sub/superscripts.",
                snips[:4],
                action_class=ACTION_REVIEW_HINT,
            )
        ]
    if not warn_parts:
        return [
            Finding(
                "font_health",
                "Unmapped coded /Differences font present",
                INFO,
                "; ".join(info_parts) + "; spot-check for leaked legacy glyph names (legacy_glyph_leak).",
                snips[:4],
                action_class=ACTION_REVIEW_HINT,
            )
        ]
    return [Finding("font_health", "Unhealthy PDF font mapping", WARN, "; ".join(all_parts), snips[:4])]


def _rule_legacy_glyph_leak(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Cross-check unmapped drawn /Differences coded glyph names against exported Markdown."""
    glyphs = (ctx.font_stats or {}).get("no_tounicode_diff_coded_glyphs") or []
    if not glyphs or not ctx.parsed_md:
        return []
    leaked: list[str] = []
    for g in glyphs:
        if len(g) < 3:
            continue
        if re.search(rf"\b{re.escape(g)}\b", ctx.parsed_md):
            leaked.append(g)
    if not leaked:
        return []
    return [
        Finding(
            "legacy_glyph_leak",
            "Legacy glyph name leaked from unmapped font",
            WARN,
            f"{len(leaked)} unmapped /Differences glyph name(s) leaked literally into output.",
            leaked[:6],
            library=LIBRARY_POSTCHECK,
            action_class=ACTION_HARD_PAGE,
        )
    ]


def _rule_pdf_annotations(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    ann = ctx.annot_stats or {}
    intrusive = {k: int(v) for k, v in ann.items() if k in ("/FreeText", "/Text", "/Ink") and int(v) > 0}
    if not intrusive:
        return []
    detail = ", ".join(f"{k.lstrip('/')}:{v}" for k, v in sorted(intrusive.items()))
    return [Finding("pdf_annotations", "Intrusive PDF annotations present", INFO, f"Detected {detail} (may bleed into extracted prose).")]


def _rule_replacement(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    md = ctx.parsed_md
    hits = len(_REPLACEMENT_RE.findall(md))
    pua = [ch for ch in md if unicodedata.category(ch) == "Co"]
    ctrl = [ch for ch in md if unicodedata.category(ch) == "Cc" and ch not in ("\n", "\r", "\t")]
    moji = _MOJIBAKE_RE.findall(md)
    if not hits and not pua and not ctrl and not moji:
        return []
    parts: list[str] = []
    if hits:
        parts.append(f"{hits} U+FFFD")
    if pua:
        parts.append(f"{len(pua)} PUA glyphs (Co)")
    if ctrl:
        parts.append(f"{len(ctrl)} control chars (Cc)")
    if moji:
        parts.append(f"{len(moji)} mojibake sequences")
    snips = snippets(_MOJIBAKE_RE, md) if moji else ([repr(x) for x in dict.fromkeys(pua)][:3] if pua else [])
    if not hits and not ctrl and not moji and len(pua) == 1:
        return [
            Finding(
                "replacement",
                "Isolated private-use glyph (verify)",
                INFO,
                f"1 isolated PUA glyph (U+{ord(pua[0]):04X}) — often a copyright/symbol font mapping; spot-check visually.",
                snips,
                action_class=ACTION_REVIEW_HINT,
            )
        ]
    return [Finding("replacement", "Unicode health defect", WARN, ", ".join(parts), snips)]


def _rule_runaway(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    sr = int(params.get("min_slash_repeats", DEFAULT_RUNAWAY_SLASH_REPEATS))
    lr = int(params.get("min_left_dot_repeats", DEFAULT_RUNAWAY_LEFT_DOT_REPEATS))
    pat = (
        RUNAWAY_RE
        if (sr == DEFAULT_RUNAWAY_SLASH_REPEATS and lr == DEFAULT_RUNAWAY_LEFT_DOT_REPEATS)
        else build_runaway_re(sr, lr)
    )
    hits = pat.findall(ctx.parsed_md)
    if not hits:
        return []
    return [Finding("runaway", "Suspected decoder repetition loop", WARN, f"{len(hits)} runaway repeated sequence(s) detected.", [h[:40] for h in hits[:2]])]


def _rule_math_split(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    hits = _MATH_SPLIT_RE.findall(ctx.parsed_md)
    if not hits:
        return []
    return [Finding("math_split", "Possibly split display equation", WARN, f"{len(hits)} display math block(s) start with + or =.")]


def _rule_formula_swallows_prose(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    blocks = re.findall(r"\$\$([\s\S]*?)\$\$", ctx.parsed_md)
    if not blocks:
        return []
    prose_trigrams = _word_trigrams(prose_scope(ctx.parsed_md))
    intertext_hits = overlap_hits = prose_hits = 0
    hard_snips: list[str] = []
    hint_snips: list[str] = []
    for blk in blocks:
        if _INTERTEXT_RE.search(blk):
            intertext_hits += 1
            hard_snips.append(re.sub(r"\s+", " ", blk).strip()[:60])
            continue
        cleaned = clean_latex_commands(blk)
        shared = _word_trigrams(cleaned) & prose_trigrams
        if shared:
            overlap_hits += 1
            hint_snips.append("overlap: " + " ".join(next(iter(shared))))
            continue
        m = FORMULA_SPACED_PROSE_RE.search(cleaned)
        if m:
            prose_hits += 1
            hard_snips.append(re.sub(r"\s+", " ", m.group(0)).strip()[:50])
    findings: list[Finding] = []
    if intertext_hits or prose_hits:
        hard_parts: list[str] = []
        if intertext_hits:
            hard_parts.append(f"{intertext_hits} block(s) with \\intertext")
        if prose_hits:
            hard_parts.append(f"{prose_hits} block(s) contain spaced single letters")
        findings.append(
            Finding(
                "formula_swallows_prose",
                "Formula/prose boundary defect",
                WARN,
                "; ".join(hard_parts),
                hard_snips[:3],
                action_class=ACTION_HARD_BLOCK,
            )
        )
    if overlap_hits:
        findings.append(
            Finding(
                "formula_swallows_prose",
                "Formula/prose boundary defect",
                WARN,
                f"{overlap_hits} block(s) share 3-grams with prose",
                hint_snips[:3],
                action_class=ACTION_REVIEW_HINT,
            )
        )
    return findings


def _rule_inline_math_displaced(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    min_hits = int(params.get("min_hits", 2))
    prose = prose_scope_masked(ctx.parsed_md)
    hits = _INLINE_SLOT_GAP_RE.findall(prose)
    if len(hits) < min_hits:
        return []
    return [
        Finding(
            "inline_math_displaced",
            "Possible missing/displaced inline math",
            WARN,
            f"{len(hits)} grammar slot gap(s) detected in prose.",
            snippets(_INLINE_SLOT_GAP_RE, prose, limit=3, radius=14),
        )
    ]


def _rule_heading_letter_spacing(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    hits = [ln.strip()[:60] for ln in ctx.parsed_md.splitlines() if _HEADING_LETTER_SPACE_RE.search(ln)]
    if not hits:
        return []
    return [Finding("heading_letter_spacing", "Letter-spaced decorative heading", INFO, f"{len(hits)} heading(s) have spaced letters.", hits[:3])]


def _rule_inline_math_flattened(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    prose = prose_scope(ctx.parsed_md)
    prose = _IPA_PHONETIC_SLASH_RE.sub(lambda m: m.group(0).replace("∫", " "), prose)
    hits = _UNICODE_MATH_PROSE_RE.findall(prose)
    if not hits:
        return []
    return [
        Finding(
            "inline_math_flattened",
            "Math operators outside LaTeX delimiters",
            WARN,
            f"{len(hits)} Unicode math operator(s) found in prose.",
            snippets(_UNICODE_MATH_PROSE_RE, prose, limit=3, radius=14),
        )
    ]


def _rule_de_umlaut_gap(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Detect broken German umlauts structurally without brittle word/suffix whitelists.

    1. Isolated single umlaut token (e.g. ``Kr ä fte``, ``f ü r``) works with or without PDF.
    2. Split ``left right`` pairs are only flagged when ``left+right`` truly appears as one
       unspaced word in ``ctx.pdf_text`` (and ``left right`` does not).
    """
    if ctx.lang_profile not in ("de", "multi"):
        return []
    prose = prose_scope_masked(ctx.parsed_md)
    seen: list[str] = []

    for m in _ISOLATED_UMLAUT_RE.finditer(prose):
        val = m.group(0)
        if val not in seen:
            seen.append(val)

    pdf_text = ctx.pdf_text if ctx.has_pdf else ""
    if pdf_text:
        for m in _UMLAUT_GAP_RE.finditer(prose):
            val = m.group(0)
            if val in seen:
                continue
            left, right = val.split()
            joined = left + right
            if (
                re.search(rf"\b{re.escape(joined)}\b", pdf_text)
                and not re.search(rf"\b{re.escape(left)}\s+{re.escape(right)}\b", pdf_text)
            ):
                seen.append(val)

    if not seen:
        return []
    return [Finding("umlaut_gap", "Possible German umlaut break", WARN, f"{len(seen)} verified umlaut break(s).", seen[:3])]


def _rule_hyphen_break(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if ctx.lang_profile not in ("de", "en", "multi"):
        return []
    prose = prose_scope(ctx.parsed_md)
    snips = snippets(_HYPHEN_BREAK_RE, prose)
    soft = len(_SOFT_HYPHEN_RE.findall(prose))
    if not snips and not soft:
        return []
    parts: list[str] = []
    if snips:
        parts.append(f"{len(snips)} line-break hyphen(s)")
    if soft:
        parts.append(f"{soft} soft hyphen(s)")
    return [Finding("hyphen_break", "Residual hyphenation / soft hyphens", INFO, ", ".join(parts), snips)]


def _rule_zh_spaced(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if ctx.lang_profile not in ("zh", "multi"):
        return []
    prose_no_tables = "\n".join(ln for ln in prose_scope(ctx.parsed_md).splitlines() if not _TABLE_ROW_RE.match(ln))
    snips = snippets(_ZH_SPACED_RE, prose_no_tables)
    if not snips:
        return []
    return [Finding("zh_spaced", "Spaced CJK characters in prose", WARN, f"{len(snips)} CJK run(s) split by spaces.", snips)]


def _rule_spaced_letters(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    hits: list[str] = []
    seen: set[str] = set()
    for m in _SPACED_LETTERS_RE.finditer(math_scope(ctx.parsed_md)):
        val = m.group(0)
        letters = val.split()
        if val in seen or len(set(letters)) == 1 or set(letters) <= set("lcr"):
            continue
        if set(letters) <= set("abcdefghijklmnopqrstuvwxyz"):
            continue
        seen.add(val)
        hits.append(val)
    if not hits:
        return []
    return [Finding("spaced_letters", "Spaced word characters in math", WARN, f"{len(hits)} spaced sequence(s) inside math delimiters.", hits[:3])]


def _rule_ligature_garble(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    hits = _LIGATURE_GARBLE_RE.findall(ctx.parsed_md)
    if not hits:
        return []
    return [Finding("ligature_garble", "Unexpanded ligature or slash glyph", INFO, f"{len(hits)} ligature/special glyph(s) found.", snippets(_LIGATURE_GARBLE_RE, ctx.parsed_md))]


def _rule_broken_words(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    runs = _SHORT_WORD_RUN_RE.findall(prose_scope(ctx.parsed_md))
    if not runs:
        return []
    return [Finding("broken_words", "Consecutive short word fragments", WARN, f"{len(runs)} run(s) of 1–2 letter fragments (possible bad font mapping).", [re.sub(r"\s+", " ", r).strip()[:80] for r in runs[:2]])]


def _rule_code_fence(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    fence_lines = sum(1 for ln in ctx.parsed_md.splitlines() if ln.strip().startswith("```"))
    if fence_lines % 2 == 1:
        findings.append(
            Finding(
                "code_fence",
                "Unclosed code fence",
                WARN,
                f"Odd number of code fence markers ({fence_lines}).",
                action_class=ACTION_REVIEW_HINT,
            )
        )
    if fence_lines >= 2:
        code_text = "\n".join(re.findall(r"```[^\n]*\n([\s\S]*?)```", ctx.parsed_md))
        hard = CODE_HARD_DAMAGE_RE.findall(code_text)
        if hard:
            findings.append(
                Finding(
                    "code_damage",
                    "Corrupted characters in code block",
                    WARN,
                    f"{len(hard)} HTML entity/replacement char(s) inside code fence.",
                    snippets(CODE_HARD_DAMAGE_RE, code_text),
                    action_class=ACTION_HARD_BLOCK,
                )
            )
        quotes = CODE_SMART_QUOTE_RE.findall(code_text)
        if quotes:
            findings.append(
                Finding(
                    "code_damage",
                    "Smart quotes in code block",
                    INFO,
                    f"{len(quotes)} smart quote char(s) inside code fence (may be harmless prose comments).",
                    snippets(CODE_SMART_QUOTE_RE, code_text),
                    action_class=ACTION_REVIEW_HINT,
                )
            )
    return findings


def _rule_code_garble(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Flag fenced code blocks exhibiting structural ASCII-noise collapse (e.g. broken code enrichment)."""
    hits: list[str] = []
    for lang, body in re.findall(r"```([^\n]*)\n([\s\S]*?)```", ctx.parsed_md):
        reason = code_garble_reason(body, lang=lang)
        if reason:
            hits.append(reason)
    if not hits:
        return []
    return [
        Finding(
            "code_garble",
            "Code block garble collapse",
            WARN,
            f"{len(hits)} code fence(s) show abnormal symbol/noise collapse (e.g. broken code enrichment).",
            hits[:3],
            library=LIBRARY_POSTCHECK,
            action_class=ACTION_HARD_BLOCK,
        )
    ]


def _rule_image_missing(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if not ctx.images_missing:
        return []
    return [Finding("image_missing", "Missing referenced image", WARN, f"{ctx.images_missing} referenced image file(s) not found.")]


def _rule_math_fallback(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if not ctx.math_fallback:
        return []
    return [Finding("math_fallback", "MathML preview fallback", INFO, f"{ctx.math_fallback} LaTeX expression(s) fell back to raw source in HTML preview.")]


_PROSE_HTML_ENTITY_RE = re.compile(r"&(?:lt|gt|amp);")
_BARE_AMP_RE = re.compile(r"(?<!\\)&")
_LATEX_ALIGN_ENV_RE = re.compile(
    r"\\begin\{[^}]*(?:matrix|align|array|cases|split|eqn|gather|stack|multlined)[^}]*\}",
    re.IGNORECASE,
)
_DOCVORTEX_DIV_RE = re.compile(r'<div\s+class="docvortex-[^"]*"', re.IGNORECASE)


def _rule_html_entity_leak(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Flag HTML entity escapes (&lt;, &gt;, &amp;) leaked into prose outside code/HTML tables/display math."""
    text = re.sub(r"```[\s\S]*?```|`[^`]+`", " ", ctx.parsed_md)
    text = re.sub(r"<table[\s\S]*?</table>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\$\$[\s\S]*?\$\$", " ", text)
    hits = _PROSE_HTML_ENTITY_RE.findall(text)
    if not hits:
        return []
    return [
        Finding(
            "html_entity_leak",
            "HTML entity leaked into prose",
            INFO,
            f"{len(hits)} unescaped HTML entity token(s) in prose (e.g. &lt;/&gt;/&amp;).",
            snippets(_PROSE_HTML_ENTITY_RE, text),
            library=LIBRARY_POSTCHECK,
            action_class=ACTION_REVIEW_HINT,
        )
    ]


def _rule_bare_math_amp(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Flag unescaped '&' alignment tabs inside display math blocks lacking an alignment/matrix environment."""
    bad: list[str] = []
    for m in re.finditer(r"\$\$([\s\S]*?)\$\$", ctx.parsed_md):
        body = m.group(1)
        if not _LATEX_ALIGN_ENV_RE.search(body) and _BARE_AMP_RE.search(body):
            bad.append(re.sub(r"\s+", " ", body.strip())[:80])
    if not bad:
        return []
    return [
        Finding(
            "bare_math_amp",
            "Bare '&' in display math without environment",
            INFO,
            f"{len(bad)} display math block(s) contain bare '&' without aligned/cases/matrix environment.",
            bad[:2],
            library=LIBRARY_POSTCHECK,
            action_class=ACTION_REVIEW_HINT,
        )
    ]


def _rule_raw_html_wrapper(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Flag parser-internal HTML wrapper divs leaked into Markdown."""
    hits = _DOCVORTEX_DIV_RE.findall(ctx.parsed_md)
    if not hits:
        return []
    return [
        Finding(
            "raw_html_wrapper",
            "Parser-internal HTML wrapper leaked",
            INFO,
            f"{len(hits)} parser-internal HTML wrapper div(s) found in Markdown.",
            hits[:2],
            library=LIBRARY_POSTCHECK,
            action_class=ACTION_REVIEW_HINT,
        )
    ]


def _rule_scanned_page(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if not ctx.has_pdf or ctx.pdf_text.strip():
        return []
    return [Finding("scanned_page", "No native text layer", INFO, "Source PDF page has no extractable text layer; verify OCR output visually.")]


def _rule_slide_sparse(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if not ctx.is_landscape or len(re.sub(r"\s+", "", ctx.parsed_text)) >= 25 or ctx.images_ok:
        return []
    return [Finding("slide_sparse", "Sparse landscape page", WARN, "Landscape page has <25 non-whitespace chars and no images.")]


def _rule_empty_page(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    if ctx.parsed_text.strip() or ctx.images_ok or ctx.is_landscape or ctx.source_is_blank:
        return []
    return [Finding("empty_page", "Empty parsed page", WARN, "Page contains neither extracted text nor images.")]


def _rule_low_text(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    min_pdf_len = int(params.get("min_pdf_chars", 200))
    ratio = float(params.get("min_output_ratio", 0.15))
    pdf_len = len(re.sub(r"\s+", "", ctx.pdf_text))
    parsed_len = len(re.sub(r"\s+", "", ctx.parsed_text))
    if pdf_len < min_pdf_len:
        return []
    if parsed_len < max(20, int(pdf_len * ratio)):
        return [Finding("low_text", "Possible major content drop", WARN, f"Source PDF has ~{pdf_len} chars, output only has {parsed_len} chars.")]
    return []


def register_common_rules(registry: RuleRegistry) -> None:
    rules = [
        Rule("font_health", "meta", WARN, "Detect proprietary/ISO-contradicting math fonts missing /ToUnicode, Type3 fonts, and PUA ratios.", _rule_font_health, layer="font_cmap", library=LIBRARY_PRECHECK, action_class=ACTION_HARD_PAGE),
        Rule("legacy_glyph_leak", "meta", WARN, "Detect literal legacy glyph names leaked from unmapped /Differences fonts (requires --pdf).", _rule_legacy_glyph_leak, layer="font_cmap", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_PAGE),
        Rule("pdf_annotations", "meta", INFO, "Note intrusive annotations (/FreeText, /Text, /Ink).", _rule_pdf_annotations, layer="layout_order", library=LIBRARY_PRECHECK, action_class=ACTION_REVIEW_HINT),
        Rule("replacement", "prose", WARN, "Detect U+FFFD, Private Use Area (Co), control chars (Cc), and mojibake.", _rule_replacement, layer="encoding", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_PAGE),
        Rule("runaway", "formula", WARN, "Detect decoder repetition loops (e.g., repeated \\\\ or \\left.).", _rule_runaway, layer="decoder_loop", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK),
        Rule("math_split", "formula", WARN, "Detect display equations starting with + or =.", _rule_math_split, engines=("generic", "docling"), layer="formula_prose", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("formula_swallows_prose", "formula", WARN, "Check formula/prose boundaries via \\intertext and 3-gram overlap.", _rule_formula_swallows_prose, layer="formula_prose", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("inline_math_displaced", "prose", WARN, "Detect probable stripped/displaced inline math slots.", _rule_inline_math_displaced, layer="layout_order", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("heading_letter_spacing", "prose", INFO, "Detect wide letter-spaced decorative headings.", _rule_heading_letter_spacing, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("inline_math_flattened", "prose", WARN, "Detect Unicode math operators outside LaTeX delimiters.", _rule_inline_math_flattened, layer="formula_prose", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("umlaut_gap", "prose", WARN, "Detect unexpected spaces before German umlauts/ß.", _rule_de_umlaut_gap, layer="encoding", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("hyphen_break", "prose", INFO, "Detect residual end-of-line hyphens and soft hyphens.", _rule_hyphen_break, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("zh_spaced", "prose", WARN, "Detect CJK runs abnormally split by spaces.", _rule_zh_spaced, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("spaced_letters", "formula", WARN, "Detect word letters split by spaces inside math mode.", _rule_spaced_letters, layer="formula_prose", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("ligature_garble", "prose", INFO, "Detect unexpanded typographic ligatures.", _rule_ligature_garble, layer="encoding", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("broken_words", "prose", WARN, "Detect consecutive 1–2 character fragments.", _rule_broken_words, layer="font_cmap", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("code_fence", "code", WARN, "Detect unclosed code fences and entity/smart-quote corruption.", _rule_code_fence, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK),
        Rule("code_garble", "code", WARN, "Detect structural symbol/noise garble collapse inside code fences.", _rule_code_garble, layer="decoder_loop", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK),
        Rule("image_missing", "page", WARN, "Detect missing referenced image files.", _rule_image_missing, layer="asset_integrity", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_PAGE),
        Rule("math_fallback", "formula", INFO, "Note LaTeX blocks falling back to raw text in HTML preview.", _rule_math_fallback, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("scanned_page", "page", INFO, "Note source PDF pages without a native text layer.", _rule_scanned_page, layer="font_cmap", library=LIBRARY_PRECHECK, action_class=ACTION_REVIEW_HINT),
        Rule("html_entity_leak", "prose", INFO, "Detect HTML entity escapes (&lt;/&gt;/&amp;) leaked into prose.", _rule_html_entity_leak, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("bare_math_amp", "formula", INFO, "Detect bare '&' inside display math lacking aligned/cases/matrix environment.", _rule_bare_math_amp, layer="formula_prose", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("raw_html_wrapper", "prose", INFO, "Detect parser-internal HTML wrapper divs leaked into Markdown.", _rule_raw_html_wrapper, layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("slide_sparse", "page", WARN, "Detect nearly blank landscape pages.", _rule_slide_sparse, layer="layout_order", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT),
        Rule("empty_page", "page", WARN, "Detect empty parsed pages.", _rule_empty_page, layer="layout_order", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_PAGE),
        Rule("low_text", "page", WARN, "Detect drastic character drop vs native PDF text layer.", _rule_low_text, layer="layout_order", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_PAGE),
    ]
    for r in rules:
        registry.register(r)


__all__ = ["_TOC_RE", "math_scope", "prose_scope", "prose_scope_masked", "register_common_rules", "snippets"]
