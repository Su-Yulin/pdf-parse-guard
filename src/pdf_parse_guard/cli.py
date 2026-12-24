"""Command-line interface for pdf-parse-guard."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from .adapters.docling_cli import build_docling_hint, build_docling_python_snippet
from .adapters.mineru_cli import build_mineru_hint
from .compare import build_comparison_report, load_summary_items
from .config import load_profile, write_profile_template
from .probe import (
    detect_pdf_profile,
    export_sample_pdf,
    pick_sample_pages,
    resolve_docling_preset,
    resolve_mineru_preset,
)
from .report import open_html_report, render_check_html
from .rules.base import build_default_registry, compute_composite_grade
from .rules.context import PageContext


def _cmd_init(args: argparse.Namespace) -> int:
    out = write_profile_template(args.out, overwrite=args.force)
    print(f"Created editable profile config: {out}")
    print(f"Use it with: pdf-parse-guard probe <file.pdf> --engine docling --config \"{out}\"")
    print(f"         or: pdf-parse-guard probe <file.pdf> --engine mineru --config \"{out}\"")
    return 0


def _cmd_rules(args: argparse.Namespace) -> int:
    reg = build_default_registry()
    if args.json:
        payload = [
            {
                "rule_id": r.rule_id,
                "scope": r.scope,
                "default_severity": r.default_severity,
                "engines": list(r.engines),
                "description": r.description,
            }
            for r in reg.list_rules()
        ]
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    print(f"{'RULE_ID':<26} {'SCOPE':<8} {'SEV':<5} {'ENGINES':<22} DESCRIPTION")
    print("-" * 100)
    for r in reg.list_rules():
        print(f"{r.rule_id:<26} {r.scope:<8} {r.default_severity:<5} {','.join(r.engines):<22} {r.description}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    target = Path(args.path).expanduser().resolve()
    if not target.exists():
        raise SystemExit(f"Path not found: {target}")
    pdfs = [target] if target.is_file() else sorted(p for p in target.rglob("*.pdf") if not p.name.startswith("._"))
    if not pdfs:
        raise SystemExit(f"No PDF files found in: {target}")

    results = []
    for pdf in pdfs:
        prof = detect_pdf_profile(pdf, profile=gp)
        if args.lang:
            prof["lang"] = args.lang
        if args.layer:
            prof["layer"] = args.layer
        if args.genre:
            prof["genre"] = args.genre
        if args.engine == "docling":
            preset = resolve_docling_preset(prof, gp)
            hint = build_docling_hint(pdf, preset)
            py_snippet = build_docling_python_snippet(preset)
        else:
            preset = resolve_mineru_preset(prof, gp)
            hint = build_mineru_hint(pdf, preset)
            py_snippet = None
        item = {"profile": prof, "preset": preset, "suggested_cli": hint}
        if py_snippet:
            item["python_options"] = py_snippet
        results.append(item)

    if args.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2, ensure_ascii=False))
        return 0

    for item in results:
        p = item["profile"]
        d = item["preset"]
        fw = ", ".join(p["font_warnings"]) or "OK"
        print(f"{p['file']} ({p['total_pages']}pp) | {p['lang']}/{p['layer']}/{p['genre']} | fonts={fw}")
        print(f"  -> preset: {d['label']} | {d['reason']}")
        print(f"  -> cli:    {' '.join(item['suggested_cli'])}")
        if item.get("python_options"):
            print("  -> python (recommended for Docling #4082 safety):")
            for line in item["python_options"].splitlines():
                print(f"       {line}")
    return 0


def _cmd_sample(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    pdf = Path(args.path).expanduser().resolve()
    if not pdf.is_file():
        raise SystemExit(f"PDF file not found: {pdf}")
    picks = pick_sample_pages(pdf, profile=gp, limit=args.max_pages, genre_override=args.genre)
    page_nos = [p["page_no"] for p in picks]
    exported: str | None = None
    if args.export_pdf:
        exported = str(export_sample_pdf(pdf, page_nos, args.export_pdf))

    if args.json:
        print(json.dumps({"file": pdf.name, "pages": picks, "exported_pdf": exported}, indent=2, ensure_ascii=False))
        return 0

    print(f"Sample pages for {pdf.name} ({len(picks)} selected):")
    for item in picks:
        print(f"  P.{item['page_no']:<4}  {', '.join(item['reasons'])}")
    if exported:
        print(f"Exported mini-PDF: {exported}")
    return 0


def _extract_pdf_context(pdf_path: Path, max_pages: int = 12) -> tuple[str, bool]:
    """Extract combined text and landscape hint from a source/sample PDF."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    texts: list[str] = []
    landscape_cnt = 0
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
        is_landscape = landscape_cnt > (count / 2)
    finally:
        doc.close()
    return "\n".join(texts), is_landscape


