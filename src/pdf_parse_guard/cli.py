"""Command-line interface for pdf-parse-guard."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .adapters.docling_cli import build_docling_hint
from .adapters.mineru_cli import build_mineru_hint
from .compare import build_comparison_report, load_summary_items
from .config import load_profile, write_profile_template
from .probe import detect_pdf_profile, resolve_auto_engine
from .report import open_html_report, render_check_html
from .rules.base import build_default_registry, compute_composite_grade
from .rules.context import PageContext


def _cmd_init(args: argparse.Namespace) -> int:
    out = write_profile_template(args.out, overwrite=args.force)
    print(f"Created editable profile config: {out}")
    print(f"Use it with: pdf-parse-guard probe <file.pdf> --config \"{out}\"")
    return 0


def _cmd_rules(_args: argparse.Namespace) -> int:
    reg = build_default_registry()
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
        decision = resolve_auto_engine(prof, gp)
        hint = (
            build_docling_hint(pdf, prof)
            if decision["engine"] == "docling"
            else build_mineru_hint(pdf, decision)
        )
        results.append({"profile": prof, "routing": decision, "suggested_cli": hint})

    if args.json:
        print(json.dumps(results if len(results) > 1 else results[0], indent=2, ensure_ascii=False))
        return 0

    for item in results:
        p = item["profile"]
        d = item["routing"]
        fw = ", ".join(p["font_warnings"]) or "OK"
        print(f"{p['file']} ({p['total_pages']}pp) | {p['lang']}/{p['layer']}/{p['genre']} | fonts={fw}")
        print(f"  -> route: {d['label']} | {d['reason']}")
        if d.get("alt"):
            print(f"  -> alt:   {d['alt']}")
        print(f"  -> cli:   {' '.join(item['suggested_cli'])}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    md_path = Path(args.markdown).expanduser().resolve()
    if not md_path.is_file():
        raise SystemExit(f"Markdown file not found: {md_path}")
    md_text = md_path.read_text(encoding="utf-8")
    ctx = PageContext(
        page_no=1,
        lang_profile=args.lang,
        genre=args.genre,
        layer=args.layer,
        engine=args.engine,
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
            render_check_html(f"pdf-parse-guard check: {md_path.name}", md_text, finding_dicts, image_base_dir=md_path.parent),
            encoding="utf-8",
        )
        print(f"Wrote HTML report: {out_html}")
        if args.open:
            open_html_report(out_html)

    if args.json:
        print(json.dumps({"file": md_path.name, "grade": grade, "findings": finding_dicts}, indent=2, ensure_ascii=False))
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
    p_rules.set_defaults(func=_cmd_rules)

    p_probe = sub.add_parser("probe", help="Inspect PDF font health, layer, language, genre, and suggested engine route.")
    p_probe.add_argument("path", help="PDF file or directory.")
    p_probe.add_argument("--config", help="Optional TOML profile override.")
    p_probe.add_argument("--lang", choices=["en", "de", "zh", "multi"])
    p_probe.add_argument("--layer", choices=["native", "broken", "scan"])
    p_probe.add_argument("--genre", choices=["stem_textbook", "eng_handbook", "code_book", "slides", "dictionary", "general"])
    p_probe.add_argument("--json", action="store_true")
    p_probe.set_defaults(func=_cmd_probe)

    p_check = sub.add_parser("check", help="Run invariant QA rules on a parsed Markdown file.")
    p_check.add_argument("markdown", help="Path to parsed Markdown file.")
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
