# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**Catch silent PDF parsing errors in Docling and MinerU — with quality-first presets, risk-based spot-checks, minimal image-crop fallback, adaptive local-library iteration, and an evolving QA rule library.**

![Real legacy font leak case: Docling emits HS11005 and shoves inline formulas to the paragraph end](docs/assets/hero_silent_swap_en.png)

Parsers often finish silently with all-clear flags (even `parse_score = 1.0 / EXCELLENT`), yet turn `≠` into `HS11005` or `3`, push inline math to the end of a paragraph, or drop denominators from nested table fractions — especially in **classic multi-edition textbooks with decorative layouts that aid human understanding**.

`pdf-parse-guard` does not replace your engine (and is unrelated to prompt-injection filters like `pdfguardrail`), has zero heavy model dependencies, and adds negligible overhead. Rather than a static one-off script, it works out of the box while continuously adapting presets and QA rules to your own library. *(A separate repository for cross-engine auto-routing is currently in development.)*

Highlights:
- **Adaptive closed-loop iteration on your own library**: Pair with any agent harness (DeepSeek Harness, Claude Code, Antigravity, Pi, etc.) for **non-repeating sampling, failing-page regression checks, and guided small-step parameter search** — plus cross-book sampling-priority updates and `extends`-based genre splitting/merging stored in an editable local TOML profile (also manually tunable);
- **Continuously collected & generalized QA rules**: Ships with **31** general invariant rules distilled from real parsing failures; log new edge cases as candidate rules and consolidate them into reusable root-cause checks with positive/negative tests at a configurable threshold or on demand (governed by [PATCH_LEDGER.md](PATCH_LEDGER.md) with zero book/publisher hardcoding);
- **Out-of-the-box quality with separated engine presets**: Strictly separate quality-first preset libraries for Docling and MinerU, automatic 4–6 page pre-run spot-checks with side-by-side HTML reports, and minimal image-crop fallback that replaces only confirmed broken blocks without touching healthy equations;
- **Lightweight & agent-ready**: Install via `pip install pdf-parse-guard` or use the bundled Agent Skill (`skills/pdf-parse-guard/`, with localized progress updates), with structured `--json` outputs and standalone MathML HTML reports.

![pdf-parse-guard overview diagram](docs/assets/overview.svg)

### Contents

<table>
  <tr>
    <td width="33%" valign="top">
      <a href="#real-cases-docling-mineru--image-fallback"><b>01 · Real Cases</b></a><br>
      <sub>6 anonymized Docling / MinerU crops: glyph leaks, dropped fractions, dict collapse & fallback</sub>
    </td>
    <td width="33%" valign="top">
      <a href="#three-operating-modes"><b>02 · Three Operating Modes</b></a><br>
      <sub>Automated runs · pre-run spot-check gate · one-prompt agent-driven iteration</sub>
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
      <sub>Docling #2963 / #2737 / #4082 & MinerU #5882 / #4742 / #1233 / #4464</sub>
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

## Three Operating Modes

1. **Formal Processing (automated, open loop)**: Automatically detects document type and text-layer health, selects either the built-in presets or your profile iteratively tuned on your local library in Mode 3, runs Docling or MinerU, checks QA invariants, applies minimal fallback crops to confirmed broken blocks, and outputs in each engine's native structure (Markdown alongside images or archive packages) — with negligible extra overhead.
2. **Pre-Run Spot-Check Gate (automated sampling + browser preview)**: Before parsing a long book, simply ask your agent to spot-check it (or run `sample`). The tool automatically selects the 4–6 riskiest pages by genre priority and font hazards, slices a mini-PDF, and opens a side-by-side HTML visual report directly in the default browser alongside a concise text summary.
3. **Personalized Iteration (closed-loop backbone + Agent Harness)**:
   Pair with **Claude Code, Antigravity, Pi**, or similar harnesses to continuously tune presets and rules on your own library (with Docling and MinerU tracks kept strictly separate):
   - **Non-repeating sampling**: remembers already-seen pages, shifts the scan window each round, and optionally reserves random exploration slots so later rounds actually inspect fresh pages;
   - **Separate exploration and regression**: unseen pages test generalization while previously failing pages verify fixes without regressing; books converge after consecutive clean rounds with minimum coverage, or trip cleanly on max rounds / exhaustion / stagnation with a residual issue list;
   - **Guided preset search**: prunes invalid choices during preflight, then steps methodically per engine (MinerU tier ladder; Docling symptom-directed single-variable toggles) with quality strictly ahead of speed;
   - **Extensible taxonomy & governance**: add, **split, or merge** material types via parent-child inheritance (`extends`) in your local TOML; detect conflicting presets or rules within the same text layer to emit minimal split patches; combine a configurable soft generalization threshold with always-available on-demand audits.

<details>
<summary><b>Expand architecture & adaptive iteration flowcharts (for curious readers & AI Agents)</b></summary>

#### Diagram 1 | How One Book Stabilizes

