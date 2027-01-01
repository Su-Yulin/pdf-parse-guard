# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**A lightweight, ready-to-use QA and tuning layer for Docling and MinerU — catches silent PDF parsing errors with quality-first presets, pre/postcheck rules, minimal crop fallback, and local-library iteration.**

![Real legacy font leak case: Docling emits HS11005 and shoves inline formulas to the paragraph end](docs/assets/hero_silent_swap_en.png)

When we convert PDFs to Markdown with Docling or MinerU, nothing is worse than a silent green light (even `parse_score = 1.0 / EXCELLENT`) hiding `≠` turned into `HS11005` or `3`, inline math shoved to the paragraph end, or dropped denominators in nested table fractions... Especially in **classic multi-edition textbooks with decorative layouts that aid human understanding**, which are precisely one of the most important real-world use cases for PDF parsers.

`pdf-parse-guard` does not replace your parser (and is unrelated to prompt-injection filters like `pdfguardrail`). With zero heavy model dependencies and negligible overhead, it is not a rigid static script — it is a lightweight, ready-to-use foundation that adapts rules and presets to your actual PDFs, aiming to **leverage ~20% effort in spot-checking and generalization for 80%+ payoff** on common engine presets and silent parsing errors (the current version does not focus on absolute guarantees for zero-tolerance finance or legal tasks, since 100% page-by-page checks defeat the token-saving purpose of converting PDFs to Markdown).

### Highlights

- **Continuous local iteration**: Pair with any agent harness (Claude Code, Antigravity, Pi, DeepSeek Harness, etc.) for **rule collection & generalization** (dual-perspective, two-stage), non-repeating sampling, regression re-checks, **engine parameter** tuning, and sanitized GitHub exports.
- **Dual-perspective rule library (currently 37 rules)**: Splits **precheck (PDF view)** and **postcheck (Markdown view)**, moving checks left into precheck whenever feasible to cut rework while sharing one defect-detection core to minimize false alarms (see [PATCH_LEDGER.md](PATCH_LEDGER.md)).
- **Separate presets + single-engine `run`**: Keeps Docling and MinerU preset matrices strictly separate and ships a thin `run` entry point for precheck, fast parse, subset OCR rerun, and block cropping — zero cross-engine switching (a separate repository for cross-engine auto-routing is planned).
- **Minimal image-crop fallback**: Replaces only confirmed broken blocks (e.g., auxiliary-line block matrices, runaway equations, malformed tables) with high-res PNG crops and reason comments — leaving healthy large formulas intact.
- **Lightweight & ready to use**: Install via `pip install pdf-parse-guard` with a bundled Agent Skill (`skills/pdf-parse-guard/`, HTML preview off by default in VLM-driven loops).

![pdf-parse-guard v0.3.0 Dual Workflows & Color-Coded Rule Sources](docs/assets/workflows_v03.svg)

### Contents

<table>
  <tr>
    <td width="33%" valign="top">
      <a href="#real-cases-docling-mineru--image-fallback"><b>01 · Real Cases</b></a><br>
      <sub>6 anonymized Docling / MinerU crops: glyph leaks, dropped fractions, dict collapse & fallback</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#two-core-workflows-v03-dual-perspective-libraries"><b>02 · Two Core Workflows</b></a><br>
      <sub>Daily full parsing · VLM two-stage generalization · dual-perspective libraries & flywheel</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#built-to-be-maintained-and-extended"><b>03 · Maintained & Extensible</b></a><br>
      <sub>Editable TOML profiles · JSON / MathML outputs · rule generalization & zero heavy deps</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <a href="#built-in-presets-docling-and-mineru-strictly-separated"><b>04 · Built-in Presets</b></a><br>
      <sub>Docling & MinerU strictly separated: language × text layer × genre matrices</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#quick-start"><b>05 · Quick Start</b></a><br>
      <sub>Agent prompts · 3-command core tour · full CLI reference</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#relevant-upstream-issues"><b>06 · Upstream Issues</b></a><br>
      <sub>Docling #6420 / #2963 / #2737 / #4082 & MinerU #5882 / #4742 / #1233 / #4464</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <a href="#benchmarks--evidence"><b>07 · Benchmarks & Evidence</b></a><br>
      <sub>Anonymized A/B report · 52-sample census · EN / DE / ZH public demo sources</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#known-limitations--downstream-defense-patch"><b>08 · Limitations & Defense</b></a><br>
      <sub>Clear boundaries + 4-tier downstream prompt patch for LLM / study workflows</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#contributing--license"><b>09 · Contributing & License</b></a><br>
      <sub>PATCH_LEDGER rule governance · bilingual contributor guides · MIT License</sub>
    </td>
  </tr>
