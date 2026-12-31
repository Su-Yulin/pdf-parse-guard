"""Tests for Stage 3: intuitive CLI aliases, export-contribution privacy, crop-blocks, and single-engine run."""
from __future__ import annotations

import json
import subprocess
import zipfile
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject

import pdf_parse_guard
from pdf_parse_guard.cli import main
from pdf_parse_guard.contribute import check_bundle_privacy_clean
from pdf_parse_guard.runner import execute_single_engine_run


def _make_blank_pdf(path: Path) -> Path:
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with path.open("wb") as f:
        w.write(f)
    return path


def _make_native_diff_pdf(path: Path, *, with_tounicode: bool = False) -> Path:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    f_helv = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            }
        )
    )
    fd = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/FontDescriptor"),
                NameObject("/FontName"): NameObject("/ABCDEF+SyntheticLegacy"),
                NameObject("/Flags"): NumberObject(4),
            }
        )
    )
    enc = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Encoding"),
                NameObject("/Differences"): ArrayObject([NumberObject(2), NameObject("/HS11005"), NameObject("/H17039")]),
            }
        )
    )
    sym = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/TrueType"),
            NameObject("/BaseFont"): NameObject("/ABCDEF+SyntheticLegacy"),
            NameObject("/Encoding"): enc,
            NameObject("/FontDescriptor"): fd,
        }
    )
    if with_tounicode:
        tu = DecodedStreamObject()
        tu.set_data(b"begincmap\n<02> <2260>\n<03> <00D7>\nendcmap\n")
        sym[NameObject("/ToUnicode")] = writer._add_object(tu)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): f_helv, NameObject("/M1"): writer._add_object(sym)})}
    )
    body = b"Hello readable body text for native PDF classification check. " * 2
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 40 760 Td (" + body + b") Tj /M1 12 Tf <0203> Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    # Add 2 clean extra pages so 1/3 <= 0.40 -> subset OCR rerun (not full escalation)
    for _ in range(2):
        p2 = writer.add_blank_page(width=612, height=792)
        p2[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): f_helv})})
        s2 = DecodedStreamObject()
        s2.set_data(b"BT /F1 12 Tf 40 760 Td (" + body + b") Tj ET")
        p2[NameObject("/Contents")] = writer._add_object(s2)
    with path.open("wb") as f:
        writer.write(f)
    return path


