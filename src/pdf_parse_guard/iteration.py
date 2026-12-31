"""Single-book iteration ledger, explore/regression separation, and convergence state machine."""
from __future__ import annotations

import json
import math
import re
import subprocess
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path
from typing import Any

from .config import GuardProfile, load_profile
from .probe import detect_pdf_profile, resolve_docling_preset, resolve_mineru_preset

SCHEMA_VERSION = 2
VALID_ENGINES = ("docling", "mineru")
VALID_MODES = ("explore", "regression")


def _detect_guard_provenance() -> tuple[str, str | None]:
    """Return (guard_version, short_git_commit_or_None) for ledger traceability."""
    try:
        gv = pkg_version("pdf-parse-guard")
    except PackageNotFoundError:
        from . import __version__

        gv = __version__
    commit: str | None = None
    try:
        repo_root = Path(__file__).resolve().parents[2]
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            commit = proc.stdout.strip()
    except Exception:
        commit = None
    return gv, commit


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sanitize_book_id(name: str) -> str:
    stem = Path(name).stem.strip()
    cleaned = re.sub(r"[^\w\-.]+", "_", stem).strip("_")
    return cleaned or "document"


def load_json_file(path: str | Path) -> Any:
    p = Path(path).expanduser().resolve()
    raw = p.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig")
    return json.loads(text)


def load_book_state(path: str | Path) -> dict[str, Any]:
    data = load_json_file(path)
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"Invalid iteration state file (expected schema_version={SCHEMA_VERSION}): {path}")
    return data


def save_book_state(state: dict[str, Any], path: str | Path) -> Path:
    dst = Path(path).expanduser().resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    return dst


def init_book_state(
    pdf_path: str | Path,
    *,
    engine: str,
    profile: GuardProfile | None = None,
    mode: str | None = None,
    lang: str | None = None,
    layer: str | None = None,
    genre: str | None = None,
    tags: dict[str, str] | None = None,
    state_path: str | Path | None = None,
) -> dict[str, Any]:
    """Initialize a new single-book iteration state ledger."""
    if engine not in VALID_ENGINES:
        raise ValueError(f"Unsupported engine '{engine}'; expected one of {VALID_ENGINES}.")
    gp = profile or load_profile()
    prof = detect_pdf_profile(pdf_path, profile=gp)
    if lang:
        prof["lang"] = lang
    if layer:
        prof["layer"] = layer
    if genre:
        prof["genre"] = genre

    if engine == "docling":
        preset = resolve_docling_preset(prof, gp)
    else:
        preset = resolve_mineru_preset(prof, gp)

    it_cfg = gp.resolve_iteration(mode=mode)
    guard_version, guard_commit = _detect_guard_provenance()
    state: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "guard_version": guard_version,
        "guard_commit": guard_commit,
        "created_at": _utc_now_iso(),
        "updated_at": _utc_now_iso(),
        "book_id": _sanitize_book_id(str(prof.get("file", "document"))),
        "engine": engine,
        "total_pages": int(prof.get("total_pages", 0)),
        "lang": str(prof.get("lang", "en")),
        "layer": str(prof.get("layer", "native")),
        "genre": str(prof.get("genre", "stem_textbook")),
        "tags": {str(k): str(v) for k, v in (tags or {}).items()},
        "active_preset": preset,
        "config_snapshot": {
            "mode": str(it_cfg.get("mode", "balanced")),
            "batch_size": int(it_cfg.get("batch_size", 6)),
            "random_slots": int(it_cfg.get("random_slots", 1)),
            "consecutive_ok_rounds": int(it_cfg.get("consecutive_ok_rounds", 2)),
            "preset_consecutive_ok_rounds": int(it_cfg.get("consecutive_ok_rounds", 2)),
            "max_error_warns": int(it_cfg.get("max_error_warns", 0)),
            "min_coverage_pages": int(it_cfg.get("min_coverage_pages", 12)),
            "min_coverage_ratio": float(it_cfg.get("min_coverage_ratio", 0.05)),
            "max_rounds": int(it_cfg.get("max_rounds", 8)),
            "stagnation_rounds": int(it_cfg.get("stagnation_rounds", 2)),
        },
        "seen_pages": [],
        "regression_pages": [],
        "healthy_anchor_pages": [],
        "rounds": [],
        "category_stats": {},
        "rule_stats": {},
        "parameter_trials": [],
        "status": "CONTINUE",
        "stop_reason": None,
        "last_event": "initialized",
        "residual_issues": [],
    }
    if state_path is not None:
        save_book_state(state, state_path)
    return state