</table>

---

## Real Cases (Docling, MinerU & Image Fallback)

All case visuals are tiny, equal-height local crops (1–2 lines, anonymized without commercial book titles).

### Docling Cases

#### Case 1: Legacy glyph leak + displaced inline math — **2.1x faster** after fixing
On a classic engineering textbook A/B subset (same book as the `HS11005` leak above), default Docling pulled inline `λ` to the end of the paragraph, split headings into `E XAMP L E 1`, and leaked legacy font tokens (e.g., `H17039`) — taking **121.61s** while reporting `EXCELLENT`. After preflight probing triggered full-page OCR, leaks dropped to **0**, inline math returned to place, and runtime fell to **57.96s**.

![Docling Case 1: displaced inline math and 2.1x speedup](docs/assets/case_docling_inline_en.png)

#### Case 2: Proprietary math fonts missing `/ToUnicode` (`≠` silently becomes `3`)
Even with Docling's native `replace_broken_text_layer=True`, fonts without `/ToUnicode` CMaps that still emit valid-looking ASCII digits (`≠ -> 3`, `() -> 12`, `> -> 7`) can slip through with **`parse_score = 1.0 / EXCELLENT`**. Preflight font probing flags them in 1–2 seconds before parsing starts.

![Docling Case 2: parentheses turn into 12 and > turns into 7](docs/assets/case_docling_mathfont_en.png)

### MinerU Cases

#### Case 3: Dropped denominators in nested table fractions
In local MinerU 4.4.6 testing, **multi-level fractions inside engineering handbook tables dropped denominators** under `standard` (fixed under `advanced`). After parsing, `pdf-parse-guard` expands HTML `<table>` elements into a 2D grid to catch structural errors (and guards against extreme span overflows such as the `rowspan=465` failure reported publicly in MinerU `#5882`).

![MinerU Case: nested fraction in engineering table drops denominator](docs/assets/case_mineru_fraction_en.png)

#### Case 4: Dictionary collapses into a single-column table — **47x faster** with `flash`
On a 3-page native German dictionary sample, MinerU `standard` took **132.1s**, collapsed the dual-column entries into a single-column Markdown table (`single_col_table` + `entry_loss`), glued grammar tags onto headwords (`be-glei·chenmit OBJ`), and silently dropped inflection brackets (`<begleichst, beglich, hat beglichen>`). Selecting `flash` via the `dictionary` preset preserved flowing entries cleanly with **0 `WARN`** in **2.8s**.

![MinerU Case: dictionary collapses into a single-column table and flash is 47x faster](docs/assets/case_mineru_dict_en.png)

#### Case 5: Slide equations split prose keywords letter-by-letter — **1.8x faster** with `standard`
On a 3-page landscape lecture-slide sample, MinerU `basic` took **29.8s** and emitted `\mathsf { m i n i m i z e }` / `\mathsf { s u b j e c t ~ t o }` (triggering `formula_swallows_prose`), breaking search and inflating token count. Selecting `standard` via the `slides` preset produced clean `\text {minimize}` / `\text {subject to}` labels with **0 `WARN`** in **16.5s**.

![MinerU Case: slide equations split prose keywords and standard is 1.8x faster](docs/assets/case_mineru_slides_en.png)

### Image Fallback Cases (Docling & MinerU)

