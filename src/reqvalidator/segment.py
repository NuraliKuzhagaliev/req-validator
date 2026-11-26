"""Segmentation: document -> structural blocks -> requirements (with coverage control).

Deterministic baseline first; the LLM (optional) may only *refine* the baseline
(rescue context blocks, split multi-requirement paragraphs, set kinds). Every LLM
refinement is verified against the source text and silently falls back to the baseline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .document import Document, normalize
from .models import Block, Line, Requirement

_BULLET = re.compile(r"^\s*(?:[*\-+•]|\d+[.)])\s+(.*)$")
_ID = re.compile(
    r"^[\s*_`]*((?:[A-Za-zА-Яа-яЁё]{1,8}[-–]\d+(?:\.\d+)*)|(?:\d+(?:\.\d+){1,5}))[\s*_`]*[.):]?[\s*_`]+(?=\S)")
_SEP_ROW = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_HR = re.compile(r"^\s*([-*_])\1{2,}\s*$")

CONTEXT_SECTION = re.compile(
    r"общие сведения|общие параметры|ревью требований|согласующ|история изменений|glossary|глоссарий|"
    r"оглавлени|table of contents|document control|revision history", re.I)
REQ_SECTION = re.compile(
    r"требовани|requirement|критери|логика|правил|параметр|ответ|статус|функци|интеграц|данн|цел[иь]|"
    r"дизайн|архитектур|схема|bpmn|sequence|нефункц|ограничен|constraint|scope|область|assumption|допущен", re.I)
NORMATIVE = re.compile(
    r"\b(должен|должна|должно|должны|обязан\w*|необходимо|shall|must|should|will|may)\b|"
    r"\b(не\s+должен|не\s+допуска\w+|запрещ\w+|разрешен\w*|может|могут)\b", re.I)
NFR_SECTION = re.compile(r"нефункц|non-?functional|качеств|quality|производительн|performance", re.I)
KIND_RULES = [
    ("acceptance", re.compile(r"критери\w*\s+прием|acceptance", re.I)),
    ("nonfunctional", NFR_SECTION),
    ("data", re.compile(r"требовани\w*\s+к\s+данн|data req|модель данных", re.I)),
    ("interface", re.compile(r"интеграц|integration|rest|api|interface|интерфейс|ответ|статус|параметр", re.I)),
    ("functional", re.compile(r"функци|functional|логика|правил|процесс", re.I)),
]
TEMPLATE_CELL = re.compile(r"^\s*(да\s*/\s*нет(\s*/\s*не требуется)?|yes\s*/\s*no|—|-|–|tbd|tbc|n/?a)?\s*$", re.I)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[«\"A-ZА-ЯЁ0-9])")
ABBREV = re.compile(r"(т\.\s?д\.|т\.\s?п\.|т\.\s?е\.|т\.\s?к\.|напр\.|стр\.|п\.|рис\.|e\.g\.|i\.e\.|etc\.)$", re.I)


@dataclass
class Segmentation:
    blocks: list[Block]
    requirements: list[Requirement]
    context: list[tuple[Block, str]] = field(default_factory=list)  # (block, reason)
    llm_refined: bool = False


def strip_md(text: str) -> str:
    """Requirement text for display/checking: no bullet marker, no bold markers, no outer table pipes."""
    t = text.strip()
    if t.startswith("|"):
        t = t.strip("|").strip()
    t = t.replace("**", "")
    t = re.sub(r"^(?:[*\-+•]|\d+[.)])\s+", "", t)
    return re.sub(r"\s+", " ", t).strip()


def extract_doc_id(text: str) -> str:
    m = _ID.match(text)
    return m.group(1).replace("–", "-") if m else ""


def parse_blocks(doc: Document) -> list[Block]:
    """Split lines into headings, list items, paragraphs, table rows and code blocks."""
    blocks: list[Block] = []
    lines = doc.lines
    i, n = 0, len(lines)
    table_header = ""
    md = doc.fmt in ("md", "markdown", "docx")
    head_lines = set() if md else {sec.line for sec in doc.sections}
    in_table = False

    def first_cell(row: str) -> str:
        return row.strip().strip("|").split("|")[0].strip().replace("**", "").replace("`", "")

    def add(kind: str, text: str, a: Line, b: Line, ctx: str = "") -> None:
        t = text.strip()
        if not t:
            return
        blocks.append(Block(idx=len(blocks), kind=kind, text=t, section=a.section,  # type: ignore[arg-type]
                            line_start=a.no, line_end=b.no, page=a.page,
                            doc_id=(extract_doc_id(t) if kind in ("list_item", "paragraph")
                                    else extract_doc_id(first_cell(t) + " x") if kind == "table_row" else ""),
                            context=ctx))

    while i < n:
        ln = lines[i]
        t = ln.text.strip()
        if not t or _HR.match(t):
            table_header = "" if not t.startswith("|") else table_header
            in_table = in_table and t.startswith("|")
            i += 1
            continue
        if ln.no in head_lines:  # numbered headings in PDF/TXT
            add("heading", t, ln, ln)
            i += 1
            continue
        if t.startswith("```"):
            j = i + 1
            while j < n and not lines[j].text.strip().startswith("```"):
                j += 1
            body = "\n".join(x.text for x in lines[i + 1:j])
            add("code", body, lines[i], lines[min(j, n - 1)])
            i = j + 1
            continue
        if md and re.match(r"^#{1,6}\s", t):
            add("heading", t.lstrip("#").strip(), ln, ln)
            table_header = ""
            i += 1
            continue
        if t.startswith("|"):
            if _SEP_ROW.match(t):
                i += 1
                continue
            nxt = lines[i + 1].text.strip() if i + 1 < n else ""
            first_row = not in_table
            in_table = True
            looks_header = first_row and nxt.startswith("|") and not extract_doc_id(first_cell(t) + " x") and (
                bool(extract_doc_id(first_cell(nxt) + " x")) or
                bool(re.fullmatch(r"(?i)(id|№|#|номер|req\w*|идентификатор)", first_cell(t))))
            if _SEP_ROW.match(nxt) or looks_header:  # header row
                table_header = t
            else:
                add("table_row", t, ln, ln, ctx=table_header)
            i += 1
            continue
        table_header = ""
        in_table = False
        m = _BULLET.match(ln.text)
        if m:
            j = i + 1
            while j < n and lines[j].text.strip() and not _BULLET.match(lines[j].text) \
                    and not lines[j].text.strip().startswith(("|", "```", "#")) and lines[j].text.startswith((" ", "\t")):
                j += 1
            text = " ".join(x.text.strip() for x in lines[i:j])
            add("list_item", text, ln, lines[j - 1])
            i = j
            continue
        # paragraph (md: consecutive non-blank, non-special lines; hard breaks keep paragraphs together)
        j = i + 1
        while j < n and lines[j].text.strip() and not _BULLET.match(lines[j].text) \
                and not (md and lines[j - 1].text.endswith("  ")) \
                and not lines[j].text.strip().startswith(("|", "```", "#")) and lines[j].no not in head_lines \
                and not (extract_doc_id(lines[j].text) and extract_doc_id(lines[j].text) != extract_doc_id(ln.text)):
            j += 1
        add("paragraph", " ".join(x.text.strip() for x in lines[i:j]), ln, lines[j - 1])
        i = j
    return blocks


def split_sentences(text: str) -> list[str]:
    parts = SENT_SPLIT.split(text.strip())
    out: list[str] = []
    for p in parts:
        if out and (ABBREV.search(out[-1]) or len(p) < 12 or re.fullmatch(r"[\d.)]+", out[-1])):
            out[-1] = f"{out[-1]} {p}"
        else:
            out.append(p)
    return [s.strip() for s in out if s.strip()]


def infer_kind(block: Block) -> str:
    probe = f"{block.section} {block.text[:200]}"
    for kind, rx in KIND_RULES:
        if rx.search(block.section) or (kind == "nonfunctional" and rx.search(block.text[:60])):
            return kind
    if re.search(r"секунд|минут|мс\b|доступност|производительн|нагрузк|\brps\b|latency|availability", probe, re.I):
        return "nonfunctional"
    return "functional"


def classify(block: Block) -> tuple[str, str]:
    """Return (role, reason); role in requirement|context|placeholder|skip."""
    if block.kind == "heading":
        return "skip", "заголовок"
    if block.kind == "code":
        return "context", "пример кода/JSON (иллюстрация, не требование)"
    t = block.text
    if block.kind == "table_row":
        cells = [c.strip() for c in t.strip().strip("|").split("|")]
        if all(TEMPLATE_CELL.match(re.sub(r"[*`]", "", c)) for c in cells):
            return "placeholder", "пустая строка таблицы / незаполненный шаблон"
    if CONTEXT_SECTION.search(block.section):
        return "context", "служебный раздел (паспорт документа, шаблон ревью, согласование)"
    if len(normalize(t)) < 8:
        return "skip", "слишком короткий фрагмент"
    if block.doc_id or NORMATIVE.search(t) or REQ_SECTION.search(block.section):
        return "requirement", ""
    return "context", "описательный текст без нормативного содержания"


def build_segmentation(doc: Document, blocks: list[Block] | None = None,
                       overrides: dict[int, dict] | None = None) -> Segmentation:
    """Deterministic segmentation; `overrides` (from the LLM) may adjust role/kind/split per block."""
    blocks = blocks if blocks is not None else parse_blocks(doc)
    overrides = overrides or {}
    reqs: list[Requirement] = []
    ctx: list[tuple[Block, str]] = []
    counter = 0

    def new_req(block: Block, text: str, kind: str, doc_id: str, assigned: bool) -> None:
        nonlocal counter
        counter += 1
        text = strip_md(text)
        li, lj = block.line_start, block.line_end
        hit = doc.find(text) if strip_md(block.text) != text else None
        if hit:
            li, lj = doc.lines[hit[0]].no, doc.lines[hit[1]].no
        reqs.append(Requirement(rid=f"R-{counter:03d}", doc_id=doc_id, kind=kind, text=text, section=block.section,
                                line_start=li, line_end=lj, page=block.page, block_idx=block.idx,
                                id_assigned=assigned))

    for b in blocks:
        role, reason = classify(b)
        ov = overrides.get(b.idx, {})
        if ov.get("role") in ("requirement", "context") and role in ("requirement", "context"):
            if ov["role"] != role:
                role, reason = ov["role"], ("уточнено моделью" if ov["role"] == "context" else "")
        kind = ov.get("kind") or infer_kind(b)
        if role == "requirement":
            parts: list[str] = ov.get("split") or []
            if not parts and b.kind == "paragraph" and not b.doc_id:
                sents = split_sentences(b.text)
                parts = sents if len(sents) > 1 else []
            if parts:
                for s in parts:
                    new_req(b, s, kind, "", True)
            else:
                new_req(b, b.text, kind, b.doc_id, not b.doc_id)
        elif role in ("context", "placeholder"):
            ctx.append((b, reason))
    return Segmentation(blocks=blocks, requirements=reqs, context=ctx)


def segment_deterministic(doc: Document) -> Segmentation:
    return build_segmentation(doc)