def _preset_signature(preset: dict[str, Any]) -> str:
    eng = preset.get("engine")
    if eng == "mineru":
        return f"mineru(tier={preset.get('tier')},ocr={preset.get('ocr_mode')},noimg={bool(preset.get('disable_image_analysis', False))})"
    if eng == "docling":
        return (
            f"docling(ocr={bool(preset.get('do_ocr', False))},"
            f"mode={preset.get('ocr_mode')},"
            f"repl={bool(preset.get('replace_broken_text_layer', False))},"
            f"tbl={bool(preset.get('do_table_structure', True))}/{preset.get('table_mode', 'accurate')},"
            f"form={bool(preset.get('do_formula_enrichment', False))},"
            f"code={bool(preset.get('do_code_enrichment', False))})"
        )
    return str(preset.get("label", eng or "unknown"))


def _extract_pages_from_summaries(
    summaries: list[dict[str, Any]],
    sample_manifest: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], dict[int, str], float | None, bool]:
    """Normalize summary JSONs into page records plus page->category map.

    Returns (page_records, page_cat_map, total_elapsed_sec, is_batch_collapsed).
    """
    page_cat_map: dict[int, str] = {}
    manifest_pages: list[int] = []
    if isinstance(sample_manifest, dict):
        for item in sample_manifest.get("pages") or []:
            if not isinstance(item, dict) or "page_no" not in item:
                continue
            pno = int(item["page_no"])
            manifest_pages.append(pno)
            cat = str(item.get("primary_category") or "")
            if not cat:
                reasons = item.get("reasons") or []
                first = str(reasons[0]) if reasons else ""
                if "font" in first or "pua" in first or "type3" in first or "tounicode" in first:
                    cat = "font_hazard"
                elif first.startswith("genre_priority:"):
                    cat = first.split(":")[-1]
                elif first.startswith("random"):
                    cat = "random"
                else:
                    cat = "span"
            page_cat_map[pno] = cat

    raw_pages: list[dict[str, Any]] = []
    elapsed_vals: list[float] = []
    for s in summaries:
        if not isinstance(s, dict):
            continue
        el = s.get("elapsed_sec", s.get("parse_sec"))
        if isinstance(el, (int, float)):
            elapsed_vals.append(float(el))
        if isinstance(s.get("pages"), list) and s["pages"]:
            for pg in s["pages"]:
                if isinstance(pg, dict):
                    raw_pages.append(
                        {
                            "page_no": int(pg.get("page_no", 1)),
                            "findings": list(pg.get("findings") or []),
                        }
                    )
        elif isinstance(s.get("findings"), list):
            raw_pages.append(
                {
                    "page_no": int(s.get("page_no", 1)),
                    "findings": list(s["findings"]),
                }
            )

    # Detect single-file batch check (e.g. merged mini-PDF checked as page_no=1)
    is_batch_collapsed = (
        len(raw_pages) == 1
        and raw_pages[0]["page_no"] == 1
        and len(manifest_pages) > 1
    )
    elapsed_total = round(sum(elapsed_vals), 3) if elapsed_vals else None
    return raw_pages, page_cat_map, elapsed_total, is_batch_collapsed


