"""Optional MinerU CLI command hint builder aligned with MinerU preset schema."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


def find_mineru_cli() -> str | None:
    return shutil.which("mineru-kit")


def build_mineru_hint(
    pdf_path: str | Path,
    preset: dict[str, Any],
    output_path: str | Path | None = None,
) -> list[str]:
    """Return a suggested MinerU 4.4.6 CLI invocation based on a resolved MinerU preset."""
    exe = find_mineru_cli() or "mineru-kit"
    fmt = str(preset.get("format") or "zip")
    tier = str(preset.get("tier") or "standard")
    ocr_mode = str(preset.get("ocr_mode") or "auto")
    if output_path is not None:
        out_target = str(output_path)
    elif fmt == "zip":
        out_target = f"{Path(pdf_path).stem}_mineru.zip"
    elif fmt == "markdown":
        out_target = f"{Path(pdf_path).stem}_mineru.md"
    else:
        out_target = f"{Path(pdf_path).stem}_mineru_out"
    cmd = [
        exe,
        "parse",
        str(pdf_path),
        "-o",
        out_target,
        "-f",
        fmt,
        "--tier",
        tier,
        "--ocr-mode",
        ocr_mode,
    ]
    if preset.get("disable_image_analysis"):
        cmd.append("--disable-image-analysis")
    return cmd
