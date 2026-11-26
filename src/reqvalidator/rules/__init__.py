"""Deterministic detectors (no LLM): reproducible baseline and safety net when the API is down."""
from __future__ import annotations

from ..document import Document
from ..models import Finding, Requirement
from ..segment import Segmentation
from .detectors import run_requirement_rules, run_set_rules


def run_all_rules(doc: Document, seg: Segmentation) -> list[Finding]:
    out: list[Finding] = []
    for r in seg.requirements:
        out.extend(run_requirement_rules(doc, r))
    out.extend(run_set_rules(doc, seg))
    return out


__all__ = ["run_all_rules", "run_requirement_rules", "run_set_rules", "Requirement"]
