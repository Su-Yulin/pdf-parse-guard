---
name: pdf-parse-guard
description: Catch silent PDF parsing errors in Docling and MinerU before and after converting textbooks, handbooks, slides, or dictionaries to Markdown for LLMs and RAG. Use when a user wants to probe PDF font health, get engine-specific presets, spot-check risky pages, QA-check or compare Docling/MinerU Markdown outputs, apply minimal fallback image crops to broken blocks, or run v0.2 multi-round adaptive iteration and cross-book profile evolution. Do NOT use for ordinary "read or summarize this PDF" requests unrelated to Docling/MinerU parsing quality.
version: 0.3.0
license: MIT
compatibility: Python 3.10+ (pypdf, pypdfium2, latex2mathml, markdown-it-py; optional Pillow for crop-blocks/fallback_crop). Core precheck, run (--dry-run), sample, postcheck, compare-reports, rules, loop, generalize, maintain, and export-contribution workflows require no Docling/MinerU or heavy model dependencies.
metadata:
  author: Su-Yulin
  repository: https://github.com/Su-Yulin/pdf-parse-guard
  openclaw:
    requires:
      bins:
        - python3
---

# pdf-parse-guard

Catch silent PDF parsing errors in **Docling** and **MinerU** with quality-first presets, risk-based spot-checks, minimal image-crop fallback, and adaptive local-library iteration.

Especially useful for **classic multi-edition textbooks with decorative layouts that aid human understanding**, where parsers often report all-clear flags (even `parse_score = 1.0 / EXCELLENT`) while turning symbols into plausible-looking wrong text, displacing inline math, or dropping nested table denominators.

> **v0.3 boundary**: `pdf-parse-guard` does **not** replace Docling or MinerU and does **not** auto-route across engines. Always pass `--engine docling` or `--engine mineru` explicitly, and keep each engine's presets, iteration state, and regression bank strictly separate. In VLM-driven loops, HTML side-by-side reports stay **off by default** unless requested for manual CLI inspection. 80/20 positioning: ~20% spot-checking & generalization to avoid ~80% of common pitfalls (no absolute guarantee for zero-tolerance finance/legal workflows).

## Safe Setup Check (Ask Before Installing)

1. First check whether `pdf-parse-guard` is already available in the active Python environment:

   ```bash
   pdf-parse-guard --help
   ```

2. If it is **not** installed, **ask the user for explicit confirmation before running `pip install`**. Do not install packages silently.
3. Once approved, install from PyPI (requires Python 3.10+; no Docling or MinerU install is needed for core checks, sampling, or comparison):

   ```bash
   pip install pdf-parse-guard
   ```

   *(Optional Pillow support for `pdf_parse_guard.fallback_crop`: `pip install "pdf-parse-guard[crop]"`. Or run without modifying an environment via `uvx pdf-parse-guard ...`. For local development from a clone: `pip install -e ".[dev]"`.)*

## Task Router

| User intent | Workflow / Load on demand |
| --- | --- |
| Check PDF font risks and get a Docling or MinerU preset | Run **1. Preflight Probe** below (no engine install needed) |
| Spot-check risky pages, QA parsed Markdown, or compare runs | Run **2. Spot-Check, QA & Compare** below |
| Replace broken blocks with image crops or harden downstream LLM prompts | Read [references/downstream-defense.md](references/downstream-defense.md) |
| Run multi-round tuning, parameter search, `extends` taxonomy splits, or rule governance | Read [references/adaptive-iteration.md](references/adaptive-iteration.md) |

## Core Workflows (Quick 3-Step Flow)

### 1. Preflight Probe (`probe`)

Scan font health in 1–2 seconds—flagging missing Unicode mappings (`/ToUnicode`), `/Type3` fonts, and PUA (Private Use Area: non-standard font code points that often decode as garbled boxes)—and print a quality-first preset for one chosen engine:

```bash
pdf-parse-guard probe path/to/book.pdf --engine docling
# or
pdf-parse-guard probe path/to/book.pdf --engine mineru
```

Optional flags: `--config my_profile.toml`, `--lang en|de|zh|multi`, `--layer native|broken|scan`, `--genre <name>`, `--json`.

