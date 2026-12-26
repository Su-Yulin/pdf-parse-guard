"""Tests for guided, engine-separated parameter search (Docling & MinerU symmetry)."""
from __future__ import annotations

from pathlib import Path

from pypdf import PdfWriter

from pdf_parse_guard.iteration import init_book_state, record_round
from pdf_parse_guard.search import rank_trials, suggest_next_trial


def _make_pdf(path: Path, pages: int = 20) -> Path:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=595, height=842)
    with path.open("wb") as f:
        w.write(f)
    return path


def _summary(rule_ids: list[str] | None = None, elapsed: float = 5.0) -> dict:
    findings = [
        {"rule_id": rid, "title": rid, "severity": "warn", "message": "err"}
        for rid in (rule_ids or [])
    ]
    return {"pages": [{"page_no": 1, "text_len": 120, "findings": findings}], "elapsed_sec": elapsed}


def test_mineru_search_escalates_tier_then_optimizes_speed(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "m.pdf")
    st = init_book_state(pdf, engine="mineru", layer="native", genre="code_book")
    # Default code_book starts at basic/txt
    assert st["active_preset"]["tier"] == "basic"

    # Warns -> step up basic -> standard
    record_round(st, [_summary(["table_shape"], elapsed=4.0)], mode="explore")
    s1 = suggest_next_trial(st)
    assert s1["action"] == "TRY_PRESET"
    assert s1["candidate_preset"]["tier"] == "standard"

    # Record clean standard -> default action is LOCK_PRESET
    record_round(st, [_summary([], elapsed=10.0)], mode="explore", preset_override=s1["candidate_preset"])
    s_lock = suggest_next_trial(st, optimize_speed=False)
    assert s_lock["action"] == "LOCK_PRESET"
    assert s_lock["candidate_preset"]["tier"] == "standard"

    # Rank prefers 0-warn standard over warning-bearing basic even though basic was faster
    ranked = rank_trials(st["parameter_trials"])
    assert ranked[0]["preset"]["tier"] == "standard"


def test_mineru_native_switches_to_ocr_on_text_layer_defect(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "m2.pdf")
    st = init_book_state(pdf, engine="mineru", layer="native", genre="stem_textbook")
    record_round(st, [_summary(["replacement"])], mode="explore")
    nxt = suggest_next_trial(st)
    assert nxt["action"] == "TRY_PRESET"
    assert nxt["candidate_preset"]["ocr_mode"] == "ocr"


def test_docling_search_symptom_directed_single_variable(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "d.pdf")
    st = init_book_state(pdf, engine="docling", layer="native", genre="general")
    # general defaults: do_table_structure=True, do_formula_enrichment=False, do_code_enrichment=False
    record_round(st, [_summary(["formula_swallows_prose"])], mode="explore")
    nxt = suggest_next_trial(st)
    assert nxt["action"] == "TRY_PRESET"
    assert nxt["candidate_preset"]["do_formula_enrichment"] is True
    assert nxt["candidate_preset"]["do_code_enrichment"] is False

    # If code defect fires next, enable code enrichment only
    record_round(st, [_summary(["code_damage"])], mode="explore", preset_override=nxt["candidate_preset"])
    nxt2 = suggest_next_trial(st)
    assert nxt2["action"] == "TRY_PRESET"
    assert nxt2["candidate_preset"]["do_code_enrichment"] is True


def test_docling_clean_run_lock_and_speed_probe(tmp_path: Path) -> None:
    pdf = _make_pdf(tmp_path / "d2.pdf")
    st = init_book_state(pdf, engine="docling", layer="native", genre="stem_textbook")
    record_round(st, [_summary([], elapsed=8.0)], mode="explore")
    assert suggest_next_trial(st, optimize_speed=False)["action"] == "LOCK_PRESET"
    probe = suggest_next_trial(st, optimize_speed=True)
    assert probe["action"] == "TRY_PRESET"
    assert probe["candidate_preset"]["table_mode"] == "fast"
