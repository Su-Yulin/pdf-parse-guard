"""Sanitized community contribution bundle exporter (GitHub PR/Issue flywheel)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .rules.base import LIBRARY_POSTCHECK, LIBRARY_PRECHECK

_DRIVE_PATH_RE = re.compile(
    r"[A-Za-z]:\\(?:[^\r\n\"'<>|?*]+?\.pdf\b|[^\r\n\"'<>|?*]+?(?=(?:\s+(?:and|or|on|with|in|to|for)\b|[,;\"']|$)))",
    re.IGNORECASE,
)
_DRIVE_PATH_FALLBACK_RE = re.compile(r"[A-Za-z]:\\[^\s\"']+")
_UNIX_HOME_RE = re.compile(
    r"/(?:Users|home)/(?:[^\r\n\"'<>|?*]+?\.pdf\b|[^\s\"']+)",
    re.IGNORECASE,
)
_PDF_FILENAME_RE = re.compile(
    r"(?:[^\s/\\\"']+(?:\s+[^\s/\\\"']+){0,12}\.pdf\b|[^\s/\\\"']+\.pdf\b)",
    re.IGNORECASE,
)
_RESIDUAL_DIR_RE = re.compile(r"(?:^|[\s\"'(<])(?:Library|Personal\s+Library)\\[^\r\n\"']+", re.IGNORECASE)

_PRIVATE_RULE_KEYS = frozenset({"source_books", "evidence_pages"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sanitize_text(text: str) -> tuple[str, int]:
    """Redact absolute paths (including spaces/CJK) and .pdf filenames from free-form text."""
    removed = 0
    out = text
    for pat, repl in (
        (_DRIVE_PATH_RE, "<REDACTED_PATH>"),
        (_DRIVE_PATH_FALLBACK_RE, "<REDACTED_PATH>"),
        (_UNIX_HOME_RE, "<REDACTED_PATH>"),
        (_RESIDUAL_DIR_RE, " <REDACTED_PATH>"),
        (_PDF_FILENAME_RE, "<REDACTED_PDF>"),
    ):
        out, n = pat.subn(repl, out)
        removed += n
    return out, removed


def _sanitize_rule(rule: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Strip book titles, page lists, and paths from a single local rule entry."""
    removed = 0
    clean: dict[str, Any] = {}
    for k, v in rule.items():
        if k in _PRIVATE_RULE_KEYS:
            removed += 1
            continue
        if k in ("note", "warning") and isinstance(v, str):
            sanitized, n = _sanitize_text(v)
            clean[k] = sanitized
            removed += n
        elif k == "raw_examples" and isinstance(v, list):
            # Keep only short abstract tokens (font names / coded glyph IDs), drop prose/paths.
            kept: list[str] = []
            for item in v:
                s = str(item)
                if len(s) <= 48 and not _DRIVE_PATH_RE.search(s) and not _UNIX_HOME_RE.search(s) and ".pdf" not in s.lower():
                    kept.append(s)
                else:
                    removed += 1
            clean[k] = kept
        else:
            clean[k] = v
    return clean, removed


def _extract_custom_genres_from_toml(toml_text: str) -> tuple[str, int]:
    """Extract only [genres.*], [docling.genres.*], [mineru.genres.*], [rules.genre_*] blocks."""
    kept_blocks: list[str] = []
    cur_header = ""
    cur_lines: list[str] = []
    removed = 0

    def _flush() -> None:
        nonlocal removed
        if not cur_header:
            return
        if re.match(
            r"^\[(?:genres\.|docling\.genres\.|mineru\.(?:broken_|scan_)?genres\.|rules\.genre_|sampling\.genre_priority)",
            cur_header.strip(),
        ):
            block, n = _sanitize_text("\n".join(cur_lines).strip())
            removed += n
            kept_blocks.append(block)

    for ln in toml_text.splitlines():
        if ln.strip().startswith("["):
            _flush()
            cur_header = ln.strip()
            cur_lines = [ln]
        elif cur_header:
            cur_lines.append(ln)
    _flush()
    return "\n\n".join(kept_blocks).strip(), removed


