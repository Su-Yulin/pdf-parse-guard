"""Pluggable QA rule registry and composite grading."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..config import GuardProfile
from .context import PageContext

WARN = "warn"
INFO = "info"

LIBRARY_PRECHECK = "precheck"
LIBRARY_POSTCHECK = "postcheck"

ACTION_HARD_PAGE = "hard_page"
ACTION_HARD_BLOCK = "hard_block"
ACTION_REVIEW_HINT = "review_hint"

RuleFn = Callable[[PageContext, dict[str, Any]], list["Finding"]]

SEVERE_RULE_IDS: frozenset[str] = frozenset(
    {
        "font_health",
        "legacy_glyph_leak",
        "runaway",
        "math_split",
        "math_split_mineru",
        "formula_swallows_prose",
        "inline_math_displaced",
        "inline_math_flattened",
        "replacement",
        "formula_not_decoded",
        "low_text",
        "html_table_shape",
        "equation_image_missing",
        "table_image_missing",
        "entry_loss",
    }
)


@dataclass
class Finding:
    rule_id: str
    title: str
    severity: str
    message: str
    snippets: list[str] = field(default_factory=list)
    library: str | None = None
    action_class: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "severity": self.severity,
            "message": self.message,
            "snippets": list(self.snippets),
            "library": self.library or LIBRARY_POSTCHECK,
            "action_class": self.action_class or ACTION_REVIEW_HINT,
        }


@dataclass(frozen=True)
class Rule:
    rule_id: str
    scope: str  # prose | formula | table | code | page | meta
    default_severity: str
    description: str
    fn: RuleFn
    engines: tuple[str, ...] = ("generic", "docling", "mineru")
    genres: tuple[str, ...] = ()
    layer: str = "general"
    status: str = "active"  # candidate | active | deprecated
    library: str = LIBRARY_POSTCHECK  # precheck (PDF view) | postcheck (Markdown view)
    action_class: str = ACTION_REVIEW_HINT  # hard_page | hard_block | review_hint


class RuleRegistry:
    """Ordered, extensible registry allowing enable/disable, genre scoping, and parameter overrides."""

    def __init__(self) -> None:
        self._rules: dict[str, Rule] = {}

    def register(self, rule: Rule, *, replace: bool = False) -> None:
        if rule.rule_id in self._rules and not replace:
            raise ValueError(f"Rule already registered: {rule.rule_id}")
        self._rules[rule.rule_id] = rule

    def list_rules(self) -> list[Rule]:
        return list(self._rules.values())

    def filter_rules(
        self,
        *,
        engine: str | None = None,
        genre: str | None = None,
        profile: GuardProfile | None = None,
        layer: str | None = None,
        status: str | None = None,
        library: str | None = None,
        action_class: str | None = None,
    ) -> list[Rule]:
        """Filter registered rules by engine, inherited genre scope, layer, status, library, or action_class."""
        lineage = set(profile.genre_lineage(genre)) if (genre and profile is not None) else ({genre} if genre else set())
        out: list[Rule] = []
        for rule in self._rules.values():
            if engine and engine != "all" and engine not in rule.engines:
                continue
            if layer and rule.layer != layer:
                continue
            if status and rule.status != status:
                continue
            if library and rule.library != library:
                continue
            if action_class and rule.action_class != action_class:
                continue
            if genre and rule.genres and not (set(rule.genres) & lineage):
                continue
            out.append(rule)
        return out

    def evaluate(
        self,
        ctx: PageContext,
        *,
        engine: str = "generic",
        profile: GuardProfile | None = None,
        disabled: set[str] | None = None,
    ) -> list[Finding]:
        blocked = set(disabled or ())
        sev_overrides: dict[str, str] = {}
        lineage: set[str] = {ctx.genre} if ctx.genre else set()
        if profile is not None:
            blocked |= profile.disabled_rules_for_genre(ctx.genre)
            sev_overrides = profile.severity_overrides
            if ctx.genre:
                lineage = set(profile.genre_lineage(ctx.genre))

        findings: list[Finding] = []
        for rule in self._rules.values():
            if rule.status == "deprecated":
                continue
            if rule.rule_id in blocked:
                continue
            if engine != "all" and engine not in rule.engines:
                continue
            if rule.genres and not (set(rule.genres) & lineage):
                continue
            params = profile.rule_params(rule.rule_id) if profile is not None else {}
            hits = rule.fn(ctx, params)
            for f in hits:
                if f.library is None:
                    f.library = rule.library
                if f.action_class is None:
                    f.action_class = rule.action_class
                ov = sev_overrides.get(f.rule_id)
                if ov in (WARN, INFO):
                    f.severity = ov
                findings.append(f)
        return findings


def derive_page_action(findings: list[dict[str, Any]]) -> dict[str, Any]:
    """Derive a single-page recommended action from postcheck/precheck finding dicts.

    Priority:
      1. ``ocr_page``    — at least one WARN finding with ``action_class == 'hard_page'``
      2. ``crop_block``  — at least one WARN finding with ``action_class == 'hard_block'``
      3. ``review_hint`` — non-empty findings that are soft hints or INFO notices
      4. ``pass``        — no findings
    """
    hard_page: list[str] = []
    hard_block: list[str] = []
    hints: list[str] = []
    for f in findings:
        rid = str(f.get("rule_id", ""))
        sev = str(f.get("severity", INFO)).lower()
        ac = str(f.get("action_class") or ACTION_REVIEW_HINT)
        if sev == WARN and ac == ACTION_HARD_PAGE:
            if rid not in hard_page:
                hard_page.append(rid)
        elif sev == WARN and ac == ACTION_HARD_BLOCK:
            if rid not in hard_block:
                hard_block.append(rid)
        elif rid and rid not in hints:
            hints.append(rid)

    if hard_page:
        action = "ocr_page"
    elif hard_block:
        action = "crop_block"
    elif hints:
        action = "review_hint"
    else:
        action = "pass"
    return {
        "action": action,
        "hard_page_rules": hard_page,
        "hard_block_rules": hard_block,
        "review_hint_rules": hints,
    }


def build_default_registry() -> RuleRegistry:
    """Build the default registry with all generalized common and engine-specific rules."""
    from .common import register_common_rules
    from .docling_rules import register_docling_rules
    from .html_table import register_html_table_rules
    from .markdown_table import register_markdown_table_rules
    from .mineru_rules import register_mineru_rules

    reg = RuleRegistry()
    register_common_rules(reg)
    register_markdown_table_rules(reg)
    register_html_table_rules(reg)
    register_docling_rules(reg)
    register_mineru_rules(reg)
    return reg


def compute_composite_grade(
    page_results: list[dict[str, Any]],
    *,
    raw_doc_grade: str | None = None,
) -> dict[str, Any]:
    """Compute a capped composite quality grade from invariant findings (and optional native grade)."""
    rank = {"POOR": 1, "FAIR": 2, "GOOD": 3, "EXCELLENT": 4}
    inv_rank = {v: k for k, v in rank.items()}

    content_pages = [
        p
        for p in page_results
        if not any(f.get("rule_id") == "empty_page" for f in p.get("findings", []))
    ]
    severe_hits: set[str] = set()
    severe_pages = 0
    for p in content_pages:
        p_sev = {
            f["rule_id"]
            for f in p.get("findings", [])
            if f.get("severity") == WARN and f.get("rule_id") in SEVERE_RULE_IDS
        }
        if p_sev:
            severe_pages += 1
            severe_hits |= p_sev

    if not content_pages:
        return {
            "grade": "UNKNOWN",
            "raw_doc_grade": raw_doc_grade,
            "severe_pages": 0,
            "severe_rules": [],
            "note": "No non-empty content pages evaluated.",
        }

    if raw_doc_grade:
        raw = raw_doc_grade.replace("QualityGrade.", "").upper()
        base_score = rank.get(raw, 3)
        note = "Native document grade."
        if severe_pages >= 2 or len(severe_hits) >= 2:
            if base_score > rank["FAIR"]:
                base_score = rank["FAIR"]
                note = f"Capped at FAIR due to severe invariants ({', '.join(sorted(severe_hits))})."
        elif severe_pages == 1:
            if base_score > rank["GOOD"]:
                base_score = rank["GOOD"]
                note = f"Capped at GOOD due to single-page severe invariant ({', '.join(sorted(severe_hits))})."
        return {
            "grade": inv_rank.get(base_score, "UNKNOWN"),
            "raw_doc_grade": raw,
            "severe_pages": severe_pages,
            "severe_rules": sorted(severe_hits),
            "note": note,
        }

    if severe_pages >= 2 or len(severe_hits) >= 2:
        grade = "FAIR"
        note = f"Capped at FAIR due to severe invariants ({', '.join(sorted(severe_hits))})."
    elif severe_pages == 1:
        grade = "GOOD"
        note = f"Capped at GOOD due to single-page severe invariant ({', '.join(sorted(severe_hits))})."
    else:
        grade = "PASS_PRECHECK"
        note = "Invariant precheck passed; visual spot-check is still recommended for complex math/tables."

    return {
        "grade": grade,
        "raw_doc_grade": None,
        "severe_pages": severe_pages,
        "severe_rules": sorted(severe_hits),
        "note": note,
    }
