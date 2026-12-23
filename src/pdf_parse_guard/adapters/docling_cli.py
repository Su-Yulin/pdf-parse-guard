"""Optional Docling CLI command hint builder."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


def find_docling_cli() -> str | None:
    return shutil.which("docling")


def build_docling_hint(pdf_path: str | Path, pdf_profile: dict[str, Any]) -> list[str]:
    """Return a suggested Docling CLI invocation based on preflight profile."""
    exe = find_docling_cli() or "docling"
    cmd = [exe, str(pdf_path), "--to", "md", "--to", "json"]
    layer = pdf_profile.get("layer", "native")
    if layer == "native":
        cmd.append("--no-ocr")
    else:
        cmd.extend(["--ocr", "--replace-broken-text-layer"])
    if pdf_profile.get("genre") in ("stem_textbook", "eng_handbook", "slides", "code_book"):
        cmd.append("--enrich-formula")
    return cmd
