"""Core data models shared across the pipeline."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["critical", "major", "minor", "info"]


class Line(BaseModel):
    no: int  # 1-based line number in the extracted text
    text: str
    page: int | None = None
    pline: int = 0  # line number within the page (PDF)
    section: str = ""  # heading path, e.g. "Часть A › Функциональные требования"


class Block(BaseModel):
    """Structural unit of the document: list item, paragraph, table row, ..."""
    idx: int
    kind: Literal["list_item", "paragraph", "table_row", "code", "heading"]
    text: str
    section: str
    line_start: int
    line_end: int
    page: int | None = None
    doc_id: str = ""
    context: str = ""  # e.g. table header row


class Requirement(BaseModel):
    rid: str  # R-001
    doc_id: str = ""  # ID in the source document, "" if none
    kind: str = "functional"  # functional|nonfunctional|data|interface|acceptance|constraint|other
    text: str
    section: str
    line_start: int
    line_end: int
    page: int | None = None
    block_idx: int = -1
    id_assigned: bool = False

    @property
    def short(self) -> str:
        t = re.sub(r"\s+", " ", re.sub(r"[*_`|]", "", self.text)).strip()
        return t if len(t) <= 110 else t[:107].rstrip() + "…"


class Evidence(BaseModel):
    quote: str
    location: str = ""
    line_start: int | None = None
    page: int | None = None
    verified: bool = False
    match_ratio: float = 0.0


class Finding(BaseModel):
    id: str = ""
    scope: Literal["requirement", "set"] = "requirement"
    req_ids: list[str] = Field(default_factory=list)  # report IDs (R-001)
    criterion: str = "unambiguous"
    defect_type: str = "ambiguity"
    severity: Severity = "minor"
    title: str = ""
    evidence: list[Evidence] = Field(default_factory=list)
    explanation: str = ""
    suggestion: str = ""
    acceptance_hint: str = ""
    source: str = ""  # rule:<NAME> | llm:<stage>
    critic_note: str = ""
    original_severity: str = ""
    priority: float = 0.0


class ClarificationAnswer(BaseModel):
    finding_id: str
    question: str
    answer: str


class Section(BaseModel):
    title: str
    path: str
    line: int
    page: int | None = None
