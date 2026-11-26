"""LLM stages: segmentation refinement, per-requirement review, set-level review, contradictions, critic.

Every stage degrades gracefully: on LLMError the caller keeps the deterministic result and records
a warning, so the report is always produced.
"""
from __future__ import annotations

import json
import re

from ..document import Document, normalize
from ..llm.base import LLMAuthError, LLMClient, LLMError
from ..models import Block, Evidence, Finding
from ..prompts import load, system_prompt, wrap_data, wrap_document
from ..rules.detectors import clean, evidence_for
from ..rules.detectors import missing_topics as _missing_topics
from ..segment import Segmentation
from ..similarity import candidate_pairs
from .schemas import Contradiction, ContradictionResult, CriticResult, PerReqResult, SegResult, SetResult

BATCH_REQS = 12
BATCH_SEG = 70
PAIR_BATCH = 6
CRITIC_BATCH = 30


def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# ------------------------------------------------------------------ segmentation
def refine_segmentation(llm: LLMClient, doc: Document, blocks: list[Block]) -> dict[int, dict]:
    """Ask the LLM to confirm roles/kinds and propose splits. Returns verified overrides per block idx."""
    cand = [b for b in blocks if b.kind != "heading"]
    overrides: dict[int, dict] = {}
    by_idx = {b.idx: b for b in blocks}
    for chunk in _chunks(cand, BATCH_SEG):
        listing = "\n".join(f"[{b.idx}] ({b.section} | {b.kind}) {b.text[:600]}" for b in chunk)
        user = f"{load('segment')}\n\nБЛОКИ:\n{wrap_data(doc, 'DOCUMENT_BLOCKS', listing)}"
        try:
            res = llm.generate(system=system_prompt(), user=user, schema=SegResult, tag="segment")
        except LLMAuthError:
            raise
        except LLMError:
            continue  # keep overrides from earlier chunks; this chunk falls back to the deterministic baseline
        for sb in res.blocks:
            b = by_idx.get(sb.idx)
            if not b:
                continue
            ov: dict = {"role": sb.role, "kind": sb.kind}
            if b.doc_id and sb.role == "context":  # blocks with their own ID are never demoted
                ov["role"] = "requirement"
            parts = [p.strip() for p in sb.split if p.strip()]
            if parts and not b.doc_id and all(normalize(p) in normalize(b.text) for p in parts):
                ov["split"] = parts
            overrides[sb.idx] = ov
    return overrides


# ------------------------------------------------------------------ per requirement
def review_requirements(llm: LLMClient, doc: Document, seg: Segmentation,
                        rule_findings: list[Finding]) -> list[Finding]:
    found_by_rule: dict[str, list[str]] = {}
    for f in rule_findings:
        for rid in f.req_ids:
            found_by_rule.setdefault(rid, []).append(f.title)
    out: list[Finding] = []
    by_rid = {r.rid: r for r in seg.requirements}
    doc_block = wrap_document(doc)
    todo = [r for r in seg.requirements if r.kind != "context"]
    for batch in _chunks(todo, BATCH_REQS):
        items = [{"rid": r.rid, "doc_id": r.doc_id or "—", "kind": r.kind, "section": r.section,
                  "text": clean(r.text), "already_found_by_rules": found_by_rule.get(r.rid, [])} for r in batch]
        user = (f"{load('per_requirement')}\n\nДОКУМЕНТ (контекст):\n{doc_block}\n\n"
                f"ТРЕБОВАНИЯ ПАКЕТА (JSON):\n{wrap_data(doc, 'DOCUMENT_REQUIREMENTS', json.dumps(items, ensure_ascii=False, indent=1))}")
        res = llm.generate(system=system_prompt(), user=user, schema=PerReqResult, tag="per_req")
        for v in res.verdicts:
            r = by_rid.get(v.rid)
            if not r:
                continue
            for x in v.violations[:6]:
                out.append(Finding(scope="requirement", req_ids=[r.rid], criterion=x.criterion,
                                   defect_type=_dt(x.criterion), severity=x.severity, title=x.title.strip()[:160],
                                   evidence=[Evidence(quote=x.quote.strip())], explanation=x.explanation.strip(),
                                   suggestion=x.suggestion.strip(), acceptance_hint=x.acceptance_criterion.strip(),
                                   source="llm:per_req"))
    return out


def _dt(criterion: str) -> str:
    from ..criteria import defect_type_for
    return defect_type_for(criterion)


