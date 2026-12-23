# Docling `replace_broken_text_layer` A/B Experiment (Anonymized)

> Date: 2026-12-23
> Purpose: Evaluate whether Docling's native `OcrMode.DEFAULT` + `replace_broken_text_layer=True` catches silent symbol corruption from proprietary math fonts missing `/ToUnicode`, compared with forcing `OcrMode.FULL_PAGE` when `pdf-parse-guard`'s preflight probe flags `layer=broken`.

## Setup
- **Group A (Docling native only)**: `RapidOcrOptions(lang=["en"], mode=OcrMode.DEFAULT, replace_broken_text_layer=True)` passed via constructor (avoiding post-construction assignment bug noted in Docling `#4082`).
- **Group B (probe-triggered full-page OCR)**: `RapidOcrOptions(lang=["en"], mode=OcrMode.FULL_PAGE, replace_broken_text_layer=True)`.
- **Shared options**: `do_table_structure=True` (`ACCURATE`), `do_formula_enrichment=True`, `images_scale=2.0`.
- **Samples** (anonymized; original commercial PDFs are not redistributed):
  - `sample_a_broken_math_fonts`: 3 pages with 1 / 8 / 5 proprietary math fonts missing `/ToUnicode`.
  - `sample_b_legacy_glyph_leak`: 2 pages with 2 proprietary math fonts missing `/ToUnicode` and legacy glyph leaks.
  - `sample_c_healthy_native_ctrl`: 2 healthy native pages (0 missing `/ToUnicode`).

## Quantitative Summary

| Sample | Group | Elapsed (s) | Docling Grade | Glyph Leaks | Key Observations |
| --- | --- | ---: | --- | ---: | --- |
| `sample_a_broken_math_fonts` (3 pp) | A (`DEFAULT + replace_broken`) | 46.49 | `EXCELLENT` (`parse_score=1.0`) | 0 (silent remaps!) | **Missed broken math font layer**: `≠` mapped to `3`, `()` mapped to `1`/`2`, `>` mapped to `7`, while reporting `parse_score=1.0` |
| `sample_a_broken_math_fonts` (3 pp) | B (`FULL_PAGE + replace_broken`) | 43.45 | `EXCELLENT` (`ocr_score=0.98–0.99`) | 0 | **Recovered symbols**: `≠`, `()`, and `>` restored (minor residual note: subscript `0` OCR'd as `o` in one heading, reinforcing the need for math spot-checks) |
| `sample_b_legacy_glyph_leak` (2 pp) | A (`DEFAULT + replace_broken`) | 121.61 | `EXCELLENT` (`parse_score=1.0`) | 3 (`2 + 1`) | Triggered `formula_swallows_prose` and `inline_math_displaced` on both pages; **2.1x slower** than Group B |
| `sample_b_legacy_glyph_leak` (2 pp) | B (`FULL_PAGE + replace_broken`) | 57.96 | `EXCELLENT` (`ocr_score=0.96–0.97`) | 0 | **0 glyph leaks, 0 WARN rules, 2.1x faster** |
| `sample_c_healthy_native_ctrl` (2 pp) | A (`DEFAULT + replace_broken`) | 145.02 | `FAIR` (P.49 `parse_score=0.0`) | 0 | Docling's native detector triggered OCR on a healthy math page and dropped grade to `FAIR` |
| `sample_c_healthy_native_ctrl` (2 pp) | B (`FULL_PAGE + replace_broken`) | 215.01 | `EXCELLENT` | 0 | **48% slower** than Group A — confirms healthy native PDFs should stay on `do_ocr=False` via preflight probe |

## Takeaways for `pdf-parse-guard` and Docling `#2963`
1. **Why preflight font probing still matters alongside `replace_broken_text_layer=True`**: Docling's native broken-layer check can miss proprietary math fonts that lack `/ToUnicode` CMaps yet still emit valid-looking ASCII digits (`≠→3`, `()→12`, `>→7`), keeping `parse_score=1.0` and `mean_grade=EXCELLENT`.
2. **Practical win on both accuracy and runtime**: On `sample_b`, proactively routing to `OcrMode.FULL_PAGE` eliminated all 3 glyph leaks and ran **2.1x faster** (58.0s vs 121.6s).
3. **Why healthy PDFs must NOT default to `FULL_PAGE`**: On `sample_c`, running `FULL_PAGE` wasted 215s (vs leaving native text intact with `do_ocr=False`).
4. **Honest boundary**: Even when `FULL_PAGE` fixes missing-`/ToUnicode` remaps, OCR itself can still introduce subtle character confusion (e.g., subscript `0` vs letter `o`), so post-parse QA and visual spot-checking remain essential.
