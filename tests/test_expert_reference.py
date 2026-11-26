from __future__ import annotations

import hashlib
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
    crlf, lf = bytes([13, 10]), bytes([10])
    raw = (ROOT / "docs" / "requirements.md").read_bytes().replace(crlf, lf)  # upstream blob is LF
    assert hashlib.sha256(raw).hexdigest() == "e7dae55e5453a250d93e335f5ff9c7f775f4457ccddd333f4a67e47b20d74381"