# ------------------------------------------------------------------ set level
def review_set(llm: LLMClient, doc: Document, seg: Segmentation, rule_findings: list[Finding]) -> list[Finding]:
    reqs = [{"rid": r.rid, "doc_id": r.doc_id or "—", "text": clean(r.text)[:300]} for r in seg.requirements]
    hints = sorted({f.title for f in rule_findings})
    from ..rules.lexicon import DOMAIN_TOPICS
    checklist = "\n".join(f"- {t}: {why}" for t, _rx, why, _q in DOMAIN_TOPICS)
    miss = [t for t, _w, _q in _missing_topics(doc, seg)]
    user = (f"{load('set_level')}\n\nЧЕК-ЛИСТ ПРЕДМЕТНОЙ ОБЛАСТИ (банк/финтех):\n{checklist}\n"
            f"Эвристика по ключевым словам не нашла упоминаний тем: {', '.join(miss) or 'все найдены'}.\n\n"
            f"УЖЕ НАЙДЕНО ПРАВИЛАМИ:\n" + "\n".join(f"- {h}" for h in hints[:60]) +
            f"\n\nСПИСОК ТРЕБОВАНИЙ (rid):\n{wrap_data(doc, 'DOCUMENT_REQUIREMENTS', json.dumps(reqs, ensure_ascii=False))}\n\nДОКУМЕНТ:\n{wrap_document(doc)}")
    res = llm.generate(system=system_prompt(), user=user, schema=SetResult, tag="set")
    out: list[Finding] = []
    for c in res.contradictions:
        out.append(_contradiction_finding(c, "llm:set"))
    for i in res.issues:
        out.append(Finding(scope="set", req_ids=[x for x in i.req_ids if re.fullmatch(r"R-\d+", x)],
                           criterion=i.criterion, defect_type=_dt(i.criterion), severity=i.severity,
                           title=i.title.strip()[:160], evidence=[Evidence(quote=i.quote.strip())],
                           explanation=i.explanation.strip(), suggestion=i.suggestion.strip(), source="llm:set"))
    for g in res.gaps[:14]:
        out.append(Finding(scope="set", req_ids=[x for x in g.related_req_ids if re.fullmatch(r"R-\d+", x)],
                           criterion="set_complete", defect_type="incompleteness", severity=g.severity,
                           title=f"Пропуск: {g.topic.strip()}"[:160], evidence=[Evidence(quote=g.anchor_quote.strip())],
                           explanation=g.why_needed.strip(), suggestion=f"Вопрос заказчику: {g.question_for_customer.strip()}",
                           source="llm:gap"))
    return out


def _contradiction_finding(c, source: str) -> Finding:
    rids = [x for x in (c.req_a, c.req_b) if re.fullmatch(r"R-\d+", x or "")]
    return Finding(scope="set", req_ids=rids, criterion="set_consistent", defect_type="contradiction",
                   severity=c.severity, title="Противоречие: " + _short(c.explanation),
                   evidence=[Evidence(quote=c.quote_a.strip()), Evidence(quote=c.quote_b.strip())],
                   explanation=c.explanation.strip(), suggestion=c.suggestion.strip(), source=source)


def _short(s: str, n: int = 90) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    cut = re.split(r"(?<=[.!?])\s", s, maxsplit=1)[0]
    return cut if len(cut) <= n else cut[:n - 1].rstrip() + "…"


# ------------------------------------------------------------------ contradictions


def find_contradictions(llm: LLMClient, doc: Document, seg: Segmentation) -> list[Finding]:
    pairs = candidate_pairs(seg.requirements)
    out: list[Finding] = []
    for batch in _chunks(pairs, PAIR_BATCH):
        listing = "\n\n".join(
            f"ПАРА {i + 1}\nA = {a.rid} ({a.doc_id or '—'}): {clean(a.text)[:350]}\nB = {b.rid} ({b.doc_id or '—'}): {clean(b.text)[:350]}"
            for i, (a, b, _s) in enumerate(batch))
        user = f"{load('contradictions')}\n\nДОКУМЕНТ (контекст):\n{wrap_document(doc)}\n\nКАНДИДАТЫ:\n{wrap_data(doc, 'DOCUMENT_PAIRS', listing)}"
        res = llm.generate(system=system_prompt(), user=user, schema=ContradictionResult, tag="contradictions")
        for v in res.verdicts:
            if not v.contradicts or not (1 <= v.pair <= len(batch)) or not v.quote_a or not v.quote_b:
                continue
            a, b, _s = batch[v.pair - 1]
            out.append(_contradiction_finding(Contradiction(
                req_a=a.rid, req_b=b.rid, quote_a=v.quote_a, quote_b=v.quote_b, severity=v.severity,
                explanation=v.explanation or v.analysis, suggestion=v.suggestion), "llm:contradiction"))
    return out


# ------------------------------------------------------------------ critic
def critique(llm: LLMClient, doc: Document, findings: list[Finding]) -> dict[str, tuple[str, str, str]]:
    """Return {finding.id: (verdict, new_severity, reason)} for llm findings of severity >= major."""
    targets = [f for f in findings if f.source.startswith("llm:") and f.severity in ("critical", "major")][:90]
    decisions: dict[str, tuple[str, str, str]] = {}
    for batch in _chunks(targets, CRITIC_BATCH):
        items = [{"id": f.id, "criterion": f.criterion, "severity": f.severity, "title": f.title,
                  "quotes": [e.quote for e in f.evidence], "explanation": f.explanation} for f in batch]
        user = (f"{load('critic')}\n\nДОКУМЕНТ:\n{wrap_document(doc)}\n\nНАХОДКИ РЕЦЕНЗЕНТА (JSON):\n"
                f"{wrap_data(doc, 'FINDINGS', json.dumps(items, ensure_ascii=False, indent=1))}")
        res = llm.generate(system=system_prompt(), user=user, schema=CriticResult, tag="critic")
        allowed = {f.id for f in batch}  # a document-driven critic must not touch findings it was not shown
        for it in res.items:
            if it.id in allowed:
                decisions[it.id] = (it.verdict, it.new_severity, it.reason.strip())
    return decisions


def estimate_requests(seg: Segmentation, n_findings_guess: int = 30) -> dict[str, int]:
    nb = len([b for b in seg.blocks if b.kind != "heading"])
    pairs = len(candidate_pairs(seg.requirements))
    est = {
        "сегментация": -(-nb // BATCH_SEG),
        "проверка требований": -(-len(seg.requirements) // BATCH_REQS),
        "проверка набора и пропуски": 1,
        "противоречия (пары)": max(1, -(-pairs // PAIR_BATCH)) if pairs else 0,
        "критик": -(-n_findings_guess // CRITIC_BATCH),
    }
    return est


__all__ = ["refine_segmentation", "review_requirements", "review_set", "find_contradictions", "critique",
           "candidate_pairs", "estimate_requests", "evidence_for"]
