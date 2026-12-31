"""Two-stage, dual-perspective rule generalization (per-book cache -> secondary library).

Functional workflow (aligned with the VLM-first rule growth loop):
  1. ``generalize first`` (per page):
       specific uncaptured issues (split into ``precheck`` [PDF] / ``postcheck`` [Markdown])
       -> derive preliminary generalized rules
       -> verify each rule catches the error on that page
       -> deduplicate & flag conflicts inside the per-book temporary cache (2 lists).
  2. ``generalize merge`` (end of book):
       per-book cache + existing formal secondary library (2 lists)
       -> move PDF-decidable rules left from ``postcheck`` to ``precheck``
       -> deduplicate, detect subsumption, and resolve conflicts
       -> merge into the formal secondary library (user-local, never mutates bundled defaults)
       -> return an empty per-book cache + plain-language summary.
"""
from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .rules.base import (
    ACTION_HARD_BLOCK,
    ACTION_HARD_PAGE,
    ACTION_REVIEW_HINT,
    LIBRARY_POSTCHECK,
    LIBRARY_PRECHECK,
)

CACHE_SCHEMA_VERSION = 1
SECONDARY_SCHEMA_VERSION = 1
VALID_PERSPECTIVES = (LIBRARY_PRECHECK, LIBRARY_POSTCHECK)
VALID_KINDS = ("font_family", "glyph_leak", "pattern", "preset_note")

