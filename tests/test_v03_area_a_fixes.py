"""Regression tests for v0.3.0 Area A fixes found during real local-library VLM review."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdf_parse_guard.cli import main
from pdf_parse_guard.contribute import build_contribution_bundle, check_bundle_privacy_clean
from pdf_parse_guard.fallback_crop import should_crop_item
from pdf_parse_guard.generalize import derive_preliminary_rule
from pdf_parse_guard.report import render_check_html
from pdf_parse_guard.rules.base import build_default_registry
from pdf_parse_guard.rules.context import PageContext
from pdf_parse_guard.rules.defects import code_defect_reason
from pdf_parse_guard.runner import execute_single_engine_run


def _make_pdf(path: Path, pages: int = 2) -> Path:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=612, height=792)
    with path.open("wb") as f:
        w.write(f)
    return path


def test_export_contribution_redacts_spaced_cjk_paths_and_book_titles() -> None:
    sec = {
        "schema_version": 1,
        "engine": "docling",
        "precheck": [],
        "postcheck": [
            {
                "rule_id": "cand_pat_demo",
                "kind": "pattern",
                "pattern": "&gt;",
                "note": r"Seen in D:\Personal Library\数学大类\My Secret Book Title (2020).pdf",
                "source_books": ["My Secret Book Title"],
                "evidence_pages": [12],
            }
        ],
    }
    notes = (
        r"Tested against D:\Personal Library\数学大类\Sample Book One - Author.pdf "
        r"and /home/alice/My Books/Second Title.pdf"
    )
    bundle = build_contribution_bundle(sec, notes=notes)
    assert "Secret Book" not in json.dumps(bundle, ensure_ascii=False)
    assert "Sample Book" not in json.dumps(bundle, ensure_ascii=False)
    assert "Second Title" not in json.dumps(bundle, ensure_ascii=False)
    assert "Library\\" not in json.dumps(bundle, ensure_ascii=False)
    assert check_bundle_privacy_clean(bundle) == []


def test_prepare_review_and_vlm_gate_on_loop_record(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("PIL")
    pdf = _make_pdf(tmp_path / "sample.pdf", pages=2)
    md = tmp_path / "parsed.md"
    b64 = "data:image/png;base64," + ("A" * 500)
    md.write_text(f"# Title\n\n![img]({b64})\n\nClean body.\n", encoding="utf-8")
    sample_man = tmp_path / "sample_manifest.json"
    sample_man.write_text(json.dumps({"pages": [{"page_no": 10}, {"page_no": 25}]}), encoding="utf-8")

    # postcheck strips embedded base64 before counting text_len
    assert main(["postcheck", str(md), "--engine", "docling", "-o", str(tmp_path / "sum.json"), "--json"]) == 0
    sum_data = json.loads(capsys.readouterr().out)
    assert sum_data["stripped_base64_images"] == 1
    assert sum_data["pages"][0]["text_len"] < 100

    # prepare-review outputs p10.png, p25.png, parsed_clean.md, review_manifest.json
    rev_dir = tmp_path / "review"
    assert main(["prepare-review", str(pdf), "--md", str(md), "--sample", str(sample_man), "-o", str(rev_dir), "--json"]) == 0
    rev = json.loads(capsys.readouterr().out)
    assert (rev_dir / "p10.png").is_file() and (rev_dir / "p25.png").is_file()
    assert rev["stripped_base64_images"] == 1
    rev_path = Path(rev["manifest_path"])

    state_path = tmp_path / "state.json"
    assert main(["loop", "init", str(pdf), "--engine", "docling", "--state", str(state_path)]) == 0
    capsys.readouterr()

    # --require-vlm-review without manifest fails
    with pytest.raises(SystemExit):
        main(["loop", "record", "--state", str(state_path), "--sample", str(sample_man), "--summary", str(tmp_path / "sum.json"), "--require-vlm-review"])

    # Incomplete manifest fails
    with pytest.raises(SystemExit):
        main(["loop", "record", "--state", str(state_path), "--sample", str(sample_man), "--summary", str(tmp_path / "sum.json"), "--vlm-review", str(rev_path)])

    # Complete all pages -> succeeds and records vlm_reviewed=True
    manifest_obj = json.loads(rev_path.read_text(encoding="utf-8"))
    for p in manifest_obj["pages"]:
        p["reviewed"] = True
        p["verdict"] = "pass"
    rev_path.write_text(json.dumps(manifest_obj), encoding="utf-8")

    assert main(["loop", "record", "--state", str(state_path), "--sample", str(sample_man), "--summary", str(tmp_path / "sum.json"), "--vlm-review", str(rev_path), "--require-vlm-review", "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["rounds"][-1]["vlm_reviewed"] is True


def test_secondary_library_wired_into_postcheck_and_maintain_rules(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sec_path = tmp_path / "secondary.json"
    sec_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "engine": "docling",
                "precheck": [{"rule_id": "cand_font_foo", "pattern": "FooMath", "action_class": "hard_page", "tier": "L3"}],
                "postcheck": [{"rule_id": "cand_custom_tok", "pattern": "BADTOK_99", "action_class": "review_hint", "tier": "L1"}],
            }
        ),
        encoding="utf-8",
    )
    md = tmp_path / "p.md"
    md.write_text("Text with BADTOK_99 inside.\n", encoding="utf-8")

    assert main(["postcheck", str(md), "--engine", "docling", "--secondary", str(sec_path), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["local_rule_hits"]) == 1 and out["local_rule_hits"][0]["rule_id"] == "cand_custom_tok"

    assert main(["maintain", "rules", "--secondary", str(sec_path), "--now", "--json"]) == 0
    gov = json.loads(capsys.readouterr().out)
    assert gov["candidate_count"] == 2


def test_generalize_readable_rule_id_and_explicit_override() -> None:
    r1 = derive_preliminary_rule({"perspective": "postcheck", "kind": "pattern", "raw_value": r"\$\$[\s\S]*?(?:\s&\s*=|&\s*&)[\s\S]*?\$\$"})
    assert "s_s_s" not in r1["rule_id"]
    assert r1["rule_id"].startswith("cand_pat_")

    r2 = derive_preliminary_rule({"perspective": "postcheck", "kind": "pattern", "raw_value": "&gt;", "rule_id": "prose_html_entity_gt"})
    assert r2["rule_id"] == "prose_html_entity_gt"


def test_area_a_rules_positive_and_negative() -> None:
    reg = build_default_registry()

    # 1. Giant 1x1 single-column table caught in both rule and fallback_crop
    giant_cell = "container ship Containerschiff (n) " * 14
    md_giant = f"| {giant_cell} |\n|---|\n"
    f_giant = reg.evaluate(PageContext(page_no=1, parsed_md=md_giant), engine="docling")
    assert any(f.rule_id == "single_col_table" for f in f_giant)
    assert should_crop_item("table", md_giant, 200, 300, 595, mode="auto") is not None

    md_small_tbl = "| Header |\n|---|\n| Short |\n"
    assert not any(f.rule_id == "single_col_table" for f in reg.evaluate(PageContext(page_no=1, parsed_md=md_small_tbl), engine="docling"))

    # 2. Isolated single PUA downgraded to INFO/review_hint; 2+ PUA stays WARN/hard_page
    f_one_pua = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md="\uf8e9 Copyright 2020"), engine="docling") if f.rule_id == "replacement"]
    assert len(f_one_pua) == 1 and f_one_pua[0].severity == "info" and f_one_pua[0].action_class == "review_hint"

    f_two_pua = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md="\uf8e9 bad \ue001 text"), engine="docling") if f.rule_id == "replacement"]
    assert len(f_two_pua) == 1 and f_two_pua[0].severity == "warn" and f_two_pua[0].action_class == "hard_page"

    # 3. scanned_page action_class matches INFO/review_hint
    f_scan = [f for f in reg.evaluate(PageContext(page_no=1, has_pdf=True, pdf_text="", parsed_md="OCR text"), engine="mineru") if f.rule_id == "scanned_page"]
    assert len(f_scan) == 1 and f_scan[0].action_class == "review_hint"

    # 4. html_entity_leak: prose flagged, code block ignored
    f_ent = reg.evaluate(PageContext(page_no=1, parsed_md="Property 1: |z| &gt; 0."), engine="docling")
    assert any(f.rule_id == "html_entity_leak" and f.severity == "info" for f in f_ent)
    f_ent_code = reg.evaluate(PageContext(page_no=1, parsed_md="```py\nif a &lt; b:\n    pass\n```"), engine="docling")
    assert not any(f.rule_id == "html_entity_leak" for f in f_ent_code)

    # 5. bare_math_amp: bare & flagged, smallmatrix/aligned exempted
    f_amp_bad = reg.evaluate(PageContext(page_no=1, parsed_md="$$a & = b + c$$"), engine="docling")
    assert any(f.rule_id == "bare_math_amp" and f.severity == "info" for f in f_amp_bad)
    f_amp_ok = reg.evaluate(PageContext(page_no=1, parsed_md=r"$$\begin{smallmatrix} 1 & 0 \\ 0 & 1 \end{smallmatrix}$$"), engine="docling")
    assert not any(f.rule_id == "bare_math_amp" for f in f_amp_ok)

    # 6. raw_html_wrapper: MinerU docvortex div flagged, clean text ignored
    f_div = reg.evaluate(PageContext(page_no=1, parsed_md='<div class="docvortex-algorithm">step</div>'), engine="mineru")
    assert any(f.rule_id == "raw_html_wrapper" and f.severity == "info" for f in f_div)
    f_div_ok = reg.evaluate(PageContext(page_no=1, parsed_md="Plain markdown text."), engine="mineru")
    assert not any(f.rule_id == "raw_html_wrapper" for f in f_div_ok)


def test_render_check_html_wraps_bare_amp_and_isolates_intertext() -> None:
    md = "$$a & = b \\\\ c & = d$$\n\n$$x \\intertext{bad} y$$\n"
    html_out = render_check_html("Demo", md, [])
    assert "minmax(0,1fr)" in html_out
    assert ".parsed img{max-width:100%" in html_out
    assert "math-raw-label" in html_out
    assert "<mtable" in html_out and "<mtd" in html_out


def test_code_garble_positive_and_negative() -> None:
    reg = build_default_registry()
    bad_samples = [
        "```ruby\n#=[B]| 4-7   #E`=#`\n```",
        "```ruby\n#|%| 12-3   DoppelDict2 {|| AnswerDict2 {|%}\n```",
        "```python\n#J[J]18-5  flags_asyncio.py: [H#]asyncio f[J] aiohttp [E3;B[J;H\n```",
        "```python\n#!/usr/bin/awk{#|#|} Python 3#||||RC4|#|#|#|#|#|\n```",
    ]
    for md in bad_samples:
        hits = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md=md), engine="docling") if f.rule_id == "code_garble"]
        assert len(hits) == 1 and hits[0].severity == "warn" and hits[0].action_class == "hard_block", md

    assert code_defect_reason("#=[B]| 4-7   #E`=#`", lang="ruby") is not None
    assert code_defect_reason("A[\"A\"] -->|1| B[\"B\"]", lang="mermaid") is None

    clean_samples = [
        "```python\ncell[i][j] = max(cell[i-1][j], cell[i][j-1])\n```",
        "```python\nreturn '{!r:{width}} {}\\n{}'.format(a, b, c)\n```",
        "```mermaid\nA[\"A\"] -->|1| B[\"B\"]\n```",
        "```python\n# -------------------\nx = 1\n```",
    ]
    for md in clean_samples:
        hits = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md=md), engine="docling") if f.rule_id == "code_garble"]
        assert hits == [], md


def test_table_row_duplicate_positive_and_negative() -> None:
    reg = build_default_registry()
    md_bad = (
        "| Data Acquisition ... 1 | Data Acquisition ... 1 | Data Acquisition ... 1 | Data Acquisition ... 1 |\n"
        "|---|---|---|---|\n"
        "| 1.1 Sensors | 1.2 Types | 1.3 Units | 1.4 Refs |\n"
    )
    hits = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md=md_bad), engine="docling") if f.rule_id == "table_row_duplicate"]
    assert len(hits) == 1 and hits[0].severity == "info" and hits[0].action_class == "review_hint"

    md_bad_cjk = "| 第五部分 控制流程 | 第五部分 控制流程 | 第五部分 控制流程 |\n|---|---|---|\n"
    hits_cjk = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md=md_bad_cjk), engine="docling") if f.rule_id == "table_row_duplicate"]
    assert len(hits_cjk) == 1

    # Negative: only 2 repeats, short cells, pure numbers, or numeric ranges
    md_clean = (
        "| Name | Col A | Col B | Col C |\n"
        "|---|---|---|---|\n"
        "| Two repeats | Header label | Header label | Other |\n"
        "| Numeric | 498.000000 | 498.000000 | 498.000000 |\n"
        "| Range | 35°~ 40° | 35°~ 40° | 35°~ 40° |\n"
        "| Short | N/A | N/A | N/A |\n"
    )
    hits_clean = [f for f in reg.evaluate(PageContext(page_no=1, parsed_md=md_clean), engine="docling") if f.rule_id == "table_row_duplicate"]
    assert hits_clean == []


def test_runner_short_stage2_paths_and_deep_path_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    import pdf_parse_guard.runner as runner_mod

    # Build a 3-page native PDF with 1 legacy diff-coded page to trigger subset OCR rerun
    pdf = tmp_path / "long_book_name_for_path_check.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    f_helv = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica"), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")}))
    fd = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/FontDescriptor"), NameObject("/FontName"): NameObject("/ABCDEF+Sym"), NameObject("/Flags"): NumberObject(4)}))
    enc = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Encoding"), NameObject("/Differences"): ArrayObject([NumberObject(2), NameObject("/HS11005")])}))
    sym = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/TrueType"), NameObject("/BaseFont"): NameObject("/ABCDEF+Sym"), NameObject("/Encoding"): enc, NameObject("/FontDescriptor"): fd})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): f_helv, NameObject("/M1"): writer._add_object(sym)})})
    body = b"Hello readable body text for native PDF classification check. " * 2
    s1 = DecodedStreamObject()
    s1.set_data(b"BT /F1 12 Tf 40 760 Td (" + body + b") Tj /M1 12 Tf <02> Tj ET")
    page[NameObject("/Contents")] = writer._add_object(s1)
    for _ in range(2):
        p2 = writer.add_blank_page(width=612, height=792)
        p2[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): f_helv})})
        s2 = DecodedStreamObject()
        s2.set_data(b"BT /F1 12 Tf 40 760 Td (" + body + b") Tj ET")
        p2[NameObject("/Contents")] = writer._add_object(s2)
    with pdf.open("wb") as f:
        writer.write(f)

    seen_cmds: list[list[str]] = []

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        out_dir = Path(cmd[cmd.index("--output") + 1])
        out_dir.mkdir(parents=True, exist_ok=True)
        in_stem = Path(cmd[2]).stem
        md_body = "Equation bn HS11005 0.\n" if len(seen_cmds) == 1 else "Clean OCR.\n"
        (out_dir / f"{in_stem}.md").write_text(md_body, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    # Normal depth: uses short "op" dir and "p.pdf"
    out_normal = tmp_path / "normal_out"
    meta = execute_single_engine_run(pdf, engine="docling", out_dir=out_normal, cmd_runner=fake_runner)
    assert meta["rerun_mode"] == "subset_ocr"
    assert Path(seen_cmds[1][2]).name == "p.pdf"
    assert Path(seen_cmds[1][seen_cmds[1].index("--output") + 1]).name == "op"
    assert meta["ocr_md"] is not None and meta["ocr_md"].endswith("op\\p.md" if runner_mod.os.name == "nt" else "op/p.md")

    # Deep path limit hit: triggers short temp dir fallback + warning
    import shutil

    seen_cmds.clear()
    monkeypatch.setattr(runner_mod, "_WIN_SAFE_PATH_LIMIT", 10)
    monkeypatch.setattr(runner_mod, "_is_windows", lambda: True)
    meta_deep = execute_single_engine_run(pdf, engine="docling", out_dir=tmp_path / "deep_out", cmd_runner=fake_runner)
    try:
        assert meta_deep.get("path_length_fallback") is True
        assert len(meta_deep["warnings"]) >= 1
        assert "ppg_op_" in str(meta_deep["ocr_md"])
    finally:
        if meta_deep.get("ocr_md"):
            fallback_dir = Path(meta_deep["ocr_md"]).parent
            if "ppg_op_" in fallback_dir.name:
                shutil.rmtree(fallback_dir, ignore_errors=True)

