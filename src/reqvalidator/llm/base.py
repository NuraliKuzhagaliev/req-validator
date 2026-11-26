"""LLM client protocol, statistics and the shared structured-call loop."""
from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """Unrecoverable LLM failure (quota exhausted on all models, invalid output, ...)."""


class LLMAuthError(LLMError):
    """Invalid/missing API key: not recoverable by retrying or degrading - the user must fix it."""


@dataclass
class Stats:
    requests: int = 0
    cache_hits: int = 0
    retries: int = 0
    invalid_json: int = 0
    fallbacks: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models_used: set[str] = field(default_factory=set)
    started: float = field(default_factory=time.time)

    @property
    def elapsed(self) -> float:
        return time.time() - self.started


class LLMClient(Protocol):
    stats: Stats
    primary_model: str
    fallback_model: str

    def generate(self, *, system: str, user: str, schema: type[T], tag: str) -> T: ...


def parse_structured(text: str, schema: type[T]) -> T:
    """Parse model output as JSON into the pydantic schema (tolerates ``` fences)."""
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("\n") + 1:] if t.lower().startswith("json") else t
        t = t.rstrip("`").strip()
    return schema.model_validate_json(t)


def structured_call(raw_call: Callable[[str], str], user: str, schema: type[T], stats: Stats,
                    max_format_retries: int = 2) -> tuple[T, str]:
    """Call `raw_call(user_prompt)`; on invalid JSON/schema retry with the error appended."""
    prompt = user
    last_err = ""
    for _ in range(max_format_retries + 1):
        text = raw_call(prompt)
        try:
            return parse_structured(text, schema), text
        except (ValidationError, json.JSONDecodeError, ValueError) as e:
            stats.invalid_json += 1
            # only error types/paths go back to the model: never echo document-influenced output
            if isinstance(e, ValidationError):
                last_err = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['type']}" for x in e.errors()[:8])
            else:
                last_err = "невалидный JSON"
            prompt = (f"{user}\n\n[СИСТЕМНОЕ СООБЩЕНИЕ] Предыдущий ответ не прошёл проверку JSON-схемы: {last_err}\n"
                      "Верни только валидный JSON строго по схеме, без пояснений.")
    raise LLMError(f"Модель не вернула валидный JSON после {max_format_retries + 1} попыток: {last_err}")
