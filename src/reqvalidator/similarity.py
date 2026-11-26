"""Cheap lexical/numeric similarity used to pick candidate pairs (contradictions, dependencies)."""
from __future__ import annotations

import re
from itertools import combinations

from .document import normalize
from .models import Requirement

MAX_PAIRS = 36

_STOP = {"должен", "должна", "должны", "системa", "система", "клиент", "когда", "если", "этого", "также", "после", "через"}


def _stems(text: str) -> tuple[set[str], set[str]]:
    t = normalize(text)
    words = {w[:5] for w in re.findall(r"[a-zа-я]{4,}", t) if w not in _STOP}
    nums = set(re.findall(r"\d[\d\s]*\d|\d", t))
    nums = {n.replace(" ", "") for n in nums}
    return words, nums


def candidate_pairs(reqs: list[Requirement], limit: int = MAX_PAIRS) -> list[tuple[Requirement, Requirement, float]]:
    """Cheap lexical + numeric prefilter: don't compare everything with everything."""
    feats = {r.rid: _stems(r.text) for r in reqs if r.kind not in ("context",)}
    df: dict[str, int] = {}
    for w, _n in feats.values():
        for s in w:
            df[s] = df.get(s, 0) + 1
    scored: list[tuple[float, Requirement, Requirement]] = []
    for a, b in combinations([r for r in reqs if r.rid in feats], 2):
        wa, na = feats[a.rid]
        wb, nb = feats[b.rid]
        shared = wa & wb
        if len(shared) < 2 and not (na & nb):
            continue
        score = sum(1.0 / (1 + df[s] / 4) for s in shared) + 0.6 * len(na & nb)
        if a.doc_id and a.doc_id in b.text or b.doc_id and b.doc_id in a.text:
            score += 1.5
        if score >= 1.2:
            scored.append((score, a, b))
    scored.sort(key=lambda t: (-t[0], t[1].rid, t[2].rid))
    return [(a, b, s) for s, a, b in scored[:limit]]


