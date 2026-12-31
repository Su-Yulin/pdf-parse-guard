"""Self-contained HTML side-by-side inspection report with MathML rendering."""
from __future__ import annotations

import base64
import html
import io
import re
import struct
import webbrowser
import zlib
from pathlib import Path
from typing import Any

import latex2mathml.converter
from markdown_it import MarkdownIt

MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".svg": "image/svg+xml",
}

_RAW_MATH_RE = re.compile(r"(?<!\$)\$([^$\n]+?)\$(?!\$)")
_HTML_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")
_IMG_SRC_RE = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.IGNORECASE)


def to_mathml(tex: str, display: bool) -> str | None:
    try:
        return latex2mathml.converter.convert(tex.strip(), display="block" if display else "inline")
    except Exception:
        return None


def _math_block_rule(state, startLine, endLine, silent):
    if state.sCount[startLine] - state.blkIndent >= 4:
        return False
    pos = state.bMarks[startLine] + state.tShift[startLine]
    line = state.src[pos : state.eMarks[startLine]]
    if not line.startswith("$$"):
        return False
    rest = line[2:]
    close = rest.find("$$")
    if close != -1:
        if not silent:
            tok = state.push("math_block", "math", 0)
            tok.content = rest[:close]
            tok.markup = "$$"
        state.line = startLine + 1
        return True
    lines = []
    nxt = startLine + 1
    while nxt < endLine:
        p = state.bMarks[nxt] + state.tShift[nxt]
        txt = state.src[p : state.eMarks[nxt]]
        idx = txt.find("$$")
        if idx != -1:
            lines.append(txt[:idx])
            if not silent:
                tok = state.push("math_block", "math", 0)
                tok.content = "\n".join(lines)
                tok.markup = "$$"
            state.line = nxt + 1
            return True
        lines.append(txt)
        nxt += 1
    return False


def _math_inline_rule(state, silent):
    src = state.src
    pos = state.pos
    if src[pos] != "$" or src[pos : pos + 2] == "$$" or (pos > 0 and src[pos - 1] == "\\"):
        return False
    end = pos + 1
    while True:
        end = src.find("$", end)
        if end == -1 or src[end - 1] != "\\":
            break
        end += 1
    if end == -1:
        return False
    content = src[pos + 1 : end]
    if not content.strip() or "\n\n" in content:
        return False
    if not silent:
        tok = state.push("math_inline", "math", 0)
        tok.content = content
    state.pos = end + 1
    return True


_DISPLAY_ENV_RE = re.compile(
    r"\\begin\{[^}]*(?:matrix|align|array|cases|split|eqn|gather|stack|multlined)[^}]*\}",
    re.IGNORECASE,
)


def _render_display_math(tex: str, stats: dict[str, int]) -> str:
    """Render display math nicely in HTML without mutating the underlying Markdown."""
    raw = tex.strip()
    if "\\intertext" in raw:
        stats["math_fallback"] += 1
        return (
            '<div class="math-block math-raw">'
            '<div class="math-raw-label">Raw formula (contains \\intertext — broken block)</div>'
            f"<pre>{html.escape(tex)}</pre></div>\n"
        )
    candidate = raw
    if not _DISPLAY_ENV_RE.search(raw) and (re.search(r"(?<!\\)&", raw) or r"\\" in raw):
        candidate = f"\\begin{{align*}}\n{raw}\n\\end{{align*}}"
    m = to_mathml(candidate, True)
    if m is None and candidate != raw:
        m = to_mathml(raw, True)
    if m is None:
        stats["math_fallback"] += 1
        return f'<div class="math-block math-raw"><pre>{html.escape(tex)}</pre></div>\n'
    return f'<div class="math-block">{m}</div>\n'


