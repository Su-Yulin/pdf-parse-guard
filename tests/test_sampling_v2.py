"""Tests for stateful, non-repeating multi-round sampling (exclude, window shift, random slots, --state)."""
from __future__ import annotations

import json
from pathlib import Path

from pypdf import PdfWriter

from pdf_parse_guard.cli import main
from pdf_parse_guard.iteration import init_book_state, save_book_state
from pdf_parse_guard.probe import auto_pick_pages, pick_sample_pages


def _make_blank_pdf(path: Path, pages: int = 80) -> Path:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=595, height=842)
    with path.open("wb") as f:
        w.write(f)
    return path


def test_pick_sample_pages_excludes_seen_and_handles_exhaustion(tmp_path: Path) -> None:
    pdf = _make_blank_pdf(tmp_path / "book.pdf", pages=40)
    r1 = pick_sample_pages(pdf, limit=6, round_num=1)
    p1 = {x["page_no"] for x in r1}
    assert len(p1) == 6
    assert all("source" in x and "primary_category" in x for x in r1)

    r2 = pick_sample_pages(pdf, limit=6, exclude_pages=p1, round_num=2)
    p2 = {x["page_no"] for x in r2}
    assert len(p2) == 6
    assert p1.isdisjoint(p2)

    # Exhausted pool returns empty list gracefully
    r_empty = pick_sample_pages(pdf, limit=6, exclude_pages=range(1, 41), round_num=3)
    assert r_empty == []


def test_random_slots_deterministic_and_respects_exclude(tmp_path: Path) -> None:
    pdf = _make_blank_pdf(tmp_path / "book.pdf", pages=60)
    excluded = {1, 2, 3, 4, 5, 10, 20, 30}
    a = pick_sample_pages(pdf, limit=6, exclude_pages=excluded, round_num=2, random_slots=2, seed=42)
    b = pick_sample_pages(pdf, limit=6, exclude_pages=excluded, round_num=2, random_slots=2, seed=42)
    assert a == b
    assert {x["page_no"] for x in a}.isdisjoint(excluded)
    assert sum(1 for x in a if x["source"] == "random_explore") == 2


def test_auto_pick_pages_excludes_seen(tmp_path: Path) -> None:
    import pypdfium2 as pdfium

    pdf = _make_blank_pdf(tmp_path / "small.pdf", pages=10)
    doc = pdfium.PdfDocument(str(pdf))
    try:
        picked = auto_pick_pages(doc, limit=5, exclude_pages={1, 2, 3, 4, 5})
        assert picked == [6, 7, 8, 9, 10]
    finally:
        doc.close()


def test_cli_sample_with_state_auto_excludes_and_advances_round(tmp_path: Path, capsys) -> None:
    pdf = _make_blank_pdf(tmp_path / "sample_book.pdf", pages=50)
    state_path = tmp_path / "state.json"
    st = init_book_state(pdf, engine="mineru", state_path=state_path)
    st["seen_pages"] = [1, 2, 3, 6, 12, 24]
    st["rounds"] = [{"round_index": 1, "mode": "explore", "effective_warns": 0}]
    save_book_state(st, state_path)

    manifest = tmp_path / "manifest.json"
    rc = main(["sample", str(pdf), "--state", str(state_path), "--max-pages", "5", "-o", str(manifest), "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["round"] == 2
    assert payload["excluded_count"] == 6
    picked = {p["page_no"] for p in payload["pages"]}
    assert picked.isdisjoint({1, 2, 3, 6, 12, 24})
    assert manifest.is_file()
