---
name: pdf-parse-guard
description: Catch silent PDF parsing errors in Docling and MinerU before and after converting textbooks, handbooks, slides, or dictionaries to Markdown for LLMs and RAG. Use when a user wants to classify/precheck PDF font health, get engine-specific presets, run single-engine bad-page OCR reruns, spot-check risky pages, postcheck or compare Docling/MinerU Markdown outputs, crop confirmed broken blocks, run two-stage VLM-driven rule generalization (per-document cache -> secondary library), run multi-round adaptive loops and cross-book maintenance, or export sanitized contribution bundles. Do NOT use for ordinary "read or summarize this PDF" requests unrelated to Docling/MinerU parsing quality.
version: 0.3.1
license: MIT
compatibility: Python 3.10+ (pypdf, pypdfium2, latex2mathml, markdown-it-py; optional Pillow for PNG rendering in prepare-review and crop-blocks/fallback_crop). Core precheck, classify, run (--dry-run), sample, postcheck, prepare-review, crop-blocks (--dry-run), compare-reports, rules, loop, param-tune, generalize, maintain, and export-contribution require no Docling/MinerU or heavy model dependencies.
metadata:
  author: Su-Yulin
  repository: https://github.com/Su-Yulin/pdf-parse-guard
---

# pdf-parse-guard

A lightweight, ready-to-use QA and tuning layer for **Docling** and **MinerU** — catches silent PDF parsing errors with quality-first presets, dual-perspective `precheck`/`postcheck` rules, minimal image-crop fallback, and adaptive local-library iteration.

Especially useful for **classic multi-edition textbooks with decorative layouts that aid human understanding**, where parsers often report all-clear flags (even `parse_score = 1.0 / EXCELLENT`) while turning symbols into plausible-looking wrong text, displacing inline math, or dropping nested table denominators.

> **v0.3 boundary & positioning**: `pdf-parse-guard` does **not** replace Docling or MinerU and does **not** auto-route across engines *(a separate repository for cross-engine auto-routing is planned)*. Always pass `--engine docling` or `--engine mineru` explicitly, and keep each engine's presets, state ledgers, rule libraries, and regression banks strictly separate. In VLM-driven loops, keep `--html` **off** by default and consume `page_actions` JSON directly. Positioning: leverage ~20% effort in spot-checking and generalization for 80%+ payoff on common engine presets and silent parsing errors (the current version does not focus on absolute guarantees for zero-tolerance finance or legal tasks, since 100% page-by-page checks defeat the token-saving purpose of converting PDFs to Markdown).

## Safe Setup Check (Ask Before Installing)

1. First check whether `pdf-parse-guard` is already available in the active Python environment:

   ```bash
   pdf-parse-guard --help
   ```

2. If it is **not** installed, **ask the user for explicit confirmation before running `pip install`**. Do not install packages silently.
3. Once approved, install from PyPI (Python 3.10+; no Docling or MinerU needed for core workflows):

   ```bash
   pip install pdf-parse-guard
   ```

   *(Optional Pillow for PNG rendering in `crop-blocks` / `fallback_crop`: `pip install "pdf-parse-guard[crop]"`. Or run without modifying an environment via `uvx pdf-parse-guard ...`. Local clone dev: `pip install -e ".[dev]"`.)*

## Task Router

| User intent | Workflow / Load on demand |
| --- | --- |
| Classify PDF, get Docling/MinerU presets, and precheck PDF font risks | **1. Precheck & Preset** (`precheck` / `classify`) |
| Single-engine open-loop parse + subset OCR rerun for bad pages | **2. Single-Engine Run** (`run --engine ...`) |
| Spot-check risky pages, postcheck Markdown, or compare reports | **3. Sample, Postcheck & Compare** (`sample`, `postcheck`, `compare-reports`) |
| Inspect the 37 dual-perspective rules or export a local TOML profile | **4. Rules & Local Profile** (`rules`, `init`) |
| Crop confirmed broken blocks (`crop-blocks` CLI / Python API) or harden downstream LLM prompts | Read [references/downstream-defense.md](references/downstream-defense.md) |
| Run VLM-driven two-stage rule generalization (`generalize first/merge`), multi-round `loop`/`param-tune`, `maintain` cross-book evolution, or `export-contribution` | Read [references/adaptive-iteration.md](references/adaptive-iteration.md) |

