"""Command line interface: python -m reqvalidator --input <requirements> --output <report>."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import PROMPT_VERSION, __version__
from .loaders import LoadError, load_document

DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_FALLBACK = "gemini-4-hydrogen"

NO_KEY_HELP = """\
Не найден ключ GEMINI_API_KEY.

Что сделать (2 минуты, бесплатно):
  1. Откройте https://aistudio.google.com/apikey и нажмите «Create API key».
  2. Скопируйте файл .env.example в .env и вставьте ключ:  GEMINI_API_KEY=<ваш ключ>
     (или задайте переменную окружения GEMINI_API_KEY).
  3. Запустите команду ещё раз.

Без ключа можно запустить ограниченную проверку правилами:  --offline
Посмотреть план запросов без вызовов модели:                --dry-run
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="reqvalidator",
        description="ИИ-агент статической проверки документа требований (ISO/IEC/IEEE 29148, IEEE 830). "
                    "Читает документ и записывает отчёт на русском языке.")
    p.add_argument("--input", "-i", required=True, help="путь к документу требований (.pdf, .md, .docx, .txt)")
    p.add_argument("--output", "-o", required=True, help="путь к файлу отчёта (например, reports/report.md)")
    p.add_argument("--format", "-f", choices=["md", "html", "json", "all"], default="md",
                   help="формат отчёта (по умолчанию md; all = md + html + json рядом)")
    p.add_argument("--model", help=f"основная модель (по умолчанию $GEMINI_MODEL или {DEFAULT_MODEL})")
    p.add_argument("--fallback-model", help=f"резервная модель (по умолчанию $GEMINI_FALLBACK_MODEL или {DEFAULT_FALLBACK})")
    p.add_argument("--offline", action="store_true", help="без LLM: только детерминированные проверки (ключ не нужен)")
    p.add_argument("--dry-run", action="store_true", help="показать разбор документа и оценку числа запросов, не вызывая модель")
    p.add_argument("--no-cache", action="store_true", help="не использовать кэш ответов LLM")
    p.add_argument("--no-critic", action="store_true", help="пропустить проход критика (экономит 1–3 запроса)")
    p.add_argument("--interactive-clarification", action="store_true",
                   help="задать до 5 вопросов заказчику и записать ответы в отчёт")
    p.add_argument("--cache-dir", default=None, help="каталог кэша (по умолчанию .reqvalidator_cache рядом с запуском)")
    p.add_argument("--rpm", type=float, default=None, help="лимит запросов в минуту на стороне клиента (по умолчанию $GEMINI_RPM или 8)")
    p.add_argument("--thinking", default=None, help="thinking_level для моделей Gemini 3.5+ (auto = по этапам; либо low|medium|high|default для всех)")
    p.add_argument("--max-requests", type=int, default=None,
                   help="жёсткий лимит запросов к LLM на прогон (по умолчанию 80; 0 = без лимита)")
    p.add_argument("--verbose", "-v", action="store_true")
    p.add_argument("--version", action="version", version=f"reqvalidator {__version__} (prompts {PROMPT_VERSION})")
    return p


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(Path.cwd() / ".env")
        load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    except ImportError:  # pragma: no cover
        pass


