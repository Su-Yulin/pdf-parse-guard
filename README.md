# pdf-parse-guard

> Draft v0.1.0 scaffold (Phase 1 complete — real multi-language demos, diagrams, and regression tests follow in Phase 2–3).

Lightweight **preflight font probe**, **pluggable invariant QA rules**, and **element-level crop fallback** sitting outside PDF parsers such as Docling and MinerU.

- **Not** a replacement PDF parser (and not a security prompt-injection filter).
- **Zero heavy engine dependencies**: `probe`, `check`, and `compare` run with lightweight Python packages (`pypdf`, `pypdfium2`, `latex2mathml`, `markdown-it-py`).
- **One-click customization**: run `pdf-parse-guard init` to generate your own editable TOML profile and tune thresholds for your hardware and quality/speed trade-off.

## Quick Start

```bash
pip install -e .
pdf-parse-guard rules
pdf-parse-guard init -o my_profile.toml
pdf-parse-guard probe path/to/book.pdf --config my_profile.toml
pdf-parse-guard check path/to/parsed.md --engine mineru --html report.html
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [PATCH_LEDGER.md](PATCH_LEDGER.md) for rule governance.
