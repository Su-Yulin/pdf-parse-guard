"""Tests for single-book iteration ledger, explore/regression separation, and circuit breakers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdf_parse_guard.cli import main as cli_main
from pdf_parse_guard.config import load_profile
from pdf_parse_guard.iteration import init_book_state, load_json_file, record_round, resolve_dynamic_targets


def _make_pdf(path: Path, pages: int = 30) -> Path:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=595, height=842)
    with path.open("wb") as f:
        w.write(f)
    return path


def _summary(page_no: int, rule_ids: list[str] | None = None, elapsed: float = 1.0) -> dict:
    findings = [
        {"rule_id": rid, "title": rid, "severity": "warn", "message": "err"}
        for rid in (rule_ids or [])
    ]
    return {
        "pages": [{"page_no": page_no, "text_len": 100, "findings": findings}],
        "elapsed_sec": elapsed,
    }


def test_converges_only_after_consecutive_ok_and_min_coverage(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "book.pdf", pages=40)
    bank = tmp_path / "mineru_bank.json"
    st = init_book_state(pdf, engine="mineru")
    st["config_snapshot"]["min_coverage_pages"] = 4
    st["config_snapshot"]["min_coverage_ratio"] = 0.1
    st["config_snapshot"]["consecutive_ok_rounds"] = 2

    # Round 1: clean, only 2 pages (< 4 required) -> CONTINUE
    record_round(st, [_summary(1), _summary(2)], mode="explore", bank_path=bank)
    assert st["status"] == "CONTINUE"
    assert not bank.exists()

    # Round 2: clean, now 4 pages and 2 consecutive clean rounds -> CONVERGED
    record_round(st, [_summary(3), _summary(4)], mode="explore", bank_path=bank)
    assert st["status"] == "CONVERGED"
    assert st["stop_reason"] == "consecutive_ok_and_min_coverage"
    assert bank.is_file()
    bank_data = load_json_file(bank)
    assert bank_data["engine"] == "mineru"
    assert "book" in bank_data["books"]


def test_regression_bank_refuses_mixing_engines(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "b.pdf", pages=10)
    bank = tmp_path / "bank.json"
    s1 = init_book_state(pdf, engine="docling")
    s1["config_snapshot"]["min_coverage_pages"] = 2
    s1["config_snapshot"]["consecutive_ok_rounds"] = 1
    record_round(s1, [_summary(1), _summary(2)], mode="explore", bank_path=bank)
    assert s1["status"] == "CONVERGED"

    s2 = init_book_state(pdf, engine="mineru")
    s2["config_snapshot"]["min_coverage_pages"] = 2
    s2["config_snapshot"]["consecutive_ok_rounds"] = 1
    with pytest.raises(ValueError, match="engine mismatch"):
        record_round(s2, [_summary(1), _summary(2)], mode="explore", bank_path=bank)


def test_regression_failure_resets_streak_and_does_not_inflate_seen(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "book.pdf", pages=40)
    st = init_book_state(pdf, engine="docling")
    st["config_snapshot"]["min_coverage_pages"] = 2
    st["config_snapshot"]["consecutive_ok_rounds"] = 2

    record_round(st, [_summary(1, ["table_shape"])], mode="explore")
    assert st["seen_pages"] == [1]
    assert st["regression_pages"] == [1]

    record_round(st, [_summary(2), _summary(3)], mode="explore")
    assert st["status"] == "CONTINUE"

    # Regression check on page 1 still fails -> must NOT inflate seen_pages and resets streak
    record_round(st, [_summary(1, ["table_shape"])], mode="regression")
    assert st["seen_pages"] == [1, 2, 3]
    assert st["last_event"] == "REGRESSION_FAILED"
    assert st["status"] == "CONTINUE"

    # One clean explore round is not enough (streak reset)
    record_round(st, [_summary(4)], mode="explore")
    assert st["status"] == "CONTINUE"

    # Second clean explore round converges
    record_round(st, [_summary(5)], mode="explore")
    assert st["status"] == "CONVERGED"


def test_circuit_breakers_max_rounds_stagnation_and_exhausted(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "book.pdf", pages=20)

    # Stagnation breaker
    st_stag = init_book_state(pdf, engine="mineru")
    st_stag["config_snapshot"]["stagnation_rounds"] = 1  # trips on 2 non-decreasing bad rounds
    st_stag["config_snapshot"]["max_rounds"] = 10
    record_round(st_stag, [_summary(1, ["replacement"])], mode="explore")
    assert st_stag["status"] == "CONTINUE"
    record_round(st_stag, [_summary(2, ["replacement"])], mode="explore")
    assert st_stag["status"] == "TRIPPED"
    assert st_stag["stop_reason"] == "stagnation_detected"
    assert len(st_stag["residual_issues"]) == 1

    # Max rounds breaker
    st_max = init_book_state(pdf, engine="docling")
    st_max["config_snapshot"]["max_rounds"] = 2
    st_max["config_snapshot"]["min_coverage_pages"] = 10
    record_round(st_max, [_summary(1)], mode="explore")
    record_round(st_max, [_summary(2)], mode="explore")
    assert st_max["status"] == "TRIPPED"
    assert st_max["stop_reason"] == "max_rounds_reached"

    # Pool exhausted breaker
    small_pdf = _make_pdf(tmp_path / "tiny.pdf", pages=2)
    st_ex = init_book_state(small_pdf, engine="mineru")
    st_ex["config_snapshot"]["consecutive_ok_rounds"] = 3
    record_round(st_ex, [_summary(1), _summary(2)], mode="explore")
    assert st_ex["status"] == "TRIPPED"
    assert st_ex["stop_reason"] == "pool_exhausted"


def test_batch_collapsed_summary_updates_category_stats(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "book.pdf", pages=40)
    st = init_book_state(pdf, engine="docling")
    manifest = {
        "pages": [
            {"page_no": 5, "primary_category": "formula", "reasons": ["genre_priority:stem_textbook:formula"]},
            {"page_no": 12, "primary_category": "table", "reasons": ["genre_priority:stem_textbook:table"]},
        ]
    }
    record_round(st, [_summary(1, ["formula_swallows_prose"])], sample_manifest=manifest, mode="explore")
    assert st["rounds"][-1]["attribution"] == "batch_collapsed"
    assert st["seen_pages"] == [5, 12]
    assert st["category_stats"]["formula"] == {"sampled": 1, "warn_hits": 1}
    assert st["category_stats"]["table"] == {"sampled": 1, "warn_hits": 1}


def test_iteration_modes_presets_override_and_invalid(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "modes.pdf", pages=100)

    st_bal = init_book_state(pdf, engine="mineru")
    assert st_bal["config_snapshot"]["mode"] == "balanced"
    assert st_bal["config_snapshot"]["batch_size"] == 4
    assert st_bal["config_snapshot"]["consecutive_ok_rounds"] == 2
    assert st_bal["config_snapshot"]["min_coverage_pages"] == 12
    assert st_bal["config_snapshot"]["max_rounds"] == 6

    st_light = init_book_state(pdf, engine="mineru", mode="light")
    assert st_light["config_snapshot"]["mode"] == "light"
    assert st_light["config_snapshot"]["batch_size"] == 4
    assert st_light["config_snapshot"]["consecutive_ok_rounds"] == 2
    assert st_light["config_snapshot"]["min_coverage_pages"] == 8
    assert st_light["config_snapshot"]["max_rounds"] == 5
    # Light requires K=2 clean rounds (never signs off in 1 round)
    record_round(st_light, [_summary(1), _summary(2), _summary(3), _summary(4)], mode="explore")
    assert st_light["status"] == "CONTINUE"
    record_round(st_light, [_summary(5), _summary(6), _summary(7), _summary(8)], mode="explore")
    assert st_light["status"] == "CONVERGED"

    st_thorough = init_book_state(pdf, engine="docling", mode="thorough")
    assert st_thorough["config_snapshot"]["mode"] == "thorough"
    assert st_thorough["config_snapshot"]["batch_size"] == 6
    assert st_thorough["config_snapshot"]["random_slots"] == 2
    assert st_thorough["config_snapshot"]["consecutive_ok_rounds"] == 3
    assert st_thorough["config_snapshot"]["min_coverage_pages"] == 20
    assert st_thorough["config_snapshot"]["min_coverage_ratio"] == 0.08
    assert st_thorough["config_snapshot"]["max_rounds"] == 10
    assert st_thorough["config_snapshot"]["stagnation_rounds"] == 3

    # User TOML flat override wins on top of mode
    cfg = tmp_path / "override.toml"
    cfg.write_text('[iteration]\nmode = "light"\nmax_rounds = 4\n', encoding="utf-8")
    gp = load_profile(cfg)
    assert gp.iteration["mode"] == "light"
    assert gp.iteration["consecutive_ok_rounds"] == 2
    assert gp.iteration["max_rounds"] == 4

    # Removed 'fast' and unknown modes are rejected
    with pytest.raises(ValueError, match="Unknown iteration mode"):
        init_book_state(pdf, engine="mineru", mode="fast")

    # CLI --mode wiring
    state_out = tmp_path / "light_state.json"
    rc = cli_main(["iterate", "init", str(pdf), "--engine", "docling", "--mode", "light", "--state", str(state_out)])
    assert rc == 0
    saved = load_json_file(state_out)
    assert saved["config_snapshot"]["mode"] == "light"
    assert saved["config_snapshot"]["max_rounds"] == 5


def test_dynamic_targets_for_extreme_large_and_small_pdfs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 1. Pure target math across sizes
    bal_cfg = load_profile().resolve_iteration(mode="balanced")
    huge = resolve_dynamic_targets(1283, bal_cfg)
    assert huge["raw_required_coverage"] == 65
    assert huge["coverage_budget"] == 24
    assert huge["required_coverage"] == 24
    assert huge["coverage_capped"] is True
    assert huge["effective_coverage_ratio"] == round(24 / 1283, 4)

    thorough_cfg = load_profile().resolve_iteration(mode="thorough")
    huge_t = resolve_dynamic_targets(1283, thorough_cfg)
    assert huge_t["raw_required_coverage"] == 103
    assert huge_t["required_coverage"] == 60
    assert huge_t["coverage_capped"] is True

    norm = resolve_dynamic_targets(100, bal_cfg)
    assert norm["required_coverage"] == 12
    assert norm["coverage_capped"] is False
    assert norm["is_small_pdf"] is False

    zero = resolve_dynamic_targets(0, bal_cfg)
    assert zero["required_coverage"] == 0
    assert zero["coverage_capped"] is False

    # 2. Huge PDF (1283pp) actually converges in balanced mode at budget cap instead of deadlocking
    huge_pdf = _make_pdf(tmp_path / "huge.pdf", pages=10)
    st_huge = init_book_state(huge_pdf, engine="mineru", mode="balanced")
    st_huge["total_pages"] = 1283
    p = 1
    for _ in range(6):
        record_round(st_huge, [_summary(p + i) for i in range(4)], mode="explore")
        p += 4
    assert st_huge["status"] == "CONVERGED"
    assert st_huge["stop_reason"] == "consecutive_ok_and_budget_capped_coverage"
    assert st_huge["progress"]["coverage_capped"] is True
    assert st_huge["progress"]["raw_required_coverage"] == 65
    assert st_huge["progress"]["required_coverage"] == 24

    # 3. Tiny PDF (2pp): 1 spotless full round converges (no false pool_exhausted)
    tiny_pdf = _make_pdf(tmp_path / "tiny_clean.pdf", pages=2)
    st_tiny = init_book_state(tiny_pdf, engine="docling", mode="thorough")
    record_round(st_tiny, [_summary(1), _summary(2)], mode="explore")
    assert st_tiny["status"] == "CONVERGED"
    assert st_tiny["stop_reason"] == "full_pdf_covered_clean"
    assert st_tiny["progress"]["is_small_pdf"] is True
    assert st_tiny["progress"]["effective_batch_size"] == 2

    # Tiny PDF (2pp) WITH a real defect still trips pool_exhausted honestly
    st_tiny_bad = init_book_state(tiny_pdf, engine="docling", mode="balanced")
    record_round(st_tiny_bad, [_summary(1, ["replacement"]), _summary(2)], mode="explore")
    assert st_tiny_bad["status"] == "TRIPPED"
    assert st_tiny_bad["stop_reason"] == "pool_exhausted"

    # 4. CLI prints dynamic target notice for small PDF
    state_out = tmp_path / "tiny_state.json"
    assert cli_main(["loop", "init", str(tiny_pdf), "--engine", "mineru", "--mode", "balanced", "--state", str(state_out)]) == 0
    out_init = capsys.readouterr().out
    assert "dynamic_targets: required_coverage=2/2" in out_init
    assert "100% small PDF" in out_init

    # 5. CLI prints budget-capped suffix for huge PDF status
    st_huge_path = tmp_path / "huge_state.json"
    st_huge_path.write_text(json.dumps(st_huge), encoding="utf-8")
    assert cli_main(["loop", "status", "--state", str(st_huge_path), "--ui-lang", "zh"]) == 0
    out_stat = capsys.readouterr().out
    assert "预算封顶，原目标 65" in out_stat
