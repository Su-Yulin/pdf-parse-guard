"""Thin single-engine runner: classify -> precheck -> parse -> postcheck OCR rerun.

Strictly single-engine (Docling OR MinerU per call — never switches across engines).
Adds zero heavy dependencies: invokes external engine CLIs via ``subprocess.run``.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Callable

from .adapters.docling_cli import build_docling_hint
from .adapters.mineru_cli import build_mineru_hint
from .config import GuardProfile, load_profile
from .iteration import _detect_guard_provenance
from .probe import (
    aggregate_pdf_page_meta,
    detect_pdf_profile,
    export_sample_pdf,
    is_pdf_page_blank,
    probe_pdf_page_meta,
    resolve_docling_preset,
    resolve_mineru_preset,
)
from .rules.base import build_default_registry, derive_page_action
from .rules.context import PageContext

VALID_ENGINES = ("docling", "mineru")
# Docling ``--image-export-mode referenced`` writes ``<stem>_artifacts/image_000000_<64-sha256>.png`` (~85 chars after stem dir).
_DOCLING_ARTIFACT_TAIL_LEN = 85
_WIN_SAFE_PATH_LIMIT = 250
CommandRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _is_windows() -> bool:
    return os.name == "nt"


def _projected_docling_artifact_len(out_dir: Path, stem: str) -> int:
    return len(str(out_dir / f"{stem}_artifacts")) + _DOCLING_ARTIFACT_TAIL_LEN


def _default_cmd_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def _resolve_preset(prof: dict[str, Any], engine: str, gp: GuardProfile) -> dict[str, Any]:
    if engine == "docling":
        return resolve_docling_preset(prof, gp)
    return resolve_mineru_preset(prof, gp)


def _build_engine_cmd(
    pdf_path: Path,
    preset: dict[str, Any],
    engine: str,
    out_dir: Path,
    *,
    engine_bin: str | None = None,
) -> list[str]:
    if engine == "docling":
        cmd = build_docling_hint(pdf_path, preset)
        cmd.extend(["--output", str(out_dir)])
    else:
        cmd = build_mineru_hint(pdf_path, preset)
        if "-o" in cmd:
            idx = cmd.index("-o")
            cmd[idx + 1] = str(out_dir / f"{pdf_path.stem}_mineru.zip")
    if engine_bin:
        cmd[0] = str(engine_bin)
    return cmd


def _pick_preferred_md(mds: list[Path], pdf_stem: str) -> Path | None:
    if not mds:
        return None
    ordered = sorted(mds)
    if pdf_stem:
        stem_low = pdf_stem.lower()
        for m in ordered:
            if m.stem.lower() == stem_low:
                return m
    non_generic = [m for m in ordered if m.name.lower() != "markdown.md"]
    if non_generic:
        return non_generic[0]
    return ordered[0]


def _safe_extract_zip(zip_path: Path, extract_dir: Path) -> None:
    extract_root = extract_dir.resolve()
    extract_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = (extract_root / member.filename).resolve()
            if not member_path.is_relative_to(extract_root):
                raise ValueError(f"Unsafe zip member path blocked: {member.filename!r}")
            if member.is_dir():
                member_path.mkdir(parents=True, exist_ok=True)
                continue
            member_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, member_path.open("wb") as dst:
                dst.write(src.read())


def _extract_or_find_markdown(out_dir: Path, *, pdf_stem: str = "") -> Path | None:
    extract_dir = (out_dir / "_extracted").resolve()
    direct_mds = [
        p for p in out_dir.rglob("*.md") if not p.resolve().is_relative_to(extract_dir)
    ]
    picked = _pick_preferred_md(direct_mds, pdf_stem)
    if picked is not None:
        return picked

    zips = sorted(
        p for p in out_dir.rglob("*.zip") if not p.resolve().is_relative_to(extract_dir)
    )
    if not zips:
        return None
    preferred_zip = zips[0]
    if pdf_stem:
        want = f"{pdf_stem}_mineru.zip".lower()
        for z in zips:
            if z.name.lower() == want:
                preferred_zip = z
                break

    _safe_extract_zip(preferred_zip, extract_dir)
    extracted_mds = list(extract_dir.rglob("*.md"))
    return _pick_preferred_md(extracted_mds, pdf_stem)


def _extract_pdf_postcheck_context(pdf_path: Path, max_pages: int = 12) -> tuple[str, bool, bool]:
    """Extract combined PDF text, landscape hint, and whether all sampled pages are blank."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    texts: list[str] = []
    landscape_cnt = 0
    all_blank = len(doc) > 0
    try:
        count = min(len(doc), max(1, max_pages))
        for idx in range(count):
            page = doc[idx]
            w, h = page.get_size()
            if w > h * 1.1:
                landscape_cnt += 1
            try:
                texts.append(page.get_textpage().get_text_range() or "")
            except Exception:
                texts.append("")
            if all_blank and not is_pdf_page_blank(page):
                all_blank = False
        is_landscape = landscape_cnt > (count / 2)
    finally:
        doc.close()
    return "\n".join(texts), is_landscape, all_blank


