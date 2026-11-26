"""Document loaders: PDF (with page numbers), Markdown, DOCX, TXT."""
from __future__ import annotations

from pathlib import Path

from ..document import Document, assign_sections, sha256_file
from ..models import Line

MAX_BYTES = 50_000_000


class LoadError(Exception):
    """Raised for unreadable / unsupported input documents."""


def _title(lines: list[Line], fallback: str) -> str:
    for ln in lines:
        t = ln.text.strip().lstrip("#").strip(" *")
        if len(t) > 2:
            return t
    return fallback


def load_document(path: str | Path) -> Document:
    p = Path(path)
    if not p.is_file():
        raise LoadError(f"Файл не найден: {p}")
    ext = p.suffix.lower()
    if p.stat().st_size > MAX_BYTES:
        raise LoadError(f"Файл больше {MAX_BYTES // 1_000_000} МБ — слишком велик для проверки.")
    try:
        if ext == ".pdf":
            from .pdf import read_pdf
            lines, md = read_pdf(p), False
        elif ext in (".md", ".markdown"):
            from .text import read_text
            lines, md = read_text(p), True
        elif ext == ".docx":
            from .docx import read_docx
            lines, md = read_docx(p), True
        elif ext in (".txt", ""):
            from .text import read_text
            lines, md = read_text(p), False
        else:
            raise LoadError(f"Неподдерживаемый формат «{ext}». Поддерживаются: .pdf, .md, .docx, .txt")
    except LoadError:
        raise
    except Exception as e:  # corrupt/hostile files must end in a friendly error, not a traceback
        raise LoadError(f"Не удалось прочитать «{p.name}» ({type(e).__name__}): файл повреждён или не поддерживается.") from e
    if not any(ln.text.strip() for ln in lines):
        raise LoadError("Документ пуст или текст не извлечён (скан без текстового слоя? нужен OCR).")
    sections = assign_sections(lines, md_headings=md)
    return Document(path=p, fmt=ext.lstrip(".") or "txt", lines=lines, sha256=sha256_file(p),
                    title=_title(lines, p.stem), sections=sections)
