"""Self-contained HTML side-by-side inspection report with MathML rendering."""
from __future__ import annotations

import base64
import html
import re
import webbrowser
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


def build_md_renderer() -> tuple[MarkdownIt, dict[str, int]]:
    stats = {"math_fallback": 0}
    md = MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.block.ruler.before("fence", "math_block", _math_block_rule, {"alt": ["paragraph", "reference", "blockquote", "list"]})
    md.inline.ruler.before("escape", "math_inline", _math_inline_rule)

    def r_block(tokens, idx, options, env):
        tex = tokens[idx].content
        m = to_mathml(tex, True)
        if m is None:
            stats["math_fallback"] += 1
            return f'<div class="math-block math-raw"><pre>{html.escape(tex)}</pre></div>\n'
        return f'<div class="math-block">{m}</div>\n'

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


def render_check_html(title: str, md_text: str, findings: list[dict[str, Any]], *, image_base_dir: Path | None = None) -> str:
    """Render a standalone HTML QA report for a parsed Markdown document."""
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

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>
body{{font:15px/1.6 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1f2328}}
header{{background:#fff;border-bottom:1px solid #dfe3e8;padding:12px 20px;font-weight:600}}
main{{max-width:1100px;margin:20px auto;padding:0 16px}}
.card{{background:#fff;border:1px solid #dfe3e8;border-radius:10px;overflow:hidden;margin-bottom:20px}}
.findings{{list-style:none;margin:0;padding:12px 18px;background:#fffdf7;border-bottom:1px solid #dfe3e8}}
.findings li.warn::before{{content:"[WARN] ";color:#b45309;font-weight:600}}
.findings li.info::before{{content:"[INFO] ";color:#1f6feb;font-weight:600}}
.findings code{{background:#fff;border:1px solid #eadfbf;border-radius:3px;padding:0 4px;font-size:12px}}
.ok{{padding:12px 18px;background:#f0fdf4;color:#166534;border-bottom:1px solid #dfe3e8}}
.parsed{{padding:16px 22px;overflow-x:auto}}
.parsed table{{border-collapse:collapse;margin:10px 0;font-size:13px}}
.parsed th,.parsed td{{border:1px solid #c9ced6;padding:4px 8px;vertical-align:top}}
.math-raw pre,.math-raw{{color:#b42318;background:#fff5f5}}
</style></head>
<body><header>{html.escape(title)}</header>
<main><div class="card">{findings_html}<div class="parsed">{body_html}</div></div></main>
</body></html>
"""


def open_html_report(html_path: Path) -> None:
    """Open an HTML report using the system default browser."""
    webbrowser.open(html_path.resolve().as_uri())
