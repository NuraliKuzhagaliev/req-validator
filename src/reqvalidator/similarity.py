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


_MEMO: dict[tuple, list] = {}


def candidate_pairs(reqs: list[Requirement], limit: int = MAX_PAIRS) -> list[tuple[Requirement, Requirement, float]]:
    """Lexical + numeric prefilter via an inverted index (no all-pairs scan); memoised per requirement set."""
    memo_key = (tuple((r.rid, hash(r.text)) for r in reqs), limit)
    if memo_key in _MEMO:
        return _MEMO[memo_key]
    usable = [r for r in reqs if r.kind != "context"]
    feats = {r.rid: _stems(r.text) for r in usable}
    by_rid = {r.rid: r for r in usable}
    df: dict[str, int] = {}
    index: dict[str, list[str]] = {}
    for rid, (w, nums) in feats.items():
        for t in w | {"#" + n for n in nums}:
            df[t] = df.get(t, 0) + 1
            index.setdefault(t, []).append(rid)
    cap = max(25, len(usable) // 4)  # ultra-common tokens carry no signal and explode pair counts
    pair_shared: dict[tuple[str, str], list[str]] = {}
    for t, rids in index.items():
        if len(rids) > cap:
            continue
        for x, y in combinations(rids, 2):
            pair_shared.setdefault((x, y), []).append(t)
    scored: list[tuple[float, str, str]] = []
    for (x, y), toks in pair_shared.items():
        words = [t for t in toks if not t.startswith("#")]
        nums = [t for t in toks if t.startswith("#")]
        if len(words) < 2 and not nums:
            continue
        score = sum(1.0 / (1 + df[t] / 4) for t in words) + 0.6 * len(nums)
        a, b = by_rid[x], by_rid[y]
        if a.doc_id and a.doc_id in b.text or b.doc_id and b.doc_id in a.text:
            score += 1.5
        if score >= 1.2:
            scored.append((score, x, y))
    scored.sort(key=lambda t: (-t[0], t[1], t[2]))
    out = [(by_rid[x], by_rid[y], sc) for sc, x, y in scored[:limit]]
    _MEMO[memo_key] = out
    return out
