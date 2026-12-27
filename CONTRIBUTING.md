# Contributing to `pdf-parse-guard`

[English](CONTRIBUTING.md) | [简体中文](CONTRIBUTING.zh-CN.md)

Thank you for helping improve `pdf-parse-guard`! The default `quality-first` profile is only a starting point tuned for quality and stability on consumer hardware — community profiles, thresholds, and generalized QA rules are very welcome.

## Guiding Principles
1. **No one-book patches**: Do not hardcode book titles, publisher names, or local filesystem paths inside `src/`. Put personal overrides in a user TOML config generated via `pdf-parse-guard init`.
2. **Prefer root-cause invariants (no blacklist whack-a-mole)**: Before adding a regex heuristic, check which layer failed (PDF font/CMap, OCR, layout ordering, or serialization) and express the rule as a conservation check, Unicode property, or PDF ground-truth check. If a heuristic rule needs a second word/suffix/adverb exception patch, rewrite the invariant instead of expanding a whitelist/blacklist.
3. **Log every rule**: Add a row to `PATCH_LEDGER.md` when introducing or changing a rule.
4. **Test both sides & offline re-audit**: Include a positive sample (triggers the rule) and a negative sample (healthy edge case that must not false-positive), and re-audit changed rules offline against saved real outputs when available.
5. **Keep engine presets strictly separated**: Specify clearly whether a preset PR targets `[docling.*]` or `[mineru.*]`.

## Adding a Custom Rule (Without Forking)
You can register custom rules in Python via `RuleRegistry.register(...)`, or disable noisy rules in your profile TOML under `[rules].disabled`.

## Local Dev & Tests
```bash
pip install -e ".[dev]"
pytest -v
```
