"""GeminiClient behaviour with a faked google-genai transport (no network, no key)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from google.genai import errors
from pydantic import BaseModel

from reqvalidator.llm.base import LLMAuthError, LLMError
from reqvalidator.llm.cache import ResponseCache
from reqvalidator.llm.gemini import GeminiClient, flat_schema


class Out(BaseModel):
    items: list[str]


def _resp(payload: dict):
    return SimpleNamespace(text=json.dumps(payload), usage_metadata=SimpleNamespace(
        prompt_token_count=10, candidates_token_count=5, thoughts_token_count=0))


def _client(script, tmp_path, monkeypatch, **kw):
    monkeypatch.setattr("time.sleep", lambda s: None)
    c = GeminiClient("fake-key", "model-a", "model-b", rpm=1000, cache=ResponseCache(tmp_path), **kw)
    calls = []

    def generate_content(model, contents, config):
        calls.append(model)
        return script(model, len(calls))

    c._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return c, calls


def test_success_cache_and_stats(tmp_path, monkeypatch):
    c, calls = _client(lambda m, n: _resp({"items": ["a"]}), tmp_path, monkeypatch)
    assert c.generate(system="s", user="u", schema=Out, tag="t").items == ["a"]
    assert c.generate(system="s", user="u", schema=Out, tag="t").items == ["a"]  # served from cache
    assert len(calls) == 1 and c.stats.requests == 1 and c.stats.cache_hits == 1
    assert c.stats.input_tokens == 10 and c.stats.output_tokens == 5


def test_rate_limit_retry_then_ok(tmp_path, monkeypatch):
    def script(m, n):
        if n == 1:
            raise errors.ClientError(429, {"error": {"message": "Resource exhausted. Please retry in 2s.", "status": "RESOURCE_EXHAUSTED"}})
        return _resp({"items": ["ok"]})

    c, calls = _client(script, tmp_path, monkeypatch)
    assert c.generate(system="s", user="u", schema=Out, tag="t").items == ["ok"]
    assert c.stats.retries == 1 and calls == ["model-a", "model-a"]


def test_daily_quota_switches_to_fallback(tmp_path, monkeypatch):
    def script(m, n):
        if m == "model-a":
            raise errors.ClientError(429, {"error": {"message": "Quota exceeded for metric GenerateRequestsPerDayPerProject", "status": "RESOURCE_EXHAUSTED"}})
        return _resp({"items": ["fb"]})

    c, calls = _client(script, tmp_path, monkeypatch)
    assert c.generate(system="s", user="u", schema=Out, tag="t").items == ["fb"]
    assert c.stats.fallbacks == 1 and "model-b" in c.stats.models_used


def test_all_models_exhausted(tmp_path, monkeypatch):
    def script(m, n):
        raise errors.ClientError(429, {"error": {"message": "per day quota", "status": "RESOURCE_EXHAUSTED"}})

    c, _ = _client(script, tmp_path, monkeypatch)
    with pytest.raises(LLMError, match="Квота исчерпана"):
        c.generate(system="s", user="u", schema=Out, tag="t")


def test_bad_key_is_fatal(tmp_path, monkeypatch):
    def script(m, n):
        raise errors.ClientError(403, {"error": {"message": "API key not valid", "status": "PERMISSION_DENIED"}})

    c, _ = _client(script, tmp_path, monkeypatch)
    with pytest.raises(LLMAuthError):
        c.generate(system="s", user="u", schema=Out, tag="t")


def test_invalid_config_falls_back_to_minimal(tmp_path, monkeypatch):
    def script(m, n):
        if n == 1:
            raise errors.ClientError(400, {"error": {"message": "thinking_level not supported", "status": "INVALID_ARGUMENT"}})
        return _resp({"items": ["min"]})

    c, calls = _client(script, tmp_path, monkeypatch)
    assert c.generate(system="s", user="u", schema=Out, tag="t").items == ["min"]
    assert "model-a" in c._no_extras


def test_invalid_json_is_retried_with_feedback(tmp_path, monkeypatch):
    seen = []

    def script(m, n):
        seen.append(n)
        return SimpleNamespace(text="oops" if n == 1 else json.dumps({"items": []}), usage_metadata=None)

    c, _ = _client(script, tmp_path, monkeypatch)
    assert c.generate(system="s", user="u", schema=Out, tag="t").items == []
    assert c.stats.invalid_json == 1


def test_thinking_depth_is_per_stage_in_auto_mode(tmp_path, monkeypatch):
    c, _ = _client(lambda m, n: _resp({"items": []}), tmp_path, monkeypatch, thinking_level="auto")
    assert c.effective_thinking("contradictions") == "high" and c.effective_thinking("segment") == "low"
    fixed, _ = _client(lambda m, n: _resp({"items": []}), tmp_path, monkeypatch, thinking_level="medium")
    assert fixed.effective_thinking("contradictions") == "medium"


def test_flat_schema_has_no_refs():
    from reqvalidator.checks.schemas import SetResult

    assert "$ref" not in json.dumps(flat_schema(SetResult)) and "$defs" not in json.dumps(flat_schema(SetResult))


def test_flat_schema_keeps_fields_named_title_and_required():
    from reqvalidator.checks.schemas import PerReqResult

    fl = flat_schema(PerReqResult)
    viol = fl["properties"]["verdicts"]["items"]["properties"]["violations"]["items"]
    assert "title" in viol["properties"] and "title" in viol["required"]
    assert all(r in viol["properties"] for r in viol["required"])
