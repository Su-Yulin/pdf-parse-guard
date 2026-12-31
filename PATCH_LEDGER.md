# Patch Ledger (Rule Governance)

This ledger tracks every heuristic and invariant rule in `pdf-parse-guard` so fixes never pile up as brittle book- or publisher-specific patches.

## Generalization Policy
- **No book/publisher/title hardcoding** in core code or default profiles.
- **No blacklist whack-a-mole**: If a heuristic rule needs a *second* word/suffix/adverb/unit exception list patch, stop patching and rewrite it as a structural invariant, PDF ground-truth verification, or scoped `[rules.genre_disabled]` override (otherwise downgrade or deprecate it).
- **Offline re-audit gate**: Synthetic `pytest` checks alone are not enough — after changing any rule, re-run it offline against saved real samples to confirm false positives dropped without losing real defects.
- Every rule carries structured metadata: root-cause `layer`, inherited `genres` scope, and lifecycle `status` (`candidate` / `active` / `deprecated`).
- **Soft threshold + on-demand trigger**: When `candidate` rules reach `[governance].generalize_threshold` (default `3`, configurable; `0` disables automatic reminders), pause adding new one-off rules and refactor to a root-cause invariant. You can also trigger consolidation at any time with `pdf-parse-guard evolve govern --now`.
- Every rule PR must include at least one positive (failing) and one negative (healthy, must not false-positive) test case.

### Evidence / Generalization Tiers (L1–L4)
When designing or revising a rule — especially for legal-ASCII silent swaps (e.g., `≠ -> 3`, `≠ -> HS11005`) — prefer the highest reliable tier:
- **L1 (`output_heuristic`)**: Local regex/word-list checks on exported Markdown only (highest whack-a-mole risk).
- **L2 (`output_invariant`)**: Structural conservation, grid geometry, or Unicode category invariants on exported Markdown (e.g., `formula_swallows_prose` 3-gram overlap, HTML grid checks, `Co`/`Cc`).
- **L3 (`pdf_protocol`)**: Source PDF dictionary/encoding/draw-stream invariants and source-to-output cross-checks (e.g., `umlaut_gap` ground-truth word check, ISO `Symbolic` + Latin encoding contradiction, `legacy_glyph_leak` `/Differences` intersection). **Must include a single-variable counterfactual control test** (e.g., identical PDF with only `/ToUnicode` restored).
- **L4 (`visual_fallback`)**: Honest boundary for silent corruptions that cannot be proven from PDF metadata alone (e.g., `Nonsymbolic` fonts lying about Greek glyphs like `λ -> l`). Route these to visual spot-check / external VLM review / `fallback_crop` rather than loosening L3 rules into high false positives.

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

## Source-PDF Protocol Invariants & Cross-Checks (Post-v0.2.3)

| Date | Tier | Root-Cause Layer | Symptom | Generalized Fix / Guardrail | Status |
| --- | --- | --- | --- | --- | --- |
| 2026-12-30 | L3 | PDF font / encoding | Unlisted non-Standard-14 simple fonts with `Symbolic` (`Flags & 4`) + `!Nonsymbolic` + predefined Latin encoding, no `/Differences`, and no `/ToUnicode` silently swap symbols while keeping `parse_score=1.0` | `probe.py`: keep `PROPRIETARY_MATH_FONT_RE` fallback and add ISO 32000-1 contradiction check (requiring drawn visible non-whitespace bytes; fail closed on stream errors or ambiguous `/BaseFont`). Enters `broken_page_ratio`, `ocr_candidate_pages`, and `sample` `font_hazard` priority. Audited on 288/290 library PDFs: 6/6 real math/symbol fonts (4 new beyond regex, 2 `native -> broken` flips), 0 normal-text FPs. | Active |
| 2026-12-30 | L3 | PDF `/Differences` CMap | Fonts missing `/ToUnicode` with coded legacy `/Differences` glyph names (e.g., `HS11005`, `H17039`) leak literal glyph IDs under `docling-parse` (`parse_score=1.0`) | `probe.py` emits `font_warnings` + `sample` `font_hazard` priority (**without** forcing full-book `broken`, avoiding false flips on diagram fonts like `LCIRCLE10`). `cli.py` now wires `aggregate_pdf_page_meta` into `check --pdf` (`font_stats`/`annot_stats`), and `rules/common.py` adds `legacy_glyph_leak` (case-sensitive word-boundary intersection of drawn unmapped coded glyph names vs Markdown; added to `SEVERE_RULE_IDS`). | Active |
| 2026-12-30 | L4 | Protocol blind spot | `Nonsymbolic` (`Flags & 32`) + `/WinAnsiEncoding` + missing `/ToUnicode` fonts (e.g., `λ -> l`) cannot be distinguished from healthy body fonts via `Flags` | Explicitly **not** flagged by L3 `probe`: offline audit hit 102/288 PDFs (including 58 books with `ArialMT`/`Calibri`/`TimesNewRoman`). Left honestly to visual/VLM spot-check. | Documented |

