from __future__ import annotations

from reqvalidator.document import normalize
from reqvalidator.loaders import load_document
from reqvalidator.models import Evidence, Finding
from reqvalidator.rules import run_all_rules
from reqvalidator.scoring import compute
from reqvalidator.segment import segment_deterministic
from reqvalidator.verify import verify_findings


def test_segmentation_ids_and_kinds(req_doc):
    doc = load_document(req_doc)
    seg = segment_deterministic(doc)
    ids = [r.doc_id for r in seg.requirements]
    assert ids[:3] == ["FR-1", "FR-2", "FR-3"]
    assert any(r.kind == "nonfunctional" for r in seg.requirements)
    assert [r.rid for r in seg.requirements] == [f"R-{i:03d}" for i in range(1, len(seg.requirements) + 1)]
    # coverage: every non-heading block is either a requirement block or listed as excluded
    covered = {r.block_idx for r in seg.requirements} | {b.idx for b, _ in seg.context}
    assert all(b.idx in covered for b in seg.blocks if b.kind not in ("heading",) and len(b.text) > 8)


def test_rules_find_expected_defects(req_doc):
    doc = load_document(req_doc)
    seg = segment_deterministic(doc)
    fs = run_all_rules(doc, seg)
    sources = {f.source for f in fs}
    assert "rule:WEAK_WORD" in sources            # "быстро", "и т.д."
    assert "rule:NFR_NO_CONDITIONS" in sources    # "в течение минуты" without percentile
    assert "rule:NO_VERSION" in sources
    assert all(e.verified for f in fs for e in f.evidence), "rule quotes must be verbatim in the source"


def test_verify_exact_fuzzy_and_dropped(req_doc):
    doc = load_document(req_doc)
    seg = segment_deterministic(doc)
    good = Finding(id="a", evidence=[Evidence(quote="Пользователь задаёт лимит перевода от 100 до 5 000 ₸")], source="llm:per_req")
    fuzzy = Finding(id="b", evidence=[Evidence(quote="Пользователь задает лимит перевода от 100 до 5000 ₸ включительно!")], source="llm:per_req")
    fake = Finding(id="c", evidence=[Evidence(quote="Система должна шифровать все данные алгоритмом AES-256")], source="llm:per_req")
    kept, st = verify_findings(doc, [good, fuzzy, fake], seg.requirements)
    assert [f.id for f in kept] == ["a", "b"]
    assert st.n_dropped == 1 and "AES" in st.dropped[0]["reason"]
    assert kept[0].evidence[0].location.startswith("раздел") or "строка" in kept[0].evidence[0].location


def test_normalize_handles_markdown_and_quotes():
    assert normalize("**Ф-1.** «Порог»  ёж") == normalize("ф-1. порог еж")


def test_scoring_traffic_light(req_doc):
    doc = load_document(req_doc)
    seg = segment_deterministic(doc)
    assert compute([], seg.requirements).light == "green"
    crit = Finding(id="x", severity="critical", req_ids=[seg.requirements[0].rid])
    assert compute([crit], seg.requirements).light == "red"
