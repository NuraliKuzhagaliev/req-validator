from __future__ import annotations

from pathlib import Path

from ..models import Line


def read_text(p: Path) -> list[Line]:
    raw = p.read_bytes()
    txt = ""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        txt = raw.decode("utf-16", errors="replace")
    else:
        for enc in ("utf-8-sig", "cp1251", "latin-1"):
            try:
                txt = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if "\x00" in txt:
            from . import LoadError
            raise LoadError("Файл выглядит бинарным (нулевые байты) — укажите текстовый документ.")
    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    return [Line(no=i, text=t.rstrip()) for i, t in enumerate(txt.split("\n"), 1)]
