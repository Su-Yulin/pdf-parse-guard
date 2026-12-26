"""Guided, engine-separated parameter search (hard pruning + ladder / single-variable A/B)."""
from __future__ import annotations

import math
from typing import Any

from .config import GuardProfile
from .iteration import _preset_signature

MINERU_TIERS = ("flash", "basic", "standard", "advanced")

_TEXT_LAYER_RULES = frozenset(
    {"font_health", "replacement", "broken_words", "inline_math_displaced", "low_text", "umlaut_gap"}
)
_TABLE_RULES = frozenset({"table_shape", "html_table_shape", "single_col_table"})
_FORMULA_RULES = frozenset(
    {"formula_swallows_prose", "math_split", "math_split_mineru", "formula_not_decoded", "runaway", "spaced_letters"}
)
_CODE_RULES = frozenset({"code_fence", "code_damage"})


def rank_trials(trials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Quality-first ranking: fewest regression warns, fewest explore warns, then fastest runtime."""
    return sorted(
        trials,
        key=lambda t: (
            int(t.get("regression_warns", 0)),
            int(t.get("explore_warns", 0)),
            float(t["elapsed_sec"]) if isinstance(t.get("elapsed_sec"), (int, float)) else math.inf,
        ),
    )


def _active_warn_rules(state: dict[str, Any], current_trial: dict[str, Any] | None) -> set[str]:
    rules: set[str] = set()
    if current_trial and current_trial.get("warn_rules"):
        rules.update(str(k) for k, v in current_trial["warn_rules"].items() if int(v) > 0)
    rounds = state.get("rounds") or []
    for r in reversed(rounds):
        ew = r.get("effective_warn_rules") or {}
        if ew:
            rules.update(str(k) for k, v in ew.items() if int(v) > 0)
            break
    return rules


def _format_preset_toml_patch(genre: str, preset: dict[str, Any]) -> str:
    eng = preset.get("engine")
    if eng == "mineru":
        return (
            f"[mineru.genres.{genre}]\n"
            f'tier = "{preset.get("tier", "standard")}"\n'
            f"disable_image_analysis = {'true' if preset.get('disable_image_analysis') else 'false'}\n"
        )
    return (
        f"[docling.genres.{genre}]\n"
        f"do_table_structure = {'true' if preset.get('do_table_structure', True) else 'false'}\n"
        f"do_formula_enrichment = {'true' if preset.get('do_formula_enrichment', False) else 'false'}\n"
        f"do_code_enrichment = {'true' if preset.get('do_code_enrichment', False) else 'false'}\n"
    )


def _suggest_mineru(
    state: dict[str, Any],
    best: dict[str, Any] | None,
    tried: set[str],
    warn_rules: set[str],
    *,
    optimize_speed: bool,
) -> dict[str, Any]:
    layer = str(state.get("layer", "native"))
    genre = str(state.get("genre", "stem_textbook"))
    cur = dict((best or {}).get("preset") or state.get("active_preset") or {})
    cur["engine"] = "mineru"
    cur_warns = int(best.get("regression_warns", 0)) + int(best.get("explore_warns", 0)) if best else 0

    def _emit_if_new(cand: dict[str, Any], reason: str) -> dict[str, Any] | None:
        sig = _preset_signature(cand)
        if sig in tried:
            return None
        return {
            "action": "TRY_PRESET",
            "engine": "mineru",
            "genre": genre,
            "reason": reason,
            "candidate_preset": cand,
            "candidate_signature": sig,
            "toml_patch": _format_preset_toml_patch(genre, cand),
        }

    # Hard pruning: scan/broken PDFs always keep ocr_mode='ocr'
    if layer in ("scan", "broken") and cur.get("ocr_mode") != "ocr":
        cand = {**cur, "ocr_mode": "ocr", "label": f"mineru({cur.get('tier', 'standard')}/ocr)"}
        res = _emit_if_new(cand, f"Hard pruning: layer={layer} requires ocr_mode='ocr'.")
        if res:
            return res

    if cur_warns > 0:
        # 1. Text-layer defect on native -> try ocr_mode='ocr' at current tier
        if layer == "native" and cur.get("ocr_mode", "txt") == "txt" and (warn_rules & _TEXT_LAYER_RULES):
            cand = {**cur, "ocr_mode": "ocr", "label": f"mineru({cur.get('tier', 'standard')}/ocr)"}
            res = _emit_if_new(cand, "Text-layer defect rule(s) triggered on native PDF; switch ocr_mode to 'ocr'.")
            if res:
                return res

        # 2. Image analysis disabled + table/formula defects -> enable image analysis
        if cur.get("disable_image_analysis") and (warn_rules & (_TABLE_RULES | _FORMULA_RULES)):
            cand = {**cur, "disable_image_analysis": False}
            res = _emit_if_new(cand, "Table/formula defects occurred with disable_image_analysis=True; re-enable it.")
            if res:
                return res

        # 3. Step UP ordered tier ladder
        cur_tier = str(cur.get("tier", "standard"))
        idx = MINERU_TIERS.index(cur_tier) if cur_tier in MINERU_TIERS else 2
        for next_idx in range(idx + 1, len(MINERU_TIERS)):
            nxt = MINERU_TIERS[next_idx]
            cand = {**cur, "tier": nxt, "label": f"mineru({nxt}/{cur.get('ocr_mode', 'txt')})"}
            res = _emit_if_new(cand, f"Escalating MinerU tier {cur_tier} -> {nxt} due to unresolved warnings.")
            if res:
                return res

        return {
            "action": "EXHAUSTED",
            "engine": "mineru",
            "genre": genre,
            "reason": "No untested MinerU preset moves remain with warnings still present; escalate to rule/taxonomy evolution.",
            "candidate_preset": None,
            "toml_patch": None,
        }

    # cur_warns == 0
    if optimize_speed:
        cur_tier = str(cur.get("tier", "standard"))
        idx = MINERU_TIERS.index(cur_tier) if cur_tier in MINERU_TIERS else 2
        if idx > 0:
            nxt = MINERU_TIERS[idx - 1]
            cand = {**cur, "tier": nxt, "label": f"mineru({nxt}/{cur.get('ocr_mode', 'txt')})"}
            res = _emit_if_new(cand, f"Speed optimization probe: try stepping down MinerU tier {cur_tier} -> {nxt} to verify 0 WARN.")
            if res:
                return res

    return {
        "action": "LOCK_PRESET",
        "engine": "mineru",
        "genre": genre,
        "reason": "Best observed MinerU preset achieved 0 warnings; lock into user TOML profile.",
        "candidate_preset": cur,
        "candidate_signature": _preset_signature(cur),
        "toml_patch": _format_preset_toml_patch(genre, cur),
    }


def _suggest_docling(
    state: dict[str, Any],
    best: dict[str, Any] | None,
    tried: set[str],
    warn_rules: set[str],
    *,
    optimize_speed: bool,
) -> dict[str, Any]:
    layer = str(state.get("layer", "native"))
    genre = str(state.get("genre", "stem_textbook"))
    cur = dict((best or {}).get("preset") or state.get("active_preset") or {})
    cur["engine"] = "docling"
    cur_warns = int(best.get("regression_warns", 0)) + int(best.get("explore_warns", 0)) if best else 0

    def _emit_if_new(cand: dict[str, Any], reason: str) -> dict[str, Any] | None:
        sig = _preset_signature(cand)
        if sig in tried:
            return None
        return {
            "action": "TRY_PRESET",
            "engine": "docling",
            "genre": genre,
            "reason": reason,
            "candidate_preset": cand,
            "candidate_signature": sig,
            "toml_patch": _format_preset_toml_patch(genre, cand),
        }

    # Hard pruning: scan/broken PDFs always keep do_ocr=True, ocr_mode='full_page'
    if layer in ("scan", "broken") and not cur.get("do_ocr", False):
        cand = {
            **cur,
            "do_ocr": True,
            "ocr_mode": "full_page",
            "replace_broken_text_layer": (layer == "broken"),
        }
        res = _emit_if_new(cand, f"Hard pruning: layer={layer} requires full-page OCR.")
        if res:
            return res

    if cur_warns > 0:
        # Symptom-directed single-variable toggles
        if (warn_rules & _TABLE_RULES):
            if not cur.get("do_table_structure", True):
                res = _emit_if_new({**cur, "do_table_structure": True}, "Table defect detected; enable do_table_structure=True.")
                if res:
                    return res
            if cur.get("table_mode", "accurate") != "accurate":
                res = _emit_if_new({**cur, "table_mode": "accurate"}, "Table defect detected; switch table_mode='accurate'.")
                if res:
                    return res

        if (warn_rules & _FORMULA_RULES) and not cur.get("do_formula_enrichment", False):
            res = _emit_if_new({**cur, "do_formula_enrichment": True}, "Formula defect detected; enable do_formula_enrichment=True.")
            if res:
                return res

        if (warn_rules & _CODE_RULES) and not cur.get("do_code_enrichment", False):
            res = _emit_if_new({**cur, "do_code_enrichment": True}, "Code defect detected; enable do_code_enrichment=True.")
            if res:
                return res

        if layer == "native" and not cur.get("do_ocr", False) and (warn_rules & _TEXT_LAYER_RULES):
            cand = {**cur, "do_ocr": True, "ocr_mode": "full_page", "replace_broken_text_layer": True}
            res = _emit_if_new(cand, "Text-layer defects detected on native PDF; escalate to full-page OCR with replace_broken_text_layer=True.")
            if res:
                return res

        return {
            "action": "EXHAUSTED",
            "engine": "docling",
            "genre": genre,
            "reason": "No untested symptom-directed Docling moves remain; escalate to rule/taxonomy evolution.",
            "candidate_preset": None,
            "toml_patch": None,
        }

    # cur_warns == 0
    if optimize_speed:
        if cur.get("do_table_structure", True) and cur.get("table_mode", "accurate") == "accurate":
            res = _emit_if_new({**cur, "table_mode": "fast"}, "Speed optimization probe: try table_mode='fast' and verify 0 WARN.")
            if res:
                return res
        if cur.get("do_code_enrichment", False):
            res = _emit_if_new({**cur, "do_code_enrichment": False}, "Speed optimization probe: try disabling do_code_enrichment if unused.")
            if res:
                return res

    return {
        "action": "LOCK_PRESET",
        "engine": "docling",
        "genre": genre,
        "reason": "Best observed Docling preset achieved 0 warnings; lock into user TOML profile.",
        "candidate_preset": cur,
        "candidate_signature": _preset_signature(cur),
        "toml_patch": _format_preset_toml_patch(genre, cur),
    }


def suggest_next_trial(
    state: dict[str, Any],
    profile: GuardProfile | None = None,
    *,
    optimize_speed: bool = False,
) -> dict[str, Any]:
    """Recommend the next guided parameter step (or LOCK_PRESET / EXHAUSTED) for one engine."""
    _ = profile  # reserved for future profile-configurable search ladders
    engine = str(state.get("engine", ""))
    trials = list(state.get("parameter_trials") or [])
    ranked = rank_trials(trials)
    best = ranked[0] if ranked else None
    active_sig = _preset_signature(state.get("active_preset") or {})
    if best is not None and int(best.get("regression_warns", 0)) + int(best.get("explore_warns", 0)) > 0:
        active_trial = next((t for t in trials if t.get("signature") == active_sig), None)
        if active_trial is not None:
            best_score = (int(best.get("regression_warns", 0)), int(best.get("explore_warns", 0)))
            act_score = (int(active_trial.get("regression_warns", 0)), int(active_trial.get("explore_warns", 0)))
            if act_score == best_score:
                best = active_trial
    tried = {str(t.get("signature")) for t in trials if t.get("signature")}
    warn_rules = _active_warn_rules(state, best)

    if engine == "mineru":
        return _suggest_mineru(state, best, tried, warn_rules, optimize_speed=optimize_speed)
    if engine == "docling":
        return _suggest_docling(state, best, tried, warn_rules, optimize_speed=optimize_speed)
    raise ValueError(f"Unsupported engine for guided search: '{engine}'")
