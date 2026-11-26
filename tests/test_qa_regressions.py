"""Regression tests for defects found by the independent QA review."""
from __future__ import annotations

from conftest import FakeLLM

from reqvalidator.checks import schemas as S
from reqvalidator.loaders import load_document
from reqvalidator.models import Evidence, Finding
from reqvalidator.pipeline import dedupe, run_pipeline
from reqvalidator.report.markdown import build_markdown
from reqvalidator.segment import segment_deterministic


def _doc(tmp_path, text, name="d.md"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return load_document(p)


def test_empty_requirement_set_is_not_green(tmp_path):
    res = run_pipeline(_doc(tmp_path, "# A\n## B\n## C\n"), None)
    assert res.score.light == "none" and "Не оценено" in res.score.verdict
    assert "оценить документ невозможно" in build_markdown(res)


def test_short_title_does_not_drop_rule_findings(tmp_path):
    res = run_pipeline(_doc(tmp_path, "# ТЗ\n## Функциональные требования\n* **FR-1.** Система должна быстро работать.\n"), None)
    assert res.passport["unverified_dropped"] == 0
    assert any(f.source == "rule:NO_VERSION" for f in res.findings)


def test_dedupe_keeps_distinct_findings():
    def f(title, r, quote, source="llm:per_req", dt="ambiguity", crit="unambiguous"):
        return Finding(title=title, req_ids=r, criterion=crit, defect_type=dt, source=source, severity="major",
                       evidence=[Evidence(quote=quote)])

    a = f("Нет метрики А", ["R-001"], "система должна быстро работать")
    b = f("Другая проблема Б совсем", ["R-001"], "система должна быстро работать")
    assert len(dedupe([a, b])) == 2
    c1 = f("Противоречие 1", ["R-008", "R-009"], "лимит 100 000", dt="contradiction", crit="set_consistent")
    c2 = f("Противоречие 2", ["R-008", "R-010"], "лимит 100 000", dt="contradiction", crit="set_consistent")
    assert len(dedupe([c1, c2])) == 2
    assert [x.title for x in dedupe([a, b])] == [x.title for x in dedupe([b, a])]  # order-independent


def test_unverified_llm_quote_does_not_absorb_rule_finding(req_doc):
    def script(schema, user):
        if schema == "PerReqResult":
            return S.PerReqResult(verdicts=[S.ReqVerdict(rid="R-002", violations=[S.Violation(
                criterion="ambiguity" if False else "unambiguous", severity="critical", title="Выдумка",
                quote="быстро обрабатывать и т.д. вообще никогда", explanation="x", suggestion="y")])])
        return None

    res = run_pipeline(load_document(req_doc), FakeLLM(script), critic=False)
    assert any(f.source == "rule:WEAK_WORD" for f in res.findings)
    assert not any(f.title == "Выдумка" for f in res.findings)


def test_invented_requirement_ids_are_removed_and_wrong_requirement_quote_dropped(req_doc):
    def script(schema, user):
        if schema == "PerReqResult":  # quote belongs to FR-3 but is attached to R-002
            return S.PerReqResult(verdicts=[S.ReqVerdict(rid="R-002", violations=[S.Violation(
                criterion="complete", severity="major", title="Чужая цитата",
                quote="Лимит перевода составляет 10 000 ₸ в сутки", explanation="x", suggestion="y")])])
        if schema == "SetResult":
            return S.SetResult(issues=[S.SetIssue(criterion="traceable", severity="minor", title="t", req_ids=["R-999"],
                                                  quote="Система переводов", explanation="e", suggestion="s")])
        return None

    res = run_pipeline(load_document(req_doc), FakeLLM(script), critic=False)
    assert not any(f.title == "Чужая цитата" for f in res.findings)
    assert not any("R-999" in f.req_ids for f in res.findings)


def test_ids_from_table_first_cell_and_header_without_separator(tmp_path):
    seg = segment_deterministic(_doc(tmp_path, "## Требования\n| ID | Требование |\n| FR-1 | Система должна работать. |\n| FR-2 | Система должна считать. |\n"))
    assert [r.doc_id for r in seg.requirements] == ["FR-1", "FR-2"]


def test_txt_headings_are_not_requirements_and_pdf_lines_are_per_page(tmp_path):
    seg = segment_deterministic(_doc(tmp_path, "1. Функциональные требования\nREQ-1 Система должна считать суммы.\n", "a.txt"))
    assert all("Функциональные требования" not in r.text for r in seg.requirements)
    import pymupdf
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "REQ-1 The system shall log.", fontsize=11)
    pg = pdf.new_page()
    pg.insert_text((72, 72), "REQ-2 The system shall audit.", fontsize=11)
    pdf.save(tmp_path / "p.pdf")
    doc = load_document(tmp_path / "p.pdf")
    hit = doc.find("shall audit")
    assert "стр. 2, строка 1" in doc.location(*hit)


def test_utf16_and_binary_text(tmp_path):
    p = tmp_path / "u.txt"
    p.write_bytes("REQ-1 Система должна считать.".encode("utf-16"))
    assert "Система должна считать" in load_document(p).lines[0].text


def test_cache_key_depends_on_model(tmp_path):
    import json
    from types import SimpleNamespace

    from pydantic import BaseModel

    from reqvalidator.llm.cache import ResponseCache
    from reqvalidator.llm.gemini import GeminiClient

    class Out(BaseModel):
        x: list[str]

    def mk(model):
        c = GeminiClient("k", model, "fb", rpm=1000, cache=ResponseCache(tmp_path))
        c._client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: SimpleNamespace(
            text=json.dumps({"x": [model]}), usage_metadata=None)))
        return c

    assert mk("m1").generate(system="s", user="u", schema=Out, tag="t").x == ["m1"]
    assert mk("m2").generate(system="s", user="u", schema=Out, tag="t").x == ["m2"]


def test_network_errors_become_llm_errors(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import pytest
    from pydantic import BaseModel

    from reqvalidator.llm.base import LLMError
    from reqvalidator.llm.gemini import GeminiClient

    class Out(BaseModel):
        x: list[str] = []

    monkeypatch.setattr("time.sleep", lambda s: None)

    class BoomError(Exception):
        pass

    c = GeminiClient("k", "m1", "", rpm=1000)

    def boom(**kw):
        raise BoomError("connect")

    c._client = SimpleNamespace(models=SimpleNamespace(generate_content=boom))
    with pytest.raises(LLMError):
        c.generate(system="s", user="u", schema=Out, tag="t")


def test_lowercase_example_values_are_not_dangling_requirement_refs(tmp_path):
    res = run_pipeline(_doc(tmp_path, "# Doc\n## Функциональные требования\n* **FR-1.** Система должна принимать cardId=demo-42 и ссылаться на FR-9.\n"), None)
    titles = [f.title for f in res.findings if f.source == "rule:DANGLING_REF"]
    assert any("FR-9" in t for t in titles) and not any("demo-42" in t for t in titles)
