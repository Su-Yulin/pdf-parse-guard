"""Shared page context dataclass across Docling, MinerU, and generic Markdown QA."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PageContext:
    page_no: int = 1
    lang_profile: str = "en"
    genre: str = "stem_textbook"
    layer: str = "native"
    engine: str = "generic"
    has_pdf: bool = False
    pdf_text: str = ""
    parsed_md: str = ""
    parsed_text: str = ""
    labels: list[str] = field(default_factory=list)
    block_types: list[str] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    html_tables: list[str] = field(default_factory=list)
    images_ok: int = 0
    images_missing: int = 0
    equation_images_expected: int = 0
    equation_images_missing: int = 0
    table_images_expected: int = 0
    table_images_missing: int = 0
    math_fallback: int = 0
    is_landscape: bool = False
    source_is_blank: bool = False
    confidence: dict[str, Any] = field(default_factory=dict)
    font_stats: dict[str, Any] = field(default_factory=dict)
    annot_stats: dict[str, int] = field(default_factory=dict)
    continued_table: bool = False
