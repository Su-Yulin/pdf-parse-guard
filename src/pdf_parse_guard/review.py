"""Lightweight VLM review preparation and anti-shortcut verification helpers."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

EMBEDDED_DATA_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(data:image/[^)]+\)")


def strip_embedded_images(md_text: str) -> tuple[str, int]:
    """Replace inline base64 data-URI images with compact placeholders."""
    return EMBEDDED_DATA_IMAGE_RE.subn("[EMBEDDED_IMG]", md_text or "")


def prepare_vlm_review(
    pdf_path: str | Path,
    md_path: str | Path,
    out_dir: str | Path,
    *,
    sample_manifest: dict[str, Any] | None = None,
    scale: float = 1.2,
) -> dict[str, Any]:
    """Render sample PDF pages to PNGs, strip base64 images from MD, and emit a review checklist."""
    import pypdfium2 as pdfium

    pdf_p = Path(pdf_path).expanduser().resolve()
    md_p = Path(md_path).expanduser().resolve()
    dst = Path(out_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)

    raw_md = md_p.read_text(encoding="utf-8", errors="replace")
    clean_md, stripped_count = strip_embedded_images(raw_md)
    clean_md_path = dst / "parsed_clean.md"
    header = f"<!-- stripped {stripped_count} embedded base64 image(s); raw_chars={len(raw_md)} clean_chars={len(clean_md)} -->\n\n"
    clean_md_path.write_text(header + clean_md, encoding="utf-8")

    orig_pages: list[int] = []
    if isinstance(sample_manifest, dict):
        orig_pages = [int(p["page_no"]) for p in (sample_manifest.get("pages") or []) if isinstance(p, dict) and "page_no" in p]

    doc = pdfium.PdfDocument(str(pdf_p))
    pages_out: list[dict[str, Any]] = []
    try:
        for i in range(len(doc)):
            orig_pno = orig_pages[i] if i < len(orig_pages) else (i + 1)
            png_path = dst / f"p{orig_pno}.png"
            try:
                pil_img = doc[i].render(scale=scale).to_pil()
                pil_img.save(png_path, format="PNG")
                size = [pil_img.width, pil_img.height]
                png_str: str | None = str(png_path)
            except ModuleNotFoundError as exc:
                raise RuntimeError(
                    "prepare-review requires optional Pillow for PNG rendering: pip install 'pdf-parse-guard[crop]'"
                ) from exc
            pages_out.append(
                {
                    "sample_index": i + 1,
                    "page_no": orig_pno,
                    "png": png_str,
                    "size": size,
                    "reviewed": False,
                    "verdict": "",
                    "issues": [],
                }
            )
    finally:
        doc.close()

    manifest = {
        "schema_version": 1,
        "source_pdf": str(pdf_p),
        "source_md": str(md_p),
        "clean_md": str(clean_md_path),
        "stripped_base64_images": stripped_count,
        "raw_chars": len(raw_md),
        "clean_chars": len(clean_md),
        "instructions": (
            "For every entry in pages[], open both `png` and `clean_md` side by side, "
            "set `reviewed: true`, fill `verdict` ('pass' | 'minor' | 'defect'), and log missed errors in `issues`. "
            "Pass this file to `loop record --vlm-review <manifest>`."
        ),
        "pages": pages_out,
    }
    manifest_path = dst / "review_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def validate_vlm_review(
    review: dict[str, Any],
    expected_pages: list[int] | None = None,
) -> dict[str, Any]:
    """Check whether all expected sampled pages have `reviewed == True`."""
    entries = review.get("pages") if isinstance(review, dict) else None
    if not isinstance(entries, list):
        raise ValueError("Invalid VLM review manifest: missing 'pages' list.")
    reviewed_map = {int(e["page_no"]): bool(e.get("reviewed")) for e in entries if isinstance(e, dict) and "page_no" in e}
    if expected_pages:
        targets = sorted(set(int(p) for p in expected_pages))
    else:
        targets = sorted(reviewed_map.keys())
    missing = [p for p in targets if not reviewed_map.get(p, False)]
    all_done = bool(targets) and not missing
    issues_count = sum(len(e.get("issues") or []) for e in entries if isinstance(e, dict))
    return {
        "expected_pages": targets,
        "reviewed_pages": [p for p in targets if reviewed_map.get(p, False)],
        "missing_pages": missing,
        "all_reviewed": all_done,
        "issues_count": issues_count,
    }


__all__ = [
    "EMBEDDED_DATA_IMAGE_RE",
    "prepare_vlm_review",
    "strip_embedded_images",
    "validate_vlm_review",
]
