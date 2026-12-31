"""Regression tests for Stage 1: dual libraries, action classes, shared defects, and check --pdf wiring."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

from pdf_parse_guard.cli import main
from pdf_parse_guard.fallback_crop import should_crop_item
from pdf_parse_guard.rules import (
    ACTION_HARD_BLOCK,
    ACTION_HARD_PAGE,
    ACTION_REVIEW_HINT,
    LIBRARY_POSTCHECK,
    LIBRARY_PRECHECK,
    PageContext,
    build_default_registry,
    derive_page_action,
)


def _eval(ctx: PageContext, engine: str = "generic") -> list:
    return build_default_registry().evaluate(ctx, engine=engine)


def test_all_rules_have_valid_library_and_action_class(capsys: pytest.CaptureFixture[str]) -> None:
    reg = build_default_registry()
    valid_libs = {LIBRARY_PRECHECK, LIBRARY_POSTCHECK}
    valid_actions = {ACTION_HARD_PAGE, ACTION_HARD_BLOCK, ACTION_REVIEW_HINT}
    for rule in reg.list_rules():
        assert rule.library in valid_libs
        assert rule.action_class in valid_actions

    assert main(["rules", "--library", "precheck", "--json"]) == 0
    pre = json.loads(capsys.readouterr().out)
    assert {r["rule_id"] for r in pre} >= {"font_health", "pdf_annotations", "scanned_page"}
    assert all(r["library"] == "precheck" for r in pre)

    assert main(["rules", "--action-class", "hard_block", "--json"]) == 0
    hb = json.loads(capsys.readouterr().out)
    assert {r["rule_id"] for r in hb} >= {"runaway", "html_table_shape", "formula_not_decoded"}


def test_runaway_threshold_is_unified_between_rules_and_fallback_crop() -> None:
    eleven = r"a \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ \\ b"
    five = r"a \\ \\ \\ \\ \\ b"

    assert should_crop_item("formula", eleven, 100, 20, 595, mode="auto") is not None
    assert any(f.rule_id == "runaway" and f.action_class == ACTION_HARD_BLOCK for f in _eval(PageContext(parsed_md=f"$${eleven}$$")))

    assert should_crop_item("formula", five, 100, 20, 595, mode="auto") is None
    assert not any(f.rule_id == "runaway" for f in _eval(PageContext(parsed_md=f"$${five}$$")))


def test_code_damage_distinguishes_hard_entities_from_smart_quotes() -> None:
    smart_md = "```python\n# 数组是“有序”的\nx = 1\n```"
    smart_hits = [f for f in _eval(PageContext(parsed_md=smart_md)) if f.rule_id == "code_damage"]
    assert len(smart_hits) == 1
    assert smart_hits[0].severity == "info"
    assert smart_hits[0].action_class == ACTION_REVIEW_HINT
    assert should_crop_item("code", smart_md, 100, 30, 595, mode="auto") is None

    ent_md = "```python\nif a &lt; b:\n    pass\n```"
    ent_hits = [f for f in _eval(PageContext(parsed_md=ent_md)) if f.rule_id == "code_damage"]
    assert len(ent_hits) == 1
    assert ent_hits[0].severity == "warn"
    assert ent_hits[0].action_class == ACTION_HARD_BLOCK
    assert should_crop_item("code", ent_md, 100, 30, 595, mode="auto") is not None


def test_per_finding_action_class_splits_hard_block_and_review_hint() -> None:
    intertext = "$$a = b \\intertext{then} c = d$$"
    hits_it = [f for f in _eval(PageContext(parsed_md=intertext)) if f.rule_id == "formula_swallows_prose"]
    assert hits_it and hits_it[0].action_class == ACTION_HARD_BLOCK

    overlap = "We move to and from home.\n\n$$x = \\text{to and from}$$"
    hits_ov = [f for f in _eval(PageContext(parsed_md=overlap)) if f.rule_id == "formula_swallows_prose"]
    assert hits_ov and hits_ov[0].action_class == ACTION_REVIEW_HINT

    empty_hdr = "| A |  |  |\n| --- | --- | --- |\n| 1 | 2 | 3 |"
    hits_hdr = [f for f in _eval(PageContext(parsed_md=empty_hdr)) if f.rule_id == "table_shape"]
    assert hits_hdr and hits_hdr[0].action_class == ACTION_REVIEW_HINT

    mismatch = "| A | B |\n| --- | --- |\n| 1 | 2 | 3 |"
    hits_mm = [f for f in _eval(PageContext(parsed_md=mismatch)) if f.rule_id == "table_shape"]
    assert hits_mm and hits_mm[0].action_class == ACTION_HARD_BLOCK

    html_empty_hdr = "<table><tr><td>A</td><td></td><td></td></tr><tr><td>1</td><td>2</td><td>3</td></tr></table>"
    hits_hh = [f for f in _eval(PageContext(parsed_md=html_empty_hdr)) if f.rule_id == "html_table_shape"]
    assert hits_hh and hits_hh[0].action_class == ACTION_REVIEW_HINT


def test_derive_page_action_priority() -> None:
    assert derive_page_action([])["action"] == "pass"
    assert derive_page_action([{"rule_id": "code_damage", "severity": "info", "action_class": "review_hint"}])["action"] == "review_hint"
    assert derive_page_action([{"rule_id": "runaway", "severity": "warn", "action_class": "hard_block"}])["action"] == "crop_block"
    assert (
        derive_page_action(
            [
                {"rule_id": "runaway", "severity": "warn", "action_class": "hard_block"},
                {"rule_id": "replacement", "severity": "warn", "action_class": "hard_page"},
            ]
        )["action"]
        == "ocr_page"
    )


def test_check_pdf_wires_font_stats_annot_stats_and_page_actions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf_path = tmp_path / "risky_font.pdf"
    w = PdfWriter()
    page = w.add_blank_page(width=612, height=792)
    font_obj = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/ABCDEF+MTSYN"),
        }
    )
    annot_obj = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject("/FreeText"),
            NameObject("/Rect"): ArrayObject([NumberObject(10), NumberObject(10), NumberObject(100), NumberObject(40)]),
            NameObject("/Contents"): TextStringObject("margin note"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): w._add_object(font_obj)})}
    )
    page[NameObject("/Annots")] = ArrayObject([w._add_object(annot_obj)])
    with pdf_path.open("wb") as f:
        w.write(f)

    md_path = tmp_path / "out.md"
    md_path.write_text("# Sample\n\nSome parsed text.\n", encoding="utf-8")

    rc = main(["check", str(md_path), "--pdf", str(pdf_path), "--engine", "docling", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    ids = {f["rule_id"] for f in payload["findings"]}
    assert "font_health" in ids
    assert "pdf_annotations" in ids
    assert payload["page_actions"][0]["action"] == "ocr_page"
    assert "font_health" in payload["page_actions"][0]["hard_page_rules"]
