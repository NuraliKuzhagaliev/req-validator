"""Pydantic schemas for structured LLM output (kept flat/simple for Gemini JSON-schema support)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Sev = Literal["critical", "major", "minor", "info"]
ReqCrit = Literal["necessary", "appropriate", "unambiguous", "complete", "singular", "feasible",
                  "verifiable", "correct", "conforming"]
SetCrit = Literal["set_complete", "set_consistent", "set_feasible", "set_comprehensible", "set_validatable",
                  "ranked", "modifiable", "traceable"]
Kind = Literal["functional", "nonfunctional", "data", "interface", "acceptance", "constraint", "other"]


class SegBlock(BaseModel):
    idx: int
    role: Literal["requirement", "context"]
    kind: Kind
    split: list[str] = Field(default_factory=list)


class SegResult(BaseModel):
    blocks: list[SegBlock]


class Violation(BaseModel):
    criterion: ReqCrit
    severity: Sev
    title: str
    quote: str
    explanation: str
    suggestion: str
    acceptance_criterion: str = ""


class ReqVerdict(BaseModel):
    rid: str
    violations: list[Violation] = Field(default_factory=list)


class PerReqResult(BaseModel):
    verdicts: list[ReqVerdict]


class Contradiction(BaseModel):
    req_a: str = ""
    req_b: str = ""
    quote_a: str
    quote_b: str
    severity: Sev
    explanation: str
    suggestion: str


class SetIssue(BaseModel):
    criterion: SetCrit
    severity: Sev
    title: str
    req_ids: list[str] = Field(default_factory=list)
    quote: str
    explanation: str
    suggestion: str


class Gap(BaseModel):
    topic: str
    severity: Sev
    why_needed: str
    question_for_customer: str
    anchor_quote: str
    related_req_ids: list[str] = Field(default_factory=list)


class SetResult(BaseModel):
    contradictions: list[Contradiction] = Field(default_factory=list)
    issues: list[SetIssue] = Field(default_factory=list)
    gaps: list[Gap] = Field(default_factory=list)


class PairVerdict(BaseModel):
    pair: int
    analysis: str  # reasoning FIRST: what each side says about the same thing, then the decision
    contradicts: bool
    quote_a: str = ""
    quote_b: str = ""
    severity: Sev = "major"
    explanation: str = ""
    suggestion: str = ""


class ContradictionResult(BaseModel):
    verdicts: list[PairVerdict] = Field(default_factory=list)


class CriticItem(BaseModel):
    id: str
    verdict: Literal["keep", "downgrade", "drop"]
    new_severity: Sev
    reason: str


class CriticResult(BaseModel):
    items: list[CriticItem]
