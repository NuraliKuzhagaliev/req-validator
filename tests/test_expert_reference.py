from __future__ import annotations

from pathlib import Path

import yaml

from reqvalidator.loaders import load_document

ROOT = Path(__file__).resolve().parents[1]


def test_expert_quotes_exist_in_document():
    doc = load_document(ROOT / "docs" / "requirements.md")
    items = yaml.safe_load((ROOT / "tests" / "fixtures" / "expert_reference.yaml").read_text(encoding="utf-8"))["items"]
    missing = [(i["id"], q) for i in items for q in i["quotes"] if not doc.find(q)]
    assert not missing, missing


def test_organizer_document_is_untouched():
    import hashlib
    h = hashlib.sha256((ROOT / "docs" / "requirements.md").read_bytes()).hexdigest()
    assert h == "8c2b35d617f1629bef0871ec058658b51b2dc093b75eadb3cb59487f4e7da6b5"
