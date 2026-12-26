# Adaptive Iteration & Cross-Book Evolution (`v0.2.0`)

Use this reference when tuning presets and rules across multiple rounds or multiple books. Always keep **Docling** and **MinerU** tracks strictly separate (separate `--engine`, state directories, and `*_bank.json` files).

---

## 1. Single-Book Closed-Loop Iteration (`iterate`)

### Step A: Initialize the book state ledger

```bash
pdf-parse-guard iterate init path/to/book.pdf --engine mineru --state states/book1.json --tag source=library
```

Optional flags: `--config my_profile.toml`, `--lang en|de|zh|multi`, `--layer native|broken|scan`, `--genre <name>`, repeatable `--tag key=value` (tags help `evolve taxonomy` detect split axes), `--json`.

### Step B: Sample unseen pages with memory

```bash
pdf-parse-guard sample path/to/book.pdf --state states/book1.json --max-pages 6 --export-pdf round1.pdf -o round1_sample.json
```

Passing `--state` automatically:
- excludes previously seen pages (`seen_pages`),
- shifts the candidate window for `round >= 2`,
- applies `random_slots` (or explicit `--random-slots` / `--seed`) for deterministic exploration.

### Step C: Parse externally and check

Run Docling or MinerU on `round1.pdf`, then evaluate the Markdown output while recording the original PDF page number:

```bash
pdf-parse-guard check path/to/parsed.md --pdf round1.pdf --page-no 12 --engine mineru -o round1_summary.json
```

*(Prefer `-o` / `--json-out` over shell `>` for UTF-8 safety on Windows. Optional `--elapsed <sec>` records runtime for speed-aware comparisons. Pass `--page-no <N>` only when checking a **single-page** extract; for a **merged multi-page mini-PDF**, omit `--page-no` so default `1` allows `iterate record` to recognize it as a batch-collapsed check rather than attributing all findings only to page `<N>`.)*

### Step D: Record explore or regression round

```bash
pdf-parse-guard iterate record --state states/book1.json --sample round1_sample.json --summary round1_summary.json --mode explore --bank mineru_bank.json
```

- Use `--mode explore` for unseen pages and `--mode regression` when re-checking previously failing pages after a preset tweak.
- Use `--false-positive RULE_ID` (repeatable) if visual review confirms a finding is a false positive.
- Keep separate regression banks per engine: `docling_bank.json` vs `mineru_bank.json`.
- **Bank write timing**: `*_bank.json` is created or updated **only once a book reaches converged status** (meeting both `consecutive_ok_rounds` and minimum coverage `max(12, ceil(total * 0.05))`). Nothing is written to the bank while `status=CONTINUE`.

### Step E: Guided parameter search & status check

```bash
# Suggest the next small directed trial (quality strictly before speed)
pdf-parse-guard iterate search --state states/book1.json --config my_profile.toml

# Optionally probe one faster step after achieving 0 WARN
pdf-parse-guard iterate search --state states/book1.json --config my_profile.toml --optimize-speed

# Check convergence, circuit-breaker stop reason, and residual issues
pdf-parse-guard iterate status --state states/book1.json --json
```

- **Docling search**: symptom-directed single-variable toggles.
- **MinerU search**: tier ladder (`flash` / `basic` / `standard` / `advanced`) with hard OCR pruning on broken/scan layers.
- Books converge after consecutive clean rounds with minimum coverage, or stop cleanly on max rounds / exhausted pool / stagnation with a `residual_issues` list.

---

## 2. Cross-Book Evolution & Taxonomy (`evolve`)

### Re-rank sampling priorities from real hit rates

```bash
pdf-parse-guard evolve priorities ./states/ --engine mineru --min-samples 2 --write-config my_profile.toml
```

Writes `[sampling.genre_priority]` updates **only** to the user-owned TOML (`my_profile.toml`), never to the bundled default profile. Omit `--write-config` to preview suggestions only.

### Detect taxonomy split or merge signals

```bash
pdf-parse-guard evolve taxonomy ./states/ --engine mineru --json
```

Buckets `preset_conflict` signals by `(engine, genre, layer)` so cross-layer differences (for example, `native` vs `broken`) do not trigger false splits. Emits minimal `[genres.<child>]` TOML patches using `extends` inheritance (override only differing fields) and merge proposals when sibling subtypes behave identically.

### Rule governance & generalization audit

```bash
pdf-parse-guard evolve govern ./states/ --ledger local_ledger.json --config my_profile.toml --now --json
```

- By default, a soft reminder triggers when candidate rules reach `[governance].generalize_threshold = 3` (configurable in TOML; set `0` to disable automatic reminders).
- Pass `--now` to run the consolidation and rule-conflict audit immediately regardless of the threshold.

---

## 3. Rule Filtering & Generalization Policy

Filter rules by inheritance scope, root-cause layer, or lifecycle status:

```bash
pdf-parse-guard rules --genre stem_textbook --status active --json
pdf-parse-guard rules --layer unicode --config my_profile.toml
```

When adding or adjusting rules (per `PATCH_LEDGER.md`):
- **Never hardcode book titles, publisher names, or local file paths** in core code or shared presets.
- Generalize recurring fixes into root-cause invariant checks (conservation, Unicode properties, HTML/MathML parsability) with paired positive (failing) and negative (healthy) regression tests.
- **v0.2 MinerU preset note**: `broken` text layers have dedicated `[mineru.broken_genres]` overrides—for example, broken-layer `dictionary` escalates to `standard`/`ocr` with `disable_image_analysis = false` (whereas healthy native `dictionary` stays on `flash`/`txt`).
