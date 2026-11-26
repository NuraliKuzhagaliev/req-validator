"""Document container with quote normalisation and location lookup."""
from __future__ import annotations

import hashlib
import re
import time
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from .models import Line, Section

_QUOTES = dict.fromkeys(map(ord, "«»“”„‟\"'`’‘"), None)
_MD = dict.fromkeys(map(ord, "*_|#>"), " ")
_DASH = dict.fromkeys(map(ord, "–—−‑"), "-")


_INVISIBLE = dict.fromkeys(list(range(0x200B, 0x2010)) + [0x2060, 0xFEFF, 0xAD], None)


def normalize(s: str, keep_case: bool = False) -> str:
    """Strip invisible chars/quotes/markdown, unify dashes and whitespace, casefold (for quote matching).
    With keep_case=True the original letter case is kept (used before pattern matching on raw text)."""
    s = unicodedata.normalize("NFKC", s).translate(_INVISIBLE).translate(_QUOTES).translate(_MD).translate(_DASH)
    if not keep_case:
        s = s.casefold().replace("ё", "е")
    s = re.sub(r"-\s*\n\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Document:
    path: Path
    fmt: str
    lines: list[Line]
    sha256: str
    title: str = ""
    sections: list[Section] = field(default_factory=list)
    _norm: str = ""
    _map: list[int] = field(default_factory=list)  # normalised char idx -> line index
    _built: bool = False

    @property
    def name(self) -> str:
        return self.path.name

    def numbered_text(self) -> str:
        """Text with line-number prefixes - what the LLM sees (so it can cite lines)."""
        out = []
        for ln in self.lines:
            pg = f"p{ln.page} " if ln.page else ""
            out.append(f"[{pg}L{ln.no}] {ln.text}")
        return "\n".join(out)

    def _build(self) -> None:
        if self._built:
            return
        chars: list[str] = []
        idx: list[int] = []
        for i, ln in enumerate(self.lines):
            seg = normalize(ln.text) if ln.text.strip() else ""
            if not seg:
                continue
            if chars:
                chars.append(" ")
                idx.append(i)
            chars.extend(seg)
            idx.extend([i] * len(seg))
        self._norm = "".join(chars)
        self._map = idx
        self._built = True

    def find(self, quote: str) -> tuple[int, int] | None:
        """Exact lookup on normalised text. Returns (first_line_idx, last_line_idx) or None."""
        self._build()
        q = normalize(quote)
        if len(q) < 3:
            return None
        pos = self._norm.find(q)
        if pos < 0:
            return None
        return self._map[pos], self._map[min(pos + len(q) - 1, len(self._map) - 1)]

    def fuzzy(self, quote: str, threshold: float = 0.88) -> tuple[int, int, float, str] | None:
        """Best fuzzy window match: (line_i, line_j, ratio, matched_text) or None."""
        self._build()
        q = normalize(quote)[:300]  # prompts ask for <= 220 chars; cap to bound the cost
        if len(q) < 8 or not self._norm:
            return None
        deadline = time.monotonic() + 3.0  # hard time budget per quote
        n = len(q)
        step = max(1, n // 8)
        text = self._norm
        best: tuple[float, int, int] = (0.0, 0, 0)
        probes = {q[:4], q[-4:], q[n // 2:n // 2 + 4]}
        for w in (n, int(n * 1.15) + 1, max(8, int(n * 0.85))):
            for start in range(0, max(1, len(text) - w + 1), step):
                if time.monotonic() > deadline:
                    break
                chunk = text[start:start + w]
                if not any(p in chunk for p in probes):
                    continue
                r = SequenceMatcher(None, q, chunk, autojunk=False).ratio()
                if r > best[0]:
                    best = (r, start, start + len(chunk))
        if best[0] < threshold:
            return None
        s, e = best[1], best[2]
        return self._map[s], self._map[min(e - 1, len(self._map) - 1)], best[0], text[s:e]

    def location(self, line_i: int, line_j: int | None = None) -> str:
        """Human-readable location: 'стр. 7, п. 3.2, раздел «…», строка 45'."""
        ln = self.lines[line_i]
        parts: list[str] = []
        if ln.page:
            parts.append(f"стр. {ln.page}")
        sec = ln.section
        if self.title and sec.split(" › ")[0] == self.title:
            sec = " › ".join(sec.split(" › ")[1:])
        if sec:
            m = re.match(r"^(\d+(?:\.\d+)*)[.)]?\s", sec.split(" › ")[-1])
            if m:
                parts.append(f"п. {m.group(1)}")
            parts.append(f"раздел «{sec}»")
        if line_j is not None and self.lines[line_j].no != ln.no:
            a, b = (ln.pline, self.lines[line_j].pline) if ln.pline and self.lines[line_j].page == ln.page else (ln.no, self.lines[line_j].no)
            parts.append(f"строки {a}–{b}")
        else:
            parts.append(f"строка {ln.pline or ln.no}")
        return ", ".join(parts)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_HEAD_MD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_HEAD_NUM = re.compile(r"^(\d+(?:\.\d+){0,5})[.)]?\s+(\S.{0,100})$")


def assign_sections(lines: list[Line], md_headings: bool) -> list[Section]:
    """Fill Line.section from markdown headings or numbered headings (PDF/TXT)."""
    stack: list[tuple[int, str]] = []
    sections: list[Section] = []
    in_code = False
    for ln in lines:
        t = ln.text.strip()
        if t.startswith("```"):
            in_code = not in_code
        level, title = 0, ""
        if not in_code:
            if md_headings:
                m = _HEAD_MD.match(t)
                if m:
                    level, title = len(m.group(1)), m.group(2).strip("* ")
            else:
                mn = _HEAD_NUM.match(t)
                # numbered heading like "3.2 Security"; a bare "1 Text" must be short
                if mn and len(t) < 90 and not t.endswith((".", ";", ",", ":")) and ("." in mn.group(1) or len(t) < 50):
                    level, title = mn.group(1).count(".") + 1, t
        if level:
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            sections.append(Section(title=title, path=" › ".join(s[1] for s in stack), line=ln.no, page=ln.page))
        ln.section = " › ".join(s[1] for s in stack)
    return sections
