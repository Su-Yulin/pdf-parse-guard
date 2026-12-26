"""Tests for hierarchical material taxonomy (extends inheritance, overrides, validation, detection)."""
from __future__ import annotations

from pathlib import Path

import pytest

from pdf_parse_guard.config import load_profile, write_profile_template
from pdf_parse_guard.probe import resolve_docling_preset, resolve_mineru_preset
from pdf_parse_guard.rules.base import Finding, Rule, RuleRegistry, build_default_registry
from pdf_parse_guard.rules.context import PageContext
from pdf_parse_guard.taxonomy import detect_genre_from_taxonomy, genre_lineage, validate_taxonomy


def test_child_genre_inherits_docling_and_mineru_presets(tmp_path: Path) -> None:
    cfg = tmp_path / "custom.toml"
    write_profile_template(cfg)
    extra = """
[genres.slides_de]
extends = "slides"
langs = ["de"]
description = "German lecture slides"

[mineru.genres.slides_de]
tier = "advanced"

[docling.genres.slides_de]
do_code_enrichment = true
"""
    cfg.write_text(cfg.read_text(encoding="utf-8") + extra, encoding="utf-8")
    gp = load_profile(cfg)

    assert gp.genre_lineage("slides_de") == ["slides", "slides_de"]
    assert "slides_de" in gp.known_genres()

    # MinerU child overrides tier, inherits disable_image_analysis=false
    mp = resolve_mineru_preset({"lang": "de", "layer": "native", "genre": "slides_de"}, gp)
    assert mp["tier"] == "advanced"
    assert mp["disable_image_analysis"] is False

    # Docling child overrides do_code_enrichment, inherits table/formula=True from slides
    dp = resolve_docling_preset({"lang": "de", "layer": "native", "genre": "slides_de"}, gp)
    assert dp["do_table_structure"] is True
    assert dp["do_formula_enrichment"] is True
    assert dp["do_code_enrichment"] is True

    # Sampling priority falls back to parent `slides`
    assert gp.sampling_priority_for("slides_de") == gp.sampling_priority_for("slides")


def test_taxonomy_validation_rejects_cycles_and_unknown_parent() -> None:
    with pytest.raises(ValueError, match="unknown parent"):
        validate_taxonomy({"child": {"extends": "missing_parent"}})

    with pytest.raises(ValueError, match="Circular"):
        validate_taxonomy({"a": {"extends": "b"}, "b": {"extends": "a"}})

    with pytest.raises(ValueError, match="Circular"):
        validate_taxonomy({"self": {"extends": "self"}})


def test_detect_genre_matches_child_before_builtin_default() -> None:
    genres = {
        "slides": {"filename_keywords": ["slides"], "prefer_landscape": True},
        "slides_de": {"extends": "slides", "langs": ["de"]},
        "dictionary": {"filename_keywords": ["dictionary"]},
        "eng_handbook": {"filename_keywords": ["handbook"]},
        "code_book": {"filename_keywords": ["python"]},
        "stem_textbook": {"filename_keywords": []},
        "general": {"filename_keywords": []},
    }
    assert detect_genre_from_taxonomy("lecture_slides.pdf", "de", True, genres) == "slides_de"
    assert detect_genre_from_taxonomy("lecture_slides.pdf", "en", True, genres) == "slides"
    assert detect_genre_from_taxonomy("intro_python.pdf", "en", False, genres) == "code_book"
    assert detect_genre_from_taxonomy("math_book.pdf", "en", False, genres) == "stem_textbook"
    assert genre_lineage(genres, "slides_de") == ["slides", "slides_de"]


def test_rule_genre_inheritance_and_override(tmp_path: Path) -> None:
    cfg = tmp_path / "rules.toml"
    write_profile_template(cfg)
    cfg.write_text(
        cfg.read_text(encoding="utf-8")
        + """
[genres.dictionary_de]
extends = "dictionary"

[rules.genre_disabled]
dictionary = ["heading_letter_spacing"]

[rules.genre_enabled]
dictionary_de = ["heading_letter_spacing"]
""",
        encoding="utf-8",
    )
    gp = load_profile(cfg)
    reg = build_default_registry()

    ctx_parent = PageContext(genre="dictionary", engine="mineru", parsed_md="# E XAMP L E\n")
    ctx_child = PageContext(genre="dictionary_de", engine="mineru", parsed_md="# E XAMP L E\n")

    parent_ids = {f.rule_id for f in reg.evaluate(ctx_parent, engine="mineru", profile=gp)}
    child_ids = {f.rule_id for f in reg.evaluate(ctx_child, engine="mineru", profile=gp)}
    assert "heading_letter_spacing" not in parent_ids
    assert "heading_letter_spacing" in child_ids


def test_deprecated_rule_skipped_and_genre_scoped_rule_inherited(tmp_path: Path) -> None:
    cfg = tmp_path / "dict_child.toml"
    write_profile_template(cfg)
    cfg.write_text(
        cfg.read_text(encoding="utf-8") + '\n[genres.dict_child]\nextends = "dictionary"\n',
        encoding="utf-8",
    )
    gp = load_profile(cfg)
    reg = RuleRegistry()
    reg.register(
        Rule(
            "dict_only",
            "prose",
            "warn",
            "Dict only rule",
            lambda ctx, p: [Finding("dict_only", "t", "warn", "hit")],
            genres=("dictionary",),
        )
    )
    reg.register(
        Rule(
            "old_rule",
            "prose",
            "warn",
            "Deprecated",
            lambda ctx, p: [Finding("old_rule", "t", "warn", "hit")],
            status="deprecated",
        )
    )
    assert {f.rule_id for f in reg.evaluate(PageContext(genre="dict_child"), profile=gp)} == {"dict_only"}
    assert reg.evaluate(PageContext(genre="code_book"), profile=gp) == []