_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
_FONT_SUFFIX_RE = re.compile(
    r"(?i)(?:[-_*](?:one|two|three|four|five|six|seven|eight|nine|ten|"
    r"regular|bold|italic|oblique|medium|light|heavy|black|condensed|extended|"
    r"math|sym|symbol|roman|mt|ps|std|pro|lt)|\d{1,3}|\*\d+)$"
)
# Common body text font families that must never be turned into broad font-family blacklists.
_PROTECTED_BODY_FAMILIES = frozenset(
    {
        "arial",
        "calibri",
        "cambria",
        "courier",
        "dejavu",
        "georgia",
        "helvetica",
        "liberation",
        "noto",
        "roboto",
        "segoe",
        "source",
        "times",
        "timesnewroman",
        "verdana",
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def empty_book_cache(book_id: str = "", engine: str = "generic") -> dict[str, Any]:
    """Create an empty per-book preliminary generalization cache (2 perspective lists)."""
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "book_id": str(book_id),
        "engine": str(engine),
        "updated_at": _utc_now_iso(),
        LIBRARY_PRECHECK: [],
        LIBRARY_POSTCHECK: [],
    }


def empty_secondary_library(engine: str = "generic") -> dict[str, Any]:
    """Create an empty formal secondary generalization library (precheck + postcheck)."""
    return {
        "schema_version": SECONDARY_SCHEMA_VERSION,
        "engine": str(engine),
        "updated_at": _utc_now_iso(),
        LIBRARY_PRECHECK: [],
        LIBRARY_POSTCHECK: [],
    }


def load_store(path: str | Path, *, default_fn) -> dict[str, Any]:
    """Load a cache or secondary JSON file, or return a fresh empty store if absent."""
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        return default_fn()
    raw = json.loads(p.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected JSON object in {p}")
    raw.setdefault(LIBRARY_PRECHECK, [])
    raw.setdefault(LIBRARY_POSTCHECK, [])
    return raw


def save_store(data: dict[str, Any], path: str | Path) -> Path:
    """Persist a JSON store as UTF-8."""
    dst = Path(path).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = {**data, "updated_at": _utc_now_iso()}
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return dst


def abstract_font_family(font_name: str) -> tuple[str, bool]:
    """Generalize a concrete PDF font name into a safe family token.

    Returns ``(family_pattern, is_safe_family)``. Common body font families (e.g.
    ``ArialMT``, ``TimesNewRomanPSMT``) return ``is_safe_family=False`` so an over-broad
    font rule cannot silently trigger OCR on healthy prose.
    """
    clean = _SUBSET_PREFIX_RE.sub("", (font_name or "").lstrip("/").strip())
    if not clean:
        return "", False
    # Strip trailing variant/number suffixes iteratively (e.g. "MathematicalPi-Five" -> "MathematicalPi").
    family = clean
    for _ in range(3):
        nxt = _FONT_SUFFIX_RE.sub("", family).rstrip("-_* ")
        if nxt == family or len(nxt) < 4:
            break
        family = nxt
    family_low = re.sub(r"[^a-z0-9]", "", family.lower())
    if len(family_low) < 4 or family_low in _PROTECTED_BODY_FAMILIES:
        return clean, False
    base_check = family_low
    for _ in range(4):
        nxt_low = re.sub(r"(?:psmt|bolditalic|italic|bold|oblique|regular|roman|ps|mt)$", "", base_check)
        if nxt_low == base_check or len(nxt_low) < 4:
            break
        base_check = nxt_low
        if base_check in _PROTECTED_BODY_FAMILIES:
            return clean, False
    return family, True


def _normalize_perspective(item: dict[str, Any]) -> str:
    raw = str(item.get("perspective") or item.get("library") or "").strip().lower()
    if raw in VALID_PERSPECTIVES:
        return raw
    if raw in ("pdf", "source", "source_pdf"):
        return LIBRARY_PRECHECK
    if raw in ("md", "markdown", "output"):
        return LIBRARY_POSTCHECK
    kind = str(item.get("kind", "pattern")).strip().lower()
    if kind == "font_family":
        return LIBRARY_PRECHECK
    return LIBRARY_POSTCHECK


def _safe_slug(raw: str, prefix: str, *, max_len: int = 24) -> str:
    """Build a readable, stable rule_id slug without collapsing regex escapes into 's_s_s'."""
    cleaned = re.sub(r"\\[sSdDwWbBnrt]", " ", raw or "")
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", cleaned.lower()).strip("_")
    parts = [p for p in cleaned.split("_") if len(p) >= 2]
    slug = "_".join(parts)[:max_len].strip("_")
    if len(slug) < 3:
        digest = hashlib.sha1((raw or "").encode("utf-8", errors="replace")).hexdigest()[:8]
        return f"{prefix}_{digest}"
    return f"{prefix}_{slug}"


def derive_preliminary_rule(item: dict[str, Any]) -> dict[str, Any]:
    """Convert one specific page-level issue into a preliminary generalized rule."""
    kind = str(item.get("kind", "pattern")).strip().lower()
    if kind not in VALID_KINDS:
        kind = "pattern"
    perspective = _normalize_perspective(item)
    raw_value = str(item.get("raw_value", "")).strip()
    page_no = int(item.get("page_no", 1) or 1)
    note = str(item.get("note", "")).strip()
    pdf_only = bool(item.get("pdf_only", False))
    explicit_id = re.sub(r"[^a-zA-Z0-9_]+", "_", str(item.get("rule_id") or "").strip().lower()).strip("_")

    if kind == "font_family":
        family, safe = abstract_font_family(raw_value)
        pattern = re.escape(family) if family else re.escape(raw_value)
        action_class = str(item.get("action_class") or (ACTION_HARD_PAGE if safe else ACTION_REVIEW_HINT))
        tier = "L3"
        rule_id = explicit_id or f"cand_font_{re.sub(r'[^a-z0-9]+', '_', family.lower()).strip('_') or 'unnamed'}"
        warning = "" if safe else "protected_or_short_font_name_kept_specific"
    elif kind == "glyph_leak":
        pattern = rf"\b{re.escape(raw_value)}\b" if raw_value else ""
        action_class = str(item.get("action_class") or (ACTION_HARD_PAGE if len(raw_value) >= 3 else ACTION_REVIEW_HINT))
        tier = "L3"
        rule_id = explicit_id or f"cand_glyph_{re.sub(r'[^a-z0-9]+', '_', raw_value.lower()).strip('_') or 'unnamed'}"
        warning = "" if len(raw_value) >= 3 else "short_glyph_name_downgraded_to_review_hint"
    elif kind == "preset_note":
        pattern = raw_value
        action_class = ACTION_REVIEW_HINT
        tier = "L1"
        rule_id = explicit_id or _safe_slug(raw_value, "cand_preset")
        warning = ""
    else:
        pattern = raw_value
        action_class = str(item.get("action_class") or ACTION_REVIEW_HINT)
        tier = "L2" if item.get("structural") else "L1"
        rule_id = explicit_id or _safe_slug(raw_value, "cand_pat")
        warning = ""

    return {
        "rule_id": rule_id,
        "perspective": perspective,
        "kind": kind,
        "pattern": pattern,
        "raw_examples": [raw_value] if raw_value else [],
        "evidence_pages": [page_no],
        "action_class": action_class if action_class in (ACTION_HARD_PAGE, ACTION_HARD_BLOCK, ACTION_REVIEW_HINT) else ACTION_REVIEW_HINT,
        "tier": tier,
        "pdf_only": pdf_only,
        "status": "preliminary",
        "note": note,
        "warning": warning,
    }


def _pattern_matches(rule: dict[str, Any], text: str) -> bool:
    pat = rule.get("pattern") or ""
    if not pat or not text:
        return False
    kind = rule.get("kind")
    if kind == "preset_note":
        return pat.lower() in text.lower()
    flags = re.IGNORECASE if kind == "font_family" else 0
    try:
        return bool(re.search(pat, text, flags))
    except re.error:
        return pat in text


def verify_rule_on_page(rule: dict[str, Any], item: dict[str, Any]) -> bool:
    """Confirm the preliminary rule catches the raw error (and optional page sample)."""
    raw_value = str(item.get("raw_value", "")).strip()
    if rule.get("kind") == "font_family":
        sample_fonts = item.get("sample_pdf_fonts")
        if isinstance(sample_fonts, list) and sample_fonts:
            return any(_pattern_matches(rule, str(f)) for f in sample_fonts)
        return _pattern_matches(rule, _SUBSET_PREFIX_RE.sub("", raw_value.lstrip("/")))
    sample_md = item.get("sample_text")
    if isinstance(sample_md, str) and sample_md.strip():
        return _pattern_matches(rule, sample_md)
    return _pattern_matches(rule, raw_value)


def is_covered_by_secondary(item: dict[str, Any], secondary: dict[str, Any] | None) -> str | None:
    """Return matching rule_id if the current secondary library already covers this issue."""
    if not secondary:
        return None
    raw_value = str(item.get("raw_value", "")).strip()
    if not raw_value:
        return None
    persp = _normalize_perspective(item)
    probe_text = _SUBSET_PREFIX_RE.sub("", raw_value.lstrip("/")) if item.get("kind") == "font_family" else raw_value
    for existing in secondary.get(persp) or []:
        if _pattern_matches(existing, probe_text):
            return str(existing.get("rule_id", "existing"))
    return None


def _detect_conflict(new_rule: dict[str, Any], existing: dict[str, Any]) -> str | None:
    """Detect duplicate/conflicting preliminary rules without silently deleting either."""
    if new_rule["kind"] != existing.get("kind"):
        return None
    p_new = new_rule.get("pattern", "")
    p_old = existing.get("pattern", "")
    if p_new == p_old:
        if new_rule.get("action_class") != existing.get("action_class"):
            return f"same_pattern_action_conflict({existing.get('action_class')} vs {new_rule.get('action_class')})"
        return None
    # Substring / overlapping family name inside the same perspective
    if len(p_new) >= 4 and len(p_old) >= 4:
        low_new = p_new.lower().replace(r"\b", "")
        low_old = p_old.lower().replace(r"\b", "")
        if low_new in low_old or low_old in low_new:
            return f"overlapping_pattern({existing.get('rule_id')} vs {new_rule.get('rule_id')})"
    return None


def apply_first_stage_generalization(
    cache: dict[str, Any],
    issues: list[dict[str, Any]],
    *,
    secondary: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run Stage 1 (per-page preliminary generalization) and update the per-book cache copy.

    Returns ``(updated_cache, report)``. Does NOT mutate inputs.
    """
    out_cache = deepcopy(cache)
    out_cache.setdefault(LIBRARY_PRECHECK, [])
    out_cache.setdefault(LIBRARY_POSTCHECK, [])

    added: list[dict[str, Any]] = []
    deduped: list[str] = []
    skipped_covered: list[dict[str, str]] = []
    unverified: list[dict[str, Any]] = []
    conflicts: list[dict[str, str]] = []

    for item in issues:
        covered_by = is_covered_by_secondary(item, secondary)
        if covered_by:
            skipped_covered.append({"raw_value": str(item.get("raw_value", "")), "covered_by": covered_by})
            continue

        rule = derive_preliminary_rule(item)
        verified = verify_rule_on_page(rule, item)
        rule["verified_on_page"] = verified
        if not verified:
            unverified.append({"rule_id": rule["rule_id"], "raw_value": str(item.get("raw_value", ""))})

        bucket: list[dict[str, Any]] = out_cache[rule["perspective"]]
        exact = next(
            (r for r in bucket if r.get("kind") == rule["kind"] and r.get("pattern") == rule["pattern"] and r.get("action_class") == rule["action_class"]),
            None,
        )
        if exact is not None:
            exact["evidence_pages"] = sorted(set((exact.get("evidence_pages") or []) + rule["evidence_pages"]))
            exact["raw_examples"] = sorted(set((exact.get("raw_examples") or []) + rule["raw_examples"]))
            exact["verified_on_page"] = bool(exact.get("verified_on_page")) and verified
            deduped.append(str(exact["rule_id"]))
            continue

        for existing in bucket:
            reason = _detect_conflict(rule, existing)
            if reason:
                conflicts.append({"new_rule": rule["rule_id"], "existing_rule": str(existing.get("rule_id")), "reason": reason})

        bucket.append(rule)
        added.append(rule)

    out_cache["updated_at"] = _utc_now_iso()
    report = {
        "stage": "first",
        "added_count": len(added),
        "deduped_count": len(deduped),
        "skipped_covered_count": len(skipped_covered),
        "unverified_count": len(unverified),
        "conflict_count": len(conflicts),
        "added": [
            {"rule_id": r["rule_id"], "perspective": r["perspective"], "pattern": r["pattern"], "verified_on_page": r["verified_on_page"]}
            for r in added
        ],
        "deduped": deduped,
        "skipped_covered": skipped_covered,
        "unverified": unverified,
        "conflicts": conflicts,
    }
    return out_cache, report


def _is_subsumed_by(candidate: dict[str, Any], existing: dict[str, Any]) -> bool:
    """Return True if an existing secondary rule already subsumes ``candidate``."""
    if candidate.get("kind") != existing.get("kind"):
        return False
    if candidate.get("pattern") == existing.get("pattern"):
        return False
    raw_examples = candidate.get("raw_examples") or []
    return bool(raw_examples) and all(_pattern_matches(existing, str(ex)) for ex in raw_examples)


def _should_move_left_to_precheck(rule: dict[str, Any]) -> bool:
    """A3 efficiency rule: pure-PDF rules accidentally parked in postcheck move left to precheck."""
    if rule.get("perspective") != LIBRARY_POSTCHECK:
        return False
    return bool(rule.get("kind") == "font_family" or rule.get("pdf_only"))


def merge_cache_into_secondary(
    cache: dict[str, Any],
    secondary: dict[str, Any],
    *,
    book_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Run Stage 2 (secondary generalization): merge book cache into formal dual library and clear cache.

    Returns ``(updated_secondary, cleared_cache, report)``. Does NOT mutate inputs.
    """
    out_sec = deepcopy(secondary)
    out_sec.setdefault(LIBRARY_PRECHECK, [])
    out_sec.setdefault(LIBRARY_POSTCHECK, [])
    src_book = str(book_id or cache.get("book_id") or "").strip()

    promoted: list[dict[str, str]] = []
    merged_existing: list[str] = []
    subsumed: list[dict[str, str]] = []
    moved_left: list[str] = []
    resolved_conflicts: list[dict[str, str]] = []

    all_cached: list[dict[str, Any]] = [
        {**r, "perspective": persp}
        for persp in VALID_PERSPECTIVES
        for r in (cache.get(persp) or [])
    ]

    for raw_rule in all_cached:
        rule = deepcopy(raw_rule)
        if _should_move_left_to_precheck(rule):
            rule["perspective"] = LIBRARY_PRECHECK
            moved_left.append(str(rule.get("rule_id", "")))

        target_bucket: list[dict[str, Any]] = out_sec[rule["perspective"]]

        # 1. Exact duplicate merge
        exact = next(
            (e for e in target_bucket if e.get("kind") == rule.get("kind") and e.get("pattern") == rule.get("pattern")),
            None,
        )
        if exact is not None:
            if exact.get("action_class") != rule.get("action_class"):
                # Precision-first conflict resolution: keep review_hint unless both sides agree on hard action.
                old_ac = str(exact.get("action_class"))
                new_ac = str(rule.get("action_class"))
                if ACTION_REVIEW_HINT in (old_ac, new_ac):
                    exact["action_class"] = ACTION_REVIEW_HINT
                resolved_conflicts.append(
                    {
                        "rule_id": str(exact.get("rule_id")),
                        "reason": f"action_class_conflict({old_ac} vs {new_ac}) -> kept {exact['action_class']}",
                    }
                )
            exact["raw_examples"] = sorted(set((exact.get("raw_examples") or []) + (rule.get("raw_examples") or [])))
            exact["evidence_pages"] = sorted(set((exact.get("evidence_pages") or []) + (rule.get("evidence_pages") or [])))
            if src_book:
                exact["source_books"] = sorted(set((exact.get("source_books") or []) + [src_book]))
            exact["hit_books"] = len(exact.get("source_books") or []) or (int(exact.get("hit_books", 1)) + 1)
            merged_existing.append(str(exact.get("rule_id")))
            continue

        # 2. Subsumed by a broader existing rule
        broader = next((e for e in target_bucket if _is_subsumed_by(rule, e)), None)
        if broader is not None:
            broader["raw_examples"] = sorted(set((broader.get("raw_examples") or []) + (rule.get("raw_examples") or [])))
            if src_book:
                broader["source_books"] = sorted(set((broader.get("source_books") or []) + [src_book]))
            broader["hit_books"] = len(broader.get("source_books") or []) or int(broader.get("hit_books", 1))
            subsumed.append({"rule_id": str(rule.get("rule_id")), "covered_by": str(broader.get("rule_id"))})
            continue

        # 3. Promote as a local active rule inside the formal secondary library
        rule["status"] = "local_active"
        if src_book:
            rule["source_books"] = sorted(set((rule.get("source_books") or []) + [src_book]))
            rule["hit_books"] = len(rule["source_books"])
        else:
            rule.setdefault("hit_books", 1)
        rule.pop("verified_on_page", None)
        target_bucket.append(rule)
        promoted.append({"rule_id": str(rule["rule_id"]), "perspective": rule["perspective"], "action_class": str(rule["action_class"])})

    out_sec["updated_at"] = _utc_now_iso()
    cleared_cache = empty_book_cache(book_id=str(cache.get("book_id", "")), engine=str(cache.get("engine", "generic")))
    report = {
        "stage": "merge",
        "book_id": src_book,
        "promoted_count": len(promoted),
        "merged_existing_count": len(merged_existing),
        "subsumed_count": len(subsumed),
        "moved_left_count": len(moved_left),
        "resolved_conflict_count": len(resolved_conflicts),
        "cache_cleared": True,
        "promoted": promoted,
        "merged_existing": merged_existing,
        "subsumed": subsumed,
        "moved_left": moved_left,
        "resolved_conflicts": resolved_conflicts,
    }
    return out_sec, cleared_cache, report


def render_secondary_toml_summary(secondary: dict[str, Any]) -> str:
    """Render user-local secondary library rules as an informational TOML patch snippet."""
    lines = [
        "# User-local secondary generalization rules (generated; never edits bundled defaults).",
        f"# updated_at = {secondary.get('updated_at', '')}",
        "",
    ]
    for persp in VALID_PERSPECTIVES:
        rules = secondary.get(persp) or []
        if not rules:
            continue
        lines.append(f"# --- {persp} ({len(rules)} rule(s)) ---")
        for r in rules:
            lines.append(f"[[local_rules.{persp}]]")
            lines.append(f'rule_id = {json.dumps(str(r.get("rule_id", "")), ensure_ascii=False)}')
            lines.append(f'kind = {json.dumps(str(r.get("kind", "pattern")), ensure_ascii=False)}')
            lines.append(f'pattern = {json.dumps(str(r.get("pattern", "")), ensure_ascii=False)}')
            lines.append(f'action_class = {json.dumps(str(r.get("action_class", ACTION_REVIEW_HINT)), ensure_ascii=False)}')
            lines.append(f'tier = {json.dumps(str(r.get("tier", "L3")), ensure_ascii=False)}')
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "CACHE_SCHEMA_VERSION",
    "SECONDARY_SCHEMA_VERSION",
    "abstract_font_family",
    "apply_first_stage_generalization",
    "empty_book_cache",
    "empty_secondary_library",
    "is_covered_by_secondary",
    "load_store",
    "merge_cache_into_secondary",
    "render_secondary_toml_summary",
    "save_store",
    "verify_rule_on_page",
    "derive_preliminary_rule",
]
