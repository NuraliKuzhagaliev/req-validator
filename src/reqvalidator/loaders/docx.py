from __future__ import annotations

from pathlib import Path

from ..models import Line


def read_docx(p: Path) -> list[Line]:
    """Convert DOCX to markdown-like lines (headings, list items, pipe tables)."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(str(p))
    out: list[str] = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, d)
            t = para.text.strip()
            if not t:
                out.append("")
                continue
            style = (para.style.name or "").lower() if para.style is not None else ""
            if style.startswith("heading") or style == "title":
                digits = "".join(c for c in style if c.isdigit())
                level = min(int(digits[:2]), 6) if digits else 1
                out.append("#" * max(level, 1) + " " + t)
            elif "list" in style:
                out.append("* " + t)
            else:
                out.append(t)
        elif tag == "tbl":
            tbl = Table(child, d)
            for ri, row in enumerate(tbl.rows):
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                out.append("| " + " | ".join(cells) + " |")
                if ri == 0:
                    out.append("| " + " | ".join(":---" for _ in cells) + " |")
            out.append("")
    return [Line(no=i, text=t) for i, t in enumerate(out, 1)]
