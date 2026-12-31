"""Markdown pipe-table structural conservation rules."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .base import ACTION_HARD_BLOCK, ACTION_REVIEW_HINT, INFO, LIBRARY_POSTCHECK, WARN, Finding, Rule, RuleRegistry
from .context import PageContext
from .defects import MD_SEP_ROW_RE, MD_TABLE_ROW_RE

_TABLE_ROW_RE = MD_TABLE_ROW_RE
_SEP_ROW_RE = MD_SEP_ROW_RE


def table_groups(md: str) -> list[list[str]]:
    groups: list[list[str]] = []
    cur: list[str] = []
    for line in md.splitlines():
        if _TABLE_ROW_RE.match(line):
            cur.append(line.strip())
        elif cur:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def table_cells(row: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", row.strip().strip("|"))]


def _rule_table_shape(ctx: PageContext, _params: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    for rows in table_groups(ctx.parsed_md):
        if len(rows) < 2:
            continue
        widths = [len(table_cells(r)) for r in rows if not _SEP_ROW_RE.match(r)]
        if not widths:
            continue
        common = max(set(widths), key=widths.count)
        mismatch = sum(1 for w in widths if w != common)
        if mismatch:
            findings.append(
                Finding("table_shape", "Markdown table column mismatch", WARN, f"{mismatch} row(s) differ from dominant width ({common} columns).")
            )
        header = table_cells(rows[0])
        tail = header[1:] if len(header) >= 3 else header
        if len(header) >= 3 and sum(1 for c in tail if not c) / max(1, len(tail)) >= 0.5:
            findings.append(
                Finding(
                    "table_shape",
                    "Markdown table mostly empty header",
                    WARN,
                    "More than half of header cells are empty (possible column shift).",
                    action_class=ACTION_REVIEW_HINT,
                )
            )
    return findings


def _rule_single_col_table(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    min_rows = int(params.get("min_rows", 3))
    min_avg = float(params.get("min_avg_chars", 35))
    giant_single_min_chars = int(params.get("giant_single_min_chars", 300))
    hits = 0
    ex: list[str] = []
    for rows in table_groups(ctx.parsed_md):
        data = [r for r in rows if not _SEP_ROW_RE.match(r)]
        if not data:
            continue
        cells = [table_cells(r) for r in data]
        if not all(len(c) == 1 for c in cells):
            continue
        total_chars = sum(len(re.sub(r"\s+", "", c[0])) for c in cells)
        avg = total_chars / len(cells)
        if (len(data) >= min_rows and avg >= min_avg) or (len(data) < min_rows and total_chars >= giant_single_min_chars):
            hits += 1
            ex.append(re.sub(r"\s+", " ", cells[0][0])[:80])
    if not hits:
        return []
    return [Finding("single_col_table", "Prose collapsed into single-column table", WARN, f"{hits} single-column long-text Markdown table(s) detected.", ex[:2])]


_PURE_NUM_OR_RANGE_RE = re.compile(r"^[~≈<>±+\-−\s\d.,°%]+$")


def _rule_table_row_duplicate(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    """Flag rows repeating the same substantial non-numeric cell >= 3 times (colspan duplication artifact)."""
    min_repeats = int(params.get("min_repeats", 3))
    min_chars = int(params.get("min_chars", 8))
    hits: list[str] = []
    for rows in table_groups(ctx.parsed_md):
        for r in rows:
            if _SEP_ROW_RE.match(r):
                continue
            cells = [re.sub(r"\s+", " ", c).strip() for c in table_cells(r)]
            if len(cells) < min_repeats:
                continue
            counts = Counter(c for c in cells if c)
            for val, cnt in counts.items():
                if cnt < min_repeats or len(val) < min_chars:
                    continue
                core = re.sub(r"[\s.\-_=*]+", "", val)
                if len(core) < 4 or _PURE_NUM_OR_RANGE_RE.fullmatch(core):
                    continue
                hits.append(f"{cnt}x: {val[:60]}")
                break
    if not hits:
        return []
    return [
        Finding(
            "table_row_duplicate",
            "Repeated substantial cell across table row",
            INFO,
            f"{len(hits)} Markdown table row(s) repeat the same text cell >={min_repeats} times (possible colspan expansion).",
            hits[:3],
            library=LIBRARY_POSTCHECK,
            action_class=ACTION_REVIEW_HINT,
        )
    ]


def register_markdown_table_rules(registry: RuleRegistry) -> None:
    registry.register(Rule("table_shape", "table", WARN, "Check Markdown pipe-table column consistency and empty headers.", _rule_table_shape, layer="table_grid", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK))
    registry.register(Rule("single_col_table", "table", WARN, "Detect long prose collapsed into single-column Markdown tables.", _rule_single_col_table, layer="table_grid", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK))
    registry.register(Rule("table_row_duplicate", "table", INFO, "Detect table rows repeating the same substantial cell >= 3 times (colspan expansion).", _rule_table_row_duplicate, layer="table_grid", library=LIBRARY_POSTCHECK, action_class=ACTION_REVIEW_HINT))
