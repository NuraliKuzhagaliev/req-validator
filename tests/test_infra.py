from __future__ import annotations

import json

import pytest
from pydantic import BaseModel

from reqvalidator.cli import main
from reqvalidator.llm.base import LLMError, Stats, structured_call
from reqvalidator.llm.cache import ResponseCache
from reqvalidator.llm.gemini import is_modern
from reqvalidator.loaders import LoadError, load_document


class Out(BaseModel):
    x: int


def test_structured_call_retries_invalid_json():
    replies = iter(["not json", '```json\n{"x": 3}\n```'])
    st = Stats()
    obj, _ = structured_call(lambda p: next(replies), "u", Out, st)
    assert obj.x == 3 and st.invalid_json == 1


def test_structured_call_gives_up():
    with pytest.raises(LLMError):
        structured_call(lambda p: "nope", "u", Out, Stats(), max_format_retries=1)


def test_cache_roundtrip(tmp_path):
    c = ResponseCache(tmp_path)
    k = c.key("a", "b")
    assert c.get(k) is None
    c.put(k, {"text": json.dumps({"x": 1}), "model": "m"})
    assert c.get(k)["model"] == "m"
    assert ResponseCache(tmp_path, enabled=False).get(k) is None


def test_model_profiles():
    assert is_modern("gemini-3.8-flash") and is_modern("gemini-3.5-flash-lite") and is_modern("gemini-4-hydrogen")
    assert not is_modern("gemini-2.5-flash") and not is_modern("gemini-3.1-flash-lite")


def test_loaders(tmp_path):
    import docx
    import pymupdf as fitz

    d = docx.Document()
    d.add_heading("Spec", 1)
    d.add_paragraph("The system shall respond within 2 seconds.")
    d.save(tmp_path / "a.docx")
    assert any("respond within" in ln.text for ln in load_document(tmp_path / "a.docx").lines)

    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "1 Introduction", fontsize=12)
    page.insert_text((72, 100), "The system shall do things quickly.", fontsize=11)
    pdf.new_page().insert_text((72, 72), "REQ-2 The system shall log errors.", fontsize=11)
    pdf.save(tmp_path / "a.pdf")
    doc = load_document(tmp_path / "a.pdf")
    assert {ln.page for ln in doc.lines} == {1, 2}
    hit = doc.find("shall log errors")
    assert hit and "стр. 2" in doc.location(*hit)

    (tmp_path / "a.txt").write_text("1.1 Scope\nThe system shall work.", encoding="utf-8")
    assert load_document(tmp_path / "a.txt").sections
    with pytest.raises(LoadError):
        load_document(tmp_path / "missing.md")
    (tmp_path / "x.xyz").write_text("a")
    with pytest.raises(LoadError):
        load_document(tmp_path / "x.xyz")


def test_cli_offline_and_errors(tmp_path, req_doc, monkeypatch, capsys):
    out = tmp_path / "r" / "report.md"
    assert main(["-i", str(req_doc), "-o", str(out), "--offline"]) == 0
    txt = out.read_text(encoding="utf-8")
    assert "Паспорт запуска" in txt and "offline" in txt
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("reqvalidator.cli._load_env", lambda: None)
    assert main(["-i", str(req_doc), "-o", str(out)]) == 3
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    assert main(["-i", str(tmp_path / "none.md"), "-o", str(out), "--offline"]) == 2
    assert main(["-i", str(req_doc), "-o", str(out), "--dry-run"]) == 0