## Dual-Perspective Architecture & Two-Stage Generalization (v0.3.0)

| Date | Tier | Root-Cause Layer | Symptom | Generalized Fix / Guardrail | Status |
| --- | --- | --- | --- | --- | --- |
| 2026-12-31 | L2/L3 | Shared defects & action classes | Rules scattered across `probe.py`, `rules/`, and `fallback_crop.py` (`runaway` 20 vs 10; smart quotes in code comments caused false `WARN` / crop risk) | `rules/defects.py` unifies defect detection across QA and `fallback_crop`; `Rule`/`Finding` gain `library` (`precheck`/`postcheck`) and `action_class` (`hard_page`/`hard_block`/`review_hint`); `derive_page_action()` outputs `ocr_page`/`crop_block`/`review_hint`/`pass`. Offline re-audit (704 `.md`): 0 new `runaway` hits, 3 smart-quote false alarms downgraded to `info/review_hint`. | Active |
| 2026-12-31 | L3 | Two-stage generalization | Specific page issues discovered by VLM needed structured preliminary generalization without mutating bundled defaults | `generalize.py`: `generalize first` writes verified rules into a 2-list per-book cache (dedupe + conflict flags, body-font protection); `generalize merge` moves pure-PDF rules left to `precheck`, merges into user-local secondary dual library, and clears the per-book cache. | Active |
| 2026-12-31 | — | Single-engine runner & flywheel | Open-loop bad-page OCR rerun lived only in external prototype; no sanitized path for community PRs | `runner.py` (`run --engine docling|mineru`, `--dry-run`, zero new heavy deps); `contribute.py` (`export-contribution` strips book titles, paths, and `.pdf` filenames); intuitive CLI aliases keeping legacy commands compatible; `iteration.py` adds `guard_version`/`guard_commit`. | Active |
| 2026-12-31 | L2/L3 | VLM review gate, rule refinements & report layout | Agent harnesses skipped side-by-side checks on `pass`/`0 WARN`; isolated PUA copyright glyphs triggered `hard_page`; giant 1–2 row single-col tables, prose HTML entities, bare display-math `&`, and internal HTML wrapper divs slipped through; HTML preview broke on wide formulas/`\begin{aligned}` | Added `prepare-review` + `loop record --vlm-review/--require-vlm-review`; downgraded isolated single PUA (`len==1`) to `info/review_hint`; extended `single_col_table` to 1–2 row giant cells (`>=300` chars); added `html_entity_leak`, `bare_math_amp`, and `raw_html_wrapper` (`info/review_hint`, offline audit on 1,953 `.md` files); fixed `report.py` layout & `align*` preview wrap; hardened `export-contribution` spaced/CJK path redaction. | Active |
| 2026-12-31 | L2 | Code-enrichment collapse, colspan dupes & Windows `MAX_PATH` | Docling `--enrich-code` silently turned CJK-commented code into ASCII noise (`#=[B]|`, `#|%|`, `[E3;B[J;H`) with zero `U+FFFD` (narrow R1 literal regexes got 0 hits on unseen pages); Markdown colspan expansion duplicated long TOC/banner cells 3–4× across rows; Docling `--image-export-mode referenced` SHA-256 filenames hit Windows 260-char `MAX_PATH` inside Stage 2 `ocr_patch/` | Added `code_garble` (`warn/hard_block`, shared via `rules/defects.py:code_garble_reason`, skipping diagram DSLs like Mermaid) and `table_row_duplicate` (`info/review_hint`, `>=3` identical non-numeric cells `>=8` chars). Offline audit across 2,146 real `.md` files (912 code blocks): `code_garble` caught 24/24 real collapses with 0 FPs after skipping Mermaid; `table_row_duplicate` caught 38/40 real colspan expansions. `runner.py` shortened Stage 2 to `op/` + `p.pdf` with `<250`-char temp fallback + `meta["warnings"]`. Total built-in rules: **37**. | Active |