#### Case 6: Crop only truly broken blocks — leave healthy large formulas intact
Some layouts (such as block matrices with auxiliary guide lines added for clarity) are practically impossible for any OCR/VLM model to emit as accurate LaTeX. Instead of re-running the whole book or screenshotting every formula, `fallback_crop` (default `auto`) replaces **only confirmed broken blocks** with high-res original crops plus an inline reason comment. It is exposed as an engine-agnostic Python post-processing module (`pdf_parse_guard.fallback_crop`), keeping the CLI symmetrical across Docling and MinerU.

![Minimal fallback crop on an auxiliary-line block matrix](docs/assets/case_fallback_matrix_en.png)

<details>
<summary><b>How it works: detection rules, origin, and one-prompt iteration</b></summary>

1. **Three modes (`auto` default avoids size-based false crops)**:
   - **`auto` (default)**: Checks each element strictly on its own defect signals — **formula** (undecoded marker, PUA/replacement chars, `\intertext`, runaway loops, spaced-out single letters, MathML compile failure), **table** (`rowspan`/`colspan > 50`, column mismatch, single-column prose collapse, garbled chars), and **code** (unescaped `&lt;`/`&gt;`/`&amp;` or replacement chars). Healthy large equations stay untouched.
   - **`strict`**: Adds geometric size thresholds for large display equations; **`off`**: disables cropping.
2. **Exact content-fingerprint matching**: Locates the target block via normalized text and tag-stripped signatures; if no exact match is found, it skips replacement rather than blindly overwriting the first table or formula on the page. *(Formula matching currently targets display `$$...$$` blocks.)*
3. **Traceable write-back format**: Replaces the broken block with a high-res image crop plus an inline reason comment so both humans and downstream LLMs know to trust the image over draft text:

```markdown
![formula_p12_1](images/crop_formula_p12_1.png)<!-- fallback: MathML compilation failed -->
```

4. **Where these rules came from**: The baseline checks come from real textbook, engineering handbook, and dictionary parsing failures, then generalized under [PATCH_LEDGER.md](PATCH_LEDGER.md) into reusable invariants with zero book/publisher hardcoding — e.g., auxiliary-line block matrices, decoding loops, HTML table span overflows, collapsed dictionary columns, and private-use glyph leaks (validated across a 52-sample internal census: 27 true hits, 0 false positives on healthy large formulas). Code-block checks intentionally stay conservative (escaped entities and replacement chars only) to avoid flagging normal comments.
5. **One-prompt iteration for your own library**: Defaults are only a starting point. Tune thresholds and toggles (`max_span`, `strict_*`, etc.) directly in your local TOML profile; when you hit a new failure pattern, hand an anonymized snippet to Claude Code, Antigravity, Pi, or another Agent Harness (guided by [CONTRIBUTING.md](CONTRIBUTING.md) and [PATCH_LEDGER.md](PATCH_LEDGER.md)) to generalize the root-cause rule and add paired positive/negative tests in one pass.

</details>

---

## Two Core Workflows (v0.3 Dual-Perspective Libraries)

![pdf-parse-guard v0.3.0 Detailed Workflows & Loops](docs/assets/workflows_v03_detail.svg)

As shown in the main and detailed diagrams above, `pdf-parse-guard` organizes rules into **precheck (PDF view, blue)** and **postcheck (Markdown view, purple)** and prefers **moving checks left into precheck** whenever feasible to avoid rework. Under the hood, postcheck and fallback cropping share one defect-detection core (eliminating loop threshold drift and smart-quote false warnings), paired with source-PDF protocol contradiction checks and coded glyph-leak cross-checks (see [PATCH_LEDGER.md](PATCH_LEDGER.md)). Glowing streams trace where each rule library used in daily parsing gets updated from (both workflows stay strictly single-engine — Docling **or** MinerU, never switching across engines):

1. **Workflow 1 | Daily Full Parsing (open loop, native-PDF-first, zero VLM cost)**
   `Classify + engine preset parameters` -> **precheck** (route risky pages to OCR; keep most healthy pages native; pure scans go straight to OCR) -> **Docling / MinerU parse** -> **postcheck** (**bad-page checks** trigger same-engine subset OCR rerun; **bad-block checks** trigger `crop-blocks` / `fallback_crop`; **review hints** inform without triggering expensive reruns) -> final Markdown.
   - Exposed directly via `pdf-parse-guard run --engine docling|mineru` (use `--dry-run` to preview the plan).
