"""Docling-specific QA rules (native confidence scores and formula-not-decoded placeholders)."""
from __future__ import annotations

from typing import Any

from .base import ACTION_HARD_BLOCK, ACTION_REVIEW_HINT, INFO, LIBRARY_POSTCHECK, WARN, Finding, Rule, RuleRegistry
from .common import _TOC_RE
from .context import PageContext


def _rule_docling_confidence(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    c = ctx.confidence or {}
    if not c:
        return []
    is_toc = bool(_TOC_RE.search((ctx.parsed_md or "")[:800]))
    parse_thresh = float(params.get("parse_score_threshold", 0.65))
    toc_layout_thresh = float(params.get("toc_layout_score_threshold", 0.58))
    default_thresh = float(params.get("default_score_threshold", 0.72))

    bad_parts: list[str] = []
    for key in ("parse_score", "layout_score", "ocr_score", "table_score"):
        val = c.get(key)
        if isinstance(val, (int, float)) and val > 0:
            if key == "parse_score":
                thresh = parse_thresh
            elif key == "layout_score" and is_toc:
                thresh = toc_layout_thresh
            else:
                thresh = default_thresh
            if val < thresh:
                bad_parts.append(f"{key}={val:.2f}")
    grade = str(c.get("mean_grade", "")).upper()
    if grade in ("POOR", "FAIR") or bad_parts:
        sev = WARN if (grade == "POOR" or len(bad_parts) >= 2) else INFO
        detail = ", ".join(bad_parts) if bad_parts else f"grade={grade}"
        return [Finding("docling_confidence", "Low Docling confidence", sev, f"Page confidence warning: {detail}")]
    return []


def _rule_formula_not_decoded(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    hits = ctx.parsed_md.count("formula-not-decoded")
    if not hits:
        return []
    return [Finding("formula_not_decoded", "Undecoded formula placeholder", WARN, f"{hits} formula-not-decoded placeholder(s) found.")]


def register_docling_rules(registry: RuleRegistry) -> None:
    registry.register(Rule("docling_confidence", "meta", INFO, "Check Docling native page confidence scores.", _rule_docling_confidence, engines=("docling",), layer="meta_confidence", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT))
    registry.register(Rule("formula_not_decoded", "formula", WARN, "Detect Docling formula-not-decoded placeholders.", _rule_formula_not_decoded, engines=("docling", "generic"), layer="decoder_loop", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK))