- **Do not blindly force full-page OCR**: Healthy native PDFs should stay on `do_ocr=False` (Docling) or `ocr_mode=txt` (MinerU); only flagged `broken` or `scan` layers should route to OCR.
- **Override heuristic guesses**: `lang` and `genre` detection are heuristic—pass `--lang` or `--genre` explicitly when a sample looks misclassified (for example, scans with uninformative ASCII filenames or landscape scanned forms guessed as `slides`).
- **Adjust `suggested_cli` if needed**: Starting in `v0.2.1`, `probe` includes `-o <output>` (MinerU `mineru-kit parse`), the `convert` subcommand (Docling 2.x), and quoted paths containing spaces. For Docling `broken` layers, still prefer the emitted `python_options` constructor-safe snippet.

### 2. Risk-Based Spot-Check, QA & Compare (`sample`, `check`, `compare`)

Pick the riskiest pages and export a lightweight mini-PDF before parsing a full book:

```bash
pdf-parse-guard sample path/to/book.pdf --max-pages 6 --export-pdf sample.pdf -o sample_manifest.json
```

Parse `sample.pdf` externally with Docling or MinerU, then run QA checks and write a side-by-side HTML report plus a UTF-8 JSON summary:

```bash
pdf-parse-guard check path/to/parsed.md --pdf sample.pdf --engine mineru --lang en --html report.html --open -o run_a_summary.json
```

- Omit `--pdf` for standalone Markdown QA, and omit `--open` in headless environments. Passing `--pdf` also enables source ground-truth checks (e.g., German `umlaut_gap` split-word verification and visually blank-page exemption for `empty_page`).
- Prefer `-o` / `--json-out` over shell `>` redirection so JSON summaries stay UTF-8 on Windows PowerShell.

Compare two or more summaries side by side:

```bash
pdf-parse-guard compare run_a_summary.json run_b_summary.json -o compare.md
```

### 3. Inspect Rules or Create a Local Profile (`rules`, `init`)

```bash
# List all 32 built-in dual-perspective QA rules (supports --library, --action-class, --genre, --layer, --status, --json)
pdf-parse-guard rules

# Export an editable TOML profile for thresholds, rule toggles, or custom genres
pdf-parse-guard init -o my_profile.toml
```

*(On Windows PowerShell 5.1, use `Get-Content my_profile.toml -Encoding UTF8` when previewing UTF-8 TOML files containing Chinese or German keywords.)*

## Progress Feedback (Keep Users Informed)

Never run multi-step or multi-round workflows silently—users often think long parser runs stalled or flags were ignored. **Match the user's language** for all progress updates and explanations (e.g., Chinese, English, German) while keeping CLI flags, file paths, and rule IDs verbatim. Emit brief **1–2 line plain-language status updates** (no terminal spinners) at key milestones:
- **After `probe`**: state detected `lang/layer/genre`, font warnings, and the chosen engine preset.
- **Before calling Docling / MinerU**: announce the round, page count/numbers, engine preset, and rough wait (e.g., 10–60s for a mini-PDF; longer for OCR).
- **After `iterate record`**: report warnings caught, `coverage`, `clean_streak`, `explore_rounds`, and remind the user that `*_bank.json` writes only once `status=CONVERGED`.
- **On `CONVERGED` / `TRIPPED` / `evolve`**: summarize final preset, residual issues, or profile updates.

## On-Demand References

Load these files **only when the task needs them** to keep context lean:

- **[references/adaptive-iteration.md](references/adaptive-iteration.md)** — `v0.2` single-book closed-loop iteration (`sample --state`, `iterate init/record/search/status`), cross-book evolution (`evolve priorities/taxonomy/govern`), `extends` genre splitting, and rule governance.
- **[references/downstream-defense.md](references/downstream-defense.md)** — engine-agnostic minimal fallback cropping (`pdf_parse_guard.fallback_crop`) and the 4-tier downstream LLM / study-skill defense prompt.

## Honest Limitations

- Flattened inline math in Docling (`∫`, `∑`, `∏`, `√` left outside `$...$`) is flagged by `inline_math_flattened`, **not** auto-rewritten to LaTeX.
- Subtle OCR look-alike confusions (e.g., subscript `0` vs letter `o`, valid-Unicode swaps like `▱` vs `□`) and slight scan-tilt row-shifts are **not** guaranteed to be auto-caught; visually verify `scanned_page` notices.
- Synthetic `pytest` tests validate rule logic only—they are not real-world accuracy benchmarks.
- Heuristic `lang`/`genre` guesses should be overridden explicitly on pure scans or unusual layouts.
- No cross-engine auto-routing in `v0.2`; Docling and MinerU tracks remain strictly separated.