> Legacy aliases remain supported (`probe` -> `precheck`/`classify`, `check` -> `postcheck`, `compare` -> `compare-reports`, `iterate` -> `loop`, `iterate search` -> `param-tune`, `evolve priorities/taxonomy/govern` -> `maintain sampling-priorities/genres/rules`). Prefer the primary v0.3 names below.

## Core Workflows

### 1. Precheck & Preset (`precheck` / `classify`)

Scan PDF font tables and sample pages in 1–2 seconds (flagging ISO encoding/flag contradictions, proprietary math font families missing `/ToUnicode`, coded legacy `/Differences`, `/Type3`, and PUA code points) and print a quality-first preset for one chosen engine:

```bash
pdf-parse-guard precheck path/to/book.pdf --engine docling
# or
pdf-parse-guard precheck path/to/book.pdf --engine mineru
```

Optional flags: `--config my_profile.toml`, `--lang en|de|zh|multi`, `--layer native|broken|scan`, `--genre <name>`, `--ui-lang auto|en|zh`, `--json`.

- **Do not blindly force full-page OCR**: Healthy native PDFs stay on `do_ocr=False` (Docling) or `ocr_mode=txt` (MinerU); only flagged `broken` or `scan` layers route to OCR.
- **Override heuristic guesses**: Pass `--lang` or `--genre` explicitly when scans or unusual layouts look misclassified.
- **Prefer emitted constructor-safe Python for Docling `broken` layers**: Use the printed `python_options` snippet (avoids Docling `#4082`).

### 2. Single-Engine Open-Loop Run (`run`)

Chain classification, precheck routing, native parse, and same-engine subset OCR rerun for bad pages (never switches across engines):

```bash
pdf-parse-guard run path/to/book.pdf --engine docling -o ./out --dry-run
```

Remove `--dry-run` to invoke the installed external parser CLI (`docling` or `mineru-kit`). Optional flags: `--engine-bin`, `--config`, `--lang`, `--layer`, `--genre`, `--max-ocr-ratio 0.40` (escalates to full OCR when triggered pages exceed ratio), `--json`.

### 3. Sample, Postcheck & Compare (`sample`, `postcheck`, `compare-reports`)

Pick the riskiest pages and export a lightweight mini-PDF:

```bash
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf -o sample_manifest.json
```

Parse `sample.pdf` externally with Docling or MinerU, then postcheck Markdown (writes UTF-8 JSON with `page_actions`: `pass` / `review_hint` / `crop_block` / `ocr_page`):

```bash
# VLM-driven loop default: omit --html and consume JSON page_actions
pdf-parse-guard postcheck path/to/parsed.md --pdf sample.pdf --engine mineru --lang en -o run_a_summary.json

# Manual visual inspection only: add --html report.html --open
pdf-parse-guard postcheck path/to/parsed.md --pdf sample.pdf --engine mineru --lang en --html report.html --open -o run_a_summary.json
```

- Passing `--pdf` enables source-PDF cross-checks (including `legacy_glyph_leak` `/Differences` intersection, German `umlaut_gap` ground-truth word checks, and visually blank-page exemption for `empty_page`).
- Prefer `-o` / `--json-out` over shell `>` redirection so JSON stays UTF-8 on Windows PowerShell.

Compare two or more postcheck summaries side by side (pure table, does **not** call a VLM):

```bash
pdf-parse-guard compare-reports run_a_summary.json run_b_summary.json -o compare.md
```

