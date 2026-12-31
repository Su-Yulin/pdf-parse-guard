"""Cross-book evolution: sampling priority feedback, taxonomy split/merge, and rule governance."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from .config import GuardProfile, apply_toml_patch_to_user_file, load_profile
from .iteration import SCHEMA_VERSION, load_json_file
from .rules.base import RuleRegistry


def load_workspace_states(paths: list[str | Path], *, engine: str | None = None) -> list[dict[str, Any]]:
    """Load v0.2 iteration state JSON files from files or directories."""
    files: list[Path] = []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            files.extend(sorted(p.rglob("*.json")))

    states: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for fp in files:
        if fp in seen:
            continue
        seen.add(fp)
        try:
            data = load_json_file(fp)
        except Exception:
            continue
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            continue
        if "seen_pages" not in data or "engine" not in data:
            continue
        if engine and data.get("engine") != engine:
            continue
        states.append(data)
    return states


def _format_priority_toml(updates: dict[str, list[str]]) -> str:
    if not updates:
        return ""
    lines = ["[sampling.genre_priority]"]
    for genre, cats in sorted(updates.items()):
        arr = ", ".join(json.dumps(c) for c in cats)
        lines.append(f"{genre} = [{arr}]")
    return "\n".join(lines) + "\n"


def suggest_sampling_priorities(
    states: list[dict[str, Any]],
    profile: GuardProfile | None = None,
    *,
    min_samples: int = 2,
) -> dict[str, Any]:
    """Compute empirical failure hit rates per (genre, category) and suggest priority re-ordering."""
    gp = profile or load_profile()
    by_genre: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: {"sampled": 0, "warn_hits": 0}))
    by_lang_genre: dict[str, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(lambda: {"sampled": 0, "warn_hits": 0}))

    for st in states:
        genre = str(st.get("genre", "general"))
        lang = str(st.get("lang", "en"))
        for cat, stats in (st.get("category_stats") or {}).items():
            s = int(stats.get("sampled", 0))
            w = int(stats.get("warn_hits", 0))
            by_genre[genre][cat]["sampled"] += s
            by_genre[genre][cat]["warn_hits"] += w
            lg_key = f"{lang}:{genre}"
            by_lang_genre[lg_key][cat]["sampled"] += s
            by_lang_genre[lg_key][cat]["warn_hits"] += w

    recommendations: dict[str, dict[str, Any]] = {}
    updates: dict[str, list[str]] = {}
    for genre, cat_map in sorted(by_genre.items()):
        current = gp.sampling_priority_for(genre)
        # Keep track of existing order for tie-breaking and unseen categories
        order_idx = {c: i for i, c in enumerate(current)}
        rates: dict[str, dict[str, Any]] = {}
        eligible: list[tuple[float, int, int, str]] = []
        others: list[tuple[int, str]] = []

        all_cats = list(dict.fromkeys(list(current) + sorted(cat_map.keys())))
        for cat in all_cats:
            if cat in ("random", "span", "font_hazard", "all", "regression"):
                # Keep observational stats, but do not inject pseudo-slots into genre_priority
                if cat in cat_map:
                    cs = cat_map[cat]
                    rates[cat] = {
                        "sampled": cs["sampled"],
                        "warn_hits": cs["warn_hits"],
                        "hit_rate": round(cs["warn_hits"] / max(1, cs["sampled"]), 3),
                    }
                continue
            cs = cat_map.get(cat, {"sampled": 0, "warn_hits": 0})
            s, w = cs["sampled"], cs["warn_hits"]
            rate = w / max(1, s) if s > 0 else 0.0
            rates[cat] = {"sampled": s, "warn_hits": w, "hit_rate": round(rate, 3)}
            if s >= min_samples and w > 0:
                eligible.append((-rate, -w, order_idx.get(cat, 999), cat))
            else:
                others.append((order_idx.get(cat, 999), cat))

        eligible.sort()
        others.sort()
        suggested = [c for *_, c in eligible] + [c for _, c in others]
        changed = suggested != current
        recommendations[genre] = {
            "current": current,
            "suggested": suggested,
            "changed": changed,
            "stats": rates,
        }
        if changed:
            updates[genre] = suggested

    lang_obs: dict[str, dict[str, dict[str, Any]]] = {}
    for lg_key, cat_map in sorted(by_lang_genre.items()):
        lang_obs[lg_key] = {
            cat: {
                "sampled": cs["sampled"],
                "warn_hits": cs["warn_hits"],
                "hit_rate": round(cs["warn_hits"] / max(1, cs["sampled"]), 3),
            }
            for cat, cs in sorted(cat_map.items())
        }

    return {
        "state_count": len(states),
        "min_samples": min_samples,
        "genres": recommendations,
        "lang_genre_observations": lang_obs,
        "toml_patch": _format_priority_toml(updates),
        "updates": updates,
    }


def write_priority_updates(user_toml_path: str | Path, updates: dict[str, list[str]]) -> Path:
    """Write suggested [sampling.genre_priority] updates into a user-owned TOML file."""
    return apply_toml_patch_to_user_file(user_toml_path, {"sampling.genre_priority": dict(updates)})


def _top_failing_category(st: dict[str, Any], min_samples: int = 1) -> str | None:
    best_cat: str | None = None
    best_rate = 0.0
    for cat, cs in (st.get("category_stats") or {}).items():
        if cat in ("random", "span"):
            continue
        s = int(cs.get("sampled", 0))
        w = int(cs.get("warn_hits", 0))
        if s >= min_samples and w > 0:
            rate = w / s
            if rate > best_rate:
                best_rate = rate
                best_cat = str(cat)
    return best_cat


def _winning_preset_sig(st: dict[str, Any]) -> str:
    trials = st.get("parameter_trials") or []
    if trials:
        best = min(
            trials,
            key=lambda t: (
                int(t.get("regression_warns", 0)),
                int(t.get("explore_warns", 0)),
                float(t["elapsed_sec"]) if isinstance(t.get("elapsed_sec"), (int, float)) else 1e18,
            ),
        )
        return str(best.get("signature", ""))
    return str((st.get("active_preset") or {}).get("label", ""))


def _infer_split_axis(group_a: list[dict[str, Any]], group_b: list[dict[str, Any]]) -> tuple[str, str, str]:
    langs_a = {str(s.get("lang", "")) for s in group_a}
    langs_b = {str(s.get("lang", "")) for s in group_b}
    if len(langs_a) == 1 and len(langs_b) == 1 and langs_a != langs_b:
        return "lang", next(iter(langs_a)), next(iter(langs_b))

    all_tag_keys = sorted({k for s in (group_a + group_b) for k in (s.get("tags") or {})})
    for key in all_tag_keys:
        va = {str((s.get("tags") or {}).get(key, "")) for s in group_a} - {""}
        vb = {str((s.get("tags") or {}).get(key, "")) for s in group_b} - {""}
        if len(va) == 1 and len(vb) == 1 and va != vb:
            return f"tag:{key}", next(iter(va)), next(iter(vb))

    return "cluster", "a", "b"


def _render_split_patch(
    parent_genre: str,
    axis: str,
    val_a: str,
    val_b: str,
    sample_a: dict[str, Any],
    sample_b: dict[str, Any],
    engine: str,
    conflict_rule: str | None = None,
) -> str:
    child_a = f"{parent_genre}_{val_a}"
    child_b = f"{parent_genre}_{val_b}"
    blocks: list[str] = []
    for child, val, st in ((child_a, val_a, sample_a), (child_b, val_b, sample_b)):
        lines = [f"[genres.{child}]", f'extends = "{parent_genre}"']
        if axis == "lang":
            lines.append(f'langs = ["{val}"]')
        elif axis.startswith("tag:"):
            tkey = axis.split(":", 1)[1]
            lines.append(f'description = "Split child for {tkey}={val}."')
        else:
            lines.append(f'description = "Split child cluster {val}."')
        preset = st.get("active_preset") or {}
        if engine == "mineru" and preset.get("tier"):
            lines.append("")
            lines.append(f"[mineru.genres.{child}]")
            lines.append(f'tier = "{preset["tier"]}"')
            if "disable_image_analysis" in preset:
                lines.append(f"disable_image_analysis = {'true' if preset['disable_image_analysis'] else 'false'}")
        elif engine == "docling":
            lines.append("")
            lines.append(f"[docling.genres.{child}]")
            lines.append(f"do_table_structure = {'true' if preset.get('do_table_structure', True) else 'false'}")
            lines.append(f"do_formula_enrichment = {'true' if preset.get('do_formula_enrichment', False) else 'false'}")
            lines.append(f"do_code_enrichment = {'true' if preset.get('do_code_enrichment', False) else 'false'}")
        if conflict_rule and st.get("_high_fp_rule") == conflict_rule:
            lines.append("")
            lines.append("[rules.genre_disabled]")
            lines.append(f'{child} = ["{conflict_rule}"]')
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def detect_taxonomy_evolution(
    states: list[dict[str, Any]],
    profile: GuardProfile | None = None,
) -> dict[str, Any]:
    """Detect split signals (preset conflict, rule FP/TP conflict, risk divergence) and merge signals."""
    gp = profile or load_profile()
    gov = gp.governance
    min_samples = max(1, int(gov.get("split_min_samples", 2)))
    fp_high = float(gov.get("fp_conflict_high", 0.5))
    fp_low = float(gov.get("fp_conflict_low", 0.2))

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for st in states:
        groups[(str(st.get("engine", "generic")), str(st.get("genre", "general")))].append(st)

    split_proposals: list[dict[str, Any]] = []
    for (engine, genre), g_states in sorted(groups.items()):
        if len(g_states) < 2:
            continue

        # 1. Preset conflict: compare winning presets only within the same (engine, genre, layer)
        # so native (txt / no-OCR) vs broken/scan (ocr) differences never trigger false splits.
        by_layer: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for st in g_states:
            by_layer[str(st.get("layer", "native"))].append(st)
        found_preset_conflict = False
        for layer, l_states in sorted(by_layer.items()):
            if len(l_states) < 2:
                continue
            by_preset: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for st in l_states:
                sig = _winning_preset_sig(st)
                if sig:
                    by_preset[sig].append(st)
            if len(by_preset) >= 2:
                ordered = sorted(by_preset.items(), key=lambda kv: -len(kv[1]))
                (sig_a, grp_a), (sig_b, grp_b) = ordered[0], ordered[1]
                # Trigger if both sides have >= min_samples, OR there's an explicit tug-of-war (converged on both sides)
                both_converged = any(s.get("status") == "CONVERGED" for s in grp_a) and any(
                    s.get("status") == "CONVERGED" for s in grp_b
                )
                if (len(grp_a) >= min_samples and len(grp_b) >= min_samples) or both_converged:
                    axis, va, vb = _infer_split_axis(grp_a, grp_b)
                    split_proposals.append(
                        {
                            "engine": engine,
                            "genre": genre,
                            "layer": layer,
                            "signal": "preset_conflict",
                            "split_axis": axis,
                            "groups": {
                                va: {"books": [s["book_id"] for s in grp_a], "preset": sig_a},
                                vb: {"books": [s["book_id"] for s in grp_b], "preset": sig_b},
                            },
                            "toml_patch": _render_split_patch(genre, axis, va, vb, grp_a[0], grp_b[0], engine),
                        }
                    )
                    found_preset_conflict = True
                    break
        if found_preset_conflict:
            continue

        # 2. Rule FP/TP conflict across books in the same (engine, genre)
        rule_books: dict[str, list[tuple[float, dict[str, Any]]]] = defaultdict(list)
        for st in g_states:
            for rid, rs in (st.get("rule_stats") or {}).items():
                hits = int(rs.get("hits", 0))
                fps = int(rs.get("false_positives", 0))
                if hits > 0:
                    rule_books[str(rid)].append((fps / hits, st))
        found_rule_conflict = False
        for rid, entries in sorted(rule_books.items()):
            low_grp = [st for rate, st in entries if rate <= fp_low]
            high_grp = [st for rate, st in entries if rate >= fp_high]
            if low_grp and high_grp:
                axis, va, vb = _infer_split_axis(low_grp, high_grp)
                high_sample = {**high_grp[0], "_high_fp_rule": rid}
                split_proposals.append(
                    {
                        "engine": engine,
                        "genre": genre,
                        "signal": "rule_conflict",
                        "rule_id": rid,
                        "split_axis": axis,
                        "groups": {
                            va: {"books": [s["book_id"] for s in low_grp], "note": "low FP (true hits)"},
                            vb: {"books": [s["book_id"] for s in high_grp], "note": "high FP (false alarms)"},
                        },
                        "toml_patch": _render_split_patch(genre, axis, va, vb, low_grp[0], high_sample, engine, conflict_rule=rid),
                    }
                )
                found_rule_conflict = True
                break
        if found_rule_conflict:
            continue

        # 3. Risk distribution divergence partitioned by lang or tag
        by_lang: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for st in g_states:
            by_lang[str(st.get("lang", "en"))].append(st)
        if len(by_lang) >= 2:
            lang_top: dict[str, str] = {}
            for lg, sts in by_lang.items():
                merged_cat: dict[str, dict[str, int]] = defaultdict(lambda: {"sampled": 0, "warn_hits": 0})
                for s in sts:
                    for c, cs in (s.get("category_stats") or {}).items():
                        merged_cat[c]["sampled"] += int(cs.get("sampled", 0))
                        merged_cat[c]["warn_hits"] += int(cs.get("warn_hits", 0))
                top = _top_failing_category({"category_stats": merged_cat}, min_samples=min_samples)
                if top:
                    lang_top[lg] = top
            if len(set(lang_top.values())) >= 2:
                langs = sorted(lang_top.keys())
                la, lb = langs[0], langs[1]
                split_proposals.append(
                    {
                        "engine": engine,
                        "genre": genre,
                        "signal": "risk_divergence",
                        "split_axis": "lang",
                        "groups": {
                            la: {"books": [s["book_id"] for s in by_lang[la]], "top_category": lang_top[la]},
                            lb: {"books": [s["book_id"] for s in by_lang[lb]], "top_category": lang_top[lb]},
                        },
                        "toml_patch": _render_split_patch(genre, "lang", la, lb, by_lang[la][0], by_lang[lb][0], engine),
                    }
                )

    # Merge detection: sibling child genres with identical winning presets & no conflicts
    merge_proposals: list[dict[str, Any]] = []
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    for gname, spec in gp.genres.items():
        parent = spec.get("extends")
        if parent:
            children_by_parent[str(parent)].append(gname)

    for parent, children in sorted(children_by_parent.items()):
        if len(children) < 2:
            continue
        by_eng: dict[str, list[tuple[str, set[str]]]] = defaultdict(list)
        for eng in ("docling", "mineru"):
            for child in sorted(children):
                sts = [s for s in groups.get((eng, child), []) if s.get("status") == "CONVERGED"]
                if sts:
                    sigs = {_winning_preset_sig(s) for s in sts if _winning_preset_sig(s)}
                    by_eng[eng].append((child, sigs))
        for eng, child_sigs in by_eng.items():
            if len(child_sigs) < 2:
                continue
            for i in range(len(child_sigs)):
                for j in range(i + 1, len(child_sigs)):
                    c1, s1 = child_sigs[i]
                    c2, s2 = child_sigs[j]
                    if s1 and s1 == s2:
                        merge_proposals.append(
                            {
                                "engine": eng,
                                "parent_genre": parent,
                                "siblings": [c1, c2],
                                "shared_preset": sorted(s1)[0],
                                "reason": f"Sibling genres '{c1}' and '{c2}' converged to identical winning preset; consider merging back into '{parent}'.",
                            }
                        )

    return {
        "state_count": len(states),
        "split_proposals": split_proposals,
        "merge_proposals": merge_proposals,
    }


def analyze_governance(
    registry: RuleRegistry,
    profile: GuardProfile | None = None,
    *,
    states: list[dict[str, Any]] | None = None,
    local_ledger_path: str | Path | None = None,
    secondary_path: str | Path | None = None,
    force_now: bool = False,
) -> dict[str, Any]:
    """Audit rule lifecycle, candidate consolidation threshold, and cross-book rule conflicts."""
    gp = profile or load_profile()
    gov = gp.governance
    threshold = int(gov.get("generalize_threshold", 3))
    fp_high = float(gov.get("fp_conflict_high", 0.5))
    fp_low = float(gov.get("fp_conflict_low", 0.2))

    # Gather candidate rules from registry + optional local JSON ledger
    candidates: list[dict[str, Any]] = []
    for r in registry.list_rules():
        if r.status == "candidate":
            candidates.append(
                {
                    "rule_id": r.rule_id,
                    "layer": r.layer,
                    "genres": list(r.genres) or ["*"],
                    "source": "registry",
                }
            )
    if local_ledger_path is not None:
        lp = Path(local_ledger_path).expanduser().resolve()
        if lp.is_file():
            ldata = load_json_file(lp)
            for item in (ldata.get("candidate_rules") if isinstance(ldata, dict) else []) or []:
                if isinstance(item, dict):
                    candidates.append(
                        {
                            "rule_id": str(item.get("rule_id", "unnamed")),
                            "layer": str(item.get("layer", "general")),
                            "genres": list(item.get("genres") or ["*"]),
                            "source": "local_ledger",
                        }
                    )
    if secondary_path is not None:
        sp = Path(secondary_path).expanduser().resolve()
        if sp.is_file():
            sdata = load_json_file(sp)
            if isinstance(sdata, dict):
                for lib_key in ("precheck", "postcheck"):
                    for item in sdata.get(lib_key) or []:
                        if isinstance(item, dict):
                            candidates.append(
                                {
                                    "rule_id": str(item.get("rule_id", "unnamed")),
                                    "layer": str(item.get("tier") or lib_key),
                                    "genres": list(item.get("genres") or ["*"]),
                                    "source": f"secondary:{lib_key}",
                                }
                            )

    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in candidates:
        gkey = f"{c['layer']}::{','.join(c['genres'])}"
        by_group[gkey].append(c)

    max_group = max((len(v) for v in by_group.values()), default=0)
    total_candidates = len(candidates)
    threshold_hit = threshold > 0 and (max_group >= threshold or total_candidates >= threshold)
    triggered = bool(force_now or threshold_hit)

    # Cross-book conflict, universal high-FP audit, and stale rule analysis
    conflicting_rules: list[dict[str, Any]] = []
    high_fp_rules: list[dict[str, Any]] = []
    hit_totals: dict[str, int] = defaultdict(int)
    fp_totals: dict[str, int] = defaultdict(int)
    per_rule_rates: dict[str, list[tuple[str, str, float]]] = defaultdict(list)
    min_high_fp_hits = int(gov.get("high_fp_min_hits", 3))
    converged_books = 0

    for st in states or []:
        if st.get("status") == "CONVERGED":
            converged_books += 1
        for rid, rs in (st.get("rule_stats") or {}).items():
            hits = int(rs.get("hits", 0))
            fps = int(rs.get("false_positives", 0))
            hit_totals[str(rid)] += hits
            fp_totals[str(rid)] += fps
            if hits > 0:
                per_rule_rates[str(rid)].append((str(st.get("book_id", "")), str(st.get("genre", "")), fps / hits))

    for rid, entries in sorted(per_rule_rates.items()):
        low = [e for e in entries if e[2] <= fp_low]
        high = [e for e in entries if e[2] >= fp_high]
        if low and high:
            conflicting_rules.append(
                {
                    "rule_id": rid,
                    "low_fp_books": [e[0] for e in low],
                    "high_fp_books": [e[0] for e in high],
                    "recommendation": f"Consider narrowing '{rid}' scope by genre or adding a [rules.genre_disabled] override on high-FP child genres.",
                }
            )
        total_h = hit_totals[rid]
        total_fp = fp_totals[rid]
        if total_h >= min_high_fp_hits and (total_fp / total_h) >= fp_high:
            high_fp_rules.append(
                {
                    "rule_id": rid,
                    "hits": total_h,
                    "false_positives": total_fp,
                    "fp_rate": round(total_fp / total_h, 3),
                    "recommendation": (
                        f"Stop adding word/suffix blacklist patches to '{rid}'. Rewrite it as a structural "
                        "invariant or PDF ground-truth check, or downgrade/deprecate it."
                    ),
                }
            )
    high_fp_rules.sort(key=lambda item: (-item["fp_rate"], -item["hits"], item["rule_id"]))

    stale_rules: list[str] = []
    if converged_books >= 5:
        stale_rules = sorted(r.rule_id for r in registry.list_rules() if r.status == "active" and hit_totals.get(r.rule_id, 0) == 0)

    advisories: list[str] = []
    if force_now:
        advisories.append("On-demand generalization triggered (--now): review grouped candidate rules and extract root-cause invariants.")
    elif threshold_hit:
        advisories.append(
            f"Soft threshold reached (candidates={total_candidates}, threshold={threshold}): pause adding one-off patches and generalize."
        )
    if high_fp_rules:
        advisories.append(
            f"{len(high_fp_rules)} rule(s) show universally high FP rate (hits>={min_high_fp_hits}, fp_rate>={fp_high}): rewrite invariant instead of piling blacklist patches."
        )
    if conflicting_rules:
        advisories.append(f"{len(conflicting_rules)} rule(s) show high FP/TP conflict across books; consider splitting genre scope.")
    if not advisories:
        advisories.append("Rule governance healthy; no consolidation needed right now.")

    return {
        "trigger_mode": "manual_now" if force_now else ("soft_threshold" if threshold_hit else "none"),
        "consolidation_triggered": triggered,
        "generalize_threshold": threshold,
        "candidate_count": total_candidates,
        "candidate_groups": dict(by_group),
        "high_fp_rules": high_fp_rules,
        "conflicting_rules": conflicting_rules,
        "stale_rules": stale_rules,
        "advisory_actions": advisories,
    }
