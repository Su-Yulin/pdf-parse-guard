# Public Open-License Demo Sources (EN / DE / ZH)

To keep this MIT-licensed repository lightweight and legally clean, full third-party PDFs are **not** bundled here. Download them directly from the official sources below to reproduce checks locally:

| Language | Material | License | Official Source | Why It Is Included |
| --- | --- | --- | --- | --- |
| **English (EN)** | *Attention Is All You Need* (`arXiv:1706.03762`) | arXiv non-exclusive distribution (link & short fair-use screenshots only) | https://arxiv.org/abs/1706.03762 | Compact 15-page benchmark combining math equations, tables, and figures |
| **German (DE)** | *Mathe für Nicht-Freaks* / *OER.Stochastik.NRW* | CC BY / CC BY-SA 4.0 (verify per module) | https://oer-stochastik-nrw.de/ and https://oersi.org/ | German STEM lecture materials rich in umlauts (`ä/ö/ü/ß`) and equations |
| **Chinese (ZH)** | *Dive into Deep Learning* (中文版《动手学深度学习》) | CC BY-SA 4.0 | https://zh.d2l.ai/ | Single textbook covering Chinese prose, math derivations, code blocks, and tables |

## Reproducible Local Steps

```bash
# 1. Inspect font health, text layer, language, genre, and suggested engine route
pdf-parse-guard probe path/to/demo.pdf

# 2. Parse with your chosen engine (Docling or MinerU CLI), then run invariant QA
pdf-parse-guard check path/to/parsed.md --engine mineru --lang en --html report.html
```

*(Side-by-side comparison screenshots from these three open-license demos will be added once captured locally.)*