2. **Workflow 2 | VLM-Driven Rule Growth & Two-Stage Generalization (Agentic Harness + third-party VLM by default)**
   **`sample`** -> **Docling / MinerU parse** -> **VLM side-by-side review** (HTML comparison defaults to **off**, kept only for manual CLI inspection) -> log every issue missed by the formal secondary library (split into PDF / Markdown views) -> **`generalize first`** (verify it catches that page and write into a 2-list **per-document temporary cache** with dedupe + conflict flags) -> repeat *n* rounds -> **`generalize merge`** (dedupe, resolve conflicts conservatively, move pure-PDF rules left to precheck, merge into your local formal dual library, and **clear the temporary cache**).
   - Ready immediately for full parsing on that document; run `export-contribution` anytime to export a sanitized bundle for GitHub PR/Issue review (community flywheel).

<details>
<summary><b>Expand intuitive-to-legacy command map (for curious readers & AI Agents)</b></summary>

#### Intuitive Commands -> Legacy Aliases -> Purpose (legacy commands remain supported)

| Action | Primary Command | Legacy Alias | Input -> Output |
| --- | --- | --- | --- |
| Classify / Precheck | `classify` / `precheck` | `probe` | `PDF -> genre + preset + precheck OCR candidates` |
| Single-engine parse + OCR rerun | `run --engine ...` | *(new)* | `PDF -> precheck -> parse -> subset OCR rerun` |
| Pick risky / unseen pages | `sample` | `sample` | `PDF (+ state) -> page manifest + mini-PDF` |
| Postcheck (bad-page / bad-block / hints) | `postcheck` | `check` | `MD (+ PDF) -> page_actions + findings (HTML off by default)` |
| Crop confirmed broken blocks | `crop-blocks` | *(new CLI)* | `MD + bbox JSON + PDF -> PNG crop replacements` |
| Compare multiple postcheck reports (no VLM) | `compare-reports` | `compare` | `2+ JSON summaries -> side-by-side Markdown table` |
| Book ledger / auxiliary tuning | `loop` / `param-tune` | `iterate` / `iterate search` | `seen pages, stop status & preset tuning hints` |
| Preliminary / secondary generalization | `generalize first` / `merge` | *(new)* | `page issues -> per-doc cache (2 lists) -> formal dual library (cache cleared)` |
| Cross-book maintenance | `maintain sampling-priorities / genres / rules` | `evolve priorities / taxonomy / govern` | `multi-book states -> priority order / genre splits / rule health` |
| Sanitized community export (flywheel) | `export-contribution` | *(new)* | `local rules/genres -> redacted GitHub PR/Issue bundle` |

</details>

---

## Built to Be Maintained and Extended

- **Ready out of the box, easy to extend locally**: Defaults favor **quality and stability** over raw speed. Generate an editable TOML profile in one command to override thresholds, toggle rules, or add, split, and merge material types via `extends` inheritance — no source edits and no persistent web UI required.
- **Natively friendly to AI Agents & automation**: Structured `--json` outputs across commands and self-contained MathML HTML reports plug cleanly into Antigravity, Claude Code, Pi, Cursor, or RAG ingestion pipelines.
- **Configurable and on-demand rule governance**: [PATCH_LEDGER.md](PATCH_LEDGER.md) and structured rule metadata (root-cause layer, inherited genre scope, lifecycle status) track every rule. By default, a soft reminder fires when un-generalized candidate rules reach `[governance].generalize_threshold = 3` (configurable; `0` disables automatic reminders), and you can run `maintain rules --now` (legacy alias `evolve govern --now`) at any time.
- **Zero heavy model dependencies**: Probing, sampling, QA, and comparison require only `pypdf`, `pypdfium2`, `latex2mathml`, and `markdown-it-py`.

![Extensible design: material-type 3D cube and modular rule container bar](docs/assets/cube_containers.svg)

---

## Built-in Presets (Docling and MinerU Strictly Separated)

