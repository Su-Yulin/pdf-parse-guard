"""pdf-parse-guard: Preflight font probe, invariant QA rules, and element-level crop fallback."""

from .config import GuardProfile, load_profile
from .probe import (
    detect_pdf_profile,
    export_sample_pdf,
    pick_sample_pages,
    probe_pdf_page_meta,
    resolve_docling_preset,
    resolve_mineru_preset,
)
from .rules.base import Finding, Rule, RuleRegistry, build_default_registry
from .rules.context import PageContext

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "Finding",
    "GuardProfile",
    "PageContext",
    "Rule",
    "RuleRegistry",
    "build_default_registry",
    "detect_pdf_profile",
    "export_sample_pdf",
    "load_profile",
    "pick_sample_pages",
    "probe_pdf_page_meta",
    "resolve_docling_preset",
    "resolve_mineru_preset",
]
