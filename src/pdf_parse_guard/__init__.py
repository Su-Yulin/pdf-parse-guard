"""pdf-parse-guard: Preflight font probe, invariant QA rules, adaptive iteration, and crop fallback."""

from .config import GuardProfile, apply_toml_patch_to_user_file, load_profile
from .evolution import (
    analyze_governance,
    detect_taxonomy_evolution,
    load_workspace_states,
    suggest_sampling_priorities,
)
from .iteration import (
    evaluate_book_state,
    init_book_state,
    load_book_state,
    record_round,
    save_book_state,
)
from .probe import (
    aggregate_pdf_page_meta,
    detect_pdf_profile,
    export_sample_pdf,
    pick_sample_pages,
    probe_pdf_page_meta,
    resolve_docling_preset,
    resolve_mineru_preset,
)
from .rules.base import Finding, Rule, RuleRegistry, build_default_registry
from .rules.context import PageContext
from .search import rank_trials, suggest_next_trial
from .taxonomy import (
    detect_genre_from_taxonomy,
    genre_lineage,
    resolve_genre_spec,
    resolve_inherited_section,
    validate_taxonomy,
)

__version__ = "0.3.0"

__all__ = [
    "__version__",
    "Finding",
    "GuardProfile",
    "PageContext",
    "Rule",
    "RuleRegistry",
    "aggregate_pdf_page_meta",
    "analyze_governance",
    "apply_toml_patch_to_user_file",
    "build_default_registry",
    "detect_genre_from_taxonomy",
    "detect_pdf_profile",
    "detect_taxonomy_evolution",
    "evaluate_book_state",
    "export_sample_pdf",
    "genre_lineage",
    "init_book_state",
    "load_book_state",
    "load_profile",
    "load_workspace_states",
    "pick_sample_pages",
    "probe_pdf_page_meta",
    "rank_trials",
    "record_round",
    "resolve_docling_preset",
    "resolve_genre_spec",
    "resolve_inherited_section",
    "resolve_mineru_preset",
    "save_book_state",
    "suggest_next_trial",
    "suggest_sampling_priorities",
    "validate_taxonomy",
]