def resolve_dynamic_targets(total_pages: int, cfg: dict[str, Any]) -> dict[str, Any]:
    """Compute reachable coverage targets dynamically from PDF length and mode budget.

    - Huge PDFs: caps ``required_coverage`` at ``batch_size * max_rounds`` so clean runs can
      converge inside the mode budget instead of deadlocking on an unreachable percentage.
    - Tiny PDFs (``total_pages <= batch_size``): keeps ``required_coverage == total_pages``
      (100%) and exposes ``effective_batch_size`` / ``is_small_pdf``.
    """
    total = max(0, int(total_pages))
    min_pages = max(1, int(cfg.get("min_coverage_pages", 12)))
    min_ratio = max(0.0, float(cfg.get("min_coverage_ratio", 0.05)))
    batch_size = max(1, int(cfg.get("batch_size", 4)))
    max_rounds = max(1, int(cfg.get("max_rounds", 6)))
    raw_target = max(min_pages, math.ceil(total * min_ratio)) if total > 0 else 0
    capped_to_total = min(total, raw_target)
    budget = batch_size * max_rounds
    req_cov = min(capped_to_total, budget)
    coverage_capped = total > 0 and req_cov < capped_to_total
    eff_ratio = round(req_cov / total, 4) if total > 0 else 0.0
    eff_batch = min(batch_size, total) if total > 0 else batch_size
    min_rounds_for_all = math.ceil(total / batch_size) if total > 0 else 1
    return {
        "required_coverage": req_cov,
        "raw_required_coverage": capped_to_total,
        "coverage_budget": budget,
        "coverage_capped": coverage_capped,
        "effective_coverage_ratio": eff_ratio,
        "effective_batch_size": eff_batch,
        "min_rounds_for_all": min_rounds_for_all,
        "is_small_pdf": 0 < total <= batch_size,
    }


def _required_coverage(state: dict[str, Any]) -> int:
    total = int(state.get("total_pages", 0))
    cfg = state.get("config_snapshot") or {}
    return int(resolve_dynamic_targets(total, cfg)["required_coverage"])


def _update_regression_bank(bank_path: str | Path, state: dict[str, Any]) -> None:
    """Upsert an anonymized converged book entry into an engine-specific regression bank."""
    dst = Path(bank_path).expanduser().resolve()
    if dst.is_file():
        bank = load_json_file(dst)
        if not isinstance(bank, dict):
            bank = {}
    else:
        bank = {}

    engine = state["engine"]
    existing_engine = bank.get("engine")
    if existing_engine and existing_engine != engine:
        raise ValueError(
            f"Regression bank engine mismatch: bank is for '{existing_engine}', refusing to mix '{engine}'."
        )

    bank["schema_version"] = 1
    bank["engine"] = engine
    bank["updated_at"] = _utc_now_iso()
    books = bank.setdefault("books", {})
    books[state["book_id"]] = {
        "book_id": state["book_id"],
        "engine": engine,
        "genre": state["genre"],
        "lang": state["lang"],
        "layer": state["layer"],
        "tags": dict(state.get("tags") or {}),
        "winning_preset": dict(state.get("active_preset") or {}),
        "healthy_anchor_pages": list(state.get("healthy_anchor_pages") or []),
        "regression_pages": list(state.get("regression_pages") or []),
        "seen_count": len(state.get("seen_pages") or []),
        "total_pages": int(state.get("total_pages", 0)),
        "converged_at": _utc_now_iso(),
    }
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(bank, indent=2, ensure_ascii=False), encoding="utf-8")