def build_contribution_bundle(
    secondary: dict[str, Any] | None,
    *,
    profile_toml_text: str | None = None,
    notes: str = "",
) -> dict[str, Any]:
    """Build a privacy-sanitized JSON contribution bundle for GitHub PR/Issue review."""
    removed_count = 0
    rules_out: dict[str, list[dict[str, Any]]] = {
        LIBRARY_PRECHECK: [],
        LIBRARY_POSTCHECK: [],
    }
    engine = "generic"
    if isinstance(secondary, dict):
        engine = str(secondary.get("engine", "generic"))
        for persp in (LIBRARY_PRECHECK, LIBRARY_POSTCHECK):
            for r in secondary.get(persp) or []:
                if isinstance(r, dict):
                    clean_r, n = _sanitize_rule(r)
                    removed_count += n
                    rules_out[persp].append(clean_r)

    toml_snippet = ""
    if profile_toml_text:
        toml_snippet, n = _extract_custom_genres_from_toml(profile_toml_text)
        removed_count += n

    clean_notes, n = _sanitize_text(notes or "")
    removed_count += n

    return {
        "schema_version": 1,
        "generated_at": _utc_now_iso(),
        "engine": engine,
        "privacy_check": {
            "sanitized": True,
            "redacted_or_dropped_items": removed_count,
            "reminder": "Please verify no copyrighted PDF text, book titles, or local paths remain before opening a GitHub PR/Issue.",
        },
        "rules": rules_out,
        "custom_profile_toml": toml_snippet,
        "notes": clean_notes,
    }


def build_contribution_markdown(bundle: dict[str, Any]) -> str:
    """Render a ready-to-paste GitHub PR/Issue summary from a sanitized bundle."""
    pre = (bundle.get("rules") or {}).get(LIBRARY_PRECHECK) or []
    post = (bundle.get("rules") or {}).get(LIBRARY_POSTCHECK) or []
    lines = [
        "## Community Rule / Profile Contribution (Sanitized)",
        "",
        f"- **Engine**: `{bundle.get('engine', 'generic')}`",
        f"- **Precheck rules (PDF view)**: {len(pre)}",
        f"- **Postcheck rules (Markdown view)**: {len(post)}",
        f"- **Sanitized items removed/redacted**: {(bundle.get('privacy_check') or {}).get('redacted_or_dropped_items', 0)}",
        "",
    ]
    if pre or post:
        lines.append("### Proposed Rules")
        lines.append("")
        lines.append("| Library | Rule ID | Kind | Action | Tier | Pattern |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for persp in (LIBRARY_PRECHECK, LIBRARY_POSTCHECK):
            for r in (bundle.get("rules") or {}).get(persp) or []:
                lines.append(
                    f"| `{persp}` | `{r.get('rule_id', '')}` | `{r.get('kind', '')}` | "
                    f"`{r.get('action_class', '')}` | `{r.get('tier', '')}` | `{r.get('pattern', '')}` |"
                )
        lines.append("")
    if bundle.get("custom_profile_toml"):
        lines.append("### Profile / Genre Snippet")
        lines.append("")
        lines.append("```toml")
        lines.append(str(bundle["custom_profile_toml"]))
        lines.append("```")
        lines.append("")
    if bundle.get("notes"):
        lines.append("### Notes")
        lines.append("")
        lines.append(str(bundle["notes"]))
        lines.append("")
    lines.append(
        "> Reminder: Attach a tiny **synthetic** positive + negative test sample (never copyrighted PDF pages) when submitting."
    )
    return "\n".join(lines).rstrip() + "\n"


def _iter_strings(obj: Any):
    """Yield every raw string value nested inside JSON-like containers."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _iter_strings(v)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            yield from _iter_strings(item)


def check_bundle_privacy_clean(bundle: dict[str, Any]) -> list[str]:
    """Return any residual path/PDF filename leaks detected inside bundle string values."""
    leaks: list[str] = []
    for text in _iter_strings(bundle):
        for pat, label in (
            (_DRIVE_PATH_FALLBACK_RE, "windows_drive_path"),
            (_UNIX_HOME_RE, "unix_home_path"),
            (_RESIDUAL_DIR_RE, "residual_dir_path"),
            (_PDF_FILENAME_RE, "pdf_filename"),
        ):
            for m in pat.findall(text):
                leaks.append(f"{label}:{m.strip()}")
    return leaks


__all__ = [
    "build_contribution_bundle",
    "build_contribution_markdown",
    "check_bundle_privacy_clean",
]
