"""Tests for Stage 2: per-book cache, two-stage dual-perspective generalization, and state provenance."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdf_parse_guard.cli import main
from pdf_parse_guard.generalize import (
    abstract_font_family,
    apply_first_stage_generalization,
    empty_book_cache,
    empty_secondary_library,
    merge_cache_into_secondary,
)
from pdf_parse_guard.iteration import SCHEMA_VERSION, init_book_state


def test_abstract_font_family_generalizes_math_and_protects_body_fonts() -> None:
    fam, safe = abstract_font_family("/ABCDEF+MathematicalPi-Five")
    assert fam == "MathematicalPi"
    assert safe is True

    fam_mt, safe_mt = abstract_font_family("/XYZABC+MTSYN")
    assert fam_mt == "MTSYN"
    assert safe_mt is True

    for body in ("/ArialMT", "/TimesNewRomanPSMT", "/TimesNewRomanPS-ItalicMT", "/Calibri"):
        fam_b, is_safe = abstract_font_family(body)
        assert is_safe is False, f"{body} -> ({fam_b!r}, {is_safe})"


def test_first_stage_splits_perspectives_verifies_dedups_and_flags_conflicts() -> None:
    cache = empty_book_cache(book_id="book_a", engine="docling")
    issues = [
        {
            "perspective": "pdf",
            "kind": "font_family",
            "raw_value": "/ABCDEF+MathematicalPi-Five",
            "page_no": 3,
            "sample_pdf_fonts": ["/ABCDEF+MathematicalPi-Five"],
        },
        {
            "perspective": "markdown",
            "kind": "glyph_leak",
            "raw_value": "HS11005",
            "page_no": 3,
            "sample_text": "If bn HS11005 0, unique solution.",
        },
        # Duplicate from page 7 -> should dedupe and merge evidence_pages=[3, 7]
        {
            "perspective": "pdf",
            "kind": "font_family",
            "raw_value": "/ABCDEF+MathematicalPi-Five",
            "page_no": 7,
        },
        # Conflict: same glyph leak pattern with different action_class -> keep both & flag conflict
        {
            "perspective": "markdown",
            "kind": "glyph_leak",
            "raw_value": "HS11005",
            "page_no": 9,
            "action_class": "review_hint",
        },
        # Unverified sample -> flagged
        {
            "perspective": "markdown",
            "kind": "glyph_leak",
            "raw_value": "H99999",
            "page_no": 10,
            "sample_text": "Clean text without the glyph.",
        },
    ]

    updated, rep = apply_first_stage_generalization(cache, issues)
    # Original input cache must not be mutated (pure function)
    assert cache["precheck"] == [] and cache["postcheck"] == []

    assert rep["added_count"] == 4
    assert rep["deduped_count"] == 1
    assert rep["unverified_count"] == 1
    assert rep["conflict_count"] == 1
    assert len(updated["precheck"]) == 1
    assert updated["precheck"][0]["evidence_pages"] == [3, 7]
    assert len(updated["postcheck"]) == 3


def test_first_stage_skips_issues_already_covered_by_secondary() -> None:
    sec = empty_secondary_library(engine="docling")
    sec["precheck"].append(
        {
            "rule_id": "cand_font_mathematicalpi",
            "perspective": "precheck",
            "kind": "font_family",
            "pattern": "MathematicalPi",
            "action_class": "hard_page",
            "status": "local_active",
        }
    )
    cache = empty_book_cache(book_id="book_b", engine="docling")
    updated, rep = apply_first_stage_generalization(
        cache,
        [{"perspective": "precheck", "kind": "font_family", "raw_value": "/QQQAAA+MathematicalPi-Six", "page_no": 4}],
        secondary=sec,
    )
    assert rep["skipped_covered_count"] == 1
    assert rep["added_count"] == 0
    assert updated["precheck"] == []


def test_merge_moves_left_subsumes_resolves_conflicts_and_clears_cache() -> None:
    sec = empty_secondary_library(engine="docling")
    sec["precheck"].append(
        {
            "rule_id": "cand_font_mathematicalpi",
            "perspective": "precheck",
            "kind": "font_family",
            "pattern": "MathematicalPi",
            "raw_examples": ["MathematicalPi-One"],
            "evidence_pages": [2],
            "source_books": ["book_old"],
            "hit_books": 1,
            "action_class": "hard_page",
            "status": "local_active",
        }
    )
    sec["postcheck"].append(
        {
            "rule_id": "cand_glyph_hs11005",
            "perspective": "postcheck",
            "kind": "glyph_leak",
            "pattern": r"\bHS11005\b",
            "raw_examples": ["HS11005"],
            "evidence_pages": [5],
            "source_books": ["book_old"],
            "hit_books": 1,
            "action_class": "hard_page",
            "status": "local_active",
        }
    )
    cache = {
        "schema_version": 1,
        "book_id": "book_new",
        "engine": "docling",
        "precheck": [
            {
                "rule_id": "cand_font_mathematicalpi_five",
                "perspective": "precheck",
                "kind": "font_family",
                "pattern": "MathematicalPiFive",
                "raw_examples": ["MathematicalPi-Five"],
                "evidence_pages": [8],
                "action_class": "hard_page",
            }
        ],
        "postcheck": [
            # Pure-PDF rule accidentally placed in postcheck -> moved left to precheck
            {
                "rule_id": "cand_font_techmath",
                "perspective": "postcheck",
                "kind": "font_family",
                "pattern": "TECHMath",
                "raw_examples": ["TECHMath-Mix"],
                "evidence_pages": [1],
                "action_class": "hard_page",
            },
            # Action conflict with existing secondary -> precision-first keeps review_hint
            {
                "rule_id": "cand_glyph_hs11005",
                "perspective": "postcheck",
                "kind": "glyph_leak",
                "pattern": r"\bHS11005\b",
                "raw_examples": ["HS11005"],
                "evidence_pages": [9],
                "action_class": "review_hint",
            },
        ],
    }

    new_sec, cleared, rep = merge_cache_into_secondary(cache, sec, book_id="book_new")
    assert cleared["precheck"] == [] and cleared["postcheck"] == []
    assert rep["cache_cleared"] is True
    assert rep["moved_left_count"] == 1
    assert rep["subsumed_count"] == 1
    assert rep["resolved_conflict_count"] == 1
    assert rep["promoted_count"] == 1

    # Pure-PDF rule landed in precheck
    assert any(r["rule_id"] == "cand_font_techmath" for r in new_sec["precheck"])
    # Existing glyph rule downgraded conservatively to review_hint and tracked 2 source books
    hs = next(r for r in new_sec["postcheck"] if r["rule_id"] == "cand_glyph_hs11005")
    assert hs["action_class"] == "review_hint"
    assert hs["hit_books"] == 2


def test_cli_generalize_first_and_merge_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cache_path = tmp_path / "book_cache.json"
    sec_path = tmp_path / "secondary.json"
    issues_path = tmp_path / "page_issues.json"
    toml_out = tmp_path / "local_rules.toml"
    issues_path.write_text(
        json.dumps(
            {
                "issues": [
                    {"perspective": "pdf", "kind": "font_family", "raw_value": "/ABCDEF+CustomMath-Bold", "page_no": 2},
                    {"perspective": "markdown", "kind": "glyph_leak", "raw_value": "H17039", "page_no": 2},
                ]
            }
        ),
        encoding="utf-8",
    )

    assert (
        main(
            [
                "generalize",
                "first",
                "--cache",
                str(cache_path),
                "--issues",
                str(issues_path),
                "--book-id",
                "demo_book",
                "--engine",
                "docling",
                "--json",
            ]
        )
        == 0
    )
    r1 = json.loads(capsys.readouterr().out)
    assert r1["added_count"] == 2

    assert (
        main(
            [
                "generalize",
                "merge",
                "--cache",
                str(cache_path),
                "--secondary",
                str(sec_path),
                "--book-id",
                "demo_book",
                "--engine",
                "docling",
                "--toml-out",
                str(toml_out),
                "--json",
            ]
        )
        == 0
    )
    r2 = json.loads(capsys.readouterr().out)
    assert r2["promoted_count"] == 2
    assert r2["cache_cleared"] is True

    cache_after = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache_after["precheck"] == [] and cache_after["postcheck"] == []
    sec_after = json.loads(sec_path.read_text(encoding="utf-8"))
    assert len(sec_after["precheck"]) == 1 and len(sec_after["postcheck"]) == 1
    assert "[[local_rules.precheck]]" in toml_out.read_text(encoding="utf-8")


def test_init_book_state_records_guard_provenance(tmp_path: Path) -> None:
    pdf = tmp_path / "mini.pdf"
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with pdf.open("wb") as f:
        w.write(f)
    state = init_book_state(pdf, engine="mineru")
    assert state["schema_version"] == SCHEMA_VERSION
    assert isinstance(state.get("guard_version"), str) and state["guard_version"]
    assert "guard_commit" in state
