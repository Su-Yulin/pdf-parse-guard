# Patch Ledger (Rule Governance)

This ledger tracks every heuristic and invariant rule in `pdf-parse-guard` so fixes never pile up as brittle book- or publisher-specific patches.

## Generalization Policy
- **No book/publisher/title hardcoding** in core code or default profiles.
- Every rule carries structured metadata: root-cause `layer`, inherited `genres` scope, and lifecycle `status` (`candidate` / `active` / `deprecated`).
- **Soft threshold + on-demand trigger**: When `candidate` rules reach `[governance].generalize_threshold` (default `3`, configurable; `0` disables automatic reminders), pause adding new one-off rules and refactor to a root-cause invariant. You can also trigger consolidation at any time with `pdf-parse-guard evolve govern --now`.
- Every rule PR must include at least one positive (failing) and one negative (healthy, must not false-positive) test case.

## Initial Generalized Rules (v0.1.0 Baseline)

| Date | Root-Cause Layer | Symptom | Generalized Rule / Mechanism | Status |
| --- | --- | --- | --- | --- |
| 2026-12-23 | PDF font / CMap | Proprietary math fonts missing `/ToUnicode` produce silent garbled symbols | `probe.py` (`font_health`: proprietary math font regex + `/Type3` + PUA ratio) | Active |
| 2026-12-23 | Unicode encoding | Private Use Area (`Co`), control chars (`Cc`), `U+FFFD`, mojibake | `rules.common`: `replacement` | Active |
| 2026-12-23 | Formula/prose boundary | `\intertext`, prose swallowed into `$$...$$`, spaced letters inside math | `rules.common`: `formula_swallows_prose` (3-gram overlap conservation) | Active |
| 2026-12-23 | VLM / OCR decoding | Runaway repeated tokens (`\\\\`, `\left.`) and broken multiline equations | `rules.common`: `runaway`, `math_split` (`rules.mineru_rules` downgrades `\tag{}` continuations to `info`) | Active |
| 2026-12-23 | Table structure | Column-count mismatch, `rowspan`/`colspan` grid overflow (>50), single-column prose tables | `rules.markdown_table`, `rules.html_table` | Active |
| 2026-12-23 | Masked prose checks | Inline math stripped to spaces caused false-positive gap and umlaut warnings | `_prose_scope_masked()` preserves placeholders; umlaut gap requires prefix length >= 2 | Active |
| 2026-12-23 | Element-level fallback | Full-page re-runs or naive block replacement hurt healthy elements | `fallback_crop.py` (`auto`/`strict`/`off`, fingerprint-matched replacement + HTML comment) | Active |

## Adaptive Iteration & Governance Infrastructure (v0.2.0)

| Date | Root-Cause Layer | Gap Addressed | Generalized Mechanism | Status |
| --- | --- | --- | --- | --- |
| 2026-12-26 | Taxonomy / config | Hardcoded 6 genres couldn't expand, split, or merge when subtypes conflicted | `taxonomy.py` + `[genres.<name>]` with `extends` inheritance (presets, priorities, rule scopes) | Active |
| 2026-12-26 | Sampling coverage | Repeated sampling looped inside ~40 fixed evenly spaced pages | `probe.py` (`exclude_pages`, round-based window shift, deterministic `random_slots`, `--state`) | Active |
| 2026-12-26 | Iteration control | No explore/regression separation, convergence check, or circuit breakers | `iteration.py` (`seen_pages`, `regression_pages`, consecutive-K + coverage, stagnation/max-round/exhausted breakers, per-engine regression bank) | Active |
| 2026-12-26 | Parameter search | Manual trial-and-error across engine options | `search.py` (Docling single-variable symptom toggles vs MinerU tier ladder; hard OCR pruning; quality-first ranking) | Active |
| 2026-12-26 | Evolution / governance | Static sampling priority table & prose-only patch governance | `evolution.py` (`evolve priorities`, `evolve taxonomy` split/merge detection, `evolve govern --now` + soft threshold) | Active |
| 2026-12-26 | Evolution / MinerU preset | Cross-layer preset differences triggered false taxonomy splits; broken-layer dictionary stayed on `flash/ocr` | `evolution.py` buckets `preset_conflict` by `(engine, genre, layer)`; `quality_first.toml` + `probe.py` add `[mineru.broken_genres]` (`dictionary -> standard/ocr`, `disable_image_analysis=false`) | Active |
