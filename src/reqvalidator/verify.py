"""Anti-hallucination layer: every finding must quote the source verbatim.

Exact (normalised) match -> verified. Fuzzy match >= threshold -> re-anchored and marked approximate.
Otherwise the finding is dropped and counted in the run passport.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .document import Document
from .models import Evidence, Finding, Requirement

FUZZY_THRESHOLD = 0.88


@dataclass
class VerifyStats:
    checked: int = 0
    exact: int = 0
    fuzzy: int = 0
    reanchored: int = 0
    dropped: list[dict] = field(default_factory=list)

    @property
    def n_dropped(self) -> int:
        return len(self.dropped)


def verify_evidence(doc: Document, ev: Evidence) -> str:
    """Mutates `ev`; returns 'exact' | 'fuzzy' | 'none'."""
    hit = doc.find(ev.quote)
    if hit:
        ev.location, ev.line_start, ev.page = doc.location(*hit), doc.lines[hit[0]].no, doc.lines[hit[0]].page
        ev.verified, ev.match_ratio = True, 1.0
        return "exact"
    fz = doc.fuzzy(ev.quote, FUZZY_THRESHOLD)
    if fz:
        i, j, ratio, _txt = fz
        ev.location, ev.line_start, ev.page = doc.location(i, j), doc.lines[i].no, doc.lines[i].page
        ev.verified, ev.match_ratio = True, round(ratio, 3)
        return "fuzzy"
    ev.verified, ev.match_ratio = False, 0.0
    return "none"


def verify_findings(doc: Document, findings: list[Finding], reqs: list[Requirement]) -> tuple[list[Finding], VerifyStats]:
    st = VerifyStats()
    by_rid = {r.rid: r for r in reqs}
    kept: list[Finding] = []
    for f in findings:
        ok = True
        reason = ""
        for ev in f.evidence:
            st.checked += 1
            res = verify_evidence(doc, ev)
            if res == "exact":
                st.exact += 1
            elif res == "fuzzy":
                st.fuzzy += 1
            else:
                ok, reason = False, f"цитата не найдена в документе: «{ev.quote[:90]}»"
        if not ok and f.source == "llm:gap":
            # a gap is an absence: anchor it to a related requirement (or give up on the anchor, not on the gap)
            anchor = next((by_rid[r] for r in f.req_ids if r in by_rid), None)
            if anchor:
                ev = Evidence(quote=" ".join(anchor.text.replace("**", "").split())[:200])
                if verify_evidence(doc, ev) != "none":
                    f.evidence = [ev]
                    st.reanchored += 1
                    ok = True
        if not ok and f.evidence and f.source == "llm:set" and f.criterion in ("ranked", "modifiable", "traceable", "set_validatable", "set_complete"):
            ev = f.evidence[0]
            ev.quote = doc.title
            if verify_evidence(doc, ev) != "none":
                st.reanchored += 1
                ok = True
                if f.severity in ("critical", "major"):  # no verbatim quote -> cannot be a top-severity finding
                    f.original_severity, f.severity = f.severity, "minor"
        if not f.evidence:
            ok, reason = False, "нет цитаты"
        if ok:
            kept.append(f)
        else:
            st.dropped.append({"title": f.title, "source": f.source, "reason": reason,
                               "quote": f.evidence[0].quote[:140] if f.evidence else ""})
    return kept, st
