# Adaptive Iteration, Two-Stage Generalization & Maintenance (`v0.3.1`)

Use this reference for **VLM-driven rule growth (`generalize`)**, **multi-round single-book loops (`loop` / `param-tune`)**, **cross-book maintenance (`maintain`)**, and **community flywheel exports (`export-contribution`)**.

Always keep **Docling** and **MinerU** tracks strictly separate (separate `--engine`, state directories, secondary libraries, and `*_bank.json`). In VLM-driven loops, keep `--html` **off** by default and consume `page_actions` JSON directly.

> Legacy aliases remain supported: `iterate` (`loop`), `iterate search` (`param-tune`), `evolve priorities/taxonomy/govern` (`maintain sampling-priorities/genres/rules`), `probe` (`precheck`/`classify`), `check` (`postcheck`), `compare` (`compare-reports`).

---

## 1. Two-Stage Dual-Perspective Generalization (`generalize`)

When a VLM (or human note routed to the VLM) spots parsing errors missed by your formal secondary library, solidify them in two stages **per document**:

### Stage 1: Preliminary per-page generalization (`generalize first`)

Log uncaptured issues split into **PDF view** (`precheck`) and **Markdown view** (`postcheck`) in `page_issues.json`, verify each preliminary rule catches that page, guard common body fonts from over-generalization, and write into a **2-list per-document temporary cache** (dedupe + conflict flags only; never edits the formal library):

```bash
pdf-parse-guard generalize first \
  --cache book_cache.json \
  --issues page_issues.json \
  --secondary local_rules.json \
  --book-id book_1 \
  --engine docling \
  --json
```

Minimal `page_issues.json` schema (`kind` ∈ `font_family` | `glyph_leak` | `pattern` | `preset_note`; `perspective` ∈ `precheck`/`pdf` | `postcheck`/`markdown`):

```json
{
  "issues": [
    {"perspective": "precheck", "kind": "font_family", "raw_value": "/XYMathBoldMT", "page_no": 12, "note": "math font"},
    {"perspective": "postcheck", "kind": "glyph_leak", "raw_value": "HS11005", "page_no": 12, "pdf_only": true, "sample_text": "a HS11005 b"},
    {"perspective": "postcheck", "kind": "pattern", "raw_value": "BADTOKEN_[0-9]+", "page_no": 12, "sample_text": "foo BADTOKEN_42"}
  ]
}
```

Repeat across sampled pages in the document until all issues spotted by the VLM are caught.

### Stage 2: Secondary generalization & merge (`generalize merge`)

When finishing the document, deduplicate, resolve conflicts conservatively (`review_hint` wins), **move pure-PDF rules left into `precheck` whenever feasible**, merge into your local formal dual library, and **clear the temporary cache**:

```bash
pdf-parse-guard generalize merge \
  --cache book_cache.json \
  --secondary local_rules.json \
  --book-id book_1 \
  --engine docling \
  --toml-out local_rules.toml \
  --json
```

---

## 2. Single-Book Multi-Round Loop (`loop` & `param-tune`)

### Step A: Initialize the book state ledger

```bash
pdf-parse-guard loop init path/to/book.pdf --engine mineru --mode balanced --state states/book1.json --tag source=library
```

Optional flags: `--mode light|balanced|thorough` (default `balanced`), `--config my_profile.toml`, `--lang en|de|zh|multi`, `--layer native|broken|scan`, `--genre <name>`, repeatable `--tag key=value`, `--json`.

| Mode | `batch_size` | `K` (clean rounds) | Min coverage (pages / ratio) | `max_rounds` | `stagnation_rounds` | Use case |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `light` | `4` | `2` | `8` / `3%` | `5` | `2` | Light spot-check (requires 2 clean rounds) |
| `balanced` (default) | `4` | `2` | `12` / `5%` | `6` | `2` | Everyday balance |
| `thorough` | `6` | `3` | `20` / `8%` | `10` | `3` | Strict sign-off for core textbooks |