def _locate_postcheck_ocr_pages(
    pdf_path: Path,
    *,
    total_pages: int,
    pua_bullet_max_unique: int,
    max_pages: int = 12,
) -> tuple[list[int], str]:
    """Locate 1-based page numbers to OCR when postcheck flags ocr_page."""
    if total_pages <= 1:
        return [1], "single_page"
    from pypdf import PdfReader

    matched: list[int] = []
    try:
        reader = PdfReader(str(pdf_path))
        count = min(len(reader.pages), max(1, max_pages))
        for idx in range(count):
            fs, _ = probe_pdf_page_meta(reader, idx, pua_bullet_max_unique=pua_bullet_max_unique)
            if (
                fs.get("no_tounicode_diff_coded_fonts")
                or fs.get("no_tounicode_proprietary")
                or fs.get("no_tounicode_symbolic_latin")
            ):
                matched.append(idx + 1)
    except Exception:
        matched = []
    if matched:
        return sorted(set(matched)), "pdf_font_located"
    return [1], "unsplit_fallback"


def plan_book_run(
    pdf_path: str | Path,
    *,
    engine: str,
    profile: GuardProfile | None = None,
    lang: str | None = None,
    layer: str | None = None,
    genre: str | None = None,
    engine_bin: str | None = None,
) -> dict[str, Any]:
    """Run classify + precheck and return a pure-data single-engine execution plan."""
    if engine not in VALID_ENGINES:
        raise ValueError(f"Unsupported engine '{engine}'; expected one of {VALID_ENGINES}.")
    gp = profile or load_profile()
    pdf_p = Path(pdf_path).expanduser().resolve()
    prof = detect_pdf_profile(pdf_p, profile=gp)
    if lang:
        prof["lang"] = lang
    if layer:
        prof["layer"] = layer
    if genre:
        prof["genre"] = genre

    preset = _resolve_preset(prof, engine, gp)
    is_full_ocr = prof["layer"] in ("scan", "broken")
    strategy = "full_ocr" if is_full_ocr else "native_with_ocr_fallback"
    precheck_ocr_pages = sorted(set(int(p) for p in (prof.get("ocr_candidate_pages") or [])))
    guard_version, guard_commit = _detect_guard_provenance()

    return {
        "guard_version": guard_version,
        "guard_commit": guard_commit,
        "engine": engine,
        "engine_bin": engine_bin,
        "source_pdf": str(pdf_p),
        "strategy": strategy,
        "profile": prof,
        "preset": preset,
        "precheck_ocr_pages": precheck_ocr_pages,
    }