`pdf-parse-guard` **does not auto-route across engines**. Always pass `--engine docling` or `--engine mineru` to `precheck` / `run` (legacy `probe` also works) because their parameter spaces are completely different.

### Docling Presets (`languages x layers x genres`)

Shared defaults: `pipeline=standard`, `pdf_backend=docling_parse`, `table_mode=accurate`, `images_scale=2.0`, `heading_hierarchy=true`.

| Layer | `do_ocr` | `ocr_mode` | `replace_broken_text_layer` | Notes |
| --- | --- | --- | --- | --- |
| `native` | `false` | `default` | `false` | Avoids unnecessary slowdown and score drops on healthy native PDFs |
| `broken` | `true` | `full_page` | `true` | Passed via constructor (avoids Docling `#4082`) |
| `scan` | `true` | `full_page` | `false` | Full-page OCR with language-specific pack |

Languages (when OCR is enabled via `rapidocr`): `de -> ["iso:de"]`, `zh -> ["ch"]`, `en -> ["en"]`, `multi -> ["latin"]`.

| Genre | `do_table_structure` | `do_formula_enrichment` | `do_code_enrichment` |
| --- | --- | --- | --- |
| `stem_textbook` | `true` | `true` | `false` |
| `eng_handbook` | `true` | `true` | `false` |
| `code_book` | `true` | `true` | `true` |
| `slides` | `true` | `true` | `false` |
| `dictionary` | `false` | `false` | `false` |
| `general` | `true` | `false` | `false` |

### MinerU Presets (`layers x genres`)

Shared defaults: `format=zip`, `remote=false`, `export_md=true`, `export_middle_json=true`.

| Layer | `ocr_mode` | Notes |
| --- | --- | --- |
| `native` | `txt` | Preserves native math symbols and runs faster |
| `broken` | `ocr` | Bypasses missing `/ToUnicode` mappings |
| `scan` | `ocr` | Pairs with scan tier escalations below |

| Genre | Default Tier (`native`) | Broken Tier (`broken`) | Scan Tier (`scan`) | `disable_image_analysis` | Notes |
| --- | --- | --- | --- | --- | --- |
| `stem_textbook` | `standard` | `standard` | `advanced` | `false` | Steadier TOC, matches higher tiers on math; escalate single hard pages |
| `eng_handbook` | `advanced` | `advanced` | `advanced` | `false` | Better preserves multi-level nested fractions in tables |
| `code_book` | `basic` | `standard` | `basic` | `false` | Clean native code fences & faster; broken layer bumps to `standard` |
| `slides` | `standard` | `standard` | `standard` | `false` | Avoids equations swallowing prose on sparse layouts |
| `dictionary` | `flash` | `standard` | `advanced` | `true` (`native`) / `false` (`broken`/`scan`) | Fast native with zero single-column collapse; broken→`standard`, scan→`advanced` |
| `general` | `basic` | `basic` | `standard` | `false` | Balanced speed and stability |

---

## Quick Start

### Option A: Via an Agent Harness (simplest)

In Claude Code, Antigravity, Pi, or Cursor, prompt directly:
- **Spot-check a book**: `Run pdf-parse-guard precheck and sample on path/to/book.pdf using --engine mineru (or docling), list the riskiest pages, and open the HTML comparison report.`
- **Iterate on your library**: `Generate a local profile with pdf-parse-guard init, compare results on these sample books prioritizing formula and table fidelity, and suggest profile adjustments.`
- **Run multi-round convergence & governance audits**: `Using the pdf-parse-guard loop and maintain workflow for one chosen engine, run non-repeating sampling rounds with regression re-checks, check whether any material types need an extends split, and trigger an immediate rule governance audit.`
- **Generalize a new silent error into a rule**: `Read CONTRIBUTING.md and PATCH_LEDGER.md, analyze the root-cause layer of this new parsing error, generalize it into a reusable rule without hardcoding book or publisher names, and add paired positive/negative tests.`

### Option B: Try the 3 Core Features First (no Docling or MinerU install required)