def _cmd_check(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    md_path = Path(args.markdown).expanduser().resolve()
    if not md_path.is_file():
        raise SystemExit(f"Markdown file not found: {md_path}")
    pdf_p: Path | None = None
    has_pdf = False
    pdf_text = ""
    is_landscape = False
    if args.pdf:
        pdf_p = Path(args.pdf).expanduser().resolve()
        if not pdf_p.is_file():
            raise SystemExit(f"PDF file not found: {pdf_p}")
        has_pdf = True
        pdf_text, is_landscape = _extract_pdf_context(pdf_p)

    md_text = md_path.read_text(encoding="utf-8")
    ctx = PageContext(
        page_no=1,
        lang_profile=args.lang,
        genre=args.genre,
        layer=args.layer,
        engine=args.engine,
        has_pdf=has_pdf,
        pdf_text=pdf_text,
        is_landscape=is_landscape,
        parsed_md=md_text,
        parsed_text=md_text,
    )
    reg = build_default_registry()
    disabled = set(args.disable_rule or [])
    findings = reg.evaluate(ctx, engine=args.engine, profile=gp, disabled=disabled)
    finding_dicts = [f.to_dict() for f in findings]
    grade = compute_composite_grade([{"page_no": 1, "findings": finding_dicts}])

    if args.html:
        out_html = Path(args.html).expanduser().resolve()
        out_html.parent.mkdir(parents=True, exist_ok=True)
        out_html.write_text(
            render_check_html(
                f"pdf-parse-guard check: {md_path.name}",
                md_text,
                finding_dicts,
                image_base_dir=md_path.parent,
                pdf_path=pdf_p,
            ),
            encoding="utf-8",
        )
        stream = sys.stderr if args.json else sys.stdout
        print(f"Wrote HTML report: {out_html}", file=stream)
        if args.open:
            open_html_report(out_html)

    if args.json:
        payload = {
            "engine": args.engine,
            "pdf": pdf_p.name if pdf_p else md_path.name,
            "file": md_path.name,
            "lang": args.lang,
            "genre": args.genre,
            "layer": args.layer,
            "elapsed_sec": args.elapsed,
            "composite_grade": grade,
            "grade": grade,
            "pages": [
                {
                    "page_no": 1,
                    "text_len": len(re.sub(r"\s+", "", md_text)),
                    "findings": finding_dicts,
                }
            ],
            "findings": finding_dicts,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(f"{md_path.name} | engine={args.engine} | grade={grade['grade']}")
    if not findings:
        print("  OK: no invariant findings triggered.")
    else:
        for f in findings:
            print(f"  [{f.severity.upper()}] {f.rule_id}: {f.message}")
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    items = load_summary_items(args.summaries)
    report = build_comparison_report(items)
    if args.out:
        out_p = Path(args.out).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(report, encoding="utf-8")
        print(f"Wrote comparison report: {out_p}")
    else:
        print(report)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pdf-parse-guard", description="Preflight font probe, invariant QA, and crop fallback guard for PDF parsers.")
    sub = ap.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Generate an editable TOML profile config for your hardware/workflow.")
    p_init.add_argument("-o", "--out", default="pdf-parse-guard.local.toml")
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=_cmd_init)

    p_rules = sub.add_parser("rules", help="List all registered QA rules.")
    p_rules.add_argument("--json", action="store_true", help="Output rules as structured JSON.")
    p_rules.set_defaults(func=_cmd_rules)

    p_probe = sub.add_parser("probe", help="Inspect PDF font health and output engine-specific preset parameters.")
    p_probe.add_argument("path", help="PDF file or directory.")
    p_probe.add_argument("--engine", choices=["docling", "mineru"], required=True, help="Target engine (presets are strictly separated; no cross-engine routing).")
    p_probe.add_argument("--config", help="Optional TOML profile override.")
    p_probe.add_argument("--lang", choices=["en", "de", "zh", "multi"])
    p_probe.add_argument("--layer", choices=["native", "broken", "scan"])
    p_probe.add_argument("--genre", choices=["stem_textbook", "eng_handbook", "code_book", "slides", "dictionary", "general"])
    p_probe.add_argument("--json", action="store_true")
    p_probe.set_defaults(func=_cmd_probe)

    p_sample = sub.add_parser("sample", help="Pick the riskiest representative pages for human spot-checking (zero heavy deps).")
    p_sample.add_argument("path", help="PDF file path.")
    p_sample.add_argument("--max-pages", type=int, default=6)
    p_sample.add_argument("--genre", choices=["stem_textbook", "eng_handbook", "code_book", "slides", "dictionary", "general"], help="Override detected genre priority.")
    p_sample.add_argument("--export-pdf", help="Optional path to slice selected pages into a lightweight mini-PDF.")
    p_sample.add_argument("--config", help="Optional TOML profile override.")
    p_sample.add_argument("--json", action="store_true")
    p_sample.set_defaults(func=_cmd_sample)

    p_check = sub.add_parser("check", help="Run invariant QA rules on a parsed Markdown file.")
    p_check.add_argument("markdown", help="Path to parsed Markdown file.")
    p_check.add_argument("--pdf", help="Optional source PDF (e.g. 4-6 page sample.pdf) for side-by-side HTML and PDF-layer rules.")
    p_check.add_argument("--elapsed", type=float, default=None, help="Optional parse duration in seconds (recorded in JSON summary).")
    p_check.add_argument("--engine", choices=["generic", "docling", "mineru", "all"], default="generic")
    p_check.add_argument("--lang", choices=["en", "de", "zh", "multi"], default="en")
    p_check.add_argument("--genre", choices=["stem_textbook", "eng_handbook", "code_book", "slides", "dictionary", "general"], default="stem_textbook")
    p_check.add_argument("--layer", choices=["native", "broken", "scan"], default="native")
    p_check.add_argument("--config", help="Optional TOML profile override.")
    p_check.add_argument("--disable-rule", action="append", help="Rule ID to disable (repeatable).")
    p_check.add_argument("--html", help="Optional path to write standalone HTML QA report.")
    p_check.add_argument("--open", action="store_true", help="Open HTML report in default browser.")
    p_check.add_argument("--json", action="store_true")
    p_check.set_defaults(func=_cmd_check)

    p_cmp = sub.add_parser("compare", help="Build a Markdown comparison table from summary JSON files.")
    p_cmp.add_argument("summaries", nargs="+", help="Two or more *_summary.json paths (optional label=path).")
    p_cmp.add_argument("-o", "--out", help="Output Markdown path.")
    p_cmp.set_defaults(func=_cmd_compare)

    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
