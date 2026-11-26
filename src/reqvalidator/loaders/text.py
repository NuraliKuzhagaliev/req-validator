from __future__ import annotations

from pathlib import Path

from ..models import Line


def read_text(p: Path) -> list[Line]:
    raw = p.read_bytes()
    txt = ""
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    return [Line(no=i, text=t.rstrip()) for i, t in enumerate(txt.splitlines(), 1)]