```bash
pip install pdf-parse-guard   # or from source: pip install -e ".[dev]" (add ".[crop]" for PNG block cropping)

# 1. Spot hidden font risks (e.g. missing /ToUnicode) in 1–2s and get engine presets
pdf-parse-guard precheck path/to/book.pdf --engine docling

# 2. Automatically pick the 6 riskiest pages and slice a mini-PDF for spot-checking
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# 3. Postcheck parsed output; pass the 4–6 page sample.pdf for side-by-side HTML comparison (omit --pdf for standalone Markdown QA)
pdf-parse-guard postcheck path/to/parsed.md --pdf sample.pdf --engine mineru --lang en --html report.html --open
```

#### Full CLI Reference

> Primary v0.3 command names are shown below; legacy aliases (`probe` / `check` / `compare` / `iterate` / `evolve`) remain supported.

```bash
# List all 37 built-in dual-perspective QA rules (supports --library and --action-class)
pdf-parse-guard rules

# Generate your own editable TOML profile
pdf-parse-guard init -o my_profile.toml

# Classify & precheck PDF font health with engine-specific presets (choose ONE engine)
pdf-parse-guard precheck path/to/book.pdf --engine docling --config my_profile.toml
pdf-parse-guard precheck path/to/book.pdf --engine mineru --config my_profile.toml

# Thin single-engine run (add --dry-run to preview plan; never switches engines)
pdf-parse-guard run path/to/book.pdf --engine docling -o ./out --dry-run

# Automatically pick the 6 riskiest pages for spot-checking (optional mini-PDF)
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# Postcheck parsed Markdown (HTML report defaults to off in VLM-driven loops; add --html --open for manual review)
pdf-parse-guard postcheck path/to/parsed.md --pdf sample.pdf --engine mineru --lang en --html report.html --open -o run_a_summary.json

# Crop confirmed broken blocks (PNG rendering without --dry-run requires optional Pillow: pip install "pdf-parse-guard[crop]")
pdf-parse-guard crop-blocks path/to/parsed.md --pdf sample.pdf --elements blocks.json -o patched.md

# Compare two postcheck reports side by side (pure table, no VLM)
pdf-parse-guard compare-reports run_a_summary.json run_b_summary.json -o compare.md

# --- Single-book adaptive loop & auxiliary tuning (Docling and MinerU strictly separated) ---
# 1. Initialize a single-book state ledger (optional --mode light | balanced | thorough, default balanced; --tag helps detect split axes)
pdf-parse-guard loop init path/to/book.pdf --engine mineru --mode balanced --state book_state.json

# 2. Sample unseen pages (auto-excludes seen_pages, shifts window per round, optional random slots)
pdf-parse-guard sample path/to/book.pdf --state book_state.json --export-pdf round.pdf -o round_sample.json

# 3. Parse externally, run postcheck, prepare side-by-side PNGs + clean MD for VLM review, then record with anti-shortcut gate
pdf-parse-guard postcheck path/to/parsed.md --pdf round.pdf --page-no 12 --engine mineru -o round_summary.json
pdf-parse-guard prepare-review round.pdf --md path/to/parsed.md --sample round_sample.json -o ./review
pdf-parse-guard loop record --state book_state.json --sample round_sample.json --summary round_summary.json --vlm-review ./review/review_manifest.json --require-vlm-review --mode explore --bank mineru_bank.json

# 4. Get next guided parameter trial (--optimize-speed probes one faster step after 0 WARN)
pdf-parse-guard param-tune --state book_state.json

# --- Two-stage dual-perspective generalization, maintenance & community flywheel ---
# Per-page cache -> book-end merge into formal dual library & clear cache
pdf-parse-guard generalize first --cache book_cache.json --issues page_issues.json --secondary local_rules.json --engine docling
pdf-parse-guard generalize merge --cache book_cache.json --secondary local_rules.json --book-id book_1 --toml-out local_rules.toml

# Cross-book maintenance & sanitized community flywheel export
pdf-parse-guard maintain sampling-priorities ./states/ --engine mineru --write-config my_profile.toml
pdf-parse-guard maintain rules --now
pdf-parse-guard export-contribution --secondary local_rules.json --profile my_profile.toml -o contrib.json --md-out pr_body.md

# Optional: run engineering regression tests
pytest -v
```

