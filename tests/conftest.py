from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from reqvalidator.llm.base import Stats  # noqa: E402


class FakeLLM:
    """Scripted LLM: `script(schema_name, user) -> pydantic instance` (or None for an empty result)."""

    primary_model = "fake-model"
    fallback_model = "fake-fallback"

    def __init__(self, script):
        self.script = script
        self.stats = Stats()
        self.calls: list[tuple[str, str, str]] = []

    def generate(self, *, system, user, schema, tag):
        self.stats.requests += 1
        self.stats.models_used.add(self.primary_model)
        self.calls.append((tag, system, user))
        res = self.script(schema.__name__, user)
        return res if res is not None else schema.model_validate({k: [] for k in _list_fields(schema)})


def _list_fields(schema):
    return [n for n, f in schema.model_fields.items() if "list" in str(f.annotation)]


@pytest.fixture
def req_doc():
    return ROOT / "tests" / "fixtures" / "sample_ru.md"