def execute_single_engine_run(
    pdf_path: str | Path,
    *,
    engine: str,
    out_dir: str | Path,
    profile: GuardProfile | None = None,
    lang: str | None = None,
    layer: str | None = None,
    genre: str | None = None,
    engine_bin: str | None = None,
    dry_run: bool = False,
    max_ocr_ratio: float = 0.40,
    cmd_runner: CommandRunner | None = None,
) -> dict[str, Any]:
    """Execute Flow 1 on a single engine: classify -> precheck -> parse -> postcheck OCR rerun."""
    gp = profile or load_profile()
    pdf_p = Path(pdf_path).expanduser().resolve()
    dst = Path(out_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)
    runner = cmd_runner or _default_cmd_runner

    plan = plan_book_run(
        pdf_p,
        engine=engine,
        profile=gp,
        lang=lang,
        layer=layer,
        genre=genre,
        engine_bin=engine_bin,
    )
    stage1_cmd = _build_engine_cmd(pdf_p, plan["preset"], engine, dst, engine_bin=engine_bin)
    meta: dict[str, Any] = {
        **plan,
        "out_dir": str(dst),
        "dry_run": dry_run,
        "commands": [stage1_cmd],
        "stage1_md": None,
        "ocr_md": None,
        "postcheck_ocr_pages": [],
        "postcheck_ocr_scope": None,
        "rerun_ocr_pages": [],
        "rerun_mode": "none",
        "ocr_error": None,
        "page_action": None,
        "warnings": [],
        "elapsed_sec": 0.0,
    }
    if _is_windows() and engine == "docling":
        proj_s1 = _projected_docling_artifact_len(dst, pdf_p.stem)
        if proj_s1 >= _WIN_SAFE_PATH_LIMIT:
            meta["warnings"].append(
                f"Projected Docling artifact path length ({proj_s1}) approaches Windows MAX_PATH (260); "
                "consider a shorter --output directory or PDF filename."
            )

    if dry_run:
        (dst / "_run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return meta

    t0 = time.perf_counter()
    proc = runner(stage1_cmd)
    if proc.returncode != 0:
        meta["error"] = (proc.stderr or proc.stdout or f"exit={proc.returncode}")[-800:]
        meta["elapsed_sec"] = round(time.perf_counter() - t0, 2)
        (dst / "_run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        raise RuntimeError(f"{engine} parse failed (rc={proc.returncode}): {meta['error']}")

    md_file = _extract_or_find_markdown(dst, pdf_stem=pdf_p.stem)
    if md_file is not None:
        meta["stage1_md"] = str(md_file)
    if md_file is not None:
        md_text = md_file.read_text(encoding="utf-8", errors="replace")
        pua_bullet_max = int((gp.probe or {}).get("pua_bullet_max_unique", 2))
        pdf_text, is_landscape, all_blank = _extract_pdf_postcheck_context(pdf_p, max_pages=12)
        source_is_blank = bool(not md_text.strip() and all_blank)
        font_stats, annot_stats = aggregate_pdf_page_meta(pdf_p, max_pages=12, pua_bullet_max_unique=pua_bullet_max)
        ctx = PageContext(
            page_no=1,
            lang_profile=plan["profile"]["lang"],
            genre=plan["profile"]["genre"],
            layer=plan["profile"]["layer"],
            engine=engine,
            has_pdf=True,
            pdf_text=pdf_text,
            is_landscape=is_landscape,
            source_is_blank=source_is_blank,
            parsed_md=md_text,
            parsed_text=md_text,
            font_stats=font_stats,
            annot_stats=annot_stats,
        )
        findings = [f.to_dict() for f in build_default_registry().evaluate(ctx, engine=engine, profile=gp)]
        pa = derive_page_action(findings)
        meta["page_action"] = pa

    if md_file is not None and plan["strategy"] == "native_with_ocr_fallback":
        pa = meta["page_action"]
        total_pages = max(1, int(plan["profile"].get("total_pages", 1)))
        post_ocr: list[int] = []
        if pa["action"] == "ocr_page":
            post_ocr, scope = _locate_postcheck_ocr_pages(
                pdf_p,
                total_pages=total_pages,
                pua_bullet_max_unique=pua_bullet_max,
                max_pages=12,
            )
            meta["postcheck_ocr_scope"] = scope
        meta["postcheck_ocr_pages"] = post_ocr

        rerun_pages = sorted(set(plan["precheck_ocr_pages"]) | set(post_ocr))
        if rerun_pages:
            meta["rerun_ocr_pages"] = rerun_pages
            ocr_preset = _resolve_preset({**plan["profile"], "layer": "broken"}, engine, gp)
            if (len(rerun_pages) / total_pages) > max_ocr_ratio:
                meta["rerun_mode"] = "escalate_full_ocr"
                ocr_out_dir = dst / "ocr_full"
                ocr_out_dir.mkdir(parents=True, exist_ok=True)
                ocr_stem = pdf_p.stem
                ocr_cmd = _build_engine_cmd(pdf_p, ocr_preset, engine, ocr_out_dir, engine_bin=engine_bin)
                meta["commands"].append(ocr_cmd)
                ocr_proc = runner(ocr_cmd)
            else:
                meta["rerun_mode"] = "subset_ocr"
                # Short names ("op/" + "p.pdf") prevent Docling referenced sha256 artifacts from hitting Windows MAX_PATH.
                ocr_out_dir = dst / "op"
                ocr_stem = "p"
                if (
                    _is_windows()
                    and engine == "docling"
                    and _projected_docling_artifact_len(ocr_out_dir, ocr_stem) >= _WIN_SAFE_PATH_LIMIT
                ):
                    ocr_out_dir = Path(tempfile.mkdtemp(prefix="ppg_op_"))
                    meta["path_length_fallback"] = True
                    meta["warnings"].append(
                        f"Stage 2 Docling artifact path would exceed {_WIN_SAFE_PATH_LIMIT} chars; "
                        f"redirected OCR output to short temp dir: {ocr_out_dir}"
                    )
                ocr_out_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory() as tmp:
                    mini_pdf = Path(tmp) / f"{ocr_stem}.pdf"
                    export_sample_pdf(pdf_p, rerun_pages, mini_pdf)
                    ocr_cmd = _build_engine_cmd(mini_pdf, ocr_preset, engine, ocr_out_dir, engine_bin=engine_bin)
                    meta["commands"].append(ocr_cmd)
                    ocr_proc = runner(ocr_cmd)

            if ocr_proc.returncode != 0:
                meta["ocr_error"] = (ocr_proc.stderr or ocr_proc.stdout or f"exit={ocr_proc.returncode}")[-800:]
                meta["elapsed_sec"] = round(time.perf_counter() - t0, 2)
                (dst / "_run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                raise RuntimeError(f"{engine} OCR rerun failed (rc={ocr_proc.returncode}): {meta['ocr_error']}")

            ocr_md = _extract_or_find_markdown(ocr_out_dir, pdf_stem=ocr_stem)
            if ocr_md is not None:
                meta["ocr_md"] = str(ocr_md)

    meta["elapsed_sec"] = round(time.perf_counter() - t0, 2)
    (dst / "_run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


__all__ = ["execute_single_engine_run", "plan_book_run"]
