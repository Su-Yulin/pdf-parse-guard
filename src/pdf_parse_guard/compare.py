"""Cross-engine / cross-tier Markdown comparison report builder."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _engine_label(summary: dict[str, Any]) -> str:
    eng = summary.get("engine") or "generic"
    rp = summary.get("resolved_preset") or {}
    if not rp:
        return eng
    if eng == "mineru":
        return f"mineru({rp.get('tier', '?')}/{rp.get('ocr_mode', '?')})"
    if eng == "docling":
        return f"docling(ocr={rp.get('do_ocr', '?')},repl={rp.get('replace_broken_text_layer', '?')})"
    return eng


def build_comparison_report(items: list[tuple[str, dict[str, Any]]]) -> str:
    lines: list[str] = []
    pdf_name = Path(items[0][1].get("pdf", "document")).name if items else ""
    lines.append(f"## Comparison: {pdf_name}")
    lines.append("")
    lines.append("| Config | Time (s) | Grade | Total chars | WARN rules | INFO rules |")
    lines.append("| --- | ---: | --- | ---: | --- | --- |")
    for label, s in items:
        sec = s.get("parse_sec", s.get("elapsed_sec", "?"))
        cg = (s.get("composite_grade") or {}).get("grade", s.get("doc_grade", "?"))
        pages = s.get("pages") or []
        total_chars = sum(p.get("text_len", 0) for p in pages)
        warns: dict[str, int] = {}
        infos: dict[str, int] = {}
        for p in pages:
            for f in p.get("findings") or []:
                rid = f["rule_id"]
                if f.get("severity") == "warn":
                    warns[rid] = warns.get(rid, 0) + 1
                else:
                    infos[rid] = infos.get(rid, 0) + 1
        w_str = ", ".join(f"{k}x{v}" for k, v in sorted(warns.items())) or "—"
        i_str = ", ".join(f"{k}x{v}" for k, v in sorted(infos.items())) or "—"
        lines.append(f"| {label} | {sec} | {cg} | {total_chars} | {w_str} | {i_str} |")

    all_pages = sorted({p["page_no"] for _, s in items for p in s.get("pages") or []})
    if all_pages:
        lines.append("")
        lines.append("### Per-page breakdown")
        lines.append("| Page | " + " | ".join(label for label, _ in items) + " |")
        lines.append("| ---: | " + " | ".join("---" for _ in items) + " |")
        for pno in all_pages:
            cells = []
            for _, s in items:
                pg = next((x for x in s.get("pages") or [] if x["page_no"] == pno), None)
                if not pg:
                    cells.append("—")
                    continue
                ws = sorted({f["rule_id"] for f in pg.get("findings") or [] if f.get("severity") == "warn"})
                cells.append(f"{pg.get('text_len', 0)} chars / " + (",".join(ws) if ws else "OK"))
            lines.append(f"| P.{pno} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def _normalize_summary(data: Any, source: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise SystemExit(f"Invalid summary JSON (expected object): {source}")
    if isinstance(data.get("pages"), list):
        return data
    if isinstance(data.get("findings"), list):
        grade = data.get("composite_grade") or data.get("grade") or {}
        return {
            **data,
            "pdf": data.get("pdf") or data.get("file") or Path(source).name,
            "composite_grade": grade if isinstance(grade, dict) else {"grade": str(grade)},
            "pages": [
                {
                    "page_no": 1,
                    "text_len": int(data.get("text_len", 0)),
                    "findings": data["findings"],
                }
            ],
        }
    raise SystemExit(f"Invalid summary JSON (missing 'pages' or 'findings'): {source}")


def _read_text_auto_encoding(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def load_summary_items(specs: list[str]) -> list[tuple[str, dict[str, Any]]]:
    items: list[tuple[str, dict[str, Any]]] = []
    for raw in specs:
        if "=" in raw and not Path(raw).exists():
            label, path_s = raw.split("=", 1)
        else:
            label, path_s = "", raw
        data = json.loads(_read_text_auto_encoding(Path(path_s).expanduser().resolve()))
        norm = _normalize_summary(data, path_s)
        items.append((label or _engine_label(norm), norm))
    return items
