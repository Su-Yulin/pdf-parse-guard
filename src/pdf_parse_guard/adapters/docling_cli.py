"""Optional Docling CLI & Python options builder aligned with Docling preset schema."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


def find_docling_cli() -> str | None:
    return shutil.which("docling")


def build_docling_hint(pdf_path: str | Path, preset: dict[str, Any]) -> list[str]:
    """Return a suggested Docling 2.x CLI invocation based on a resolved Docling preset."""
    exe = find_docling_cli() or "docling"
    cmd = [exe, "convert", str(pdf_path), "--to", "md", "--to", "json", "--image-export-mode", "referenced"]
    if not preset.get("do_ocr", False):
        cmd.append("--no-ocr")
    else:
        cmd.extend(["--ocr", "--ocr-engine", "rapidocr"])
        if preset.get("ocr_lang"):
            cmd.extend(["--ocr-lang", ",".join(preset["ocr_lang"])])
        if preset.get("ocr_mode") == "full_page":
            cmd.extend(["--ocr-mode", "full_page"])
        if preset.get("replace_broken_text_layer", False):
            cmd.append("--replace-broken-text-layer")
    if preset.get("do_table_structure", True):
        cmd.extend(["--table-mode", str(preset.get("table_mode", "accurate"))])
    else:
        cmd.append("--no-tables")
    if preset.get("do_formula_enrichment", False):
        cmd.append("--enrich-formula")
    if preset.get("do_code_enrichment", False):
        cmd.append("--enrich-code")
    return cmd


def build_docling_python_snippet(preset: dict[str, Any]) -> str:
    """Return constructor-safe Docling PdfPipelineOptions snippet (avoids Docling #4082)."""
    lines = [
        "from docling.datamodel.pipeline_options import OcrMode, PdfPipelineOptions, RapidOcrOptions, TableFormerMode",
        "opts = PdfPipelineOptions()",
        f"opts.do_ocr = {bool(preset.get('do_ocr', False))}",
        f"opts.do_table_structure = {bool(preset.get('do_table_structure', True))}",
        f"opts.do_formula_enrichment = {bool(preset.get('do_formula_enrichment', False))}",
        f"opts.do_code_enrichment = {bool(preset.get('do_code_enrichment', False))}",
        f"opts.images_scale = {preset.get('images_scale', 2.0)}",
    ]
    if preset.get("do_table_structure", True):
        mode = "ACCURATE" if preset.get("table_mode", "accurate") == "accurate" else "FAST"
        lines.append(f"opts.table_structure_options.mode = TableFormerMode.{mode}")
    if preset.get("do_ocr", False):
        ocr_mode = "FULL_PAGE" if preset.get("ocr_mode") == "full_page" else "DEFAULT"
        lang = preset.get("ocr_lang") or ["en"]
        rep = bool(preset.get("replace_broken_text_layer", False))
        lines.append(
            f"opts.ocr_options = RapidOcrOptions(lang={lang!r}, mode=OcrMode.{ocr_mode}, replace_broken_text_layer={rep})"
        )
    return "\n".join(lines)
