# Patch Ledger (Rule Governance)

This ledger tracks every heuristic and invariant rule in `pdf-parse-guard` so fixes never pile up as brittle book- or publisher-specific patches.

## Generalization Policy
- **No book/publisher/title hardcoding** in core code or default profiles.
- **No blacklist whack-a-mole**: If a heuristic rule needs a *second* word/suffix/adverb/unit exception list patch, stop patching and rewrite it as a structural invariant, PDF ground-truth verification, or scoped `[rules.genre_disabled]` override (otherwise downgrade or deprecate it).
- **Offline re-audit gate**: Synthetic `pytest` checks alone are not enough — after changing any rule, re-run it offline against saved real samples to confirm false positives dropped without losing real defects.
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

## Real-Library Invariant Rewrites & Governance Hardening (v0.2.3)

| Date | Root-Cause Layer | Symptom | Generalized Fix / Guardrail | Status |
| --- | --- | --- | --- | --- |
| 2026-12-27 | Evolution / priority | Fallback `"all"` and `"regression"` pseudo-slots leaked into `genre_priority` | `evolution.py`: exclude pseudo-slots from ranking while keeping observational stats | Active |
| 2026-12-27 | Language probe | Scanned CJK PDFs fell back to `en`; long English PDFs tripped German thresholds on stray citations | `probe.py` (`_detect_language`): filename fallback on scans + sample-size-scaled German thresholds | Active |
| 2026-12-27 | Dictionary scope / IPA | IPA `∫`, blank ellipses `....`, and bilingual pairs falsely tripped math/umlaut rules | `common.py` masks slash-delimited IPA `∫` and drops `\.{2,}` from slot gaps; `quality_first.toml` disables `inline_math_flattened`, `inline_math_displaced`, and `umlaut_gap` for `dictionary` | Active |
| 2026-12-27 | Umlaut break invariant | Suffix whitelist missed normal German phrases (`Druck ändert`, `sind ähnlich`, `16 kW übertragen`) | `common.py`: removed `_COMMON_DE_ENDINGS`; checks isolated single umlaut or unspaced word in source PDF text | Active |
| 2026-12-27 | Empty page / English / HTML table | Pure blank separator pages, `"and is called"`, and grouped `colspan` headers false-positived | `cli.py` + `context.py` (`_is_pdf_blank` using `bytes(bm.buffer)`); dropped `and/or + is/are` heuristic; `html_table.py` exempts grouped `colspan >= 2` headers above populated rows | Active |
| 2026-12-27 | MinerU preset | Broken-layer Chinese code book hit `U+FFFD` on `basic/ocr` and converged on `standard/ocr` | `quality_first.toml`: add `[mineru.broken_genres.code_book]` (`tier = "standard"`, `disable_image_analysis = false`) | Active |
| 2026-12-27 | Governance | `evolve govern` caught candidate count & cross-book conflicts, but missed universally noisy `active` rules | `evolution.py` (`high_fp_rules`: `hits >= 3` & `fp_rate >= fp_conflict_high`); added anti-whack-a-mole & offline re-audit gates to `PATCH_LEDGER.md` and `CONTRIBUTING*.md` | Active |