*(Flat keys under `[iteration]` in your TOML override the chosen mode's defaults. Coverage adapts dynamically at both extremes: very large PDFs cap required coverage at `batch_size * max_rounds` and report `coverage_capped=true`, while tiny PDFs with `total_pages <= batch_size` converge on a single spotless 100% pass.)*

### Step B: Sample unseen pages with memory

```bash
pdf-parse-guard sample path/to/book.pdf --state states/book1.json --max-pages 4 --export-pdf round1.pdf -o round1_sample.json
```

Passing `--state` automatically excludes `seen_pages`, shifts the candidate window for `round >= 2`, and applies `random_slots`.

### Step C: Parse externally and postcheck

```bash
pdf-parse-guard postcheck path/to/parsed.md --pdf round1.pdf --page-no 12 --engine mineru -o round1_summary.json
```

*(Pass `--page-no <N>` only for a single-page extract; omit it for a merged multi-page mini-PDF so `loop record` recognizes it as a batch-collapsed check. Prefer `-o` over shell `>` on Windows.)*

### Step C2: Mandatory VLM Review Prep (`prepare-review`)

Before calling `loop record` in a VLM-driven iteration loop, prepare lightweight side-by-side review assets and inspect **every** sampled page (do not skip even when `postcheck` reports `0 WARN`):

```bash
pdf-parse-guard prepare-review round1.pdf --md path/to/parsed.md --sample round1_sample.json -o ./review_r1
```

Open every rendered `p{N}.png` alongside `parsed_clean.md`, set `reviewed: true` in `review_manifest.json`, fill `verdict` (`pass` | `minor` | `defect`), and log missed errors in `issues`.

### Step D: Record explore or regression round

```bash
pdf-parse-guard loop record --state states/book1.json --sample round1_sample.json --summary round1_summary.json --vlm-review ./review_r1/review_manifest.json --require-vlm-review --mode explore --bank mineru_bank.json
```

- `--mode explore` for unseen pages; `--mode regression` when re-checking past failing pages.
- `--false-positive RULE_ID` (repeatable) if visual review confirms a false alarm.
- Separate banks per engine: `docling_bank.json` vs `mineru_bank.json`.
- `*_bank.json` is written **only once a book reaches `status=CONVERGED`** (`bank: deferred (...)` printed otherwise).

### Step E: Auxiliary parameter tuning & status (`param-tune`, `loop status`)

```bash
# Suggest next small directed trial (quality strictly before speed)
pdf-parse-guard param-tune --state states/book1.json --config my_profile.toml

# Optionally probe one faster step after 0 WARN
pdf-parse-guard param-tune --state states/book1.json --config my_profile.toml --optimize-speed

# Check convergence, stop reason, residual issues, and version/commit provenance
pdf-parse-guard loop status --state states/book1.json --json
```

*(Shortcut `pdf-parse-guard param-tune` is equivalent to `pdf-parse-guard loop param-tune`.)*

### Per-Round Progress Template

Emit concise 1–2 line plain-language updates matching the user's language (no spinners):
- **Before parse**: `[Round 2/6] Picked 2 unseen pages (P.2, P.75); running MinerU (standard/txt), ~10–30s…`
- **After `loop record`**: `[Round 2 done] 1 formula WARN added to regression | coverage=4/21 pages, clean_streak=0/2 (bank deferred until CONVERGED) | Next: param-tune and regress failing pages.`
- **On stop (`CONVERGED` / `TRIPPED`)**: summarize final preset, bank update, or `residual_issues`.

---

## 3. Cross-Book Maintenance (`maintain`)

### Re-rank high-risk sampling order

```bash
pdf-parse-guard maintain sampling-priorities ./states/ --engine mineru --min-samples 2 --write-config my_profile.toml
```

Writes `[sampling.genre_priority]` **only** to your user-owned TOML (`my_profile.toml`), never bundled defaults.

### Detect genre split or merge signals

```bash
pdf-parse-guard maintain genres ./states/ --engine mineru --json
```

Buckets `preset_conflict` by `(engine, genre, layer)` so cross-layer differences do not trigger false splits; emits minimal `[genres.<child>]` TOML patches using `extends` inheritance.

### Rule governance & generalization audit

```bash
pdf-parse-guard maintain rules ./states/ --ledger local_ledger.json --secondary local_rules.json --config my_profile.toml --now --json
```

- Soft reminder triggers at `[governance].generalize_threshold = 3` (set `0` to disable).
- `--now` runs the audit immediately and flags universally noisy `active` rules (`high_fp_rules` when `hits >= 3` and `fp_rate >= fp_conflict_high`).

---

## 4. Sanitized Community Flywheel Export (`export-contribution`)

Export local rules, custom genres, and notes with book titles, paths, and copyrighted text stripped for GitHub PR/Issue review:

```bash
pdf-parse-guard export-contribution \
  --secondary local_rules.json \
  --profile my_profile.toml \
  --notes "Optional short context" \
  -o contrib.json \
  --md-out pr_body.md
```

Check `privacy_check.residual_leaks` (and stderr `[WARNING]` if any private string remains) before opening a PR or Issue.

---

## 5. Rule Filtering & L1–L4 Generalization Governance

```bash
pdf-parse-guard rules --library precheck --status active --json
pdf-parse-guard rules --library postcheck --action-class hard_page --genre stem_textbook
```

Follow `PATCH_LEDGER.md` when adding or editing rules:
- **Prefer higher-reliability evidence tiers (L1–L4)**:
  - **L1 (`output_heuristic`)**: local Markdown regex/word-lists (highest whack-a-mole risk).
  - **L2 (`output_invariant`)**: structural conservation, HTML grid geometry, Unicode categories (`Co`/`Cc`), 3-gram overlap.
  - **L3 (`pdf_protocol`)**: source PDF dictionary/encoding/draw-stream invariants & source-to-output cross-checks (e.g., ISO `Symbolic` + Latin encoding contradiction, `legacy_glyph_leak` `/Differences` intersection, `umlaut_gap` PDF ground-truth word check). **Require a single-variable counterfactual control test** (e.g., identical PDF with only `/ToUnicode` restored).
  - **L4 (`visual_fallback`)**: honest boundary for silent swaps indistinguishable from PDF metadata (e.g., `Nonsymbolic` `/Grk` lying about `λ -> l`); route to visual/VLM review or `crop-blocks`.
- **No book/publisher/path hardcoding** and **no blacklist whack-a-mole** (on a *second* word/suffix/unit exception patch, rewrite as an invariant, PDF ground-truth check, or `[rules.genre_disabled]`).
- **Offline re-audit gate**: Re-run changed rules offline against saved real outputs in addition to paired positive/negative `pytest` tests.
- **Engine preset notes**: MinerU `broken` layers escalate `dictionary` and `code_book` to `standard`/`ocr` (`disable_image_analysis = false`); healthy native `dictionary` stays on `flash`/`txt` and disables `inline_math_flattened`, `inline_math_displaced`, and `umlaut_gap` by default.
