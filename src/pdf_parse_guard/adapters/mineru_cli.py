"""Optional MinerU CLI command hint builder aligned with MinerU preset schema."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any


def find_mineru_cli() -> str | None:
    return shutil.which("mineru-kit")


def build_mineru_hint(pdf_path: str | Path, preset: dict[str, Any]) -> list[str]:
    """Return a suggested MinerU 4.4.6 CLI invocation based on a resolved MinerU preset."""
    exe = find_mineru_cli() or "mineru-kit"
    fmt = preset.get("format") or "zip"
    tier = preset.get("tier") or "standard"
    ocr_mode = preset.get("ocr_mode") or "auto"
    cmd = [exe, "parse", str(pdf_path), "-f", str(fmt), "--tier", str(tier), "--ocr-mode", str(ocr_mode)]
    if preset.get("disable_image_analysis"):
        cmd.append("--disable-image-analysis")
    return cmd
