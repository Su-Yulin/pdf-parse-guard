# Validation & Benchmarks

`pdf-parse-guard` separates **engineering regression** from **real-world evidence**:

1. **Automated regression (`tests/`, `pytest`)**: Synthetic edge cases verifying code correctness and preventing regressions across rule changes. These tests guard software logic — they are *not* claimed as real-world accuracy benchmarks.
2. **Controlled A/B experiment**: [experiments/docling_replace_broken_ab.md](experiments/docling_replace_broken_ab.md) tests Docling's native `OcrMode.DEFAULT` + `replace_broken_text_layer=True` against probe-triggered `OcrMode.FULL_PAGE`.
   - On missing-`/ToUnicode` proprietary math fonts (`sample_a`), Docling native reported `parse_score=1.0` (`EXCELLENT`) while silently remapping `≠→3`, `()→12`, and `>→7`; routing to `FULL_PAGE` recovered those symbols.
   - On legacy glyph-leak pages (`sample_b`), `FULL_PAGE` dropped glyph leaks from 3 to 0 and ran **2.1x faster** (57.96s vs 121.61s).
   - On healthy native control pages (`sample_c`), forcing `FULL_PAGE` was **48% slower** (215.01s vs 145.02s), confirming why preflight probing should keep healthy native PDFs on `do_ocr=False`.
3. **Anonymized local sample audit**: In an internal audit of 52 sampled textbook/handbook/dictionary Markdown outputs (not redistributed due to copyright), the element-level `fallback_crop` `auto` mode flagged 27 defective blocks with **0 false-positive crops** on healthy large formulas. *(Sample size is limited; community reports and PRs with additional edge cases are welcome.)*
4. **v0.2 anonymized multi-round library validation**:
   - **Preflight sweep (290 local PDFs, 288/290 probed OK in 115.7s)**: `native=155`, `broken=85` (~29.5%), `scan=48`, with 63 PDFs carrying proprietary math fonts missing `/ToUnicode`.
   - **Separate MinerU & Docling multi-round campaigns (no commercial PDFs redistributed)**:
     - Round-2 unseen sampling surfaced genuine defects missed in Round 1 on both engines (including pages where Docling natively reported `EXCELLENT`).
     - MinerU track (12 states: 11 `CONVERGED`, 1 `TRIPPED` on `max_rounds_reached`): validated guided escalation + regression re-check convergence (including a `broken` dictionary escalating `flash -> basic -> standard` to clear `inline_math_flattened`, motivating `[mineru.broken_genres.dictionary]`).
     - Docling track (12 states, 30-min budget cap cleanly stopped): validated `CONVERGED`, `TRIPPED`, and `risk_divergence` taxonomy split suggestions.
     - Re-auditing MinerU states after bucketing `preset_conflict` by `(engine, genre, layer)` reduced false cross-layer split proposals from 4 to 1 genuine same-layer conflict.
5. **Open-license multi-language demos (EN / DE / ZH)**: See [public_demos/README.md](public_demos/README.md) for download links and reproducible commands.

## Baseline Hardware & Priority Note
The bundled `quality-first` profile reflects a **quality- and stability-first** baseline tuned on consumer hardware rather than a universal speed optimum. Customize it easily with `pdf-parse-guard init`.