def test_intuitive_cli_aliases_match_legacy_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pdf = _make_blank_pdf(tmp_path / "demo.pdf")
    md = tmp_path / "demo.md"
    md.write_text("# Demo\n\nClean text.\n", encoding="utf-8")

    # precheck / classify aliases
    for cmd in ("precheck", "classify", "probe"):
        assert main([cmd, str(pdf), "--engine", "mineru", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["preset"]["engine"] == "mineru"

    # postcheck alias
    assert main(["postcheck", str(md), "--engine", "docling", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["page_actions"][0]["action"] == "pass"

    # loop / maintain aliases
    state = tmp_path / "state.json"
    assert main(["loop", "init", str(pdf), "--engine", "mineru", "--state", str(state)]) == 0
    capsys.readouterr()
    assert main(["param-tune", "--state", str(state), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["engine"] == "mineru"
    assert main(["maintain", "sampling-priorities", str(state), "--engine", "mineru", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state_count"] == 1
    assert main(["maintain", "genres", str(state), "--engine", "mineru", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state_count"] == 1
    assert main(["maintain", "rules", str(state), "--now", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["consolidation_triggered"] is True


def test_export_contribution_sanitizes_private_metadata(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sec_path = tmp_path / "secondary.json"
    prof_path = tmp_path / "local.toml"
    out_json = tmp_path / "bundle.json"
    out_md = tmp_path / "pr_body.md"
    sec_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "engine": "docling",
                "precheck": [
                    {
                        "rule_id": "cand_font_custommath",
                        "kind": "font_family",
                        "pattern": "CustomMath",
                        "action_class": "hard_page",
                        "tier": "L3",
                        "raw_examples": ["CustomMath-Bold", r"D:\SecretBooks\private.pdf"],
                        "source_books": ["Private Textbook Title"],
                        "evidence_pages": [12, 34],
                        "note": r"Seen in C:\Users\alice\book.pdf on /home/bob/notes",
                    }
                ],
                "postcheck": [],
            }
        ),
        encoding="utf-8",
    )
    prof_path.write_text(
        "[probe]\nsample_pages = 25\n\n[genres.my_slides]\nextends = \"slides\"\ndescription = \"Custom deck\"\n",
        encoding="utf-8",
    )

    assert (
        main(
            [
                "export-contribution",
                "--secondary",
                str(sec_path),
                "--profile",
                str(prof_path),
                "--notes",
                r"Tested against D:\Personal Library\foo.pdf",
                "-o",
                str(out_json),
                "--md-out",
                str(out_md),
                "--json",
            ]
        )
        == 0
    )
    bundle = json.loads(capsys.readouterr().out)
    assert bundle["privacy_check"]["sanitized"] is True
    assert bundle["privacy_check"]["residual_leaks"] == []
    assert check_bundle_privacy_clean(bundle) == []
    rule = bundle["rules"]["precheck"][0]
    assert "source_books" not in rule
    assert "evidence_pages" not in rule
    assert rule["raw_examples"] == ["CustomMath-Bold"]
    assert "[genres.my_slides]" in bundle["custom_profile_toml"]
    assert "[probe]" not in bundle["custom_profile_toml"]
    assert out_md.is_file() and "## Community Rule / Profile Contribution" in out_md.read_text(encoding="utf-8")


def test_check_bundle_privacy_clean_ignores_json_escaped_newlines() -> None:
    benign = {
        "custom_profile_toml": "# summary:\n\n[mineru.broken_genres.code_book]\ntier = \"standard\"\n",
        "notes": "Key findings:\n# item",
    }
    assert check_bundle_privacy_clean(benign) == []

    leaky = {
        "notes": r"Still mentions D:\PrivateFolder\book.txt and /home/alice/data",
    }
    leaks = check_bundle_privacy_clean(leaky)
    assert any(item.startswith("windows_drive_path:") for item in leaks)
    assert any(item.startswith("unix_home_path:") for item in leaks)


def test_run_dry_run_and_subset_ocr_rerun_with_mock_runner(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pdf = _make_native_diff_pdf(tmp_path / "native_diff.pdf", with_tounicode=False)
    out_dry = tmp_path / "dry_out"
    assert main(["run", str(pdf), "--engine", "docling", "-o", str(out_dry), "--dry-run", "--json"]) == 0
    dry_meta = json.loads(capsys.readouterr().out)
    assert dry_meta["dry_run"] is True
    assert dry_meta["strategy"] == "native_with_ocr_fallback"
    assert dry_meta["engine"] == "docling"
    assert (out_dry / "_run_meta.json").is_file()

    # Mocked real single-engine run: Stage 1 writes leaked HS11005 -> postcheck triggers subset OCR rerun
    out_real = tmp_path / "real_out"
    seen_cmds: list[list[str]] = []

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        if len(seen_cmds) == 1:
            out_real.mkdir(parents=True, exist_ok=True)
            (out_real / "native_diff.md").write_text("Equation bn HS11005 0.\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    meta = execute_single_engine_run(pdf, engine="docling", out_dir=out_real, cmd_runner=fake_runner)
    assert meta["strategy"] == "native_with_ocr_fallback"
    assert meta["postcheck_ocr_pages"] == [1]
    assert meta["rerun_mode"] == "subset_ocr"
    assert len(seen_cmds) == 2
    assert seen_cmds[0][0] == "docling" and seen_cmds[1][0] == "docling"


def test_crop_blocks_cli_replaces_only_broken_formula(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pdf = _make_blank_pdf(tmp_path / "p.pdf")
    bad_tex = "a \\intertext{swallowed} b"
    good_tex = r"\int_0^1 x^2 dx = \frac{1}{3}"
    md_in = tmp_path / "in.md"
    md_out = tmp_path / "out.md"
    elems_json = tmp_path / "elems.json"
    md_in.write_text(f"$${bad_tex}$$\n\n$${good_tex}$$\n", encoding="utf-8")
    elems_json.write_text(
        json.dumps(
            [
                {"label": "formula", "page_no": 1, "bbox": [0.1, 0.1, 0.6, 0.25], "text": bad_tex},
                {"label": "formula", "page_no": 1, "bbox": [0.1, 0.4, 0.8, 0.6], "text": good_tex},
            ]
        ),
        encoding="utf-8",
    )

    assert main(["crop-blocks", str(md_in), "--pdf", str(pdf), "--elements", str(elems_json), "-o", str(md_out), "--dry-run", "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["replaced"] == 1
    out_text = md_out.read_text(encoding="utf-8")
    assert "<!-- fallback: formula contains \\intertext -->" in out_text
    assert good_tex in out_text


def test_version_matches_and_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert pdf_parse_guard.__version__ == "0.3.0"
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "0.3.0" in capsys.readouterr().out


def test_run_mineru_zip_extraction_and_engine_bin(tmp_path: Path) -> None:
    pdf = _make_native_diff_pdf(tmp_path / "native_diff.pdf", with_tounicode=False)
    out_real = tmp_path / "mineru_out"
    seen_cmds: list[list[str]] = []

    def fake_mineru(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        out_zip = Path(cmd[cmd.index("-o") + 1])
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        md_content = "Equation bn HS11005 0.\n" if len(seen_cmds) == 1 else "Equation clean.\n"
        with zipfile.ZipFile(out_zip, "w") as zf:
            zf.writestr("markdown.md", md_content)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    meta = execute_single_engine_run(
        pdf,
        engine="mineru",
        engine_bin="/opt/mineru-kit",
        out_dir=out_real,
        cmd_runner=fake_mineru,
    )
    assert seen_cmds[0][0] == "/opt/mineru-kit"
    assert meta["engine_bin"] == "/opt/mineru-kit"
    assert meta["stage1_md"] is not None and "_extracted" in meta["stage1_md"]
    assert meta["postcheck_ocr_pages"] == [1]
    assert meta["postcheck_ocr_scope"] == "pdf_font_located"
    assert meta["rerun_mode"] == "subset_ocr"
    assert meta["ocr_md"] is not None and "_extracted" in meta["ocr_md"]


def test_run_stage2_ocr_failure_raises_and_records_ocr_error(tmp_path: Path) -> None:
    pdf = _make_native_diff_pdf(tmp_path / "native_diff.pdf", with_tounicode=False)
    out_real = tmp_path / "fail_out"
    calls = 0

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        if calls == 1:
            out_real.mkdir(parents=True, exist_ok=True)
            (out_real / "native_diff.md").write_text("Equation bn HS11005 0.\n", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="OCR boom")

    with pytest.raises(RuntimeError, match="OCR rerun failed"):
        execute_single_engine_run(pdf, engine="docling", out_dir=out_real, cmd_runner=fake_runner)

    saved_meta = json.loads((out_real / "_run_meta.json").read_text(encoding="utf-8"))
    assert "OCR boom" in (saved_meta.get("ocr_error") or "")
    assert saved_meta["rerun_mode"] == "subset_ocr"


def test_crop_blocks_cli_renders_png_when_pillow_available(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("PIL")
    pdf = _make_blank_pdf(tmp_path / "p.pdf")
    bad_tex = "a \\intertext{swallowed} b"
    good_tex = r"\int_0^1 x^2 dx = \frac{1}{3}"
    md_in = tmp_path / "in.md"
    md_out = tmp_path / "out.md"
    elems_json = tmp_path / "elems.json"
    md_in.write_text(f"$${bad_tex}$$\n\n$${good_tex}$$\n", encoding="utf-8")
    elems_json.write_text(
        json.dumps(
            [
                {"label": "formula", "page_no": 1, "bbox": [0.1, 0.1, 0.6, 0.25], "text": bad_tex},
                {"label": "formula", "page_no": 1, "bbox": [0.1, 0.4, 0.8, 0.6], "text": good_tex},
            ]
        ),
        encoding="utf-8",
    )

    assert main(["crop-blocks", str(md_in), "--pdf", str(pdf), "--elements", str(elems_json), "-o", str(md_out), "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["replaced"] == 1
    png_path = tmp_path / "images" / "crop_formula_p1_1.png"
    assert png_path.is_file() and png_path.stat().st_size > 0
    out_text = md_out.read_text(encoding="utf-8")
    assert "<!-- fallback: formula contains \\intertext -->" in out_text
    assert good_tex in out_text


def test_init_prints_precheck_hint(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    prof = tmp_path / "my.toml"
    assert main(["init", "-o", str(prof)]) == 0
    out = capsys.readouterr().out
    assert "pdf-parse-guard precheck " in out
    assert "pdf-parse-guard probe " not in out


def test_run_full_ocr_populates_page_action_without_stage2_rerun(tmp_path: Path) -> None:
    pdf = _make_blank_pdf(tmp_path / "scan.pdf")
    out_dir = tmp_path / "full_ocr_out"
    seen_cmds: list[list[str]] = []

    def fake_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "scan.md").write_text("Scanned page with clean text.\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    meta = execute_single_engine_run(pdf, engine="docling", layer="scan", out_dir=out_dir, cmd_runner=fake_runner)
    assert meta["strategy"] == "full_ocr"
    assert meta["page_action"] is not None
    assert meta["page_action"]["action"] in ("pass", "review_hint")
    assert meta["rerun_mode"] == "none"
    assert len(seen_cmds) == 1
