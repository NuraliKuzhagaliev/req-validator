"""Requirements Quality Score (RQS), traffic light, per-criterion stats and fix prioritisation."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from .criteria import CRITERIA, SEVERITY_RANK, SEVERITY_WEIGHT
from .models import Finding, Requirement
from .similarity import candidate_pairs

REQ_BUDGET = 20.0   # weight sum at which a single requirement scores 0
SET_BUDGET = 60.0   # weight sum at which the set-level component scores 0
W_REQ, W_SET = 0.6, 0.4

FORMULA = (
    "RQS = 100 × (0,6 × Q_треб + 0,4 × Q_набора), где "
    "Q_треб = среднее по требованиям max(0; 1 − Σw/20), Σw — сумма весов нарушений требования; "
    "Q_набора = max(0; 1 − Σw_набора/60). Веса: критично = 10, существенно = 5, незначительно = 2, замечание = 0."
)


@dataclass
class Score:
    rqs: float
    q_req: float
    q_set: float
    light: str  # red|yellow|green
    light_ru: str
    verdict: str
    counts: dict[str, int]
    by_criterion: dict[str, dict[str, int]] = field(default_factory=dict)
    per_req: dict[str, float] = field(default_factory=dict)


def compute(findings: list[Finding], reqs: list[Requirement], offline: bool = False) -> Score:
    if not reqs:  # nothing to assess is NOT a pass
        return Score(rqs=0.0, q_req=0.0, q_set=0.0, light="none",
                     light_ru="⚪ Не оценено — в документе не найдено ни одного требования",
                     verdict="Не оценено", counts={s: sum(1 for f in findings if f.severity == s) for s in SEVERITY_RANK},
                     by_criterion={k: {"violations": 0, "affected": 0, "total": 0} for k in CRITERIA}, per_req={})
    per_req_w: Counter[str] = Counter()
    set_w = 0.0
    for f in findings:
        w = SEVERITY_WEIGHT[f.severity]
        if f.scope == "requirement" and f.req_ids:
            per_req_w[f.req_ids[0]] += w
        else:
            set_w += w
    scored = [r for r in reqs]
    qs = {r.rid: max(0.0, 1 - per_req_w[r.rid] / REQ_BUDGET) for r in scored}
    q_req = sum(qs.values()) / len(qs) if qs else 1.0
    q_set = max(0.0, 1 - set_w / SET_BUDGET)
    rqs = round(100 * (W_REQ * q_req + W_SET * q_set), 1)
    counts = Counter(f.severity for f in findings)
    n_crit, n_major = counts["critical"], counts["major"]
    if n_crit >= 1 or n_major >= 8 or rqs < 50:
        light, ru = "red", "🔴 Красный — разработку начинать нельзя"
        verdict = "Нельзя начинать"
    elif n_major >= 1 or rqs < 80:
        light, ru = "yellow", "🟡 Жёлтый — можно начинать только с оговорками"
        verdict = "Можно с оговорками"
    else:
        light, ru = "green", "🟢 Зелёный — можно начинать"
        verdict = "Можно начинать"
    by_crit: dict[str, dict[str, int]] = {}
    for key, c in CRITERIA.items():
        fs = [f for f in findings if f.criterion == key and f.severity != "info"]
        if c.scope == "requirement":
            bad = len({f.req_ids[0] for f in fs if f.req_ids})
            by_crit[key] = {"violations": len(fs), "affected": bad, "total": len(reqs)}
        else:
            by_crit[key] = {"violations": len(fs), "affected": len(fs), "total": 0}
    return Score(rqs=rqs, q_req=round(q_req, 3), q_set=round(q_set, 3), light=light, light_ru=ru, verdict=verdict,
                 counts={s: counts[s] for s in SEVERITY_RANK}, by_criterion=by_crit,
                 per_req={k: round(100 * v, 0) for k, v in qs.items()})


def prioritise(findings: list[Finding], reqs: list[Requirement]) -> None:
    """priority = severity weight × (1 + number of requirements that depend on / are linked to the defective one)."""
    links: Counter[str] = Counter()
    for a, b, _s in candidate_pairs(reqs, limit=400):
        links[a.rid] += 1
        links[b.rid] += 1
    for f in findings:
        dep = max([links[r] for r in f.req_ids], default=0) if f.req_ids else 3
        f.priority = round(max(SEVERITY_WEIGHT[f.severity], 0.5) * (1 + min(dep, 12) / 4), 2)