def build_md_renderer() -> tuple[MarkdownIt, dict[str, int]]:
    stats = {"math_fallback": 0}
    md = MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.block.ruler.before("fence", "math_block", _math_block_rule, {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.inline.ruler.before("escape", "math_inline", _math_inline_rule)

    def r_block(tokens, idx, options, env):
        return _render_display_math(tokens[idx].content, stats)

    def r_inline(tokens, idx, options, env):
        tex = tokens[idx].content
        m = to_mathml(tex, False)
        if m is None:
            stats["math_fallback"] += 1
            return f'<code class="math-raw">{html.escape(tex)}</code>'
        return f'<span class="math-inline">{m}</span>'

    md.renderer.rules["math_block"] = r_block
    md.renderer.rules["math_inline"] = r_inline
    return md, stats


def render_raw_html_math(html_text: str, stats: dict[str, int]) -> str:
    """Convert inline $...$ inside raw HTML blocks (e.g. <td>) to MathML."""
    skip_tags = {"pre", "code", "math", "script", "style"}
    depth = dict.fromkeys(skip_tags, 0)
    out: list[str] = []
    for part in _HTML_TAG_SPLIT_RE.split(html_text):
        if part.startswith("<") and part.endswith(">"):
            m = re.match(r"</?\s*([a-zA-Z0-9]+)", part)
            if m and m.group(1).lower() in skip_tags:
                tag = m.group(1).lower()
                if part.startswith("</"):
                    depth[tag] = max(0, depth[tag] - 1)
                elif not part.endswith("/>"):
                    depth[tag] += 1
            out.append(part)
            continue
        if any(depth.values()):
            out.append(part)
            continue

        def repl(m: re.Match[str]) -> str:
            mathml = to_mathml(m.group(1), display=False)
            if mathml is None:
                stats["math_fallback"] += 1
                return m.group(0)
            return f'<span class="math-inline">{mathml}</span>'

        out.append(_RAW_MATH_RE.sub(repl, part))
    return "".join(out)


def inline_images_from_dir(html_text: str, base_dir: Path) -> tuple[str, int, int]:
    ok = missing = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal ok, missing
        src = html.unescape(m.group(2))
        if src.startswith(("data:", "http://", "https://")):
            return m.group(0)
        p = (base_dir / src) if not Path(src).is_absolute() else Path(src)
        if not p.is_file():
            hits = list(base_dir.rglob(Path(src).name))
            p = hits[0] if hits else p
        if not p.is_file():
            missing += 1
            return f'{m.group(1)}{m.group(2)}{m.group(3)} data-missing="1"'
        mime = MIME.get(p.suffix.lower(), "image/png")
        ok += 1
        uri = f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"
        return f"{m.group(1)}{uri}{m.group(3)}"

    return _IMG_SRC_RE.sub(repl, html_text), ok, missing


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)


def _bitmap_to_png_bytes(bitmap: Any) -> bytes:
    """Encode a pypdfium2 bitmap as RGB PNG using only the Python stdlib."""
    w, h = int(bitmap.width), int(bitmap.height)
    stride = int(bitmap.stride)
    buf = bytes(bitmap.buffer)
    bpp = max(1, stride // max(1, w))
    mode = str(getattr(bitmap, "mode", "BGRA")).upper()

    raw_rows = bytearray()
    for y in range(h):
        raw_rows.append(0)  # PNG filter type 0 (None)
        row = buf[y * stride : y * stride + w * bpp]
        if bpp >= 3 and mode.startswith("BGR"):
            rgb = bytearray(w * 3)
            rgb[0::3] = row[2 : w * bpp : bpp]
            rgb[1::3] = row[1 : w * bpp : bpp]
            rgb[2::3] = row[0 : w * bpp : bpp]
            raw_rows.extend(rgb)
        elif bpp >= 3:
            rgb = bytearray(w * 3)
            rgb[0::3] = row[0 : w * bpp : bpp]
            rgb[1::3] = row[1 : w * bpp : bpp]
            rgb[2::3] = row[2 : w * bpp : bpp]
            raw_rows.extend(rgb)
        else:
            for px in row[:w]:
                raw_rows.extend((px, px, px))

    ihdr = struct.pack("!IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def _render_pdf_pages_data_uris(pdf_path: Path, scale: float = 1.5, max_pages: int = 12) -> list[tuple[int, str]]:
    """Render PDF pages to base64 data URIs (JPEG if Pillow is available, stdlib PNG otherwise)."""
    import pypdfium2 as pdfium

    try:
        from PIL import Image as _PILImage  # noqa: F401
        has_pil = True
    except Exception:
        has_pil = False

    out: list[tuple[int, str]] = []
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        count = min(len(doc), max(1, max_pages))
        for idx in range(count):
            bitmap = doc[idx].render(scale=scale)
            if has_pil:
                img = bitmap.to_pil().convert("RGB")
                bio = io.BytesIO()
                img.save(bio, format="JPEG", quality=80)
                uri = f"data:image/jpeg;base64,{base64.b64encode(bio.getvalue()).decode('ascii')}"
            else:
                png_bytes = _bitmap_to_png_bytes(bitmap)
                uri = f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}"
            out.append((idx + 1, uri))
    finally:
        doc.close()
    return out


_ZOOM_JS = """
<div id="zoom-modal" onclick="this.style.display='none'"><img id="zoom-img" alt="Zoomed PDF page"></div>
<script>
document.querySelectorAll('.orig img').forEach(function(img){
  img.addEventListener('click', function(){
    document.getElementById('zoom-img').src = this.src;
    document.getElementById('zoom-modal').style.display = 'flex';
  });
});
</script>
"""


def render_check_html(
    title: str,
    md_text: str,
    findings: list[dict[str, Any]],
    *,
    image_base_dir: Path | None = None,
    pdf_path: Path | None = None,
    max_pdf_pages: int = 12,
) -> str:
    """Render a standalone HTML QA report (side-by-side when pdf_path is supplied)."""
    renderer, stats = build_md_renderer()
    body_html = render_raw_html_math(renderer.render(md_text), stats)
    if image_base_dir is not None:
        body_html, _, _ = inline_images_from_dir(body_html, image_base_dir)
    if findings:
        items = "".join(
            f'<li class="{html.escape(f["severity"])}"><b>{html.escape(f["rule_id"])}</b>: {html.escape(f["message"])}'
            + "".join(f' <code>{html.escape(s)}</code>' for s in (f.get("snippets") or [])[:3])
            + "</li>"
            for f in findings
        )
        findings_html = f'<ul class="findings">{items}</ul>'
    else:
        findings_html = '<div class="ok">No invariant findings triggered.</div>'

    raw_html = f'<details class="raw"><summary>Raw Markdown</summary><pre>{html.escape(md_text)}</pre></details>'
    pages = _render_pdf_pages_data_uris(pdf_path, max_pages=max_pdf_pages) if pdf_path and pdf_path.is_file() else []

    if pages:
        orig_blocks = "".join(
            f'<figure class="orig-page"><figcaption>P.{pno}</figcaption><img src="{uri}" alt="PDF page {pno}"></figure>'
            for pno, uri in pages
        )
        main_html = (
            f'<div class="card">{findings_html}'
            f'<div class="split"><div class="orig">{orig_blocks}</div>'
            f'<div class="parsed">{body_html}{raw_html}</div></div></div>'
        )
        header_note = f'<span class="sub">Side-by-side ({len(pages)} PDF page(s) — click image to zoom)</span>'
        zoom_html = _ZOOM_JS
    else:
        main_html = f'<div class="card">{findings_html}<div class="parsed">{body_html}{raw_html}</div></div>'
        header_note = '<span class="sub">Single-column preview (pass --pdf sample.pdf for side-by-side view)</span>'
        zoom_html = ""

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font:15px/1.6 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1f2328}}
header{{background:#fff;border-bottom:1px solid #dfe3e8;padding:12px 20px;font-weight:600;display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}}
header .sub{{font-weight:400;font-size:12.5px;color:#57606a}}
main{{max-width:1440px;margin:20px auto;padding:0 16px}}
.card{{background:#fff;border:1px solid #dfe3e8;border-radius:10px;overflow:hidden;margin-bottom:20px}}
.findings{{list-style:none;margin:0;padding:12px 18px;background:#fffdf7;border-bottom:1px solid #dfe3e8}}
.findings li.warn::before{{content:"[WARN] ";color:#b45309;font-weight:600}}
.findings li.info::before{{content:"[INFO] ";color:#1f6feb;font-weight:600}}
.findings code{{background:#fff;border:1px solid #eadfbf;border-radius:3px;padding:0 4px;font-size:12px;word-break:break-all}}
.ok{{padding:12px 18px;background:#f0fdf4;color:#166534;border-bottom:1px solid #dfe3e8}}
.split{{display:grid;grid-template-columns:minmax(320px,46%) minmax(0,1fr);gap:0;align-items:start}}
.split>*{{min-width:0;box-sizing:border-box}}
.orig{{background:#eef1f4;border-right:1px solid #dfe3e8;padding:12px;max-height:85vh;overflow-y:auto}}
.orig-page{{margin:0 0 14px 0}}
.orig-page figcaption{{font-size:12px;font-weight:600;color:#475569;margin-bottom:4px}}
.orig img{{width:100%;height:auto;border:1px solid #cbd5e1;border-radius:4px;cursor:zoom-in;background:#fff;display:block}}
.parsed{{padding:16px 22px;max-height:85vh;overflow-y:auto;overflow-x:auto;overflow-wrap:anywhere}}
.parsed img{{max-width:100%;height:auto;display:block;margin:10px 0}}
.parsed table{{border-collapse:collapse;margin:10px 0;font-size:13px;max-width:100%;display:block;overflow-x:auto}}
.parsed th,.parsed td{{border:1px solid #c9ced6;padding:4px 8px;vertical-align:top}}
.math-block{{overflow-x:auto;max-width:100%;margin:12px 0;padding:8px 10px;background:#fafbfc;border:1px solid #eceff3;border-radius:6px}}
.math-block math{{max-width:100%}}
.math-raw,.math-raw pre{{color:#b42318;background:#fff5f5;border-color:#f3c6c6}}
.math-raw-label{{font-size:11.5px;font-weight:600;color:#b42318;margin-bottom:4px}}
.math-raw pre{{white-space:pre-wrap;word-break:break-word;margin:0;font-size:12.5px}}
details.raw{{margin-top:20px;border-top:1px solid #e5e7eb;padding-top:10px}}
details.raw summary{{cursor:pointer;font-size:13px;color:#475569}}
details.raw pre{{background:#f8fafc;border:1px solid #e2e8f0;border-radius:6px;padding:10px;overflow-x:auto;font-size:12.5px;white-space:pre-wrap}}
#zoom-modal{{display:none;position:fixed;inset:0;background:rgba(15,23,42,.82);align-items:center;justify-content:center;z-index:999;cursor:zoom-out;padding:24px}}
#zoom-modal img{{max-width:96vw;max-height:94vh;border-radius:6px;background:#fff}}
@media (max-width:900px){{.split{{grid-template-columns:1fr}}.orig{{max-height:none;border-right:none;border-bottom:1px solid #dfe3e8}}}}
</style></head>
<body><header><span>{html.escape(title)}</span>{header_note}</header>
<main>{main_html}</main>{zoom_html}
</body></html>
"""


def open_html_report(html_path: Path) -> None:
    """Open an HTML report using the system default browser."""
    webbrowser.open(html_path.resolve().as_uri())
