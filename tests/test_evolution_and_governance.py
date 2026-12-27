"""Tests for sampling priority feedback, taxonomy split/merge detection, and on-demand governance."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pdf_parse_guard.config import bundled_profiles_dir, load_profile, write_profile_template
from pdf_parse_guard.evolution import (
    analyze_governance,
    detect_taxonomy_evolution,
    suggest_sampling_priorities,
    write_priority_updates,
)
from pdf_parse_guard.rules.base import Finding, Rule, RuleRegistry

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


def test_priority_feedback_reranks_and_writes_user_toml_only(tmp_path: Path) -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "b1",
            "engine": "mineru",
            "lang": "de",
            "genre": "eng_handbook",
            "category_stats": {
                "formula": {"sampled": 4, "warn_hits": 4},
                "toc": {"sampled": 4, "warn_hits": 0},
                "table": {"sampled": 4, "warn_hits": 2},
            },
        }
    ]
    res = suggest_sampling_priorities(states, gp, min_samples=2)
    suggested = res["genres"]["eng_handbook"]["suggested"]
    assert suggested[:3] == ["formula", "table", "toc"]

    # Positive: safe write to user TOML keeps valid syntax
    user_cfg = tmp_path / "my.toml"
    write_profile_template(user_cfg)
    write_priority_updates(user_cfg, res["updates"])
    reloaded = load_profile(user_cfg)
    assert reloaded.sampling_priority_for("eng_handbook")[:3] == ["formula", "table", "toc"]

    # Negative: refuse to mutate bundled default quality_first.toml
    bundled = bundled_profiles_dir() / "quality_first.toml"
    with pytest.raises(PermissionError, match="bundled default profile"):
        write_priority_updates(bundled, res["updates"])


def test_priority_feedback_does_not_reorder_on_zero_hits() -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "clean_hb",
            "engine": "mineru",
            "lang": "en",
            "genre": "eng_handbook",
            "category_stats": {
                "formula": {"sampled": 3, "warn_hits": 0},
                "text": {"sampled": 3, "warn_hits": 0},
            },
        }
    ]
    res = suggest_sampling_priorities(states, gp, min_samples=1)
    assert res["genres"]["eng_handbook"]["changed"] is False
    assert res["genres"]["eng_handbook"]["suggested"] == gp.sampling_priority_for("eng_handbook")
    assert res["updates"] == {}


def test_priority_feedback_excludes_all_and_regression_pseudo_slots() -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "small_book",
            "engine": "mineru",
            "lang": "en",
            "genre": "code_book",
            "category_stats": {
                "all": {"sampled": 6, "warn_hits": 2},
                "regression": {"sampled": 3, "warn_hits": 1},
            },
        }
    ]
    res = suggest_sampling_priorities(states, gp, min_samples=2)
    suggested = res["genres"]["code_book"]["suggested"]
    assert "all" not in suggested
    assert "regression" not in suggested
    assert res["genres"]["code_book"]["changed"] is False
    assert res["genres"]["code_book"]["stats"]["all"]["sampled"] == 6
    assert res["genres"]["code_book"]["stats"]["regression"]["sampled"] == 3


def test_taxonomy_split_detected_on_preset_conflict_and_valid_toml_patch() -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "deck_de_1",
            "engine": "mineru",
            "lang": "de",
            "genre": "slides",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "advanced", "disable_image_analysis": False},
            "parameter_trials": [{"signature": "mineru(tier=advanced,ocr=txt,noimg=False)", "regression_warns": 0, "explore_warns": 0, "elapsed_sec": 12.0}],
        },
        {
            "schema_version": 2,
            "book_id": "deck_en_1",
            "engine": "mineru",
            "lang": "en",
            "genre": "slides",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "standard", "disable_image_analysis": False},
            "parameter_trials": [{"signature": "mineru(tier=standard,ocr=txt,noimg=False)", "regression_warns": 0, "explore_warns": 0, "elapsed_sec": 8.0}],
        },
    ]
    evo = detect_taxonomy_evolution(states, gp)
    assert len(evo["split_proposals"]) == 1
    sp = evo["split_proposals"][0]
    assert sp["signal"] == "preset_conflict"
    assert sp["split_axis"] == "lang"
    parsed = tomllib.loads(sp["toml_patch"])
    assert parsed["genres"]["slides_de"]["extends"] == "slides"
    assert parsed["genres"]["slides_en"]["extends"] == "slides"


def test_taxonomy_no_spurious_split_when_books_agree() -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "b1",
            "engine": "mineru",
            "lang": "de",
            "genre": "slides",
            "layer": "native",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "standard"},
            "parameter_trials": [{"signature": "mineru(tier=standard,ocr=txt,noimg=False)", "regression_warns": 0, "explore_warns": 0}],
        },
        {
            "schema_version": 2,
            "book_id": "b2",
            "engine": "mineru",
            "lang": "en",
            "genre": "slides",
            "layer": "native",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "standard"},
            "parameter_trials": [{"signature": "mineru(tier=standard,ocr=txt,noimg=False)", "regression_warns": 0, "explore_warns": 0}],
        },
    ]
    evo = detect_taxonomy_evolution(states, gp)
    assert evo["split_proposals"] == []


def test_taxonomy_no_false_preset_conflict_across_layers() -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "handbook_native",
            "engine": "mineru",
            "lang": "en",
            "layer": "native",
            "genre": "eng_handbook",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "advanced", "ocr_mode": "txt", "disable_image_analysis": False},
            "parameter_trials": [{"signature": "mineru(tier=advanced,ocr=txt,noimg=False)", "regression_warns": 0, "explore_warns": 0}],
        },
        {
            "schema_version": 2,
            "book_id": "handbook_broken",
            "engine": "mineru",
            "lang": "en",
            "layer": "broken",
            "genre": "eng_handbook",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "advanced", "ocr_mode": "ocr", "disable_image_analysis": False},
            "parameter_trials": [{"signature": "mineru(tier=advanced,ocr=ocr,noimg=False)", "regression_warns": 0, "explore_warns": 0}],
        },
    ]
    evo = detect_taxonomy_evolution(states, gp)
    assert evo["split_proposals"] == []


def test_taxonomy_preset_conflict_within_same_layer_includes_layer() -> None:
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "dict_a",
            "engine": "mineru",
            "lang": "en",
            "layer": "broken",
            "genre": "dictionary",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "standard", "ocr_mode": "ocr", "disable_image_analysis": False},
            "parameter_trials": [{"signature": "mineru(tier=standard,ocr=ocr,noimg=False)", "regression_warns": 0, "explore_warns": 0}],
        },
        {
            "schema_version": 2,
            "book_id": "dict_b",
            "engine": "mineru",
            "lang": "de",
            "layer": "broken",
            "genre": "dictionary",
            "status": "CONVERGED",
            "active_preset": {"engine": "mineru", "tier": "advanced", "ocr_mode": "ocr", "disable_image_analysis": False},
            "parameter_trials": [{"signature": "mineru(tier=advanced,ocr=ocr,noimg=False)", "regression_warns": 0, "explore_warns": 0}],
        },
    ]
    evo = detect_taxonomy_evolution(states, gp)
    assert len(evo["split_proposals"]) == 1
    sp = evo["split_proposals"][0]
    assert sp["signal"] == "preset_conflict"
    assert sp["layer"] == "broken"
    assert sp["split_axis"] == "lang"


def test_taxonomy_merge_detected_for_identical_siblings(tmp_path: Path) -> None:
    cfg = tmp_path / "sib.toml"
    write_profile_template(cfg)
    cfg.write_text(
        cfg.read_text(encoding="utf-8")
        + '\n[genres.slides_a]\nextends = "slides"\n\n[genres.slides_b]\nextends = "slides"\n',
        encoding="utf-8",
    )
    gp = load_profile(cfg)
    states = [
        {
            "schema_version": 2,
            "book_id": "a1",
            "engine": "docling",
            "lang": "en",
            "genre": "slides_a",
            "status": "CONVERGED",
            "parameter_trials": [{"signature": "docling(ocr=False)", "regression_warns": 0, "explore_warns": 0}],
        },
        {
            "schema_version": 2,
            "book_id": "b1",
            "engine": "docling",
            "lang": "en",
            "genre": "slides_b",
            "status": "CONVERGED",
            "parameter_trials": [{"signature": "docling(ocr=False)", "regression_warns": 0, "explore_warns": 0}],
        },
    ]
    evo = detect_taxonomy_evolution(states, gp)
    assert len(evo["merge_proposals"]) == 1
    assert evo["merge_proposals"][0]["parent_genre"] == "slides"


def test_governance_soft_threshold_and_on_demand_now(tmp_path: Path) -> None:
    reg = RuleRegistry()
    reg.register(
        Rule(
            "cand_1",
            "prose",
            "warn",
            "Candidate 1",
            lambda c, p: [Finding("cand_1", "t", "warn", "m")],
            layer="encoding",
            status="candidate",
        )
    )
    gp = load_profile()
    # Count 1 < soft threshold 3 -> not triggered automatically
    res_auto = analyze_governance(reg, gp, force_now=False)
    assert res_auto["consolidation_triggered"] is False
    assert res_auto["trigger_mode"] == "none"

    # Manual --now always triggers regardless of count
    res_now = analyze_governance(reg, gp, force_now=True)
    assert res_now["consolidation_triggered"] is True
    assert res_now["trigger_mode"] == "manual_now"

    # Local ledger pushes count over threshold
    ledger = tmp_path / "ledger.json"
    ledger.write_text(
        json.dumps(
            {
                "candidate_rules": [
                    {"rule_id": "cand_2", "layer": "encoding", "genres": ["slides"]},
                    {"rule_id": "cand_3", "layer": "encoding", "genres": ["slides"]},
                ]
            }
        ),
        encoding="utf-8",
    )
    res_thr = analyze_governance(reg, gp, local_ledger_path=ledger, force_now=False)
    assert res_thr["consolidation_triggered"] is True
    assert res_thr["trigger_mode"] == "soft_threshold"


def test_governance_flags_universally_high_fp_active_rules() -> None:
    reg = RuleRegistry()
    reg.register(
        Rule(
            "noisy_rule",
            "prose",
            "warn",
            "Active noisy rule",
            lambda c, p: [],
            layer="ocr",
            status="active",
        )
    )
    gp = load_profile()
    states = [
        {
            "schema_version": 2,
            "book_id": "b1",
            "engine": "mineru",
            "genre": "stem_textbook",
            "status": "TRIPPED",
            "rule_stats": {
                "noisy_rule": {"hits": 2, "false_positives": 2},
                "clean_rule": {"hits": 4, "false_positives": 0},
                "tiny_rule": {"hits": 2, "false_positives": 2},
            },
        },
        {
            "schema_version": 2,
            "book_id": "b2",
            "engine": "docling",
            "genre": "stem_textbook",
            "status": "TRIPPED",
            "rule_stats": {
                "noisy_rule": {"hits": 2, "false_positives": 1},
            },
        },
    ]
    res = analyze_governance(reg, gp, states=states, force_now=False)
    # noisy_rule has 3/4 = 75% FP (>= 3 hits, >= 0.5 FP) across books with no low-FP conflict
    assert res["conflicting_rules"] == []
    assert len(res["high_fp_rules"]) == 1
    item = res["high_fp_rules"][0]
    assert item["rule_id"] == "noisy_rule"
    assert item["hits"] == 4
    assert item["false_positives"] == 3
    assert item["fp_rate"] == 0.75
    assert any("Stop adding word/suffix blacklist patches" in item["recommendation"] for _ in [0])
    assert any("universally high FP rate" in msg for msg in res["advisory_actions"])
