"""MinerU-specific QA rules (middle_json asset integrity, \\tag{} math continuations, split digits)."""
from __future__ import annotations

import re
from typing import Any

from .base import ACTION_HARD_PAGE, ACTION_REVIEW_HINT, INFO, LIBRARY_POSTCHECK, WARN, Finding, Rule, RuleRegistry
from .common import math_scope, snippets
from .context import PageContext

_SPLIT_NUMBERS_RE = re.compile(r"(?<![\\\w.])\d(?: \d)+(?![\d.])")
_HEADWORD_DOT_RE = re.compile(r"[A-ZÄÖÜ][a-zäöüßA-ZÄÖÜ]+(?:·[a-zäöüß]+)+")


def _rule_math_split_mineru(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    """Downgrade continuation blocks with \\tag{...} to INFO; keep untagged splits as WARN."""
    blocks = list(re.finditer(r"\$\$([\s\S]*?)\$\$", ctx.parsed_md))
    if not blocks:
        return []
    warn_hits = info_hits = 0
    for i, m in enumerate(blocks):
        body = m.group(1).lstrip()
        if not body or body[0] not in "+=":
            continue
        prev_has_tag = i > 0 and ("\\tag{" in blocks[i - 1].group(1) or "\\tag{" in body)
        if prev_has_tag:
            info_hits += 1
        else:
            warn_hits += 1
    out: list[Finding] = []
    if warn_hits:
        out.append(Finding("math_split_mineru", "Possibly split display equation", WARN, f"{warn_hits} untagged display block(s) start with + or =."))
    if info_hits:
        out.append(Finding("math_split_mineru", "Tagged continuation equation", INFO, f"{info_hits} \\tag-numbered block(s) start with + or = (normal multiline numbering)."))
    return out


def _rule_middle_asset_integrity(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    if ctx.equation_images_missing:
        findings.append(Finding("equation_image_missing", "Missing equation crop asset", WARN, f"{ctx.equation_images_missing}/{ctx.equation_images_expected} equation image(s) missing."))
    if ctx.table_images_missing:
        findings.append(Finding("table_image_missing", "Missing table crop asset", WARN, f"{ctx.table_images_missing}/{ctx.table_images_expected} table image(s) missing."))
    return findings


def _rule_split_numbers(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    snips = snippets(_SPLIT_NUMBERS_RE, math_scope(ctx.parsed_md))
    if not snips:
        return []
    return [Finding("split_numbers", "Space-split digits inside math", INFO, f"{len(snips)} multi-digit number(s) contain spaces (rendering usually OK, affects search).", snips)]


def _rule_dict_entry_conservation(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    if ctx.genre != "dictionary":
        return []
    min_ratio = float(params.get("min_ratio", 0.85))
    pdf_heads = _HEADWORD_DOT_RE.findall(ctx.pdf_text or "")
    if len(pdf_heads) < 5:
        return []
    parsed_heads = _HEADWORD_DOT_RE.findall(ctx.parsed_md)
    if len(parsed_heads) < len(pdf_heads) * min_ratio:
        return [Finding("entry_loss", "Dictionary headword count drop", WARN, f"Source text has ~{len(pdf_heads)} dotted headwords; output has {len(parsed_heads)}.")]
    return []


def register_mineru_rules(registry: RuleRegistry) -> None:
    registry.register(Rule("math_split_mineru", "formula", WARN, "Detect split display equations (downgrades \\tag{} continuations to info).", _rule_math_split_mineru, engines=("mineru",), layer="formula_prose", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT))
    registry.register(Rule("middle_asset_integrity", "page", WARN, "Verify middle_json equation/table crop image paths exist.", _rule_middle_asset_integrity, engines=("mineru",), layer="asset_integrity", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_PAGE))
    registry.register(Rule("split_numbers", "formula", INFO, "Flag space-separated digits inside math mode.", _rule_split_numbers, engines=("mineru",), layer="serialization", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT))
    registry.register(Rule("entry_loss", "prose", WARN, "Check dictionary dotted-headword conservation.", _rule_dict_entry_conservation, engines=("mineru",), genres=("dictionary",), layer="layout_order", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT))