```mermaid
flowchart TD
    A["Pick a fresh batch of unseen pages"] --> B["Parse and run automated QA"]
    B --> C{"Real defects on new pages?"}
    C -- "Yes" --> D["Adjust preset in small steps"]
    D --> E["Re-check past failing pages"]
    E --> F{"Max rounds or stalled?"}
    F -- "Yes" --> G["Stop cleanly, list remaining issues"]
    F -- "No" --> A
    C -- "No" --> H{"Clean streak and min coverage met?"}
    H -- "Yes" --> I["Book passes, save anchors"]
    H -- "No" --> A
```

#### Diagram 2 | How Your Library Evolves Across Books

```mermaid
flowchart TD
    M["Aggregate local book records"] --> P["Which page types fail most?"]
    M --> T["Do similar books conflict?"]
    M --> R["Are one-off rules piling up?"]
    P --> P1["Sample high-risk types first"]
    T --> T1["Split subtype, write only diffs"]
    R --> R1["Remind at threshold or audit now"]
```

#### Concept -> Command -> Source Quick Map

| Action (plain language) | Command | Public module (`src/pdf_parse_guard/`) | Local artifact (uncommitted) |
| --- | --- | --- | --- |
| Pick unseen pages (exclude seen, shift window, random slots) | `sample --state` | `probe.py` | Sample manifest `sample.json`, mini-PDF |
| Track book state, split explore/regression, converge or trip | `iterate init / record / status` | `iteration.py` | `state.json`, per-engine `*_bank.json` |
| Take small directed preset steps (quality before speed) | `iterate search` | `search.py` | Candidate preset & TOML snippet |
| Re-rank sampling priorities or split/merge subtypes in same layer | `evolve priorities` / `evolve taxonomy` | `evolution.py` + `taxonomy.py` + `config.py` | Personal TOML overrides (`extends`) |
| Manage rule lifecycle, soft threshold, and on-demand audits | `rules` / `evolve govern --now` | `rules/` + `evolution.py` + `PATCH_LEDGER.md` | Optional local `candidate_rules` JSON |

</details>

![Workflow details diagram](docs/assets/workflow_detail.svg)

---

## Built to Be Maintained and Extended

- **Ready out of the box, easy to extend locally**: Defaults favor **quality and stability** over raw speed. Generate an editable TOML profile in one command to override thresholds, toggle rules, or add, split, and merge material types via `extends` inheritance — no source edits and no persistent web UI required.
- **Natively friendly to AI Agents & automation**: Structured `--json` outputs across commands and self-contained MathML HTML reports plug cleanly into Antigravity, Claude Code, Pi, Cursor, or RAG ingestion pipelines.
- **Configurable and on-demand rule governance**: [PATCH_LEDGER.md](PATCH_LEDGER.md) and structured rule metadata (root-cause layer, inherited genre scope, lifecycle status) track every rule. By default, a soft reminder fires when un-generalized candidate rules reach `[governance].generalize_threshold = 3` (configurable; `0` disables automatic reminders), and you can run `evolve govern --now` at any time.
- **Zero heavy model dependencies**: Probing, sampling, QA, and comparison require only `pypdf`, `pypdfium2`, `latex2mathml`, and `markdown-it-py`.

![Extensible design: material-type 3D cube and modular rule container bar](docs/assets/cube_containers.svg)

---

## Built-in Presets (Docling and MinerU Strictly Separated)

`pdf-parse-guard` **does not auto-route across engines**. Always pass `--engine docling` or `--engine mineru` to `probe` because their parameter spaces are completely different.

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

| Genre | Default Tier (`native`) | Broken Tier (`broken`) | Scan Tier (`scan`) | `disable_image_analysis` |
| --- | --- | --- | --- | --- |
| `stem_textbook` | `standard` | `standard` | `advanced` | `false` |
| `eng_handbook` | `advanced` | `advanced` | `advanced` | `false` |
| `code_book` | `basic` | `standard` | `basic` | `false` |
| `slides` | `standard` | `standard` | `standard` | `false` |
| `dictionary` | `flash` | `standard` | `advanced` | `true` (`native`) / `false` (`broken`/`scan`) |
| `general` | `basic` | `basic` | `standard` | `false` |

---

## Quick Start

### Option A: Via an Agent Harness (simplest)

In Claude Code, Antigravity, Pi, or Cursor, prompt directly:
- **Spot-check a book**: `Run pdf-parse-guard probe and sample on path/to/book.pdf using --engine mineru (or docling), list the riskiest pages, and open the HTML comparison report.`
- **Iterate on your library**: `Generate a local profile with pdf-parse-guard init, compare results on these sample books prioritizing formula and table fidelity, and suggest profile adjustments.`
- **Run multi-round convergence & governance audits**: `Using the pdf-parse-guard iterate and evolve workflow for one chosen engine, run non-repeating sampling rounds with regression re-checks, check whether any material types need an extends split, and trigger an immediate rule governance audit.`
- **Generalize a new silent error into a rule**: `Read CONTRIBUTING.md and PATCH_LEDGER.md, analyze the root-cause layer of this new parsing error, generalize it into a reusable rule without hardcoding book or publisher names, and add paired positive/negative tests.`

