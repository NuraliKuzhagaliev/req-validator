from __future__ import annotations

from pathlib import Path

from ..models import Line


def read_pdf(p: Path) -> list[Line]:
    """Extract text line by line, keeping the page number of every line."""
    import pymupdf as fitz  # PyMuPDF

    lines: list[Line] = []
    n = 0
    with fitz.open(p) as doc:
        for pno, page in enumerate(doc, 1):
            for k, t in enumerate(page.get_text("text").splitlines(), 1):
                n += 1
                lines.append(Line(no=n, text=t.rstrip(), page=pno, pline=k))
    return lines
