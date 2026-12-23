# pdf-parse-guard

[English](README.md) | [简体中文](README.zh-CN.md)

**Stop spending hours converting textbooks only to discover your Markdown quietly turned `≠` into `3`, dumped equations to the end of paragraphs, or collapsed tables into `rowspan=465` — all while the parser still reported `parse_score = 1.0 (EXCELLENT)`.**

`pdf-parse-guard` sits right alongside **Docling** or **MinerU** to catch those silent failures *before* they waste your time or poison downstream LLMs and RAG pipelines. It requires zero heavy models to run, works out of the box with sensible quality-first defaults, and lets you customize every rule and threshold in one command.

![How pdf-parse-guard prevents silent PDF parsing bugs](docs/assets/architecture.svg)

---

## See the Difference in 10 Seconds

### 1. Silent Math-Font Corruption (`≠ → 3`, `() → 12`, `> → 7`)
Many publisher PDFs use proprietary math fonts without `/ToUnicode` maps. Docling's native `replace_broken_text_layer=True` can still rate them **`parse_score = 1.0 / EXCELLENT`** because the broken output looks like ordinary ASCII digits. `pdf-parse-guard` inspects the PDF font table in ~1–2 seconds *before* parsing and tells you to bypass the broken text layer.

![Case 1: Missing /ToUnicode math fonts silently turned operators into digits](docs/assets/case_silent_math_en.png)

### 2. Displaced Inline Math & Legacy Glyph Leaks — Fixed **2.1x Faster**
On another real STEM PDF, Docling default mode stripped inline `λ` variables, dumped them as `HS11005` garbage at the end of the paragraph, and broke the heading into `E XAMP L E 1` — taking **121.61s** while reporting `EXCELLENT`. Routing through OCR after the preflight check eliminated all leaks and finished in **57.96s**.

![Case 2: Displaced inline math and legacy glyph leak fixed 2.1x faster](docs/assets/case_glyph_leak_en.png)

### 3. Surgical Image Fallback — Only Swap Broken Blocks
Instead of re-running an entire book or turning every equation into an image, `fallback_crop` (default `auto`) checks each formula, table, and code block independently. Verifiably broken blocks are swapped with a high-res PNG crop and an audit comment; healthy large matrices and equations remain editable LaTeX.

![Case 3: Element-level fallback crop keeps healthy math intact](docs/assets/case_fallback_crop_en.png)

---

## Why People Use It (and What It Does *Not* Do)

- **Quality & stability first, plug-and-play**: Tuned on real textbooks, engineering handbooks, code books, slides, and dictionaries on consumer hardware (not chasing raw speed records).
- **One-command personalization**: Run `pdf-parse-guard init` to generate your own editable TOML config — toggle any rule, change thresholds, or shift routing toward speed without touching source code or spinning up a web UI.
- **No heavy engine lock-in**: `probe`, `check`, and `compare` only depend on `pypdf`, `pypdfium2`, `latex2mathml`, and `markdown-it-py`. Use it with Docling alone, MinerU alone, or any parser outputting Markdown.
- **Agent & RAG friendly**: Every command emits deterministic `--json` output and self-contained HTML reports (MathML rendered, opens directly in your browser), making it straightforward to plug into AI coding agents (Claude Code, Antigravity, Cursor) or automated ingestion pipelines.
- **Learns systematically instead of piling up hacks**: Inspired by root-cause engineering, [PATCH_LEDGER.md](PATCH_LEDGER.md) tracks every rule by failure layer (font/CMap, Unicode, layout boundary, table grid, decoding loop) so recurring one-off errors get generalized into reusable checks.
- **Scope clarity**: This is *not* a replacement PDF parser, and it is unrelated to prompt-injection security tools such as `pdfguardrail`.

## Preset Profiles by Document Type

Out of the box, `probe` classifies each PDF's language, text-layer health, and layout type, then suggests a single-engine route (you can override any field via CLI flags or your TOML profile):