### Option B: Try the 3 Core Features First (no Docling or MinerU install required)

```bash
pip install -e ".[dev]"

# 1. Spot hidden font risks (e.g. missing /ToUnicode) in 1–2s and get engine presets
pdf-parse-guard probe path/to/book.pdf --engine docling

# 2. Automatically pick the 6 riskiest pages and slice a mini-PDF for spot-checking
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# 3. Check parsed output; pass the 4–6 page sample.pdf for side-by-side HTML comparison (omit --pdf for standalone Markdown QA)
pdf-parse-guard check path/to/parsed.md --pdf sample.pdf --engine mineru --lang en --html report.html --open
```

#### Full CLI Reference

```bash
# List all 31 built-in QA rules
pdf-parse-guard rules

# Generate your own editable TOML profile
pdf-parse-guard init -o my_profile.toml

# Probe font health and get engine-specific presets (choose ONE engine)
pdf-parse-guard probe path/to/book.pdf --engine docling --config my_profile.toml
pdf-parse-guard probe path/to/book.pdf --engine mineru --config my_profile.toml

# Automatically pick the 6 riskiest pages for spot-checking (optional mini-PDF)
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# Check parsed Markdown and open the side-by-side HTML report (--pdf, --json, and -o/--json-out are optional; UTF-8 JSON feeds directly into compare)
pdf-parse-guard check path/to/parsed.md --pdf sample.pdf --engine mineru --lang en --html report.html --open -o run_a_summary.json

# Compare two runs side by side
pdf-parse-guard compare run_a_summary.json run_b_summary.json -o compare.md

# --- v0.2 Adaptive Iteration & Evolution (Docling and MinerU strictly separated) ---
# 1. Initialize a single-book state ledger (optional --mode light | balanced | thorough, default balanced; --tag helps detect split axes)
pdf-parse-guard iterate init path/to/book.pdf --engine mineru --mode balanced --state book_state.json

# 2. Sample unseen pages (auto-excludes seen_pages, shifts window per round, optional random slots)
pdf-parse-guard sample path/to/book.pdf --state book_state.json --export-pdf round.pdf -o round_sample.json

# 3. Parse externally + run check (optional --page-no preserves source page number), then record
pdf-parse-guard check path/to/parsed.md --pdf round.pdf --page-no 12 --engine mineru -o round_summary.json
pdf-parse-guard iterate record --state book_state.json --sample round_sample.json --summary round_summary.json --mode explore --bank mineru_bank.json

# 4. Get next guided parameter trial (--optimize-speed probes one faster step after 0 WARN)
pdf-parse-guard iterate search --state book_state.json

# 5. Cross-book evolution: sampling priority feedback, taxonomy split/merge, and on-demand governance
pdf-parse-guard evolve priorities ./states/ --engine mineru --write-config my_profile.toml
pdf-parse-guard evolve taxonomy ./states/ --engine mineru
pdf-parse-guard evolve govern ./states/ --now

# Optional: run engineering regression tests
pytest -v
```

#### Iteration Threshold Modes (`iterate init --mode`)

| Mode | `batch_size` | `K` (clean rounds) | Min coverage (pages / ratio) | `max_rounds` | `stagnation_rounds` | Use case |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `light` | `4` | `2` | `8` / `3%` | `5` | `2` | Light spot-check (still requires 2 clean rounds to avoid lucky single-round sign-off) |
| `balanced` (default) | `4` | `2` | `12` / `5%` | `6` | `2` | Everyday balance (smaller batches across more rounds for safer per-round runtimes) |
| `thorough` | `6` | `3` | `20` / `8%` | `10` | `3` | Strict sign-off for core textbooks and dense layouts |

> Any flat key placed directly under `[iteration]` in your custom TOML (for example `max_rounds = 4`) overrides the selected mode's default.

## Relevant Upstream Issues

| Project | Issue | Status (2026-12) | How `pdf-parse-guard` helps |
| --- | --- | --- | --- |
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
- **v0.2 Anonymized Multi-Round Validation**: 290-PDF preflight sweep (288/290 OK, ~30% broken text layers) plus separate MinerU and Docling multi-round runs validating unseen-round defect discovery, escalation + regression convergence, circuit-breaker tripping, and layer-aware taxonomy split detection; see [benchmarks/README.md](benchmarks/README.md) (distinct from the 64 synthetic `pytest` regression tests).
- **EN / DE / ZH Open-License Demo Sources**: [benchmarks/public_demos/README.md](benchmarks/public_demos/README.md).

## Known Limitations & Downstream Defense Patch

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

- Want to add a generalized QA rule, share hardware-specific presets, or report a new silent-failure case? See [CONTRIBUTING.md](CONTRIBUTING.md) ([中文指南](CONTRIBUTING.zh-CN.md)) and [PATCH_LEDGER.md](PATCH_LEDGER.md).
- Licensed under [MIT](LICENSE).
