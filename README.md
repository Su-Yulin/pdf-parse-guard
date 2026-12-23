# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**Have you ever spent half an hour converting a textbook, only to find `≠` silently turned into `3`, inline formulas shoved to the end of the paragraph, or multi-level fractions inside an engineering table quietly losing their denominators — while the parser still reported `parse_score = 1.0 (EXCELLENT)`?**

> **[Image Placeholder #1 · Compact Opening Pain-Point Comparison (3 equal-height panels)]**
> - **Goal**: Explain silent PDF parsing corruption in 3 seconds.
> - **Content**: Tiny 1–2 line crop from a PDF using proprietary math fonts (`PearsonMATHPRO*` without `/ToUnicode`), comparing **Original PDF | Default Parse (`HXXXXX` / wrong glyph) | After Preflight OCR**.
> - **Status**: Awaiting user confirmation before rendering.

These quiet failures are far worse than hard crashes: you either waste hours debugging or unknowingly feed corrupted formulas and tables into your knowledge base and downstream LLMs (RAG). **Classic, repeatedly re-edited textbooks with decorative typography and callout layouts** tend to break the hardest.

**Docling** and **MinerU** each have clear strengths and limitations. I originally put together `pdf-parse-guard` as a lightweight guardrail to convert ebooks locally into cleaner, token-efficient formats for LLM reading and study skills without constantly hitting silent parser failures. I am open-sourcing it so others can benefit and help improve it across broader real-world document workflows. It does not replace your engine (and is unrelated to prompt-injection filters like `pdfguardrail`), and adds almost no noticeable runtime overhead.

Highlights:
- **Two strictly separated quality-first preset libraries** for common document types (one for Docling, one for MinerU). *(A separate companion repository is planned later for cross-engine auto-routing to combine both engines' strengths, reusing most of this core.)*
- **Automatic risk-based page sampling** to inspect the 4–6 most suspicious pages before committing to a full book;
- **Easy closed-loop iteration** with an editable local TOML profile — nearly one-prompt when paired with any agent harness (Claude Code, Antigravity, Pi, etc.).

> **[Image Placeholder #2 · Minimal Overview Diagram (SVG, low text)]**
> - **Goal**: One-glance mental model with zero clutter.
> - **Content**: Main flow in 5 plain-language boxes (**Detect Type & Pick Preset -> Run Your Engine -> Automated QA -> Fallback Crop for Broken Blocks -> Markdown + Images/Zip Output**), with an optional mini-inset next to Fallback Crop showing a broken block replaced by a crisp crop. Two dashed loops below: **Pre-Run Spot-Check Gate** and **Library Iteration Loop**.
> - **Status**: Awaiting user confirmation before drawing SVG.

---

## Real Cases (Docling Majority, MinerU & Universal Fallback)

All case visuals will be tiny, equal-height local crops (1–2 lines, anonymized without commercial book titles).

### Docling Cases

#### Case 1: Legacy glyph leak + displaced inline math — **2.1x faster** after fixing
On a classic engineering textbook sample, default Docling leaked `HS11005`, pulled inline `λ` to the end of the paragraph, and split a heading into `E XAMP L E 1` — taking **121.61s** while reporting `EXCELLENT`. After preflight probing triggered full-page OCR, leaks dropped to **0**, inline math returned to place, and runtime fell to **57.96s**.

> **[Image Placeholder #3 · Docling Case 1 (tight 3-panel side-by-side crop)]**
> - **Status**: Awaiting user confirmation of exact window.

#### Case 2: Proprietary math fonts missing `/ToUnicode` (`≠` silently becomes `3`)
Even with Docling's native `replace_broken_text_layer=True`, fonts without `/ToUnicode` CMaps that still emit valid-looking ASCII digits (`≠ -> 3`, `() -> 12`, `> -> 7`) can slip through with **`parse_score = 1.0 / EXCELLENT`**. Preflight font probing flags them in 1–2 seconds before parsing starts.

> **[Image Placeholder #4 · Docling Case 2 (tight 3-panel crop)]**
> - **Status**: Confirm whether to keep separate from Placeholder #1 or merge.

### MinerU Cases

#### Case 3: Dropped denominators in nested table fractions & single-column dictionary collapse
In local MinerU 4.4.6 testing, the two most impactful silent issues were:
- **Multi-level fractions inside engineering handbook tables dropping denominators** under `standard` (fixed under `advanced`);
- **Multi-column dictionary entries collapsing into a single-column HTML table** under `standard` (avoided with adjusted tier settings).

After parsing, `pdf-parse-guard` expands HTML `<table>` elements into a 2D grid to catch structural errors (and also guards against extreme span overflows such as the `rowspan=465` failure reported publicly in MinerU `#5882`).

> **[Image Placeholder #5 · MinerU Case (tight comparison crop)]**
> - **Status**: Awaiting user selection of the exact local sample snippet (nested fraction or dictionary collapse).

### Universal Fallback (Docling & MinerU)

#### Case 4: Crop only truly broken blocks — leave healthy large formulas intact
Some layouts (such as block matrices with auxiliary guide lines added for clarity) are practically impossible for any OCR/VLM model to emit as accurate LaTeX. Instead of re-running the whole book or screenshotting every formula, `fallback_crop` (default `auto`) replaces **only confirmed broken blocks** with high-res original crops plus an inline reason comment.

> **[Image Placeholder #6 · Element-level Fallback Crop (auxiliary-line block matrix)]**
> - **Status**: Awaiting user confirmation of exact crop bounds.

---

## Three Operating Modes

1. **Formal Processing (automated, open loop)**: Automatically detects document type and text-layer health, selects either the built-in presets or your own tuned profile from Mode 3, runs Docling or MinerU, checks QA invariants, applies element-level fallback crops to confirmed broken blocks, and outputs Markdown alongside images or archive packages — with negligible extra overhead.
2. **Pre-Run Spot-Check Gate (automated sampling + browser preview)**: Before parsing a long book, simply ask your agent to spot-check it (or run `sample`). The tool automatically selects the 4–6 riskiest pages by genre priority and font hazards, slices a mini-PDF, and opens a side-by-side HTML visual report directly in the default browser alongside a concise text summary.
3. **Personalized Iteration (closed loop via any Agent Harness)**: Pair with **Claude Code, Antigravity, Pi**, or similar harnesses to iterate almost in one prompt — generate an editable local TOML profile, test on your own library, compare outputs, and refine thresholds and rules.

> **[Image Placeholder #7 · Workflow Detail Diagram (SVG)]**
> - **Content**: 3 highlighted details hidden from Placeholder #2: (1) 1–2s font/text-layer probe, (2) strictly separated Docling vs MinerU preset stores, and (3) dedicated `fallback_crop` callout block showing selective replacement.
> - **Status**: Awaiting user confirmation before drawing SVG.

---

## Built to Be Maintained and Extended

- **Ready out of the box, easy to customize**: Defaults favor **quality and stability** over raw speed. Generate an editable TOML profile in one command — no source edits and no persistent web UI required.
- **Natively friendly to AI Agents & automation**: Structured `--json` outputs across commands and self-contained MathML HTML reports plug cleanly into Antigravity, Claude Code, Pi, Cursor, or RAG ingestion pipelines.
- **Automated rule generalization**: [PATCH_LEDGER.md](PATCH_LEDGER.md) tracks every rule by root-cause layer (font mapping, encoding, math/prose boundary, table grid, decoding loops) so one-off bugs continuously evolve into reusable invariant checks.
- **Zero heavy model dependencies**: Probing, sampling, QA, and comparison require only `pypdf`, `pypdfium2`, `latex2mathml`, and `markdown-it-py`.

> **[Image Placeholder #8 · Extensible Architecture Visual (3D multi-dimensional table + pluggable bricks SVG)]**
> - **Proposed Design**: A playful 3-layer block visual showing (bottom) `language x layer x genre` preset matrices per engine, (middle) modular QA rule bricks, and (top) one custom brick sliding in while a noisy/unused brick slides out, linked to `PATCH_LEDGER`.
> - **Status**: Awaiting user confirmation before drawing SVG.

---

## Built-in Presets (Docling and MinerU Strictly Separated)

`pdf-parse-guard` v0.1 **does not auto-route across engines**. Always pass `--engine docling` or `--engine mineru` to `probe` because their parameter spaces are completely different. (A companion repository for cross-engine routing is planned separately.)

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

| Genre | Default Tier (`native`/`broken`) | Scan Tier (`scan`) | `disable_image_analysis` |
| --- | --- | --- | --- |
| `stem_textbook` | `standard` | `advanced` | `false` |
| `eng_handbook` | `advanced` | `advanced` | `false` |
| `code_book` | `basic` | `basic` | `false` |
| `slides` | `standard` | `standard` | `false` |
| `dictionary` | `flash` | `advanced` | `true` (native) / `false` (scan) |
| `general` | `basic` | `standard` | `false` |

---

## Quick Start

### Option A: Via an Agent Harness (simplest)

In Claude Code, Antigravity, Pi, or Cursor, prompt directly:
- **Spot-check a book**: `Run pdf-parse-guard probe and sample on path/to/book.pdf using --engine mineru (or docling), list the riskiest pages, and open the HTML comparison report.`
- **Iterate on your library**: `Generate a local profile with pdf-parse-guard init, compare results on these sample books prioritizing formula and table fidelity, and suggest profile adjustments.`

### Option B: CLI directly (no Docling or MinerU install required)

```bash
pip install -e ".[dev]"

# 1. List all 31 built-in QA rules
pdf-parse-guard rules

# 2. Generate your own editable TOML profile
pdf-parse-guard init -o my_profile.toml

# 3. Probe font health and get engine-specific presets (choose ONE engine)
pdf-parse-guard probe path/to/book.pdf --engine docling --config my_profile.toml
pdf-parse-guard probe path/to/book.pdf --engine mineru --config my_profile.toml

# 4. Automatically pick the 6 riskiest pages for spot-checking (optional mini-PDF)
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf

# 5. Check parsed Markdown and open the self-contained HTML report in your browser
pdf-parse-guard check path/to/parsed.md --engine mineru --lang en --html report.html --open

# 6. Compare two runs side by side
pdf-parse-guard compare run_a_summary.json run_b_summary.json -o compare.md

# Optional: run engineering regression tests
pytest -v
```

## Relevant Upstream Issues

| Project | Issue | How `pdf-parse-guard` helps |
| --- | --- | --- |
| Docling | [#2963](https://github.com/docling-project/docling/issues/2963) | Detects missing `/ToUnicode`, `/Type3`, and PUA before parsing |
| Docling | [#2737](https://github.com/docling-project/docling/issues/2737) | Post-parse Unicode/PUA QA + element-level fallback crops |
| Docling | [#4082](https://github.com/docling-project/docling/issues/4082) | Emits constructor-safe `RapidOcrOptions(...)` Python snippets |
| MinerU | [#5882](https://github.com/opendatalab/MinerU/issues/5882) | Expands HTML `<table>` grids to catch `rowspan`/`colspan` overflow (`>50`) |
| MinerU | [#4742](https://github.com/opendatalab/MinerU/issues/4742) | Flags broken font layers before wasting a full run |
| MinerU | [#1233](https://github.com/opendatalab/MinerU/issues/1233) | `umlaut_gap` QA check + targeted sampling |
| MinerU | [#4464](https://github.com/opendatalab/MinerU/issues/4464) | Tier hints + inline math & code fence integrity checks |

## Benchmarks & Evidence

- **Anonymized Docling `replace_broken_text_layer` A/B Report**: [benchmarks/experiments/docling_replace_broken_ab.md](benchmarks/experiments/docling_replace_broken_ab.md) (also confirms healthy native PDFs must stay on `do_ocr=False`, as `FULL_PAGE` was **48% slower** on the healthy control).
- **Methodology & 52-sample Census**: [benchmarks/README.md](benchmarks/README.md).
- **EN / DE / ZH Open-License Demo Sources**: [benchmarks/public_demos/README.md](benchmarks/public_demos/README.md).

## Known Limitations & Downstream Defense Patch

1. **Docling flattened inline math (detected, not auto-fixed)**: Operators such as `∫`, `∑`, `∏`, and `√` may remain as plain Unicode outside `$...$`. The `inline_math_flattened` rule emits a `WARN` for review, but does not rewrite LaTeX automatically. *(By contrast, displaced inline math pulled to paragraph end on legacy font pages was resolved in our A/B test when routing `layer=broken` to `OcrMode.FULL_PAGE`.)*
2. **Subtle OCR confusions under `FULL_PAGE`**: Even after missing-`/ToUnicode` remaps are fixed, OCR can still confuse look-alike characters (e.g., subscript `0` vs letter `o`).
3. **Heuristic genre/language detection**: Sample-based guesses are overridable via `--lang`, `--genre`, or your TOML profile.
4. **No cross-engine auto-routing in v0.1**: Routing across both engines to combine their strengths is planned for a separate companion repository.

### Recommended Companion Patch (Downstream LLM / Study Skill Prompt)

Pair parser-side guardrails with a 4-tier defense rule on the **consuming side** (e.g., reading/note-taking skills) so LLMs never silently hallucinate over damaged numbers or formulas:

| Tier | Typical Signal | Action |
| --- | --- | --- |
| **Self-verifiable hard error** | Matrix dims mismatch, wrong sign/exponent/integral limit, eigenpair fails check | Recheck original PDF page first; otherwise verify algebraically and mark explicitly as suspected parse error / inferred |
| **Unverifiable conflict** | Problem constants, experimental table numbers, truncated vector/formula, PUA, `formula-not-decoded` | **Never fill in from memory**; mark explicitly for verification against the source page |
| **Harmless layout noise** | Wide-spaced headings (`E XAMP L E`), minor hyphenation, benign entity escapes | Skip silently or normalize |
| **Fallback crop / `WARN` flag** | Embedded `crop_formula_*.png` / `crop_table_*.png` or `WARN` summary flag | **Trust the crop image over draft LaTeX** |

## Contributing & License

- See [CONTRIBUTING.md](CONTRIBUTING.md) ([中文指南](CONTRIBUTING.zh-CN.md)) and [PATCH_LEDGER.md](PATCH_LEDGER.md).
- Licensed under [MIT](LICENSE).
