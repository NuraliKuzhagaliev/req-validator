"""End-to-end pipeline: load -> segment -> rules -> LLM stages -> verify -> critic -> score."""
from __future__ import annotations

import datetime as dt
import platform
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import PROMPT_VERSION, __version__
from .checks import llm_checks as lc
from .criteria import SEVERITY_RANK
from .document import Document, normalize
from .llm.base import LLMAuthError, LLMClient, LLMError
from .models import ClarificationAnswer, Finding, Requirement
from .rules import run_all_rules
from .scoring import Score, compute, prioritise
from .segment import Segmentation, build_segmentation, parse_blocks
from .verify import VerifyStats, verify_findings


@dataclass
class RunResult:
    doc: Document
    seg: Segmentation
    findings: list[Finding]
    rejected_by_critic: list[Finding]
    vstats: VerifyStats
    score: Score
    passport: dict
    warnings: list[str] = field(default_factory=list)
    clarifications: list[ClarificationAnswer] = field(default_factory=list)


def agent_version() -> str:
    root = Path(__file__).resolve().parents[2]
    try:
        out = subprocess.run(["git", "-C", str(root), "describe", "--always", "--dirty", "--tags"],
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return f"{out.stdout.strip()} (v{__version__})"
    except (OSError, subprocess.SubprocessError):
        pass
    return f"v{__version__} (git недоступен)"


def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-zа-я0-9]{3,}", normalize(s)))


def _similar(a: Finding, b: Finding) -> bool:
    if a.criterion != b.criterion and not (a.defect_type == b.defect_type == "contradiction"):
        return False
    if a.defect_type == b.defect_type == "contradiction" and len(a.req_ids) == len(b.req_ids) == 2 \
            and set(a.req_ids) != set(b.req_ids):
        return False  # different pairs are different contradictions
    if a.req_ids and b.req_ids and not set(a.req_ids) & set(b.req_ids):
        return False
    ta = _tokens(" ".join(e.quote for e in a.evidence))
    tb = _tokens(" ".join(e.quote for e in b.evidence))
    if not ta or not tb or len(ta & tb) / len(ta | tb) < 0.7:
        return False
    if a.source == b.source:  # two findings from the same stage must also have similar titles
        wa, wb = _tokens(a.title), _tokens(b.title)
        return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.5
    return True


def _cross_scope_duplicate(a: Finding, b: Finding) -> bool:
    """Collapse a per-requirement correctness warning subsumed by a set contradiction on the same cited line."""
    per_req, set_finding = (a, b) if a.scope == "requirement" else (b, a)
    if per_req.scope != "requirement" or set_finding.scope != "set":
        return False
    if per_req.criterion != "correct" or set_finding.criterion != "set_consistent":
        return False
    if set_finding.defect_type != "contradiction" or not set(per_req.req_ids) & set(set_finding.req_ids):
        return False
    return any(
        one.line_start is not None and one.line_start == two.line_start
        and normalize(one.quote) and normalize(two.quote)
        and (normalize(one.quote) in normalize(two.quote) or normalize(two.quote) in normalize(one.quote))
        for one in per_req.evidence for two in set_finding.evidence
    )


def dedupe(findings: list[Finding]) -> list[Finding]:
    """Merge duplicates (rule vs LLM, set-level vs contradiction pass): keep the more severe / richer one."""
    kept: list[Finding] = []
    # sort by content only (never by LLM output order) so results are deterministic
    key = lambda x: (SEVERITY_RANK[x.severity], not x.source.startswith("llm"), x.criterion, x.title,  # noqa: E731
                     tuple(x.req_ids), x.evidence[0].quote if x.evidence else "")
    for f in sorted(findings, key=key):
        dup = next((k for k in kept if _similar(k, f) or _cross_scope_duplicate(k, f)), None)
        if dup is None:
            kept.append(f)
            continue
        if _cross_scope_duplicate(dup, f):
            # Keep the richer set-level contradiction; it already explains the shared line in context.
            set_finding = f if f.scope == "set" else dup
            per_req = dup if dup.scope == "requirement" else f
            if SEVERITY_RANK[per_req.severity] < SEVERITY_RANK[set_finding.severity]:
                set_finding.severity = per_req.severity
            set_finding.priority = max(set_finding.priority, per_req.priority)
            if dup.scope == "requirement":
                kept[kept.index(dup)] = f
            continue
        if not dup.acceptance_hint and f.acceptance_hint:
            dup.acceptance_hint = f.acceptance_hint
        if not dup.suggestion and f.suggestion:
            dup.suggestion = f.suggestion
        if len(f.explanation) > len(dup.explanation) and f.source.startswith("llm") and dup.source.startswith("llm"):
            dup.explanation = f.explanation
    return kept


def _order_key(f: Finding, rid_pos: dict[str, int]):
    first = min((rid_pos.get(r, 9999) for r in f.req_ids), default=10_000)
    return (SEVERITY_RANK[f.severity], 0 if f.scope == "requirement" else 1, first, f.criterion, f.title)


