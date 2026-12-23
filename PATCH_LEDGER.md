# Patch Ledger (Rule Governance)

This ledger tracks every heuristic and invariant rule in `pdf-parse-guard` so fixes never pile up as brittle book- or publisher-specific patches.

## Generalization Policy
- **No book/publisher/title hardcoding** in core code or default profiles.
- If **3 or more** rules sit in `needs-generalization`, pause adding new rules and refactor them to a root-cause invariant (PDF font/CMap probe, structural conservation, Unicode health, or syntax parsability).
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
