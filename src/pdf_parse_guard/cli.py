"""Command-line interface for pdf-parse-guard."""
from __future__ import annotations

import argparse
import ctypes
import json
import locale
import os
import re
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .adapters.docling_cli import build_docling_hint, build_docling_python_snippet
from .adapters.mineru_cli import build_mineru_hint
from .compare import build_comparison_report, load_summary_items
from .config import GuardProfile, load_profile, write_profile_template
from .contribute import (
    build_contribution_bundle,
    build_contribution_markdown,
    check_bundle_privacy_clean,
)
from .evolution import (
    analyze_governance,
    detect_taxonomy_evolution,
    load_workspace_states,
    suggest_sampling_priorities,
    write_priority_updates,
)
from .generalize import (
    apply_first_stage_generalization,
    empty_book_cache,
    empty_secondary_library,
    load_store,
    merge_cache_into_secondary,
    render_secondary_toml_summary,
    save_store,
)
from .iteration import (
    init_book_state,
    load_book_state,
    load_json_file,
    record_round,
    resolve_dynamic_targets,
    save_book_state,
)
from .probe import (
    aggregate_pdf_page_meta,
    detect_pdf_profile,
    export_sample_pdf,
    parse_pages_spec,
    pick_sample_pages,
    resolve_docling_preset,
    resolve_mineru_preset,
)
from .report import open_html_report, render_check_html
from .review import prepare_vlm_review, strip_embedded_images
from .rules.base import build_default_registry, compute_composite_grade, derive_page_action
from .rules.context import PageContext
from .runner import execute_single_engine_run
from .search import suggest_next_trial


def _validate_genre_arg(genre: str | None, gp: GuardProfile) -> None:
    if not genre:
        return
    known = gp.known_genres()
    if known and genre not in known:
        raise SystemExit(
            f"Unknown genre '{genre}'. Known genres: {', '.join(known)}. "
            "Define custom or split genres under [genres.<name>] in your profile TOML."
        )


def _cmd_init(args: argparse.Namespace) -> int:
    out = write_profile_template(args.out, overwrite=args.force)
    print(f"Created editable profile config: {out}")
    print(f"Use it with: pdf-parse-guard precheck <file.pdf> --engine docling --config \"{out}\"")
    print(f"         or: pdf-parse-guard precheck <file.pdf> --engine mineru --config \"{out}\"")
    return 0


def _cmd_rules(args: argparse.Namespace) -> int:
    gp = load_profile(args.config) if args.config else None
    reg = build_default_registry()
    rules = reg.filter_rules(
        genre=args.genre,
        profile=gp,
        layer=args.layer,
        status=args.status,
        library=args.library,
        action_class=args.action_class,
    )
    if args.json:
        payload = [
            {
                "rule_id": r.rule_id,
                "scope": r.scope,
                "default_severity": r.default_severity,
                "library": r.library,
                "action_class": r.action_class,
                "engines": list(r.engines),
                "genres": list(r.genres),
                "layer": r.layer,
                "status": r.status,
                "description": r.description,
            }
            for r in rules
        ]
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    print(f"{'RULE_ID':<26} {'LIB':<10} {'ACTION':<12} {'SEV':<5} {'LAYER':<16} {'STATUS':<10} DESCRIPTION")
    print("-" * 128)
    for r in rules:
        print(f"{r.rule_id:<26} {r.library:<10} {r.action_class:<12} {r.default_severity:<5} {r.layer:<16} {r.status:<10} {r.description}")
    return 0


def detect_ui_lang(override: str | None = None) -> str:
    """Detect user UI language ('en' or 'zh') for human-readable progress messages."""
    if override in ("en", "zh"):
        return override
    env_override = (os.environ.get("PDF_PARSE_GUARD_LANG") or "").strip().lower()
    if env_override.startswith("zh"):
        return "zh"
    if env_override.startswith("en"):
        return "en"
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(key) or "").strip().lower()
        if val.startswith("zh"):
            return "zh"
    try:
        loc = (locale.getlocale()[0] or "").lower()
    except Exception:
        loc = ""
    if loc.startswith("zh") or "chinese" in loc:
        return "zh"
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if (lang_id & 0x3FF) == 0x04:
                return "zh"
        except Exception:
            pass
    return "en"


def _format_cli_hint(tokens: list[str]) -> str:
    """Format CLI tokens for copy-paste, quoting any token containing whitespace."""
    return " ".join(f'"{t}"' if any(ch.isspace() for ch in t) else t for t in tokens)


def _format_progress_line(state: dict[str, Any], ui_lang: str = "en") -> str:
    """Format single-line human-readable iteration progress from state['progress']."""
    prog = state.get("progress")
    if isinstance(prog, dict):
        seen = int(prog.get("seen_pages", len(state.get("seen_pages") or [])))
        req_cov = int(prog.get("required_coverage", 0))
        raw_req = int(prog.get("raw_required_coverage", req_cov))
        cov_capped = bool(prog.get("coverage_capped", False))
        streak = int(prog.get("clean_streak", 0))
        req_streak = int(prog.get("required_clean_streak", 0))
        exp = int(prog.get("explore_rounds", 0))
        max_r = int(prog.get("max_rounds", 0))
    else:
        cfg = state.get("config_snapshot") or {}
        seen = len(state.get("seen_pages") or [])
        total = int(state.get("total_pages", 0))
        dt = resolve_dynamic_targets(total, cfg)
        req_cov = int(dt["required_coverage"])
        raw_req = int(dt["raw_required_coverage"])
        cov_capped = bool(dt["coverage_capped"])
        streak = 0
        req_streak = int(cfg.get("consecutive_ok_rounds", 2))
        exp = sum(1 for r in (state.get("rounds") or []) if r.get("mode") == "explore")
        max_r = int(cfg.get("max_rounds", 8))
    cap_suffix = ""
    if cov_capped and raw_req > req_cov:
        cap_suffix = f"（预算封顶，原目标 {raw_req}）" if ui_lang == "zh" else f" (budget-capped from {raw_req})"
    if ui_lang == "zh":
        return f"覆盖 {seen}/{req_cov} 页{cap_suffix} | 连续达标 {streak}/{req_streak} 轮 | 探索轮次 {exp}/{max_r}"
    return (
        f"coverage={seen}/{req_cov} pages{cap_suffix} | "
        f"clean_streak={streak}/{req_streak} rounds | "
        f"explore_rounds={exp}/{max_r}"
    )