### 4. Rules & Local Profile (`rules`, `init`)

```bash
# List all 37 built-in dual-perspective QA rules
pdf-parse-guard rules --library precheck
pdf-parse-guard rules --library postcheck --action-class hard_block

# Export an editable TOML profile (never mutates bundled defaults)
pdf-parse-guard init -o my_profile.toml
```

*(On Windows PowerShell 5.1, use `Get-Content my_profile.toml -Encoding UTF8` when previewing UTF-8 TOML files.)*

## VLM Review Anti-Shortcut Gate (Mandatory in Iteration Mode)

Never skip visual side-by-side comparison just because `postcheck` reports `pass` or `0 WARN`:
1. Run `pdf-parse-guard prepare-review sample.pdf --md parsed.md -o ./review --sample sample_manifest.json` to emit per-page `p{N}.png`, stripped `parsed_clean.md` (no base64 bloat), and `review_manifest.json`.
2. Open **every** `p{N}.png` alongside `parsed_clean.md`, set `reviewed: true`, record `verdict` (`pass` | `minor` | `defect`), and log any missed errors in `issues`.
3. Pass `--vlm-review ./review/review_manifest.json` (and `--require-vlm-review` in strict loops) to `loop record`; do **not** declare a round clean or let a book reach `CONVERGED` without completing all sampled pages.

*(For human side-by-side inspection outside a VLM loop, keep using `postcheck ... --html report.html --open`.)*

## Progress Feedback (Keep Users Informed)

Never run multi-step or multi-round workflows silently. **Match the user's language** for progress updates while keeping CLI flags, paths, and rule IDs verbatim. Emit brief **1–2 line plain-language updates** at key milestones:
- **After `precheck`**: state detected `lang/layer/genre`, font warnings, and chosen engine preset.
- **Before invoking Docling / MinerU**: announce round, page count/numbers, engine preset, and rough wait.
- **After `loop record`**: report warnings, `coverage`, `clean_streak`, `explore_rounds`, and note `*_bank.json` writes only once `status=CONVERGED`.
- **After `generalize first` / `merge` or `maintain`**: summarize rules added/merged/moved left, cache cleared, or profile updates.

## On-Demand References

- **[references/adaptive-iteration.md](references/adaptive-iteration.md)** — v0.3 two-stage dual-perspective generalization (`generalize first/merge`), single-book `loop` & `param-tune`, cross-book `maintain` (`sampling-priorities`, `genres`, `rules`), L1–L4 rule governance, and `export-contribution`.
- **[references/downstream-defense.md](references/downstream-defense.md)** — `crop-blocks` CLI (with `--dry-run`), `pdf_parse_guard.fallback_crop` Python API, and the 4-tier downstream LLM defense prompt.

## Honest Limitations

- Fonts that lie as normal `Nonsymbolic` body text (e.g., `/Grk` mapping `'l'` -> `λ`) cannot be separated from `ArialMT`/`Calibri` by PDF metadata alone — route these to VLM / visual review (L4 boundary).
- Flattened inline math in Docling (`∫`, `∑`, `∏`, `√` outside `$...$`) is flagged by `inline_math_flattened`, **not** auto-rewritten to LaTeX.
- Subtle OCR look-alike confusions (e.g., subscript `0` vs `o`) and slight scan-tilt row-shifts are **not** guaranteed to be auto-caught; visually verify `scanned_page` notices.
- Synthetic `pytest` tests validate rule logic only — they are not real-world accuracy benchmarks.
- Docling `--enrich-code` can silently collapse CJK-commented code blocks into pure ASCII gibberish (zero `U+FFFD`); `code_garble` now flags these as `hard_block`, and MinerU `basic/txt` (or disabling `--enrich-code`) is preferred for Chinese code books.
- No cross-engine auto-routing in `v0.3.x`; Docling and MinerU tracks stay strictly separated.
