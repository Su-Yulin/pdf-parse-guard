"""Thin single-engine runner: classify -> precheck -> parse -> postcheck OCR rerun.

Strictly single-engine (Docling OR MinerU per call — never switches across engines).
Adds zero heavy dependencies: invokes external engine CLIs via ``subprocess.run``.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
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
    resolve_docling_preset,
    resolve_mineru_preset,
)
from .rules.base import build_default_registry, derive_page_action
from .rules.context import PageContext

VALID_ENGINES = ("docling", "mineru")
CommandRunner = Callable[[list[str]], subprocess.CompletedProcess[str]]


def _default_cmd_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def _resolve_preset(prof: dict[str, Any], engine: str, gp: GuardProfile) -> dict[str, Any]:
    if engine == "docling":
        return resolve_docling_preset(prof, gp)
    return resolve_mineru_preset(prof, gp)


def _build_engine_cmd(pdf_path: Path, preset: dict[str, Any], engine: str, out_dir: Path) -> list[str]:
    if engine == "docling":
        cmd = build_docling_hint(pdf_path, preset)
        cmd.extend(["--output", str(out_dir)])
        return cmd
    cmd = build_mineru_hint(pdf_path, preset)
    if "-o" in cmd:
        idx = cmd.index("-o")
        cmd[idx + 1] = str(out_dir / f"{pdf_path.stem}_mineru.zip")
    return cmd


def _find_output_markdown(out_dir: Path) -> Path | None:
    mds = sorted(out_dir.rglob("*.md"))
    return mds[0] if mds else None


def plan_book_run(
    pdf_path: str | Path,
    *,
    engine: str,
    profile: GuardProfile | None = None,
    lang: str | None = None,
    layer: str | None = None,
    genre: str | None = None,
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

    plan = plan_book_run(pdf_p, engine=engine, profile=gp, lang=lang, layer=layer, genre=genre)
    stage1_cmd = _build_engine_cmd(pdf_p, plan["preset"], engine, dst)
    meta: dict[str, Any] = {
        **plan,
        "out_dir": str(dst),
        "dry_run": dry_run,
        "commands": [stage1_cmd],
        "postcheck_ocr_pages": [],
        "rerun_ocr_pages": [],
        "rerun_mode": "none",
        "page_action": None,
        "elapsed_sec": 0.0,
    }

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

    md_file = _find_output_markdown(dst)
    if md_file is not None and plan["strategy"] == "native_with_ocr_fallback":
        md_text = md_file.read_text(encoding="utf-8", errors="replace")
        pua_bullet_max = int((gp.probe or {}).get("pua_bullet_max_unique", 2))
        font_stats, annot_stats = aggregate_pdf_page_meta(pdf_p, max_pages=12, pua_bullet_max_unique=pua_bullet_max)
        ctx = PageContext(
            page_no=1,
            lang_profile=plan["profile"]["lang"],
            genre=plan["profile"]["genre"],
            layer=plan["profile"]["layer"],
            engine=engine,
            has_pdf=True,
            parsed_md=md_text,
            parsed_text=md_text,
            font_stats=font_stats,
            annot_stats=annot_stats,
        )
        findings = [f.to_dict() for f in build_default_registry().evaluate(ctx, engine=engine, profile=gp)]
        pa = derive_page_action(findings)
        meta["page_action"] = pa
        post_ocr = [1] if pa["action"] == "ocr_page" else []
        meta["postcheck_ocr_pages"] = post_ocr

        rerun_pages = sorted(set(plan["precheck_ocr_pages"]) | set(post_ocr))
        total_pages = max(1, int(plan["profile"].get("total_pages", 1)))
        if rerun_pages:
            meta["rerun_ocr_pages"] = rerun_pages
            ocr_preset = _resolve_preset({**plan["profile"], "layer": "broken"}, engine, gp)
            if (len(rerun_pages) / total_pages) > max_ocr_ratio:
                meta["rerun_mode"] = "escalate_full_ocr"
                full_ocr_dir = dst / "ocr_full"
                full_ocr_dir.mkdir(parents=True, exist_ok=True)
                ocr_cmd = _build_engine_cmd(pdf_p, ocr_preset, engine, full_ocr_dir)
                meta["commands"].append(ocr_cmd)
                runner(ocr_cmd)
            else:
                meta["rerun_mode"] = "subset_ocr"
                patch_dir = dst / "ocr_patch"
                patch_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory() as tmp:
                    mini_pdf = Path(tmp) / f"{pdf_p.stem}_ocr_pages.pdf"
                    export_sample_pdf(pdf_p, rerun_pages, mini_pdf)
                    ocr_cmd = _build_engine_cmd(mini_pdf, ocr_preset, engine, patch_dir)
                    meta["commands"].append(ocr_cmd)
                    runner(ocr_cmd)

    meta["elapsed_sec"] = round(time.perf_counter() - t0, 2)
    (dst / "_run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


__all__ = ["execute_single_engine_run", "plan_book_run"]
