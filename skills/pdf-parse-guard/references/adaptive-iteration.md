# Adaptive Iteration, Two-Stage Generalization & Maintenance (`v0.3.0`)

> **v0.3 quick aliases**: All legacy commands below remain supported. New primary names: `precheck`/`classify` (`probe`), `postcheck` (`check`), `compare-reports` (`compare`), `loop` (`iterate`), `param-tune` (`iterate search`), `maintain sampling-priorities / genres / rules` (`evolve priorities / taxonomy / govern`), plus new `run`, `crop-blocks`, `generalize first / merge`, and `export-contribution`.
> In VLM-driven loops, keep `--html` **off** by default and consume `page_actions` JSON directly.

Use this reference when tuning presets and growing rules across multiple rounds or multiple books. Always keep **Docling** and **MinerU** tracks strictly separate (separate `--engine`, state directories, and `*_bank.json` files).

---

## 1. Single-Book Closed-Loop Iteration (`iterate`)

### Step A: Initialize the book state ledger

```bash
pdf-parse-guard iterate init path/to/book.pdf --engine mineru --mode balanced --state states/book1.json --tag source=library
```

Optional flags: `--mode light|balanced|thorough` (default `balanced`), `--config my_profile.toml`, `--lang en|de|zh|multi`, `--layer native|broken|scan`, `--genre <name>`, repeatable `--tag key=value` (tags help `evolve taxonomy` detect split axes), `--json`.

| Mode | `batch_size` | `K` (clean rounds) | Min coverage (pages / ratio) | `max_rounds` | `stagnation_rounds` | Use case |
| --- | :---: | :---: | :---: | :---: | :---: | --- |
| `light` | `4` | `2` | `8` / `3%` | `5` | `2` | Light spot-check (still requires 2 clean rounds) |
| `balanced` (default) | `4` | `2` | `12` / `5%` | `6` | `2` | Everyday balance (smaller batches, safer per-round runtimes) |
| `thorough` | `6` | `3` | `20` / `8%` | `10` | `3` | Strict sign-off for core textbooks and dense layouts |

*(Any flat key placed directly under `[iteration]` in your custom TOML—e.g. `max_rounds = 4`—overrides the chosen mode's default.)*

### Step B: Sample unseen pages with memory

```bash
pdf-parse-guard sample path/to/book.pdf --state states/book1.json --max-pages 4 --export-pdf round1.pdf -o round1_sample.json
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
- **Bank write timing**: `*_bank.json` is created or updated **only once a book reaches converged status** (meeting both `consecutive_ok_rounds` and minimum coverage from the chosen `--mode`; under default `balanced`, `K=2` and `max(12, ceil(total * 0.05))`). Nothing is written to the bank while `status=CONTINUE`. In `v0.2.1+`, `iterate record` prints `bank: deferred (...)` explicitly until convergence.

### Per-Round Progress Template (keep users informed without spinners)

Emit concise 1–2 line plain-language updates **in the user's language** (keeping CLI flags, file paths, and rule IDs verbatim) at each milestone instead of running silently:
- **Before external parse**: `[Round 2/6] Picked 2 unseen pages (P.2, P.75); running MinerU (standard/txt), typically ~10–30s…`
- **After `iterate record` (`CONTINUE`)**: `[Round 2 done] 1 formula WARN added to regression | coverage=4/21 pages, clean_streak=0/2 rounds (bank deferred until CONVERGED) | Next: run iterate search and re-check past failing pages.`
- **On stop (`CONVERGED` / `TRIPPED`)**: `[CONVERGED] Locked mineru(standard/txt) after 2 clean rounds (21/21 coverage); regression bank updated.` (or list `residual_issues` if `TRIPPED`).

*(Example in Chinese: `【第 2 轮完成】新页检出 1 处 WARN，已加入回归池｜覆盖 4/21 页，连续达标 0/2 轮（bank 将在收敛后自动生成）｜下一步：运行 iterate search 并复查旧出错页。`)*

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
- **v0.2.3+ high-FP audit**: Also flags universally noisy `active` rules (`high_fp_rules` / `[HIGH_FP]` when `hits >= 3` and `fp_rate >= fp_conflict_high`), advising to stop piling blacklist patches and rewrite as a structural invariant or PDF ground-truth check (or downgrade/deprecate).

---

## 3. Rule Filtering & Generalization Policy

Filter rules by inheritance scope, root-cause layer, or lifecycle status:

```bash
pdf-parse-guard rules --genre stem_textbook --status active --json
pdf-parse-guard rules --layer unicode --config my_profile.toml
```

When adding or adjusting rules (per `PATCH_LEDGER.md`):
- **Never hardcode book titles, publisher names, or local file paths** in core code or shared presets.
- **No blacklist whack-a-mole (`v0.2.3+`)**: If a heuristic rule needs a *second* word/suffix/adverb/unit exception patch, stop patching and rewrite it as a structural invariant, PDF ground-truth verification, or scoped `[rules.genre_disabled]` override (otherwise downgrade or deprecate it).
- **Offline re-audit gate (`v0.2.3+`)**: Synthetic `pytest` tests alone are not enough—after changing any rule, re-run it offline against saved real outputs to confirm false positives dropped without losing real defects.
- Generalize recurring fixes into root-cause invariant checks (conservation, Unicode properties, HTML/MathML parsability) with paired positive (failing) and negative (healthy) regression tests.
- **v0.2 MinerU preset note**: `broken` text layers have dedicated `[mineru.broken_genres]` overrides—broken-layer `dictionary` escalates to `standard`/`ocr` (`disable_image_analysis = false`; healthy native `dictionary` stays on `flash`/`txt`), and in `v0.2.3+` broken-layer `code_book` also escalates to `standard`/`ocr` (`disable_image_analysis = false`; native stays on `basic`/`txt`).
- **v0.2.2 dictionary rule defaults**: `dictionary` disables `inline_math_flattened`, `inline_math_displaced`, and `umlaut_gap` by default via `[rules.genre_disabled]` (re-enable for math dictionaries via `[rules.genre_enabled]`), and `inline_math_flattened` masks IPA slash pronunciations such as `/...∫.../`.
- **v0.2.3 rule & QA refinements**: `umlaut_gap` dropped suffix whitelists in favor of isolated single-umlaut detection and PDF ground-truth word checks; `empty_page` skips visually blank source PDF pages (requires `--pdf`); `inline_math_displaced` removed the noisy `and/or + is/are` heuristic; `html_table_shape` exempts grouped `colspan >= 2` headers above populated rows.