def _cmd_probe(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    _validate_genre_arg(args.genre, gp)
    ui_lang = detect_ui_lang(getattr(args, "ui_lang", None))
    target = Path(args.path).expanduser().resolve()
    if not target.exists():
        raise SystemExit(f"Path not found: {target}")
    pdfs = [target] if target.is_file() else sorted(p for p in target.rglob("*.pdf") if not p.name.startswith("._"))
    if not pdfs:
        raise SystemExit(f"No PDF files found in: {target}")

    results = []
    for idx, pdf in enumerate(pdfs, start=1):
        if len(pdfs) > 1:
            msg = (
                f"[{idx}/{len(pdfs)}] 正在体检 {pdf.name} ..."
                if ui_lang == "zh"
                else f"[{idx}/{len(pdfs)}] Probing {pdf.name} ..."
            )
            print(msg, file=sys.stderr, flush=True)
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
        if args.secondary:
            sec = load_store(args.secondary, default_fn=lambda: empty_secondary_library(engine=args.engine))
            fonts_seen = " ".join(
                list(prof.get("proprietary_math_fonts") or [])
                + list(prof.get("symbolic_latin_no_tounicode_fonts") or [])
                + list(prof.get("legacy_diff_coded_fonts") or [])
                + list(prof.get("legacy_diff_coded_glyphs") or [])
            )
            local_hits: list[dict[str, Any]] = []
            for r in sec.get("precheck") or []:
                pat = str(r.get("pattern") or "")
                if pat and fonts_seen:
                    try:
                        if re.search(pat, fonts_seen, re.IGNORECASE):
                            local_hits.append({"rule_id": r.get("rule_id"), "action_class": r.get("action_class"), "pattern": pat})
                    except re.error:
                        if pat.lower() in fonts_seen.lower():
                            local_hits.append({"rule_id": r.get("rule_id"), "action_class": r.get("action_class"), "pattern": pat})
            item["local_rule_hits"] = local_hits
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
        print(f"  -> cli:    {_format_cli_hint(item['suggested_cli'])}")
        if item.get("python_options"):
            print("  -> python (recommended for Docling #4082 safety):")
            for line in item["python_options"].splitlines():
                print(f"       {line}")
    return 0


def _cmd_sample(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    _validate_genre_arg(args.genre, gp)
    pdf = Path(args.path).expanduser().resolve()
    if not pdf.is_file():
        raise SystemExit(f"PDF file not found: {pdf}")

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf))
    total = len(doc)
    doc.close()

    excluded: set[int] = set()
    round_num = args.round
    random_slots = args.random_slots
    genre_override = args.genre

    if args.state:
        st = load_book_state(args.state)
        excluded.update(int(p) for p in (st.get("seen_pages") or []))
        if round_num is None:
            explore_cnt = sum(1 for r in (st.get("rounds") or []) if r.get("mode") == "explore")
            round_num = explore_cnt + 1
        if random_slots is None:
            random_slots = int((st.get("config_snapshot") or {}).get("random_slots", gp.iteration.get("random_slots", 0)))
        if genre_override is None:
            genre_override = str(st.get("genre") or "") or None

    if args.exclude_pages:
        excluded.update(parse_pages_spec(args.exclude_pages, total))

    effective_round = int(round_num) if round_num is not None else 1
    effective_random = int(random_slots) if random_slots is not None else 0

    picks = pick_sample_pages(
        pdf,
        profile=gp,
        limit=args.max_pages,
        genre_override=genre_override,
        exclude_pages=excluded,
        round_num=effective_round,
        random_slots=effective_random,
        seed=args.seed,
    )
    page_nos = [p["page_no"] for p in picks]
    exported: str | None = None
    if args.export_pdf and page_nos:
        exported = str(export_sample_pdf(pdf, page_nos, args.export_pdf))

    payload = {
        "file": pdf.name,
        "round": effective_round,
        "excluded_count": len(excluded),
        "random_slots": effective_random,
        "pages": picks,
        "exported_pdf": exported,
    }
    if args.json_out:
        out_json = Path(args.json_out).expanduser().resolve()
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        stream = sys.stderr if args.json else sys.stdout
        print(f"Wrote sample manifest: {out_json}", file=stream)

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(f"Sample pages for {pdf.name} (round={effective_round}, {len(picks)} selected, {len(excluded)} excluded):")
    for item in picks:
        print(f"  P.{item['page_no']:<4}  [{item.get('source', 'sample')}] {', '.join(item['reasons'])}")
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


