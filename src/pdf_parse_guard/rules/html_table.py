"""HTML <table> structural conservation rule with rowspan/colspan grid expansion."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

from .base import ACTION_HARD_BLOCK, ACTION_REVIEW_HINT, LIBRARY_POSTCHECK, WARN, Finding, Rule, RuleRegistry
from .context import PageContext

HTML_TABLE_RE = re.compile(r"<table\b[^>]*>[\s\S]*?</table>", re.IGNORECASE)


class HtmlTableGridParser(HTMLParser):
    """Expand an HTML <table> into a logical row/column grid accounting for rowspan/colspan."""

    def __init__(self, max_span: int = 50) -> None:
        super().__init__(convert_charrefs=True)
        self.max_span = max_span
        self.rows: list[list[str]] = []
        self.header_rows: list[list[str]] = []
        self.data_rows: list[list[str]] = []
        self.col_count_per_row: list[int] = []
        self.span_overflow = 0
        self.first_row_has_colspan = False
        self._in_row = False
        self._in_cell = False
        self._cell_rowspan = 1
        self._cell_colspan = 1
        self._cell_buf: list[str] = []
        self._pending_spans: dict[int, tuple[int, str]] = {}
        self._row_cells: dict[int, str] = {}
        self._row_is_header: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        ad = {k.lower(): (v or "") for k, v in attrs}
        if t == "tr":
            self._in_row = True
            self._row_cells = {}
            self._row_is_header = []
            for col in list(self._pending_spans):
                rem, txt = self._pending_spans[col]
                self._row_cells[col] = txt
                if rem <= 1:
                    del self._pending_spans[col]
                else:
                    self._pending_spans[col] = (rem - 1, txt)
        elif t in ("td", "th") and self._in_row:
            self._in_cell = True
            self._cell_buf = []
            try:
                self._cell_rowspan = max(1, int(ad.get("rowspan") or 1))
            except ValueError:
                self._cell_rowspan = 1
            try:
                self._cell_colspan = max(1, int(ad.get("colspan") or 1))
            except ValueError:
                self._cell_colspan = 1
            if self._cell_rowspan > self.max_span or self._cell_colspan > self.max_span:
                self.span_overflow += 1
                self._cell_rowspan = min(self._cell_rowspan, self.max_span)
                self._cell_colspan = min(self._cell_colspan, self.max_span)
            if self._cell_colspan >= 2 and not self.rows:
                self.first_row_has_colspan = True
            self._row_is_header.append(t == "th")

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("td", "th") and self._in_cell:
            txt = re.sub(r"\s+", " ", "".join(self._cell_buf)).strip()
            col = 0
            while col in self._row_cells:
                col += 1
            for offset in range(self._cell_colspan):
                c = col + offset
                self._row_cells[c] = txt
                if self._cell_rowspan > 1:
                    self._pending_spans[c] = (self._cell_rowspan - 1, txt)
            self._in_cell = False
        elif t == "tr" and self._in_row:
            if self._row_cells:
                max_col = max(self._row_cells) + 1
                row = [self._row_cells.get(c, "") for c in range(max_col)]
                self.rows.append(row)
                self.col_count_per_row.append(max_col)
                if self._row_is_header and all(self._row_is_header):
                    self.header_rows.append(row)
                else:
                    self.data_rows.append(row)
            self._in_row = False


def _rule_html_table_shape(ctx: PageContext, params: dict[str, Any]) -> list[Finding]:
    max_span = int(params.get("max_span", 50))
    min_rows = int(params.get("single_col_min_rows", 3))
    min_avg = float(params.get("single_col_min_avg_chars", 35))
    tables = ctx.html_tables or HTML_TABLE_RE.findall(ctx.parsed_md)
    if not tables:
        return []
    findings: list[Finding] = []
    for raw in tables:
        parser = HtmlTableGridParser(max_span=max_span)
        try:
            parser.feed(raw)
            parser.close()
        except Exception:
            findings.append(Finding("html_table_shape", "Malformed HTML table", WARN, "HTML table tags could not be parsed cleanly."))
            continue
        if parser.span_overflow:
            findings.append(Finding("html_table_shape", "Runaway rowspan/colspan", WARN, f"{parser.span_overflow} cell(s) exceed max_span={max_span} (degenerate table)."))
        widths = parser.col_count_per_row
        if len(widths) >= 2:
            common = max(set(widths), key=widths.count)
            mismatch = sum(1 for w in widths if w != common)
            if mismatch:
                findings.append(Finding("html_table_shape", "HTML table column mismatch", WARN, f"{mismatch}/{len(widths)} expanded rows differ from dominant width ({common} columns)."))
            if all(w == 1 for w in widths) and len(parser.rows) >= min_rows:
                avg_len = sum(len(re.sub(r"\s+", "", r[0])) for r in parser.rows) / len(parser.rows)
                if avg_len >= min_avg:
                    findings.append(
                        Finding(
                            "single_col_table",
                            "Prose collapsed into single-column HTML table",
                            WARN,
                            f"{len(parser.rows)}-row single-column long-text HTML table detected.",
                            [parser.rows[0][0][:80]],
                        )
                    )
        if parser.rows:
            head = parser.header_rows[0] if parser.header_rows else parser.rows[0]
            # Grouped multi-row table headers often leave leading colspan cells blank above
            # a populated second header/data row (e.g. statistical summary tables).
            is_grouped_header = (
                parser.first_row_has_colspan
                and len(parser.rows) >= 2
                and sum(1 for c in parser.rows[1] if c) / max(1, len(parser.rows[1])) >= 0.5
            )
            tail = head[1:] if len(head) >= 3 else head
            if not is_grouped_header and len(head) >= 3 and sum(1 for c in tail if not c) / max(1, len(tail)) >= 0.5:
                findings.append(
                    Finding(
                        "html_table_shape",
                        "HTML table mostly empty header",
                        WARN,
                        "More than half of header cells are empty.",
                        action_class=ACTION_REVIEW_HINT,
                    )
                )
    return findings


def register_html_table_rules(registry: RuleRegistry) -> None:
    registry.register(Rule("html_table_shape", "table", WARN, "Expand HTML <table> rowspan/colspan grids and detect overflows, mismatches, and single-column collapse.", _rule_html_table_shape, layer="table_grid", library=LIBRARY_POSTCHECK, action_class=ACTION_HARD_BLOCK))