| Document Type | Default Strategy | Why |
| --- | --- | --- |
| **STEM Textbook** | `mineru(standard)` (or `advanced` if scanned) | Stable TOC/outline extraction with strong formula accuracy |
| **Engineering Handbook / Spec** | `mineru(advanced)` | Handles dense nested fractions inside tables that weaker tiers silently drop |
| **Programming / Code Book** | `mineru(basic)` (alt: Docling for strict lang tags) | Preserves fenced code blocks and indentation cleanly with lower overhead |
| **Landscape Slides / Decks** | `mineru(standard)` (or `advanced` if scanned) | Avoids formula-swallowing-prose glitches on sparse slide layouts |
| **Dictionary / Glossary** | `mineru(flash)` when healthy (`advanced` if scanned) | Avoids single-column table collapse on dense multi-column entries |
| **German / Multilingual OCR** | `docling` | Avoids umlaut (`ä/ö/ü/ß`) drop-offs in EN/ZH-centric OCR models |
| **General / Prose** | `docling` | Preserves headers/footers and exposes native confidence scores |

## Real-World Open-Source Issues It Helps Mitigate

| Project | Issue | How `pdf-parse-guard` Helps |
| --- | --- | --- |
| Docling | [#2963](https://github.com/docling-project/docling/issues/2963) (bad text layer detection) | Proactive `/ToUnicode` / `/Type3` / PUA probe catches cases `replace_broken_text_layer=True` misses |
| Docling | [#2737](https://github.com/docling-project/docling/issues/2737) (`GLYPH` leaks in tables) | Post-parse Unicode/PUA checks + element-level image crop fallback |
| Docling | [#4082](https://github.com/docling-project/docling/issues/4082) (`force_full_page_ocr` post-init bug) | CLI hints use constructor-safe flags |
| MinerU | [#5882](https://github.com/opendatalab/MinerU/issues/5882) (4.4.6 `rowspan=465` table) | Expanded HTML `<table>` grid checks catch span overflows (`>50`) and mismatched columns |
| MinerU | [#4742](https://github.com/opendatalab/MinerU/issues/4742) (missing `/ToUnicode` mojibake) | Flags broken font layers before wasting a whole-book run |
| MinerU | [#1233](https://github.com/opendatalab/MinerU/issues/1233) (German umlaut OCR gaps) | Language-aware Docling routing hint + `umlaut_gap` check |
| MinerU | [#4464](https://github.com/opendatalab/MinerU/issues/4464) (code/formula parsed as text) | Tier hints + `inline_math_flattened` & `code_fence` checks |

## Quick Start (Try It in 60 Seconds)

```bash
pip install -e ".[dev]"

# 1. See all 31 built-in checks (toggle any of them in your profile)
pdf-parse-guard rules

# 2. Generate your own editable config file (quality-first starting point)
pdf-parse-guard init -o my_profile.toml

# 3. Check a PDF's font health & get the recommended Docling/MinerU command
pdf-parse-guard probe path/to/book.pdf --config my_profile.toml

# 4. Run automated checks on parsed Markdown & open a visual HTML report
pdf-parse-guard check path/to/parsed.md --engine mineru --lang en --html report.html --open

# 5. Compare two parser runs side-by-side
pdf-parse-guard compare run_a_summary.json run_b_summary.json -o compare.md

# Run regression tests (verifies rule logic, not real-world benchmark accuracy)
pytest -v
```

## Benchmarks & Honest Trade-Offs

- **Full A/B experiment numbers**: [benchmarks/experiments/docling_replace_broken_ab.md](benchmarks/experiments/docling_replace_broken_ab.md). Important takeaway: forcing `FULL_PAGE` OCR on *healthy* native PDFs was **48% slower** (215.01s vs 145.02s), which is exactly why preflight probing matters.
- **Validation overview**: [benchmarks/README.md](benchmarks/README.md) (separates synthetic `pytest` regression checks from the 52-sample real audit where `fallback_crop` `auto` hit 27 defective blocks with 0 false crops on healthy large formulas).
- **Open-license EN / DE / ZH demos**: [benchmarks/public_demos/README.md](benchmarks/public_demos/README.md).
- **Known limitation**: OCR itself can still confuse rare look-alike characters (e.g., subscript `0` vs letter `o`), so visual spot-checking on critical equations/tables is still good practice.

## Contributing & License

- Want to add a rule, tune a preset for your GPU/CPU, or share a nasty PDF failure mode? Start with [CONTRIBUTING.md](CONTRIBUTING.md) and [PATCH_LEDGER.md](PATCH_LEDGER.md).
- Licensed under [MIT](LICENSE).
- Extracted and generalized from a real-world ebook parsing workflow.
