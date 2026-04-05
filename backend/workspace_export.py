from __future__ import annotations

import html
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import HTTPException


def tiptap_json_to_text(node: Any) -> str:
    """Best-effort plain text extraction for prompts/context."""
    parts: List[str] = []

    def walk(n: Any) -> None:
        if not isinstance(n, dict):
            return
        t = n.get("type")
        if t == "text":
            parts.append(str(n.get("text") or ""))
        for c in n.get("content") or []:
            walk(c)
        if t in {"paragraph", "heading", "listItem", "tableRow"}:
            parts.append("\n")

    walk(node)
    return "".join(parts).strip()


def _render_marks(text: str, marks: Optional[list]) -> str:
    s = html.escape(text)
    if not marks:
        return s
    for m in marks:
        mt = (m or {}).get("type")
        if mt == "bold":
            s = f"<strong>{s}</strong>"
        elif mt == "italic":
            s = f"<em>{s}</em>"
        elif mt == "strike":
            s = f"<del>{s}</del>"
        elif mt == "code":
            s = f"<code>{s}</code>"
    return s


def tiptap_json_to_html(doc: Dict[str, Any]) -> str:
    """
    Minimal Tiptap JSON -> HTML renderer.
    Covers StarterKit + Image + Table + citation.
    """

    def render(node: Any) -> str:
        if not isinstance(node, dict):
            return ""
        t = node.get("type")
        attrs = node.get("attrs") or {}
        content = node.get("content") or []

        if t == "doc":
            return "".join(render(c) for c in content)
        if t == "text":
            return _render_marks(str(node.get("text") or ""), node.get("marks"))
        if t == "paragraph":
            inner = "".join(render(c) for c in content) or "&nbsp;"
            return f"<p>{inner}</p>"
        if t == "heading":
            level = int(attrs.get("level") or 2)
            level = max(1, min(6, level))
            inner = "".join(render(c) for c in content) or ""
            return f"<h{level}>{inner}</h{level}>"
        if t == "bulletList":
            inner = "".join(render(c) for c in content)
            return f"<ul>{inner}</ul>"
        if t == "orderedList":
            inner = "".join(render(c) for c in content)
            return f"<ol>{inner}</ol>"
        if t == "listItem":
            inner = "".join(render(c) for c in content)
            return f"<li>{inner}</li>"
        if t == "blockquote":
            inner = "".join(render(c) for c in content)
            return f"<blockquote>{inner}</blockquote>"
        if t == "horizontalRule":
            return "<hr/>"
        if t == "image":
            src = html.escape(str(attrs.get("src") or ""))
            alt = html.escape(str(attrs.get("alt") or ""))
            title = html.escape(str(attrs.get("title") or ""))
            return f'<figure><img src="{src}" alt="{alt}" title="{title}"/></figure>'
        if t == "table":
            inner = "".join(render(c) for c in content)
            return f"<table>{inner}</table>"
        if t == "tableRow":
            inner = "".join(render(c) for c in content)
            return f"<tr>{inner}</tr>"
        if t == "tableHeader":
            inner = "".join(render(c) for c in content)
            return f"<th>{inner}</th>"
        if t == "tableCell":
            inner = "".join(render(c) for c in content)
            return f"<td>{inner}</td>"
        if t == "citation":
            title = html.escape(str(attrs.get("title") or ""))
            authors = html.escape(str(attrs.get("authors") or ""))
            year = html.escape(str(attrs.get("year") or ""))
            label = " · ".join([x for x in [authors, year] if x]) if (authors or year) else ""
            text = f"{label} — {title}" if label else title
            return f'<span class="citation">[{text}]</span>'

        # fallback: render children
        return "".join(render(c) for c in content)

    body = render(doc)
    return (
        "<!doctype html><html><head><meta charset='utf-8'/>"
        "<style>"
        "body{font-family:Arial,Helvetica,sans-serif;line-height:1.6;font-size:12pt;}"
        "table{border-collapse:collapse;width:100%;}td,th{border:1px solid #ddd;padding:6px;}"
        ".citation{background:#f8fafc;border:1px solid #e5e7eb;padding:2px 6px;border-radius:6px;font-size:10pt;}"
        "img{max-width:100%;}"
        "</style></head><body>"
        f"{body}"
        "</body></html>"
    )


def run_pandoc(html_path: Path, out_path: Path, fmt: str) -> None:
    """
    fmt: "docx" | "pdf"
    """
    fmt = fmt.lower().strip()
    if fmt not in {"docx", "pdf"}:
        raise HTTPException(status_code=400, detail="format 仅支持 docx/pdf")
    try:
        subprocess.run(
            ["pandoc", str(html_path), "-o", str(out_path)],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail="未检测到 pandoc，请先安装 Pandoc 并确保 pandoc 在 PATH 中。",
        )
    except subprocess.CalledProcessError as e:
        raise HTTPException(
            status_code=500,
            detail=f"Pandoc 导出失败: {e.stderr or e.stdout or str(e)}",
        )