def _ask_clarifications(result, say) -> None:
    from .models import ClarificationAnswer

    candidates = []
    seen: set[str] = set()
    for finding in sorted(result.findings, key=lambda f: (-f.priority, f.id)):
        if finding.scope != "set" or finding.criterion != "set_complete":
            continue
        prefix, sep, question = finding.suggestion.partition(":")
        if not sep or prefix.strip().casefold() != "вопрос заказчику":
            continue
        question = question.strip()
        key = question.casefold()
        if question and key not in seen:
            candidates.append((finding, question))
            seen.add(key)
        if len(candidates) == 5:
            break

    if not candidates:
        say("Агент не сформировал вопросов для уточнения.")
        return

    say("\nУточнения заказчику (до 5 вопросов). Ответы попадут в отчёт, но не изменят исходную оценку автоматически. "
        "Не вводите секретные или персональные данные.")
    for index, (finding, question) in enumerate(candidates, 1):
        say(f"\nВопрос {index}/{len(candidates)} · {finding.id}: {question}")
        try:
            answer = input("Ответ (Enter — пропустить): ").strip()
        except EOFError:
            say("Ввод завершён; оставшиеся вопросы останутся без ответа в отчёте.")
            break
        if answer:
            result.clarifications.append(ClarificationAnswer(
                finding_id=finding.id, question=question, answer=answer[:2000]
            ))
    if result.clarifications:
        say(f"Зафиксировано ответов: {len(result.clarifications)}. "
            "Внесите согласованные решения в исходное ТЗ и повторите анализ, чтобы пересчитать оценку.")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    _load_env()

    if args.interactive_clarification and not sys.stdin.isatty():
        print("Ошибка: --interactive-clarification требует интерактивный терминал.", file=sys.stderr)
        return 2

    def say(msg: str) -> None:
        print(msg, flush=True)

    out_path = Path(args.output)
    targets = [out_path] + ([out_path.with_suffix(".html"), out_path.with_suffix(".json")] if args.format == "all" else [])
    if any(t.resolve() == Path(args.input).resolve() for t in targets) or \
            (args.format == "all" and out_path.suffix.lower() in (".html", ".json")):
        print("Ошибка: путь отчёта совпадает с входным документом или с другим форматом отчёта "
              "(при --format all укажите --output с суффиксом .md).", file=sys.stderr)
        return 2
    try:
        doc = load_document(args.input)
    except LoadError as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 2
    say(f"Документ: {doc.name} ({doc.fmt}, {len(doc.lines)} строк), sha256 {doc.sha256[:12]}…")

    from .checks.llm_checks import estimate_requests
    from .segment import build_segmentation, parse_blocks
    seg0 = build_segmentation(doc, parse_blocks(doc))
    est = estimate_requests(seg0)
    total = sum(est.values())
    say(f"Выделено требований (черновая сегментация): {len(seg0.requirements)}")
    if not args.offline:
        say("Оценка числа запросов к LLM: " + ", ".join(f"{k} — {v}" for k, v in est.items()) + f" → всего ≈ {total}")
    if args.dry_run:
        say("Режим --dry-run: вызовов модели и записи отчёта нет.")
        return 0

    llm = None
    model = args.model or os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL
    fallback = args.fallback_model or os.environ.get("GEMINI_FALLBACK_MODEL") or DEFAULT_FALLBACK
    if not args.offline:
        key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not key or key in ("your_gemini_api_key_here", "<ваш ключ>"):
            print(NO_KEY_HELP, file=sys.stderr)
            return 3
        from .llm.cache import ResponseCache
        from .llm.gemini import GeminiClient
        cache = ResponseCache(Path(args.cache_dir or ".reqvalidator_cache"), enabled=not args.no_cache)
        rpm = args.rpm or float(os.environ.get("GEMINI_RPM") or 8)
        thinking = args.thinking or os.environ.get("GEMINI_THINKING_LEVEL") or "auto"
        max_req = 80 if args.max_requests is None else args.max_requests
        llm = GeminiClient(key, model, fallback, rpm=rpm, cache=cache, thinking_level=thinking, verbose=args.verbose,
                           max_requests=max_req)
        say(f"Модель: {model} (резервная: {fallback}), лимит {rpm:g} запросов/мин, кэш: {'выкл.' if args.no_cache else cache.dir}")
    else:
        say("Режим offline: LLM не используется.")

    from .llm.base import LLMAuthError, LLMError
    from .pipeline import run_pipeline
    from .report import write_reports
    try:
        result = run_pipeline(doc, llm, progress=say, critic=not args.no_critic)
    except LLMAuthError as e:
        print(f"Ошибка доступа к модели: {e}", file=sys.stderr)
        return 3
    except LLMError as e:
        print(f"Ошибка LLM: {e}", file=sys.stderr)
        return 4
    if args.interactive_clarification:
        _ask_clarifications(result, say)
    paths = write_reports(result, Path(args.output), args.format)
    sc = result.score
    say("")
    say(f"Готово. Вердикт: {sc.light_ru}; RQS {sc.rqs}/100; требований {len(result.seg.requirements)}; "
        f"нарушений {sum(v for k, v in sc.counts.items() if k != 'info')} "
        f"(критичных {sc.counts['critical']}, существенных {sc.counts['major']}).")
    if llm:
        s = llm.stats
        say(f"LLM: запросов {s.requests}, из кэша {s.cache_hits}, токенов {s.input_tokens}/{s.output_tokens}, "
            f"повторов {s.retries}, время {s.elapsed:.0f} с. Отброшено неподтверждённых находок: {result.vstats.n_dropped}.")
    for pth in paths:
        say(f"Отчёт: {pth}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
