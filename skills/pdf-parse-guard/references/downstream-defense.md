# Minimal Image-Crop Fallback & Downstream LLM Defense

Use this reference when handling blocks that OCR/VLM models cannot reliably serialize as clean LaTeX or HTML, or when feeding parsed Markdown into an LLM reading/note-taking workflow.

---

## 1. Minimal Image-Crop Fallback (`crop-blocks` CLI & `pdf_parse_guard.fallback_crop`)

Both the `crop-blocks` CLI and the underlying `pdf_parse_guard.fallback_crop` module share the same defect-detection core as `postcheck`, keeping behavior symmetrical across Docling and MinerU. Rendering PNGs requires optional Pillow (`pip install "pdf-parse-guard[crop]"`); `--dry-run` plans and rewrites Markdown markers with zero Pillow dependency.

### Three modes

| Mode | Behavior |
| --- | --- |
| **`auto` (default)** | Replaces a block **only** when element-level defect signals trigger (formula: undecoded marker, PUA/replacement chars, `\intertext`, runaway loops, spaced-out single letters, MathML compile failure; table: `rowspan`/`colspan > 50`, column mismatch, single-column prose collapse, garbled chars; code: unescaped `&lt;`/`&gt;`/`&amp;`, replacement chars, or structural `code_garble` ASCII-noise collapse, skipping diagram DSLs like Mermaid). Healthy large equations stay untouched. |
| **`strict`** | Adds geometric size thresholds for large display equations on top of `auto`. |
| **`off`** | Disables image-crop fallback. |

### CLI Usage (`crop-blocks`)

Pass a JSON list (or `{"elements": [...]}`) of `{label, page_no, bbox, text}` blocks using normalized `[x0, y0, x1, y1]` coordinates:

```bash
# Preview/plan marker replacements without Pillow PNG rendering
pdf-parse-guard crop-blocks path/to/parsed.md --pdf sample.pdf --elements blocks.json --mode auto --dry-run -o patched.md --json

# Render actual PNG crops (requires optional Pillow: pip install "pdf-parse-guard[crop]")
pdf-parse-guard crop-blocks path/to/parsed.md --pdf sample.pdf --elements blocks.json --mode auto --images-dir ./images -o patched.md
```

### Matching & write-back format

- **Exact content-fingerprint matching**: Locates target blocks via normalized text and tag-stripped signatures; if no exact match is found, skips replacement rather than blindly overwriting the wrong element on the page. *(Formula matching currently targets display `$$...$$` blocks.)*
- **Traceable inline reason comment**:

```markdown
![formula_p12_1](images/crop_formula_p12_1.png)<!-- fallback: MathML compilation failed -->
```

The comment signals both humans and downstream LLMs to trust the crop image over draft text.

### Minimal Python API example

```python
from pathlib import Path
import pypdfium2 as pdfium
from pdf_parse_guard import fallback_crop as fc

reason = fc.should_crop_item("formula", latex_or_text, w_pt=200, h_pt=60, page_w_pt=595, mode="auto")
if reason:
    span = fc.find_replace_span("formula", latex_or_text, page_md)
    if span:
        doc = pdfium.PdfDocument("sample.pdf")
        pil_page = doc[0].render(scale=2.0).to_pil()
        doc.close()
        out_png = Path("images/crop_formula_p1_1.png")
        if fc.crop_norm_bbox_to_png(pil_page, [x0, y0, x1, y1], out_png, pad_px=10):
            repl = fc.format_replacement_md("formula", 1, 1, out_png.name, reason)
            page_md = page_md[:span[0]] + repl + page_md[span[1]:]
```

*(Also exposed for standalone checks: `table_defect_reason(text, max_span=50)` and `code_defect_reason(text, lang="")`.)*

---

## 2. 4-Tier Downstream LLM / Study-Skill Defense Patch

Add this policy to the consuming-side prompt (e.g., reading, RAG, or note-taking skill) so the LLM never silently hallucinates over damaged numbers or formulas:

| Tier | Typical Signal | Action |
| --- | --- | --- |
| **Self-verifiable hard error** | Matrix dims mismatch, wrong sign/exponent/integral limit, eigenpair fails check | Recheck original PDF page first; otherwise verify algebraically and mark explicitly as suspected parse error / inferred |
| **Unverifiable conflict** | Problem constants, experimental table values, truncated vector/formula, PUA garbage, `formula-not-decoded` | **Never fill in from memory**; mark explicitly for verification against the source page |
| **Harmless layout noise** | Wide-spaced headings (`E XAMP L E`), minor hyphenation, benign entity escapes | Skip silently or normalize |
| **Fallback crop / `WARN` flag** | Embedded `crop_formula_*.png` / `crop_table_*.png` or `WARN` summary flag | **Trust the crop image over draft LaTeX** |

### Ready-to-paste prompt snippet

```markdown
## PDF Parse Defense Rules
When reading parsed Markdown from PDFs, classify anomalies before answering:
1. Self-verifiable hard error (dimension mismatch, wrong sign/exponent, failed check): recheck the source PDF page first; otherwise verify algebraically and label as suspected parse error / inferred.
2. Unverifiable conflict (constants, table values, truncated math, PUA glyphs, formula-not-decoded): never fill in from memory; explicitly mark as needing verification on source page P.xx.
3. Harmless layout noise (wide-spaced headings, minor hyphenation, benign entity escapes): skip silently or normalize.
4. Embedded fallback crop (`crop_formula_*.png` / `crop_table_*.png`) or `WARN` flag: always trust the crop image over draft LaTeX/text.
```