def evaluate_book_state(state: dict[str, Any]) -> dict[str, Any]:
    """Recompute convergence / circuit-breaker status and residual issues from `state['rounds']`."""
    cfg = state.get("config_snapshot") or {}
    consec_needed = max(1, int(cfg.get("consecutive_ok_rounds", 2)))
    max_err = int(cfg.get("max_error_warns", 0))
    max_rounds = max(1, int(cfg.get("max_rounds", 8)))
    stagnation_n = max(1, int(cfg.get("stagnation_rounds", 2)))
    total_pages = int(state.get("total_pages", 0))
    targets = resolve_dynamic_targets(total_pages, cfg)
    req_cov = int(targets["required_coverage"])
    preset_consec = cfg.get("preset_consecutive_ok_rounds")
    consec_explicitly_overridden = preset_consec is not None and int(consec_needed) != int(preset_consec)

    rounds = state.get("rounds") or []
    explore_rounds = [r for r in rounds if r.get("mode") == "explore"]
    seen_count = len(state.get("seen_pages") or [])

    # Reset streak if latest round was a failing regression check
    latest_round = rounds[-1] if rounds else None
    latest_reg_failed = (
        latest_round is not None
        and latest_round.get("mode") == "regression"
        and int(latest_round.get("effective_warns", 0)) > max_err
    )

    # Compute trailing consecutive OK explore rounds since any failing regression
    last_reg_fail_idx = -1
    for i, r in enumerate(rounds):
        if r.get("mode") == "regression" and int(r.get("effective_warns", 0)) > max_err:
            last_reg_fail_idx = i
    recent_explore = [
        r for r in rounds[last_reg_fail_idx + 1 :] if r.get("mode") == "explore"
    ]
    streak = 0
    for r in reversed(recent_explore):
        if int(r.get("effective_warns", 0)) <= max_err:
            streak += 1
        else:
            break

    state["progress"] = {
        "seen_pages": seen_count,
        "required_coverage": req_cov,
        "raw_required_coverage": int(targets["raw_required_coverage"]),
        "coverage_budget": int(targets["coverage_budget"]),
        "coverage_capped": bool(targets["coverage_capped"]),
        "effective_coverage_ratio": float(targets["effective_coverage_ratio"]),
        "effective_batch_size": int(targets["effective_batch_size"]),
        "is_small_pdf": bool(targets["is_small_pdf"]),
        "clean_streak": streak,
        "required_clean_streak": consec_needed,
        "explore_rounds": len(explore_rounds),
        "max_rounds": max_rounds,
    }

    # Build residual issues summary from unresolved latest warning rules & regression pages
    residual: list[dict[str, Any]] = []
    if state.get("regression_pages") or (
        explore_rounds and int(explore_rounds[-1].get("effective_warns", 0)) > max_err
    ):
        rule_counts: dict[str, int] = {}
        for r in reversed(rounds):
            if int(r.get("effective_warns", 0)) > 0:
                for rid, cnt in (r.get("effective_warn_rules") or {}).items():
                    rule_counts[rid] = rule_counts.get(rid, 0) + int(cnt)
                break
        residual.append(
            {
                "regression_pages": list(state.get("regression_pages") or []),
                "latest_warn_rules": rule_counts,
                "recommendation": "Run `iterate search` for parameter tuning, or `evolve govern --now` / `evolve taxonomy` if warnings persist.",
            }
        )

    if latest_reg_failed:
        state["status"] = "CONTINUE"
        state["stop_reason"] = "regression_failed"
        state["last_event"] = "REGRESSION_FAILED"
        state["residual_issues"] = residual
        return state

    if streak >= consec_needed and seen_count >= req_cov:
        state["status"] = "CONVERGED"
        state["stop_reason"] = (
            "consecutive_ok_and_budget_capped_coverage"
            if targets["coverage_capped"]
            else "consecutive_ok_and_min_coverage"
        )
        state["last_event"] = "CONVERGED"
        state["residual_issues"] = []
        return state

    # Small PDFs covered 100% cleanly within preset budget should converge rather than trip pool_exhausted.
    if (
        targets["is_small_pdf"]
        and seen_count >= total_pages
        and streak >= 1
        and not state.get("regression_pages")
        and not consec_explicitly_overridden
    ):
        state["status"] = "CONVERGED"
        state["stop_reason"] = "full_pdf_covered_clean"
        state["last_event"] = "CONVERGED"
        state["residual_issues"] = []
        return state

    # Circuit breakers
    if len(explore_rounds) >= max_rounds:
        state["status"] = "TRIPPED"
        state["stop_reason"] = "max_rounds_reached"
        state["last_event"] = "TRIPPED"
        state["residual_issues"] = residual
        return state

    if total_pages > 0 and seen_count >= total_pages:
        state["status"] = "TRIPPED"
        state["stop_reason"] = "pool_exhausted"
        state["last_event"] = "TRIPPED"
        state["residual_issues"] = residual
        return state

    # Stagnation breaker: last (stagnation_rounds + 1) explore rounds all > max_err and non-decreasing
    win = stagnation_n + 1
    if len(explore_rounds) >= win:
        tail = [int(r.get("effective_warns", 0)) for r in explore_rounds[-win:]]
        if all(w > max_err for w in tail) and all(tail[i] >= tail[i - 1] for i in range(1, len(tail))):
            state["status"] = "TRIPPED"
            state["stop_reason"] = "stagnation_detected"
            state["last_event"] = "TRIPPED"
            state["residual_issues"] = residual
            return state

    state["status"] = "CONTINUE"
    state["stop_reason"] = None
    state["last_event"] = "ROUND_RECORDED"
    state["residual_issues"] = residual
    return state