#### Iteration Threshold Modes (`loop init --mode`)

| Mode | `batch_size` | `K` (clean rounds) | Min coverage (pages / ratio) | `max_rounds` | `stagnation_rounds` | Use case |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `light` | `4` | `2` | `8` / `3%` | `5` | `2` | Light spot-check (still requires 2 clean rounds to avoid lucky single-round sign-off) |
| `balanced` (default) | `4` | `2` | `12` / `5%` | `6` | `2` | Everyday balance (smaller batches across more rounds for safer per-round runtimes) |
| `thorough` | `6` | `3` | `20` / `8%` | `10` | `3` | Strict sign-off for core textbooks and dense layouts |

> Any flat key placed directly under `[iteration]` in your custom TOML (for example `max_rounds = 4`) overrides the selected mode's default. Targets also adapt automatically at both extremes: on **very large PDFs**, required coverage is capped at `batch_size × max_rounds` and labeled `budget-capped` so convergence stays reachable; on **tiny PDFs** (`total_pages <= batch_size`), covering 100% of pages cleanly in 1 round converges directly instead of tripping `pool_exhausted`.

## Relevant Upstream Issues

| Project | Issue | Status (2026-12) | How `pdf-parse-guard` helps |
| --- | --- | --- | --- |
| Docling | [#6420](https://github.com/docling-project/docling/issues/6420) (author-filed: valid-looking silent swaps reported as `parse_score = 1.0`, minimal repro) | Open | Precheck adds ISO encoding-contradiction checks; postcheck cross-checks coded legacy glyph leaks (`legacy_glyph_leak`); fonts indistinguishable from metadata remain documented as visual/VLM review boundaries |
| Docling | [#2963](https://github.com/docling-project/docling/issues/2963) | Open | Detects missing `/ToUnicode`, `/Type3`, and PUA (Private Use Area: non-standard font code points that often decode as garbled boxes) before parsing |
| Docling | [#2737](https://github.com/docling-project/docling/issues/2737) | Closed | Post-parse Unicode/PUA QA + minimal fallback crops |
| Docling | [#4082](https://github.com/docling-project/docling/issues/4082) | Closed | Emits constructor-safe `RapidOcrOptions(...)` Python snippets |
| MinerU | [#5882](https://github.com/opendatalab/MinerU/issues/5882) | Closed | Expands HTML `<table>` grids to catch `rowspan`/`colspan` overflow (`>50`) |
| MinerU | [#4742](https://github.com/opendatalab/MinerU/issues/4742) | Closed | Flags broken font layers before wasting a full run |
| MinerU | [#1233](https://github.com/opendatalab/MinerU/issues/1233) | Closed | `umlaut_gap` QA check + targeted sampling |
| MinerU | [#4464](https://github.com/opendatalab/MinerU/issues/4464) | Closed | Tier hints + inline math & code fence integrity checks |

## Benchmarks & Evidence

- **Anonymized Docling `replace_broken_text_layer` A/B Report**: [benchmarks/experiments/docling_replace_broken_ab.md](benchmarks/experiments/docling_replace_broken_ab.md) (also confirms healthy native PDFs must stay on `do_ocr=False`, as `FULL_PAGE` was **48% slower** on the healthy control).
- **Methodology & 52-sample Census**: [benchmarks/README.md](benchmarks/README.md) (strictly separates synthetic regression tests from real-world stats: `fallback_crop` `auto` flagged 27 true defects with **0 false-positive crops** on healthy large formulas).
- **v0.2 Anonymized Multi-Round Validation**: 290-PDF preflight sweep (288/290 OK, ~30% broken text layers) plus separate MinerU and Docling multi-round runs validating unseen-round defect discovery, escalation + regression convergence, circuit-breaker tripping, and layer-aware taxonomy split detection; see [benchmarks/README.md](benchmarks/README.md) (distinct from the 64 synthetic `pytest` regression tests at v0.2).
- **v0.3 Source-PDF Protocol Audit & Offline Re-Audit (Anonymized)**:
  - Audited on 290 local PDFs (288 OK): keeping the 14-family font regex (63 hits), the new ISO contradiction precheck hit **6 genuine math/symbol books (+4 unique, 2 `native -> broken` flips, 0 normal-body false alarms)** (inspired by `@starry-cpu`'s font audit in [docling#6420](https://github.com/docling-project/docling/issues/6420)); coded legacy `/Differences` (16 hits) stays warning/sampling-weighted while postcheck `legacy_glyph_leak` cross-checks literal leaks without falsely flipping diagram fonts such as `LCIRCLE10`.
  - Re-audited across **704** saved real `.md` outputs: `page_actions` cleanly separated `pass` (444), `review_hint` (203), `crop_block` (34), and `ocr_page` (23); unifying `runaway` (`20 -> 10`) added **0 new false alarms** and downgrading smart quotes in `code_damage` cleared **3 false warnings**.
  - Engineering regression suite (synthetic, not a real-world accuracy benchmark): **`100 pytest passed`**.
- **EN / DE / ZH Open-License Demo Sources**: [benchmarks/public_demos/README.md](benchmarks/public_demos/README.md).

## Known Limitations & Downstream Defense Patch

0. **80/20 Positioning (no absolute quality guarantee)**: Designed to leverage ~20% effort in spot-checking and generalization for 80%+ payoff on common engine presets and silent parsing errors. Do **not** rely on it alone for zero-tolerance finance or legal tasks — 100% page-by-page verification defeats the token-saving purpose of converting PDFs to Markdown.
1. **Docling flattened inline math (detected, not auto-fixed)**: Operators such as `∫`, `∑`, `∏`, and `√` may remain as plain Unicode outside `$...$`. The `inline_math_flattened` rule emits a `WARN` for review, but does not rewrite LaTeX automatically. *(By contrast, displaced inline math pulled to paragraph end on legacy font pages was resolved in our A/B test when routing `layer=broken` to `OcrMode.FULL_PAGE`.)*
2. **Subtle OCR confusions under `FULL_PAGE`**: Even after missing-`/ToUnicode` remaps are fixed, OCR can still confuse look-alike characters (e.g., subscript `0` vs letter `o`).
3. **Heuristic genre/language detection**: Sample-based guesses are overridable via `--lang`, `--genre`, or your TOML profile.
4. **No cross-engine auto-routing**: Routing across both engines to combine their strengths is planned for a separate companion repository.

### Recommended Companion Patch (Downstream LLM / Study Skill Prompt)

Pair parser-side guardrails with a 4-tier defense rule on the **consuming side** (e.g., reading/note-taking skills) so LLMs never silently hallucinate over damaged numbers or formulas:

| Tier | Typical Signal | Action |
| --- | --- | --- |
| **Self-verifiable hard error** | Matrix dims mismatch, wrong sign/exponent/integral limit, eigenpair fails check | Recheck original PDF page first; otherwise verify algebraically and mark explicitly as suspected parse error / inferred |
| **Unverifiable conflict** | Problem constants, experimental table numbers, truncated vector/formula, PUA, `formula-not-decoded` | **Never fill in from memory**; mark explicitly for verification against the source page |
| **Harmless layout noise** | Wide-spaced headings (`E XAMP L E`), minor hyphenation, benign entity escapes | Skip silently or normalize |
| **Fallback crop / `WARN` flag** | Embedded `crop_formula_*.png` / `crop_table_*.png` or `WARN` summary flag | **Trust the crop image over draft LaTeX** |

## Contributing & License

- **Community flywheel**: Users iterate safely inside local profiles and local secondary libraries; run `pdf-parse-guard export-contribution` to produce a sanitized PR/Issue bundle (strips book titles, paths, and copyrighted text) for review and inclusion into the shared defaults.
- Want to add a generalized QA rule, share hardware-specific presets, or report a new silent-failure case? See [CONTRIBUTING.md](CONTRIBUTING.md) ([中文指南](CONTRIBUTING.zh-CN.md)) and [PATCH_LEDGER.md](PATCH_LEDGER.md).
- Licensed under [MIT](LICENSE).
