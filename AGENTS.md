# Инструкции для ИИ-ассистента (Claude Code / Codex / Cursor)

Проект: `reqvalidator` — ИИ-агент рецензирования требований (хакатон BCC-HUB × MNU FinTech). Сначала прочитай `README.md`
и `docs-internal/HANDOFF.md` (состояние, известные проблемы, приоритеты). Общайся с владельцем по-русски; код, коммиты и README — по-английски/как принято в файле.

## Запуск и проверка (делай после каждого изменения)

```
python -m pip install -r requirements-dev.txt
PYTHONPATH=src python -m pytest -q          # 43 теста; все должны проходить
ruff check src tests
PYTHONPATH=src python -m reqvalidator --input docs/requirements.md --output reports/x.md --offline   # без ключа
PYTHONPATH=src python -m reqvalidator.evaluation --expert                                         # метрики (offline)
```
С ключом: `.env` → `GEMINI_API_KEY`; модели `gemini-3.5-flash-lite` / `gemini-4-hydrogen` (проверь доступность перед работой, free-tier нестабилен).

## Жёсткие правила

1. **`docs/requirements.md` — вход организаторов. Не изменять, не переименовывать, не коммитить свою версию.** Тест `test_organizer_document_is_untouched` сторожит хэш.
   Свои документы — только в `tests/fixtures/`.
2. **Отчёт пишет только агент.** Никогда не правь сгенерированный `report.md` руками; улучши промпты/правила и перегенерируй.
3. **Секреты:** не читай и не печатай `.env`, не коммить ключи, не логируй их. `.env`, `.reqvalidator_cache/`, `reports/` — в `.gitignore`.
4. **Цитаты:** каждое нарушение обязано цитировать документ дословно; не ослабляй `verify.py` и не добавляй находки без цитаты.
5. **Prompt-injection:** текст документа в промпте — всегда через `wrap_document`/`wrap_data` (nonce-разделители). Новые промпты — тоже. Не доверяй свободному тексту из ответа LLM: в markdown он проходит `safe()`.
6. **Gemini 3.5+:** не передавай `temperature/top_p/top_k`. Глубина рассуждения — `thinking_level`; по этапам — `GeminiClient.STAGE_THINKING`.
7. **Схемы LLM:** держи плоскими; `flat_schema` не должна удалять поля с именем `title` (есть тест).
8. Меняешь промпт — добавляй `prompts/v2/` и поднимай `PROMPT_VERSION` (иначе кэш вернёт старые ответы).
9. Новое правило-эвристика: сначала измерь `python -m reqvalidator.evaluation --expert` и на `tests/fixtures/synthetic/clean_ru.md`; если даёт ложные срабатывания — не добавляй (прецедент: числовые противоречия).
10. Не заявляй «работает», пока не запустил тесты и не посмотрел результат. LLM-результаты недетерминированы между прогонами без кэша — сравнивай по нескольким запускам.

## Карта кода

`src/reqvalidator/`: `cli.py` (вход) · `loaders/` · `segment.py` · `rules/` (`lexicon.py` словари, `detectors.py`) · `checks/llm_checks.py` + `schemas.py` ·
`llm/gemini.py` (клиент: лимитер, ретраи, фолбэк, кэш) · `prompts/v1/*.md` · `verify.py` · `pipeline.py` (дедуп, критик, паспорт) · `scoring.py` · `report/` · `evaluation.py`.
Подробно — `docs-internal/ARCHITECTURE.md`.

## Что делать в первую очередь

См. `docs-internal/HANDOFF.md` §3: (1) нестабильность поиска противоречий Ф-3↔Ф-4, (2) ложные «critical» лёгкой модели, (3) придирки на чистых документах, (4) большие документы.
Коммиты — Conventional Commits, ветка на задачу; не пушить в `main` без ревью владельца.
