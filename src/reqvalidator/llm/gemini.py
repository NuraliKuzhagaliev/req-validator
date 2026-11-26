"""Gemini (Google AI Studio, free tier) client: structured output, throttling, retries, fallback, cache."""
from __future__ import annotations

import json
import re
import sys
import time
from typing import TypeVar

from pydantic import BaseModel

from .. import PROMPT_VERSION
from .base import LLMAuthError, LLMError, Stats, structured_call
from .cache import ResponseCache

T = TypeVar("T", bound=BaseModel)


def is_modern(model: str) -> bool:
    """Gemini 3.5+/4 ignore (and will reject) sampling params; they use thinking_level instead."""
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", model)
    if not m:
        return True
    major, minor = int(m.group(1)), int(m.group(2) or 0)
    return (major, minor) >= (3, 5)


def flat_schema(schema: type[BaseModel]) -> dict:
    """JSON schema with $ref/$defs inlined and cosmetic keys stripped (maximally portable for Gemini)."""
    raw = schema.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node, in_properties: bool = False):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].rsplit("/", 1)[-1]])
            if in_properties:  # keys here are field NAMES (e.g. a field called "title"), never strip them
                return {k: walk(v) for k, v in node.items()}
            return {k: walk(v, in_properties=(k == "properties")) for k, v in node.items()
                    if k not in ("title", "default", "$defs")}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(raw)


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class GeminiClient:
    def __init__(self, api_key: str, model: str, fallback_model: str, rpm: float = 8,
                 cache: ResponseCache | None = None, thinking_level: str = "auto", verbose: bool = False,
                 max_requests: int = 0) -> None:
        from google import genai

        self._genai = genai
        from google.genai import types as _t
        self._client = genai.Client(api_key=api_key, http_options=_t.HttpOptions(timeout=180_000))  # ms
        self.primary_model = model
        self.fallback_model = fallback_model
        self.models = [model] + ([fallback_model] if fallback_model and fallback_model != model else [])
        self._active = 0
        self.min_interval = 60.0 / max(rpm, 0.5)
        self._last_call = 0.0
        self.cache = cache or ResponseCache(None, False)
        self.thinking_level = thinking_level
        self.verbose = verbose
        self.stats = Stats()
        self._no_extras: set[str] = set()  # models for which optional config was rejected
        self.max_requests = max_requests  # hard cap per run (protects paid keys); 0 = unlimited

    # ------------------------------------------------------------------ public
    def generate(self, *, system: str, user: str, schema: type[T], tag: str) -> T:
        schema_json = json.dumps(schema.model_json_schema(), sort_keys=True)
        key = self.cache.key(PROMPT_VERSION, self.primary_model, self.fallback_model, self.effective_thinking(tag),
                             system, user, schema.__name__, schema_json)
        hit = self.cache.get(key)
        if hit:
            try:
                from .base import parse_structured
                obj = parse_structured(hit["text"], schema)
                self.stats.cache_hits += 1
                self.stats.models_used.add(hit.get("model", "cache"))
                return obj
            except Exception:  # corrupt cache entry -> recompute
                pass
        obj, text, model = self._generate_uncached(system, user, schema, tag)
        self.cache.put(key, {"text": text, "model": model, "tag": tag})
        return obj

    # ------------------------------------------------------------------ internals
    def _generate_uncached(self, system: str, user: str, schema: type[T], tag: str) -> tuple[T, str, str]:
        while True:
            model = self.models[self._active]
            used: list[str] = []

            def raw(prompt: str, model: str = model, used: list[str] = used) -> str:
                used.append(model)
                return self._request(model, system, prompt, schema, tag)

            try:
                obj, text = structured_call(raw, user, schema, self.stats)
                self.stats.models_used.add(model)
                return obj, text, model
            except _ModelExhausted as e:
                if self._active + 1 < len(self.models):
                    self._active += 1
                    self.stats.fallbacks += 1
                    _log(f"[llm] модель {model} недоступна ({e}); переключаюсь на {self.models[self._active]}")
                    continue
                raise LLMError(f"Квота исчерпана на всех моделях ({', '.join(self.models)}): {e}. "
                               "Подождите (суточный лимит сбрасывается в полночь по тихоокеанскому времени), "
                               "снизьте GEMINI_RPM или повторите запуск — завершённые вызовы возьмутся из кэша.") from e

    # thinking depth per stage when thinking_level == "auto": shallow where the task is mechanical,
    # deep where cross-checking is needed (measured: contradictions are missed at "medium")
    STAGE_THINKING = {"segment": "low", "per_req": "medium", "critic": "medium", "set": "high", "contradictions": "high"}

    def effective_thinking(self, tag: str) -> str:
        return self.STAGE_THINKING.get(tag, "medium") if self.thinking_level == "auto" else self.thinking_level

    def _config(self, model: str, schema: type[BaseModel], minimal: bool, tag: str = ""):
        from google.genai import types

        kwargs: dict = dict(response_mime_type="application/json", response_json_schema=flat_schema(schema),
                            max_output_tokens=32768)
        if not minimal:
            if is_modern(model):
                level = self.effective_thinking(tag)
                if level and level != "default":
                    kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=level)
            else:
                kwargs.update(temperature=0.0, seed=7)
        return kwargs

    def _throttle(self) -> None:
        wait = self._last_call + self.min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.time()

    def _request(self, model: str, system: str, prompt: str, schema: type[BaseModel], tag: str) -> str:
        from google.genai import errors, types

        minimal = model in self._no_extras
        delay = 4.0
        empties = 0
        server_errs = 0
        for attempt in range(1, 8):
            if self.max_requests and self.stats.requests >= self.max_requests:
                raise LLMError(f"Достигнут лимит запросов на прогон (--max-requests {self.max_requests}); "
                               "повторный запуск продолжит с кэша.")
            self._throttle()
            try:
                self.stats.requests += 1
                cfg = types.GenerateContentConfig(system_instruction=system, **self._config(model, schema, minimal, tag))
                t0 = time.time()
                resp = self._client.models.generate_content(model=model, contents=prompt, config=cfg)
                um = getattr(resp, "usage_metadata", None)
                if um:
                    self.stats.input_tokens += getattr(um, "prompt_token_count", 0) or 0
                    self.stats.output_tokens += (getattr(um, "candidates_token_count", 0) or 0) + \
                        (getattr(um, "thoughts_token_count", 0) or 0)
                if self.verbose:
                    _log(f"[llm] {tag} via {model}: {time.time() - t0:.1f}s")
                text = resp.text
                if not text:
                    empties += 1
                    if empties > 1:
                        raise LLMError("Модель дважды вернула пустой ответ (возможно, сработал фильтр безопасности).")
                    raise _Retry("пустой ответ модели (возможно, сработал фильтр безопасности)")
                return text
            except errors.APIError as e:
                code = getattr(e, "code", 0) or 0
                msg = str(e)
                if code in (401, 403) or "API key" in msg and code == 400:
                    raise LLMAuthError("Ключ Gemini отклонён (проверьте GEMINI_API_KEY в .env и доступность модели "
                                   f"{model} для вашего ключа): {msg[:200]}") from e
                if code == 404:
                    raise _ModelExhausted(f"модель {model} не найдена") from e
                if code == 429:
                    low = msg.lower()
                    if "perday" in low.replace(" ", "").replace("_", "") or "per day" in low or "limit: 0" in low:
                        raise _ModelExhausted("суточная квота исчерпана или модель недоступна на free-tier") from e
                    m = re.search(r"retry(?:Delay)?\D{0,12}(\d+(?:\.\d+)?)\s*s", msg, re.I)
                    wait = min(float(m.group(1)) + 1 if m else delay, 90)
                    self.stats.retries += 1
                    _log(f"[llm] 429 (лимит запросов в минуту); жду {wait:.0f} с (попытка {attempt}/7)")
                    time.sleep(wait)
                    delay = min(delay * 2, 60)
                    continue
                if code == 400 and not minimal:
                    minimal = True
                    self._no_extras.add(model)
                    self.stats.retries += 1
                    _log(f"[llm] 400 при расширенных параметрах ({msg[:120]}); повторяю с минимальной конфигурацией")
                    continue
                if code >= 500 or code in (408, 409):
                    server_errs += 1
                    if server_errs >= 2:  # model is overloaded/unavailable right now: don't burn minutes, switch model
                        raise _ModelExhausted(f"{model}: повторные ошибки сервера {code}") from e
                    self.stats.retries += 1
                    _log(f"[llm] {code} сервер; повтор через {delay:.0f} с")
                    time.sleep(delay)
                    delay = min(delay * 2, 60)
                    continue
                raise LLMError(f"Ошибка Gemini API {code}: {msg[:300]}") from e
            except _Retry as e:
                self.stats.retries += 1
                _log(f"[llm] {e}; повтор")
                time.sleep(delay)
                delay = min(delay * 2, 60)
            except LLMError:
                raise
            except Exception as e:  # httpx/network errors surface from the SDK with their own types
                self.stats.retries += 1
                _log(f"[llm] сеть/транспорт ({type(e).__name__}); повтор через {delay:.0f} с")
                time.sleep(delay)
                delay = min(delay * 2, 60)
        raise _ModelExhausted(f"{model}: исчерпаны попытки")


class _Retry(Exception):
    pass


class _ModelExhausted(Exception):
    pass
