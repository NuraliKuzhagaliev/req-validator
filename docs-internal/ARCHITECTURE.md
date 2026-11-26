# Архитектура

```
src/reqvalidator/
  cli.py              argparse, .env, оценка запросов, коды выхода
  loaders/            pdf (страницы), text/md, docx -> Document(lines[no,page,section])
  document.py         нормализация текста, поиск цитаты (exact/fuzzy) -> строка/страница/раздел
  segment.py          блоки (заголовок/пункт/абзац/строка таблицы/код) -> требования; покрытие
  rules/              lexicon.py (RU+EN словари, чек-лист предметной области), detectors.py
  similarity.py       отбор пар-кандидатов (основы слов, числа, ссылки на ID)
  checks/             schemas.py (pydantic), llm_checks.py (5 LLM-этапов)
  llm/                base.py (Stats, structured_call), gemini.py (клиент), cache.py
  prompts/v1/*.md     версионируемые промпты; prompts/__init__.py — оборачивание данных
  verify.py           проверка цитат, отбрасывание
  scoring.py          RQS, светофор, приоритеты
  pipeline.py         оркестрация, дедупликация, критик, паспорт
  report/             markdown.py (основной), html.py, __init__ (json)
  evaluation.py       P/R/F1 на синтетике, охват экспертного эталона
```

Поток данных: `Document` → `Segmentation(blocks, requirements, context)` → `list[Finding]` (правила + LLM) → дедупликация →
`verify_findings` → критик → сортировка и стабильные `V-NNN` → `Score` → отчёт.

Инварианты:
- Любая LLM-находка имеет `Evidence.quote`; без подтверждения в тексте документа находка не попадает в отчёт.
- Сбой LLM-этапа (кроме неверного ключа) не прекращает прогон: этап пропускается, предупреждение — в отчёте, режим помечается «частично деградировал».
- Нумерация `R-NNN` — по порядку в документе, `V-NNN` — по (серьёзность, область, позиция требования, критерий, заголовок).
- Текст документа в промптах всегда внутри `<<<LABEL nonce>>> … <<<END_LABEL nonce>>>`; `<<<`/`>>>` в самом тексте заменяются.
- Кэш LLM: ключ = sha256(версия промптов, system, user, схема); запись атомарна (tmp → replace).