def run_pipeline(doc: Document, llm: LLMClient | None, progress: Callable[[str], None] = lambda s: None,
                 model_label: str = "", critic: bool = True) -> RunResult:
    warnings: list[str] = []
    blocks = parse_blocks(doc)
    seg = build_segmentation(doc, blocks)
    degraded = False

    def guarded(name: str, fn, default):
        nonlocal degraded
        try:
            return fn()
        except LLMAuthError:
            raise
        except LLMError as e:
            degraded = True
            warnings.append(f"Этап «{name}» пропущен из-за ошибки LLM: {e}")
            progress(f"  ! {name}: {e}")
            return default

    if llm:
        progress("[1/6] Сегментация (правила + уточнение моделью)…")
        ov = guarded("сегментация (LLM)", lambda: lc.refine_segmentation(llm, doc, blocks), {})
        if ov:
            seg = build_segmentation(doc, blocks, ov)
            seg.llm_refined = True
    else:
        progress("[1/6] Сегментация (правила)…")
    progress(f"      требований: {len(seg.requirements)}, контекстных блоков: {len(seg.context)}")

    progress("[2/6] Детерминированные правила…")
    findings = run_all_rules(doc, seg)  # includes keyword-gap hints only in offline mode below
    if llm is None:
        from .rules.detectors import domain_gap_findings
        from .rules.detectors import title_anchor as _anchor
        findings += domain_gap_findings(doc, seg, _anchor(doc))
    progress(f"      найдено правилами: {len(findings)}")

    if llm:
        progress("[3/6] Проверка каждого требования (LLM)…")
        findings += guarded("проверка требований", lambda: lc.review_requirements(llm, doc, seg, findings), [])
        progress("[4/6] Проверка набора, пропуски, противоречия (LLM)…")
        findings += guarded("проверка набора", lambda: lc.review_set(llm, doc, seg, findings), [])
        findings += guarded("противоречия", lambda: lc.find_contradictions(llm, doc, seg), [])
    else:
        progress("[3-4/6] LLM-этапы пропущены (режим --offline)")

    progress("[5/6] Проверка цитат и критик…")
    rid_pos = {r.rid: i for i, r in enumerate(seg.requirements)}
    findings, vstats = verify_findings(doc, findings, seg.requirements)  # verify first: a bad LLM quote must not absorb a good rule finding
    findings = dedupe(findings)
    if len(doc.numbered_text()) > 400_000:
        warnings.append("Документ длиннее 400 000 символов: в запросы к модели передана только его начальная часть.")
    for i, f in enumerate(sorted(findings, key=lambda x: _order_key(x, rid_pos)), 1):
        f.id = f"V-{i:03d}"
    rejected: list[Finding] = []
    if llm and critic:
        decisions = guarded("критик", lambda: lc.critique(llm, doc, findings), {})
        for f in list(findings):
            d = decisions.get(f.id)
            if not d:
                continue
            verdict, new_sev, reason = d
            if f.defect_type == "contradiction" and verdict != "keep":
                # contradictions were judged pair-by-pair with explicit reasoning; a weak critic must not overturn them
                f.critic_note = f"Критик возражал, вывод сохранён: {reason}"
                continue
            if verdict == "drop":
                f.critic_note = reason
                rejected.append(f)
                findings.remove(f)
            elif verdict == "downgrade" and SEVERITY_RANK[new_sev] > SEVERITY_RANK[f.severity]:
                f.original_severity, f.severity, f.critic_note = f.severity, new_sev, reason  # type: ignore[assignment]
            else:
                f.critic_note = reason
    findings.sort(key=lambda x: _order_key(x, rid_pos))
    for i, f in enumerate(findings, 1):
        f.id = f"V-{i:03d}"
    prioritise(findings, seg.requirements)

    progress("[6/6] Скоринг и отчёт…")
    score = compute(findings, seg.requirements, offline=llm is None)
    passport = build_passport(doc, llm, vstats, len(rejected), model_label, degraded, warnings)
    return RunResult(doc, seg, findings, rejected, vstats, score, passport, warnings)


def build_passport(doc: Document, llm: LLMClient | None, vs: VerifyStats, n_critic: int, model_label: str,
                   degraded: bool, warnings: list[str]) -> dict:
    now = dt.datetime.now().astimezone()
    pages = max((ln.page or 0) for ln in doc.lines)
    p = {
        "document": doc.name,
        "title": doc.title,
        "sha256": doc.sha256,
        "format": doc.fmt,
        "size": f"{len(doc.lines)} строк" + (f", {pages} стр." if pages else ""),
        "date": now.strftime("%Y-%m-%d %H:%M:%S UTC%z"),
        "agent": "reqvalidator " + agent_version(),
        "prompt_version": PROMPT_VERSION,
        "python": platform.python_version(),
        "mode": ("offline (только детерминированные правила, LLM не использовалась)" if llm is None
                 else ("полный (правила + LLM)" + (", частично деградировал" if degraded else ""))),
        "provider": "—" if llm is None else "Google Gemini API (AI Studio)",
        "model": "—" if llm is None else (llm.primary_model + (f" (резервная: {llm.fallback_model})" if llm.fallback_model else "")),
        "models_used": "—" if llm is None else ", ".join(sorted(llm.stats.models_used)) or "—",
        "requests": 0 if llm is None else llm.stats.requests,
        "cache_hits": 0 if llm is None else llm.stats.cache_hits,
        "tokens": "—" if llm is None else f"{llm.stats.input_tokens} вх. / {llm.stats.output_tokens} исх.",
        "retries": 0 if llm is None else llm.stats.retries,
        "elapsed": "—" if llm is None else f"{llm.stats.elapsed:.0f} с",
        "unverified_dropped": vs.n_dropped,
        "quotes_checked": vs.checked,
        "quotes_exact": vs.exact,
        "quotes_fuzzy": vs.fuzzy,
        "reanchored": vs.reanchored,
        "critic_rejected": n_critic,
        "warnings": warnings,
    }
    if model_label:
        p["model_label"] = model_label
    return p


__all__ = ["run_pipeline", "RunResult", "dedupe", "agent_version", "Requirement"]