def _is_pdf_blank(pdf_path: Path, max_dark_ratio: float = 0.001) -> bool:
    """Return True if all pages in `pdf_path` are visually blank at low-res grayscale."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        if len(doc) == 0:
            return False
        for i in range(len(doc)):
            bm = doc[i].render(scale=0.15, grayscale=True)
            raw = bytes(bm.buffer)
            w, h, stride = bm.width, bm.height, bm.stride
            total = w * h
            if total <= 0:
                continue
            dark = 0
            for y in range(h):
                row = raw[y * stride : y * stride + w]
                dark += sum(1 for b in row if b < 200)
            if (dark / total) >= max_dark_ratio:
                return False
        return True
    except Exception:
        return False
    finally:
        doc.close()


def _cmd_check(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    _validate_genre_arg(args.genre, gp)
    md_path = Path(args.markdown).expanduser().resolve()
    if not md_path.is_file():
        raise SystemExit(f"Markdown file not found: {md_path}")
    pdf_p: Path | None = None
    has_pdf = False
    pdf_text = ""
    is_landscape = False
    font_stats: dict[str, Any] = {}
    annot_stats: dict[str, int] = {}
    if args.pdf:
        pdf_p = Path(args.pdf).expanduser().resolve()
        if not pdf_p.is_file():
            raise SystemExit(f"PDF file not found: {pdf_p}")
        has_pdf = True
        pdf_text, is_landscape = _extract_pdf_context(pdf_p)
        pua_bullet_max = int((gp.probe or {}).get("pua_bullet_max_unique", 2))
        font_stats, annot_stats = aggregate_pdf_page_meta(pdf_p, max_pages=12, pua_bullet_max_unique=pua_bullet_max)

    md_text = md_path.read_text(encoding="utf-8")
    source_is_blank = bool(has_pdf and pdf_p and not md_text.strip() and _is_pdf_blank(pdf_p))
    pno = int(args.page_no)
    ctx = PageContext(
        page_no=pno,
        lang_profile=args.lang,
        genre=args.genre,
        layer=args.layer,
        engine=args.engine,
        has_pdf=has_pdf,
        pdf_text=pdf_text,
        is_landscape=is_landscape,
        source_is_blank=source_is_blank,
        parsed_md=md_text,
        parsed_text=md_text,
        font_stats=font_stats,
        annot_stats=annot_stats,
    )
    reg = build_default_registry()
    disabled = set(args.disable_rule or [])
    findings = reg.evaluate(ctx, engine=args.engine, profile=gp, disabled=disabled)
    finding_dicts = [f.to_dict() for f in findings]
    grade = compute_composite_grade([{"page_no": pno, "findings": finding_dicts}])
    page_action = {"page_no": pno, **derive_page_action(finding_dicts)}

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

    clean_md_for_len, stripped_img_cnt = strip_embedded_images(md_text)
    local_hits: list[dict[str, Any]] = []
    if args.secondary:
        sec = load_store(args.secondary, default_fn=lambda: empty_secondary_library(engine=args.engine))
        for r in sec.get("postcheck") or []:
            pat = str(r.get("pattern") or "")
            if not pat:
                continue
            try:
                if re.search(pat, clean_md_for_len):
                    local_hits.append({"rule_id": r.get("rule_id"), "action_class": r.get("action_class"), "pattern": pat})
            except re.error:
                if pat in clean_md_for_len:
                    local_hits.append({"rule_id": r.get("rule_id"), "action_class": r.get("action_class"), "pattern": pat})

    payload: dict[str, Any] | None = None
    if args.json or args.json_out:
        payload = {
            "engine": args.engine,
            "pdf": pdf_p.name if pdf_p else md_path.name,
            "file": md_path.name,
            "lang": args.lang,
            "genre": args.genre,
            "layer": args.layer,
            "elapsed_sec": args.elapsed,
            "stripped_base64_images": stripped_img_cnt,
            "composite_grade": grade,
            "grade": grade,
            "pages": [
                {
                    "page_no": pno,
                    "text_len": len(re.sub(r"\s+", "", clean_md_for_len)),
                    "action": page_action["action"],
                    "findings": finding_dicts,
                }
            ],
            "page_actions": [page_action],
            "findings": finding_dicts,
            "local_rule_hits": local_hits,
        }

    if args.json_out and payload is not None:
        out_json = Path(args.json_out).expanduser().resolve()
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        stream = sys.stderr if args.json else sys.stdout
        print(f"Wrote JSON summary: {out_json}", file=stream)

    if args.json and payload is not None:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    print(f"{md_path.name} (P.{pno}) | engine={args.engine} | grade={grade['grade']} | action={page_action['action']}")
    if not findings:
        print("  OK: no invariant findings triggered.")
    else:
        for f in findings:
            print(f"  [{f.severity.upper()}/{f.action_class}] {f.rule_id}: {f.message}")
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


def _parse_tags(raw_tags: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in raw_tags or []:
        if "=" not in item:
            raise SystemExit(f"Invalid --tag '{item}'; expected key=value.")
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _cmd_iterate_init(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    _validate_genre_arg(args.genre, gp)
    tags = _parse_tags(args.tag)
    state = init_book_state(
        args.pdf,
        engine=args.engine,
        profile=gp,
        mode=args.mode,
        lang=args.lang,
        layer=args.layer,
        genre=args.genre,
        tags=tags,
        state_path=args.state,
    )
    if args.json:
        print(json.dumps(state, indent=2, ensure_ascii=False))
        return 0
    print(f"Initialized iteration state: {Path(args.state).expanduser().resolve()}")
    print(
        f"  book={state['book_id']} ({state['total_pages']}pp) | engine={state['engine']} | "
        f"{state['lang']}/{state['layer']}/{state['genre']} | mode={state['config_snapshot'].get('mode', 'balanced')}"
    )
    print(f"  active_preset={state['active_preset'].get('label')}")
    dt = resolve_dynamic_targets(int(state["total_pages"]), state["config_snapshot"])
    if dt["coverage_capped"]:
        print(
            f"  dynamic_targets: required_coverage={dt['required_coverage']}/{state['total_pages']} "
            f"(budget-capped from {dt['raw_required_coverage']}; budget={dt['coverage_budget']}pp)"
        )
    elif dt["is_small_pdf"]:
        print(
            f"  dynamic_targets: required_coverage={dt['required_coverage']}/{state['total_pages']} "
            f"(100% small PDF; effective_batch={dt['effective_batch_size']})"
        )
    return 0


def _cmd_prepare_review(args: argparse.Namespace) -> int:
    manifest = load_json_file(args.sample) if args.sample else None
    try:
        res = prepare_vlm_review(args.pdf, args.md, args.out, sample_manifest=manifest, scale=args.scale)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    print(f"[prepare-review] rendered {len(res['pages'])} page PNG(s) + clean MD (stripped {res['stripped_base64_images']} base64 img(s))")
    print(f"  manifest: {res['manifest_path']}")
    print(f"  clean_md: {res['clean_md']}")
    return 0


def _cmd_iterate_record(args: argparse.Namespace) -> int:
    state = load_book_state(args.state)
    summaries = [load_json_file(p) for p in args.summary]
    manifest = load_json_file(args.sample) if args.sample else None
    vlm_review = load_json_file(args.vlm_review) if args.vlm_review else None
    try:
        record_round(
            state,
            summaries,
            sample_manifest=manifest,
            mode=args.mode,
            false_positives=args.false_positive,
            bank_path=args.bank,
            vlm_review=vlm_review,
            require_vlm_review=args.require_vlm_review,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    save_book_state(state, args.state)
    if args.json:
        print(json.dumps(state, indent=2, ensure_ascii=False))
        return 0
    ui_lang = detect_ui_lang(getattr(args, "ui_lang", None))
    latest = state["rounds"][-1]
    print(
        f"Recorded round #{latest['round_index']} ({latest['mode']}) | "
        f"effective_warns={latest['effective_warns']} | status={state['status']}"
        + (f" ({state['stop_reason']})" if state.get("stop_reason") else "")
    )
    print(f"  seen={len(state['seen_pages'])}/{state['total_pages']} | regression_pages={state['regression_pages']}")
    if not latest.get("vlm_reviewed"):
        msg = (
            "  提示: 本轮未传入 --vlm-review 逐页核验回执（若为 VLM 迭代循环，请先 prepare-review 并逐页打开原图核验）。"
            if ui_lang == "zh"
            else "  note: recorded without --vlm-review checklist (for VLM loops, run prepare-review and inspect all page PNGs first)."
        )
        print(msg)
    prog_label = "进度" if ui_lang == "zh" else "progress"
    print(f"  {prog_label}: {_format_progress_line(state, ui_lang=ui_lang)}")
    if args.bank:
        if state["status"] == "CONVERGED":
            resolved = Path(args.bank).expanduser().resolve()
            if ui_lang == "zh":
                print(f"  回归库: 已更新 {resolved}")
            else:
                print(f"  bank: updated {resolved}")
        else:
            if ui_lang == "zh":
                print(f"  回归库: 暂缓写入（{args.bank} 将在 status=CONVERGED 收敛后自动生成）")
            else:
                print(f"  bank: deferred ({args.bank} writes automatically once status=CONVERGED)")
    return 0


def _cmd_iterate_search(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    state = load_book_state(args.state)
    result = suggest_next_trial(state, profile=gp, optimize_speed=args.optimize_speed)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    print(f"[{result['action']}] engine={result['engine']} genre={result['genre']}")
    print(f"  reason: {result['reason']}")
    if result.get("toml_patch"):
        print("  suggested TOML:")
        for ln in result["toml_patch"].splitlines():
            print(f"    {ln}")
    return 0


def _cmd_iterate_status(args: argparse.Namespace) -> int:
    state = load_book_state(args.state)
    if args.json:
        print(json.dumps(state, indent=2, ensure_ascii=False))
        return 0
    print(
        f"{state['book_id']} | engine={state['engine']} | {state['lang']}/{state['layer']}/{state['genre']} | "
        f"status={state['status']}" + (f" ({state['stop_reason']})" if state.get("stop_reason") else "")
    )
    ui_lang = detect_ui_lang(getattr(args, "ui_lang", None))
    print(f"  rounds={len(state['rounds'])} | seen={len(state['seen_pages'])}/{state['total_pages']} | regression={state['regression_pages']}")
    prog_label = "进度" if ui_lang == "zh" else "progress"
    print(f"  {prog_label}: {_format_progress_line(state, ui_lang=ui_lang)}")
    if state.get("residual_issues"):
        print(f"  residual_issues={len(state['residual_issues'])}")
    return 0


def _cmd_generalize_first(args: argparse.Namespace) -> int:
    cache_path = Path(args.cache).expanduser().resolve()
    issues_raw = load_json_file(args.issues)
    issues = issues_raw.get("issues", []) if isinstance(issues_raw, dict) else issues_raw
    if not isinstance(issues, list):
        raise SystemExit("Expected --issues JSON to be a list of issue objects or {'issues': [...]}.")
    cache = load_store(cache_path, default_fn=lambda: empty_book_cache(book_id=args.book_id or "", engine=args.engine))
    secondary = (
        load_store(args.secondary, default_fn=lambda: empty_secondary_library(engine=args.engine))
        if args.secondary
        else None
    )
    updated_cache, report = apply_first_stage_generalization(cache, issues, secondary=secondary)
    save_store(updated_cache, cache_path)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    print(
        f"[generalize first] added={report['added_count']} deduped={report['deduped_count']} "
        f"skipped_covered={report['skipped_covered_count']} unverified={report['unverified_count']} "
        f"conflicts={report['conflict_count']}"
    )
    print(f"  cache: {cache_path}")
    for cf in report["conflicts"]:
        print(f"  [CONFLICT] {cf['new_rule']} vs {cf['existing_rule']}: {cf['reason']}")
    return 0


def _cmd_generalize_merge(args: argparse.Namespace) -> int:
    cache_path = Path(args.cache).expanduser().resolve()
    sec_path = Path(args.secondary).expanduser().resolve()
    cache = load_store(cache_path, default_fn=lambda: empty_book_cache(book_id=args.book_id or "", engine=args.engine))
    secondary = load_store(sec_path, default_fn=lambda: empty_secondary_library(engine=args.engine))
    updated_sec, cleared_cache, report = merge_cache_into_secondary(cache, secondary, book_id=args.book_id)
    save_store(updated_sec, sec_path)
    save_store(cleared_cache, cache_path)
    if args.toml_out:
        toml_p = Path(args.toml_out).expanduser().resolve()
        toml_p.parent.mkdir(parents=True, exist_ok=True)
        toml_p.write_text(render_secondary_toml_summary(updated_sec), encoding="utf-8")
        report["toml_out"] = str(toml_p)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    print(
        f"[generalize merge] promoted={report['promoted_count']} merged={report['merged_existing_count']} "
        f"subsumed={report['subsumed_count']} moved_left={report['moved_left_count']} "
        f"resolved_conflicts={report['resolved_conflict_count']} cache_cleared=True"
    )
    print(f"  secondary: {sec_path}")
    return 0


def _cmd_export_contribution(args: argparse.Namespace) -> int:
    sec = load_store(args.secondary, default_fn=empty_secondary_library) if args.secondary else None
    profile_text = Path(args.profile).expanduser().resolve().read_text(encoding="utf-8-sig") if args.profile else None
    bundle = build_contribution_bundle(sec, profile_toml_text=profile_text, notes=args.notes or "")
    leaks = check_bundle_privacy_clean(bundle)
    bundle["privacy_check"]["residual_leaks"] = leaks
    if args.out:
        out_p = Path(args.out).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.md_out:
        md_p = Path(args.md_out).expanduser().resolve()
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_p.write_text(build_contribution_markdown(bundle), encoding="utf-8")
    if args.json:
        print(json.dumps(bundle, ensure_ascii=False, indent=2))
        return 0
    print(build_contribution_markdown(bundle))
    if leaks:
        print(f"[WARNING] Residual private strings detected: {leaks}", file=sys.stderr)
    return 0


def _cmd_crop_blocks(args: argparse.Namespace) -> int:
    """Apply element-level fallback cropping to a Markdown file using normalized block bboxes."""
    import pypdfium2 as pdfium
    from .fallback_crop import crop_norm_bbox_to_png, find_replace_span, format_replacement_md, should_crop_item
    from .report import to_mathml

    gp = load_profile(args.config)
    crop_cfg = gp.fallback_crop
    mode = str(args.mode or crop_cfg.get("mode", "auto"))
    md_path = Path(args.markdown).expanduser().resolve()
    pdf_path = Path(args.pdf).expanduser().resolve()
    elems = load_json_file(args.elements)
    if isinstance(elems, dict):
        elems = elems.get("elements", [])
    out_md = Path(args.out).expanduser().resolve() if args.out else md_path
    images_dir = Path(args.images_dir).expanduser().resolve() if args.images_dir else out_md.parent / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    md_text = md_path.read_text(encoding="utf-8")
    doc = pdfium.PdfDocument(str(pdf_path))
    replaced = 0
    skipped = 0
    try:
        for idx, item in enumerate(elems, start=1):
            label = str(item.get("label", ""))
            text = str(item.get("text", ""))
            pno = int(item.get("page_no", 1))
            bbox = item.get("bbox")
            if pno < 1 or pno > len(doc) or not isinstance(bbox, list) or len(bbox) < 4:
                skipped += 1
                continue
            page = doc[pno - 1]
            pw, ph = page.get_size()
            w_pt = abs(float(bbox[2]) - float(bbox[0])) * pw
            h_pt = abs(float(bbox[3]) - float(bbox[1])) * ph
            reason = should_crop_item(
                label, text, w_pt, h_pt, pw, to_mathml_fn=to_mathml, mode=mode, cfg=crop_cfg
            )
            if not reason:
                continue
            span = find_replace_span(label, text, md_text)
            if span is None:
                skipped += 1
                continue
            fname = f"crop_{label}_p{pno}_{idx}.png"
            scale = float(crop_cfg.get("scale", 2.5))
            if args.dry_run:
                repl = format_replacement_md(label, pno, idx, fname, reason)
                md_text = md_text[: span[0]] + repl + md_text[span[1] :]
                replaced += 1
                continue
            try:
                rendered = page.render(scale=scale).to_pil()
            except ModuleNotFoundError as exc:
                raise SystemExit(
                    "crop-blocks requires optional Pillow for PNG rendering: pip install 'pdf-parse-guard[crop]'"
                ) from exc
            if not crop_norm_bbox_to_png(rendered, bbox, images_dir / fname):
                skipped += 1
                continue
            repl = format_replacement_md(label, pno, idx, fname, reason)
            md_text = md_text[: span[0]] + repl + md_text[span[1] :]
            replaced += 1
    finally:
        doc.close()

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(md_text, encoding="utf-8")
    payload = {"out_md": str(out_md), "mode": mode, "replaced": replaced, "skipped": skipped}
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    print(f"[crop-blocks] mode={mode} replaced={replaced} skipped={skipped} -> {out_md}")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    _validate_genre_arg(args.genre, gp)
    meta = execute_single_engine_run(
        args.pdf,
        engine=args.engine,
        out_dir=args.out,
        profile=gp,
        lang=args.lang,
        layer=args.layer,
        genre=args.genre,
        dry_run=args.dry_run,
        max_ocr_ratio=args.max_ocr_ratio,
        engine_bin=args.engine_bin,
    )
    if args.json:
        print(json.dumps(meta, indent=2, ensure_ascii=False))
        return 0
    p = meta["profile"]
    print(f"[run] {p['file']} | engine={meta['engine']} | strategy={meta['strategy']} | preset={meta['preset']['label']}")
    print(f"  precheck_ocr_pages={meta['precheck_ocr_pages']} | rerun_ocr_pages={meta['rerun_ocr_pages']} | rerun_mode={meta['rerun_mode']}")
    print(f"  meta: {Path(meta['out_dir']) / '_run_meta.json'}")
    return 0


def _cmd_evolve_priorities(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    states = load_workspace_states(args.paths, engine=args.engine)
    res = suggest_sampling_priorities(states, profile=gp, min_samples=args.min_samples)
    if args.write_config and res["updates"]:
        out = write_priority_updates(args.write_config, res["updates"])
        res["wrote_config"] = str(out)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    print(f"Analyzed {res['state_count']} state file(s) (min_samples={res['min_samples']}):")
    for genre, info in res["genres"].items():
        mark = "CHANGE" if info["changed"] else "KEEP"
        print(f"  [{mark}] {genre}: {info['suggested']}")
    if res.get("wrote_config"):
        print(f"Updated user TOML: {res['wrote_config']}")
    elif res.get("toml_patch"):
        print("\nSuggested TOML patch:\n" + res["toml_patch"])
    return 0


def _cmd_evolve_taxonomy(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    states = load_workspace_states(args.paths, engine=args.engine)
    res = detect_taxonomy_evolution(states, profile=gp)
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    print(f"Taxonomy audit across {res['state_count']} state file(s):")
    if not res["split_proposals"] and not res["merge_proposals"]:
        print("  No split or merge signals detected.")
        return 0
    for sp in res["split_proposals"]:
        print(f"  [SPLIT] engine={sp['engine']} genre={sp['genre']} signal={sp['signal']} axis={sp['split_axis']}")
        print(sp["toml_patch"].rstrip())
    for mp in res["merge_proposals"]:
        print(f"  [MERGE] engine={mp['engine']} siblings={mp['siblings']} -> parent={mp['parent_genre']}")
        print(f"    {mp['reason']}")
    return 0


def _cmd_evolve_govern(args: argparse.Namespace) -> int:
    gp = load_profile(args.config)
    reg = build_default_registry()
    states = load_workspace_states(args.paths) if args.paths else []
    res = analyze_governance(
        reg,
        profile=gp,
        states=states,
        local_ledger_path=args.ledger,
        secondary_path=args.secondary,
        force_now=args.now,
    )
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    print(
        f"Governance audit | trigger={res['trigger_mode']} | "
        f"triggered={res['consolidation_triggered']} | candidates={res['candidate_count']}/{res['generalize_threshold']}"
    )
    for adv in res["advisory_actions"]:
        print(f"  - {adv}")
    for hf in res.get("high_fp_rules") or []:
        print(f"  [HIGH_FP] {hf['rule_id']}: {hf['false_positives']}/{hf['hits']} ({hf['fp_rate']:.0%}) -> {hf['recommendation']}")
    for cf in res["conflicting_rules"]:
        print(f"  [CONFLICT] {cf['rule_id']}: low_fp={cf['low_fp_books']} high_fp={cf['high_fp_books']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="pdf-parse-guard",
        description="Preflight font probe, invariant QA, adaptive iteration, and crop fallback guard for PDF parsers.",
    )
    ap.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Generate an editable TOML profile config for your hardware/workflow.")
    p_init.add_argument("-o", "--out", default="pdf-parse-guard.local.toml")
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=_cmd_init)

    p_rules = sub.add_parser("rules", help="List all registered QA rules.")
    p_rules.add_argument("--genre", help="Filter rules applicable to a genre (follows extends inheritance).")
    p_rules.add_argument("--layer", help="Filter rules by root-cause layer.")
    p_rules.add_argument("--status", choices=["candidate", "active", "deprecated"], help="Filter by rule lifecycle status.")
    p_rules.add_argument("--library", choices=["precheck", "postcheck"], help="Filter by rule library (PDF precheck vs Markdown postcheck).")
    p_rules.add_argument("--action-class", choices=["hard_page", "hard_block", "review_hint"], help="Filter by action class.")
    p_rules.add_argument("--config", help="Optional TOML profile override.")
    p_rules.add_argument("--json", action="store_true", help="Output rules as structured JSON.")
    p_rules.set_defaults(func=_cmd_rules)

    p_probe = sub.add_parser(
        "precheck",
        aliases=["probe", "classify"],
        help="Classify PDF, resolve engine preset parameters, and precheck PDF-view risk pages.",
    )
    p_probe.add_argument("path", help="PDF file or directory.")
    p_probe.add_argument("--engine", choices=["docling", "mineru"], required=True, help="Target engine (presets are strictly separated; no cross-engine routing).")
    p_probe.add_argument("--config", help="Optional TOML profile override.")
    p_probe.add_argument("--lang", choices=["en", "de", "zh", "multi"])
    p_probe.add_argument("--layer", choices=["native", "broken", "scan"])
    p_probe.add_argument("--genre", help="Override detected genre (supports custom/child genres).")
    p_probe.add_argument("--secondary", help="Optional local secondary dual-library JSON to check for matching local precheck rules.")
    p_probe.add_argument("--ui-lang", choices=["auto", "en", "zh"], default="auto", help="Language for human-readable progress messages.")
    p_probe.add_argument("--json", action="store_true")
    p_probe.set_defaults(func=_cmd_probe)

    p_run = sub.add_parser(
        "run",
        help="Single-engine flow: classify -> precheck -> parse -> postcheck OCR rerun (never switches engines).",
    )
    p_run.add_argument("pdf", help="Source PDF path.")
    p_run.add_argument("--engine", choices=["docling", "mineru"], required=True)
    p_run.add_argument("-o", "--out", required=True, help="Output directory.")
    p_run.add_argument("--config", help="Optional TOML profile override.")
    p_run.add_argument("--lang", choices=["en", "de", "zh", "multi"])
    p_run.add_argument("--layer", choices=["native", "broken", "scan"])
    p_run.add_argument("--genre", help="Override detected genre.")
    p_run.add_argument("--max-ocr-ratio", type=float, default=0.40, help="Escalate to full OCR if triggered pages exceed this ratio.")
    p_run.add_argument("--engine-bin", default=None, help="Optional explicit path to external docling or mineru-kit executable.")
    p_run.add_argument("--dry-run", action="store_true", help="Emit single-engine plan and _run_meta.json without invoking external parser CLI.")
    p_run.add_argument("--json", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_sample = sub.add_parser("sample", help="Pick the riskiest representative pages for spot-checking (supports Seen exclusion).")
    p_sample.add_argument("path", help="PDF file path.")
    p_sample.add_argument("--max-pages", type=int, default=6)
    p_sample.add_argument("--genre", help="Override detected genre priority (supports custom/child genres).")
    p_sample.add_argument("--exclude-pages", help="Comma/range spec of 1-based pages to exclude (e.g. '1,4,10-12').")
    p_sample.add_argument("--state", help="Optional iteration state JSON to auto-exclude seen_pages and advance round.")
    p_sample.add_argument("--round", type=int, default=None, help="Sampling round number (shifts candidate window for round >= 2).")
    p_sample.add_argument("--random-slots", type=int, default=None, help="Number of deterministic unseen random exploration slots.")
    p_sample.add_argument("--seed", type=int, default=None, help="Optional RNG seed for random exploration slots.")
    p_sample.add_argument("--export-pdf", help="Optional path to slice selected pages into a lightweight mini-PDF.")
    p_sample.add_argument("-o", "--json-out", help="Optional path to write UTF-8 sample manifest JSON.")
    p_sample.add_argument("--config", help="Optional TOML profile override.")
    p_sample.add_argument("--json", action="store_true")
    p_sample.set_defaults(func=_cmd_sample)

    p_check = sub.add_parser(
        "postcheck",
        aliases=["check"],
        help="Run postcheck QA rules (bad-page / bad-block / review_hint) on a parsed Markdown file.",
    )
    p_check.add_argument("markdown", help="Path to parsed Markdown file.")
    p_check.add_argument("--pdf", help="Optional source PDF (e.g. 4-6 page sample.pdf) for side-by-side HTML and PDF-layer rules.")
    p_check.add_argument("--page-no", type=int, default=1, help="Original 1-based PDF page number recorded in JSON output.")
    p_check.add_argument("--elapsed", type=float, default=None, help="Optional parse duration in seconds (recorded in JSON summary).")
    p_check.add_argument("--engine", choices=["generic", "docling", "mineru", "all"], default="generic")
    p_check.add_argument("--lang", choices=["en", "de", "zh", "multi"], default="en")
    p_check.add_argument("--genre", default="stem_textbook", help="Document genre (supports custom/child genres).")
    p_check.add_argument("--layer", choices=["native", "broken", "scan"], default="native")
    p_check.add_argument("--config", help="Optional TOML profile override.")
    p_check.add_argument("--disable-rule", action="append", help="Rule ID to disable (repeatable).")
    p_check.add_argument("--secondary", help="Optional local secondary dual-library JSON to report matching local postcheck rules.")
    p_check.add_argument("--html", help="Optional path to write standalone HTML QA report (default off in VLM-driven loops).")
    p_check.add_argument("--open", action="store_true", help="Open HTML report in default browser.")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("-o", "--json-out", help="Optional path to write UTF-8 JSON summary (avoids shell '>' encoding issues on Windows).")
    p_check.set_defaults(func=_cmd_check)

    p_crop = sub.add_parser(
        "crop-blocks",
        help="Replace verifiably broken blocks in Markdown with cropped PDF PNGs (requires normalized bbox JSON).",
    )
    p_crop.add_argument("markdown", help="Input Markdown file path.")
    p_crop.add_argument("--pdf", required=True, help="Source PDF path.")
    p_crop.add_argument("--elements", required=True, help="JSON list of {label, page_no, bbox, text} blocks.")
    p_crop.add_argument("--mode", choices=["auto", "strict", "off"], default=None)
    p_crop.add_argument("--images-dir", help="Optional PNG output directory (defaults to <out>/images).")
    p_crop.add_argument("--dry-run", action="store_true", help="Plan and rewrite Markdown markers without rendering PNGs (no Pillow needed).")
    p_crop.add_argument("-o", "--out", help="Output Markdown path (defaults to overwriting input).")
    p_crop.add_argument("--config", help="Optional TOML profile override.")
    p_crop.add_argument("--json", action="store_true")
    p_crop.set_defaults(func=_cmd_crop_blocks)

    p_cmp = sub.add_parser(
        "compare-reports",
        aliases=["compare"],
        help="Build a Markdown side-by-side table from 2+ postcheck JSON reports (does not call VLM).",
    )
    p_cmp.add_argument("summaries", nargs="+", help="Two or more *_summary.json paths (optional label=path).")
    p_cmp.add_argument("-o", "--out", help="Output Markdown path.")
    p_cmp.set_defaults(func=_cmd_compare)

    # loop / iterate subcommand group
    p_iter = sub.add_parser(
        "loop",
        aliases=["iterate"],
        help="Single-book closed-loop sampling ledger and auxiliary parameter tuning.",
    )
    iter_sub = p_iter.add_subparsers(dest="iterate_command", required=True)

    pi_init = iter_sub.add_parser("init", help="Initialize a single-book iteration state JSON.")
    pi_init.add_argument("pdf", help="Source PDF path.")
    pi_init.add_argument("--engine", choices=["docling", "mineru"], required=True)
    pi_init.add_argument("--state", required=True, help="Output state JSON path.")
    pi_init.add_argument("--config", help="Optional TOML profile override.")
    pi_init.add_argument("--mode", choices=["light", "balanced", "thorough"], default=None, help="Iteration threshold preset (light | balanced | thorough).")
    pi_init.add_argument("--lang", choices=["en", "de", "zh", "multi"])
    pi_init.add_argument("--layer", choices=["native", "broken", "scan"])
    pi_init.add_argument("--genre", help="Override detected genre.")
    pi_init.add_argument("--tag", action="append", help="Optional metadata tag key=value (repeatable).")
    pi_init.add_argument("--json", action="store_true")
    pi_init.set_defaults(func=_cmd_iterate_init)

    pi_rec = iter_sub.add_parser("record", help="Record an explore or regression round into state JSON.")
    pi_rec.add_argument("--state", required=True, help="Iteration state JSON path.")
    pi_rec.add_argument("--summary", nargs="+", required=True, help="One or more check summary JSON files.")
    pi_rec.add_argument("--sample", help="Optional sample manifest JSON (maps pages to sampling categories).")
    pi_rec.add_argument("--mode", choices=["explore", "regression"], default="explore")
    pi_rec.add_argument("--false-positive", action="append", help="Rule ID confirmed as false positive in this round (repeatable).")
    p_prep = sub.add_parser(
        "prepare-review",
        help="Render sample PDF pages to PNGs, strip base64 images from Markdown, and emit a VLM review checklist.",
    )
    p_prep.add_argument("pdf", help="Sample or source PDF path.")
    p_prep.add_argument("--md", required=True, help="Parsed Markdown path.")
    p_prep.add_argument("-o", "--out", required=True, help="Output directory for PNGs, parsed_clean.md, and review_manifest.json.")
    p_prep.add_argument("--sample", help="Optional sample manifest JSON (maps sample pages to original book page numbers).")
    p_prep.add_argument("--scale", type=float, default=1.2, help="PNG render scale (default 1.2).")
    p_prep.add_argument("--json", action="store_true")
    p_prep.set_defaults(func=_cmd_prepare_review)

    pi_rec.add_argument("--bank", help="Optional engine-specific cross-book regression bank JSON path.")
    pi_rec.add_argument("--vlm-review", help="Optional VLM review_manifest.json; rejects recording if any sampled page lacks reviewed=true.")
    pi_rec.add_argument("--require-vlm-review", action="store_true", help="Refuse recording / CONVERGED bank write without a completed --vlm-review manifest.")
    pi_rec.add_argument("--config", help="Optional TOML profile override.")
    pi_rec.add_argument("--ui-lang", choices=["auto", "en", "zh"], default="auto", help="Language for human-readable progress messages.")
    pi_rec.add_argument("--json", action="store_true")
    pi_rec.set_defaults(func=_cmd_iterate_record)

    pi_srch = iter_sub.add_parser("param-tune", aliases=["search"], help="Suggest next auxiliary engine parameter trial (strictly per engine).")
    pi_srch.add_argument("--state", required=True, help="Iteration state JSON path.")
    pi_srch.add_argument("--config", help="Optional TOML profile override.")
    pi_srch.add_argument("--optimize-speed", action="store_true", help="Probe one faster step if current best has 0 warnings.")
    pi_srch.add_argument("--json", action="store_true")
    pi_srch.set_defaults(func=_cmd_iterate_search)

    pi_stat = iter_sub.add_parser("status", help="Inspect current iteration state status.")
    pi_stat.add_argument("--state", required=True, help="Iteration state JSON path.")
    pi_stat.add_argument("--ui-lang", choices=["auto", "en", "zh"], default="auto", help="Language for human-readable progress messages.")
    pi_stat.add_argument("--json", action="store_true")
    pi_stat.set_defaults(func=_cmd_iterate_status)

    p_tune = sub.add_parser("param-tune", help="Shortcut for `loop param-tune`: suggest next engine parameter trial.")
    p_tune.add_argument("--state", required=True, help="Iteration state JSON path.")
    p_tune.add_argument("--config", help="Optional TOML profile override.")
    p_tune.add_argument("--optimize-speed", action="store_true", help="Probe one faster step if current best has 0 warnings.")
    p_tune.add_argument("--json", action="store_true")
    p_tune.set_defaults(func=_cmd_iterate_search)

    # generalize subcommand group (two-stage dual-perspective generalization)
    p_gen = sub.add_parser("generalize", help="Two-stage dual-perspective rule generalization (per-book cache -> secondary library).")
    gen_sub = p_gen.add_subparsers(dest="generalize_command", required=True)

    pg_first = gen_sub.add_parser("first", help="Preliminary per-page generalization into a per-book cache (2 perspective lists).")
    pg_first.add_argument("--cache", required=True, help="Per-book preliminary cache JSON path.")
    pg_first.add_argument("--issues", required=True, help="JSON file listing uncaptured page issues.")
    pg_first.add_argument("--secondary", help="Optional existing secondary library JSON (skips already-covered issues).")
    pg_first.add_argument("--book-id", default="", help="Optional book identifier for new cache creation.")
    pg_first.add_argument("--engine", choices=["generic", "docling", "mineru"], default="generic")
    pg_first.add_argument("--json", action="store_true")
    pg_first.set_defaults(func=_cmd_generalize_first)

    pg_merge = gen_sub.add_parser("merge", help="Secondary generalization: merge per-book cache into formal dual library and clear cache.")
    pg_merge.add_argument("--cache", required=True, help="Per-book preliminary cache JSON path (cleared on success).")
    pg_merge.add_argument("--secondary", required=True, help="User-local formal secondary library JSON path.")
    pg_merge.add_argument("--book-id", default=None, help="Optional book identifier tag.")
    pg_merge.add_argument("--engine", choices=["generic", "docling", "mineru"], default="generic")
    pg_merge.add_argument("--toml-out", help="Optional path to write informational TOML snippet of local rules.")
    pg_merge.add_argument("--json", action="store_true")
    pg_merge.set_defaults(func=_cmd_generalize_merge)

    # maintain / evolve subcommand group
    p_evo = sub.add_parser(
        "maintain",
        aliases=["evolve"],
        help="Cross-book maintenance: sampling-priorities, genres split/merge, and rules governance.",
    )
    evo_sub = p_evo.add_subparsers(dest="evolve_command", required=True)

    pe_pri = evo_sub.add_parser(
        "sampling-priorities",
        aliases=["priorities"],
        help="Re-rank high-risk sampling category order from real hit rates.",
    )
    pe_pri.add_argument("paths", nargs="+", help="Iteration state JSON files or directories.")
    pe_pri.add_argument("--engine", choices=["docling", "mineru"], help="Optional engine filter.")
    pe_pri.add_argument("--min-samples", type=int, default=2, help="Minimum samples before re-ranking a category.")
    pe_pri.add_argument("--config", help="Optional TOML profile override.")
    pe_pri.add_argument("--write-config", help="Write suggested updates into a user-owned TOML file (never bundled default).")
    pe_pri.add_argument("--json", action="store_true")
    pe_pri.set_defaults(func=_cmd_evolve_priorities)

    pe_tax = evo_sub.add_parser(
        "genres",
        aliases=["taxonomy"],
        help="Detect genre split/merge signals across book state files.",
    )
    pe_tax.add_argument("paths", nargs="+", help="Iteration state JSON files or directories.")
    pe_tax.add_argument("--engine", choices=["docling", "mineru"], help="Optional engine filter.")
    pe_tax.add_argument("--config", help="Optional TOML profile override.")
    pe_tax.add_argument("--json", action="store_true")
    pe_tax.set_defaults(func=_cmd_evolve_taxonomy)

    pe_gov = evo_sub.add_parser(
        "rules",
        aliases=["govern"],
        help="Audit candidate rules, conflicts, high-FP rules, and generalization threshold.",
    )
    pe_gov.add_argument("paths", nargs="*", help="Optional iteration state JSON files or directories.")
    pe_gov.add_argument("--ledger", help="Optional local JSON ledger containing candidate_rules.")
    pe_gov.add_argument("--secondary", help="Optional local secondary dual-library JSON to include in governance audit.")
    pe_gov.add_argument("--config", help="Optional TOML profile override.")
    pe_gov.add_argument("--now", action="store_true", help="Trigger generalization audit immediately regardless of soft threshold.")
    pe_gov.add_argument("--json", action="store_true")
    pe_gov.set_defaults(func=_cmd_evolve_govern)

    p_exp = sub.add_parser(
        "export-contribution",
        help="Export sanitized local rules/genres/presets for GitHub PR/Issue community flywheel.",
    )
    p_exp.add_argument("--secondary", help="User-local secondary library JSON.")
    p_exp.add_argument("--profile", help="Optional user-local TOML profile (only genre/rule sections are kept).")
    p_exp.add_argument("--notes", default="", help="Optional short notes (paths/.pdf names auto-redacted).")
    p_exp.add_argument("-o", "--out", help="Output sanitized bundle JSON path.")
    p_exp.add_argument("--md-out", help="Output ready-to-paste GitHub PR/Issue Markdown path.")
    p_exp.add_argument("--json", action="store_true")
    p_exp.set_defaults(func=_cmd_export_contribution)

    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