def record_round(
    state: dict[str, Any],
    summaries: list[dict[str, Any]],
    *,
    sample_manifest: dict[str, Any] | None = None,
    mode: str = "explore",
    preset_override: dict[str, Any] | None = None,
    false_positives: list[str] | set[str] | None = None,
    bank_path: str | Path | None = None,
    vlm_review: dict[str, Any] | None = None,
    require_vlm_review: bool = False,
) -> dict[str, Any]:
    """Record one explore or regression round into `state` and evaluate status."""
    if mode not in VALID_MODES:
        raise ValueError(f"Invalid mode '{mode}'; expected one of {VALID_MODES}.")

    if preset_override is not None:
        state["active_preset"] = dict(preset_override)
    preset = dict(state.get("active_preset") or {})
    preset_sig = _preset_signature(preset)
    fp_set = {str(r).strip() for r in (false_positives or ()) if str(r).strip()}

    raw_pages, page_cat_map, elapsed_total, is_batch_collapsed = _extract_pages_from_summaries(
        summaries, sample_manifest
    )

    warn_rules: dict[str, int] = {}
    fp_rules: dict[str, int] = {}
    eff_warn_rules: dict[str, int] = {}
    warn_pages: set[int] = set()
    clean_pages: set[int] = set()

    for pg in raw_pages:
        pno = int(pg["page_no"])
        page_has_eff_warn = False
        for f in pg.get("findings") or []:
            if f.get("severity") != "warn":
                continue
            rid = str(f.get("rule_id", "unknown"))
            warn_rules[rid] = warn_rules.get(rid, 0) + 1
            if rid in fp_set:
                fp_rules[rid] = fp_rules.get(rid, 0) + 1
            else:
                eff_warn_rules[rid] = eff_warn_rules.get(rid, 0) + 1
                page_has_eff_warn = True
        if is_batch_collapsed:
            target_pages = sorted(page_cat_map.keys())
        else:
            target_pages = [pno]
        if page_has_eff_warn:
            warn_pages.update(target_pages)
        else:
            clean_pages.update(target_pages)

    round_pages = sorted(set(page_cat_map.keys()) | warn_pages | clean_pages)
    vlm_status: dict[str, Any] | None = None
    vlm_reviewed = False
    if vlm_review is not None:
        from .review import validate_vlm_review

        vlm_status = validate_vlm_review(vlm_review, expected_pages=round_pages)
        vlm_reviewed = bool(vlm_status["all_reviewed"])
        if not vlm_reviewed:
            raise ValueError(
                f"VLM review incomplete: missing reviewed=true for page(s) {vlm_status['missing_pages']}."
            )
    elif require_vlm_review:
        raise ValueError(
            "VLM review required (--require-vlm-review), but no --vlm-review manifest was provided."
        )
    total_warns = sum(warn_rules.values())
    total_fps = sum(fp_rules.values())
    effective_warns = sum(eff_warn_rules.values())

    # Update seen / regression / healthy anchor page lists
    if mode == "explore":
        seen = set(state.get("seen_pages") or [])
        seen.update(round_pages)
        state["seen_pages"] = sorted(seen)

        reg = set(state.get("regression_pages") or [])
        reg.update(warn_pages)
        state["regression_pages"] = sorted(reg)

        anchors = list(state.get("healthy_anchor_pages") or [])
        for pno in sorted(clean_pages):
            if pno not in warn_pages and pno not in anchors and len(anchors) < 6:
                anchors.append(pno)
        state["healthy_anchor_pages"] = sorted(anchors)
    else:
        # Regression round: keep track of failing pages; do NOT inflate unseen seen_pages.
        reg = set(state.get("regression_pages") or [])
        reg.update(warn_pages)
        state["regression_pages"] = sorted(reg)

    # Update category_stats for explore rounds (feeds sampling priority evolution)
    if mode == "explore":
        cat_stats = state.setdefault("category_stats", {})
        if is_batch_collapsed:
            cats = sorted({c for c in page_cat_map.values() if c})
            for cat in cats:
                entry = cat_stats.setdefault(cat, {"sampled": 0, "warn_hits": 0})
                entry["sampled"] += 1
                if effective_warns > 0:
                    entry["warn_hits"] += 1
        else:
            for pno in round_pages:
                cat = page_cat_map.get(pno, "span")
                entry = cat_stats.setdefault(cat, {"sampled": 0, "warn_hits": 0})
                entry["sampled"] += 1
                if pno in warn_pages:
                    entry["warn_hits"] += 1

    # Update rule_stats (tracks total hits vs explicit false positives)
    rule_stats = state.setdefault("rule_stats", {})
    for rid, cnt in warn_rules.items():
        entry = rule_stats.setdefault(rid, {"hits": 0, "false_positives": 0})
        entry["hits"] += int(cnt)
    for rid, cnt in fp_rules.items():
        entry = rule_stats.setdefault(rid, {"hits": 0, "false_positives": 0})
        entry["false_positives"] += int(cnt)

    # Update parameter_trials for guided search / Pareto ranking
    trials = state.setdefault("parameter_trials", [])
    trial = next((t for t in trials if t.get("signature") == preset_sig), None)
    if trial is None:
        trial = {
            "signature": preset_sig,
            "preset": preset,
            "explore_warns": 0,
            "regression_warns": 0,
            "elapsed_sec": elapsed_total,
            "rounds": 0,
            "warn_rules": {},
        }
        trials.append(trial)
    trial["rounds"] += 1
    if mode == "explore":
        trial["explore_warns"] += effective_warns
    else:
        trial["regression_warns"] += effective_warns
    if elapsed_total is not None:
        trial["elapsed_sec"] = (
            elapsed_total
            if trial.get("elapsed_sec") is None
            else round(float(trial["elapsed_sec"]) + elapsed_total, 3)
        )
    twr = trial.setdefault("warn_rules", {})
    for rid, cnt in eff_warn_rules.items():
        twr[rid] = twr.get(rid, 0) + int(cnt)

    round_entry = {
        "round_index": len(state.get("rounds") or []) + 1,
        "recorded_at": _utc_now_iso(),
        "mode": mode,
        "preset_signature": preset_sig,
        "pages": round_pages,
        "attribution": "batch_collapsed" if is_batch_collapsed else "per_page",
        "elapsed_sec": elapsed_total,
        "total_warns": total_warns,
        "false_positive_warns": total_fps,
        "effective_warns": effective_warns,
        "warn_rules": warn_rules,
        "false_positive_rules": fp_rules,
        "effective_warn_rules": eff_warn_rules,
        "warn_pages": sorted(warn_pages),
        "vlm_reviewed": vlm_reviewed,
        "vlm_review_summary": vlm_status,
    }
    state.setdefault("rounds", []).append(round_entry)
    state["updated_at"] = _utc_now_iso()

    evaluate_book_state(state)

    if state["status"] == "CONVERGED" and require_vlm_review and not vlm_reviewed:
        state["status"] = "CONTINUE"
        state["stop_reason"] = "vlm_review_required"

    if state["status"] == "CONVERGED" and bank_path is not None:
        _update_regression_bank(bank_path, state)

    return state
