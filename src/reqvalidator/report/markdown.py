"""Markdown report (Russian), structured exactly as the hackathon brief requires."""
from __future__ import annotations

import re
from collections import defaultdict

from ..criteria import CRITERIA, DEFECT_TYPES, SEVERITIES, SEVERITY_ICON, SEVERITY_RU, criterion_label
from ..models import Evidence, Finding, Requirement
from ..pipeline import RunResult
from ..scoring import FORMULA, REQ_BUDGET, SET_BUDGET

REQ_KEYS = [k for k, c in CRITERIA.items() if c.scope == "requirement"]
SET_KEYS = [k for k, c in CRITERIA.items() if c.scope == "set"]
SHORT = {"necessary": "необходимое", "appropriate": "уместное", "unambiguous": "однозначное", "complete": "полное",
         "singular": "единичное", "feasible": "реализуемое", "verifiable": "проверяемое", "correct": "корректное",
         "conforming": "по шаблону"}
SOURCE_RU = {"rule": "правило", "llm": "модель"}


def cell(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("|", "\\|")).strip()


def q(s: str, n: int = 260) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return f"«{s if len(s) <= n else s[:n - 1] + '…'}»"


def ev_line(e: Evidence) -> str:
    approx = f" _(≈{int(e.match_ratio * 100)}% совпадение)_" if 0 < e.match_ratio < 1 else ""
    loc = e.location or "место не определено"
    return f"{q(e.quote)} — {loc}{approx}"


def src(f: Finding) -> str:
    kind, _, name = f.source.partition(":")
    return f"{SOURCE_RU.get(kind, kind)} `{name}`" if name else SOURCE_RU.get(kind, kind)


def finding_block(f: Finding, with_req: bool = False) -> str:
    sev = f"{SEVERITY_ICON[f.severity]} {SEVERITY_RU[f.severity]}"
    if f.original_severity and f.original_severity != f.severity:
        sev += f" (было: {SEVERITY_RU[f.original_severity]}, снижено критиком)"
    lines = [f"- **{f.id}** · {sev} · {criterion_label(f.criterion)} · _{src(f)}_",
             f"  - **{f.title}**" + (f" (требования: {', '.join(f.req_ids)})" if with_req and f.req_ids else "")]
    for i, e in enumerate(f.evidence):
        tag = "" if len(f.evidence) == 1 else (" А:" if i == 0 else " Б:")
        lines.append(f"  - Цитата{tag} {ev_line(e)}")
    lines.append(f"  - Почему это дефект: {f.explanation}")
    if f.suggestion:
        lines.append(f"  - Исправление: {f.suggestion}")
    if f.acceptance_hint:
        lines.append(f"  - Критерий приёмки / способ проверки: {f.acceptance_hint}")
    if f.critic_note:
        lines.append(f"  - Критик: {f.critic_note}")
    return "\n".join(lines)


def safe(s: str) -> str:
    """Neutralise markdown/HTML injection from document- or model-derived text (no fake headings, links, images, tags)."""
    s = re.sub(r"\s+", " ", s or "").strip()
    for ch, rep in (("<", "&lt;"), (">", "&gt;"), ("[", "\\["), ("]", "\\]"), ("`", "'")):
        s = s.replace(ch, rep)
    return re.sub(r"^(#+|[-*+])\s", lambda m: "\\" + m.group(0), s)


def sanitized(r: RunResult) -> RunResult:
    """Copy of the run result whose free-text fields are safe to embed in markdown."""
    import dataclasses

    def fix(f: Finding) -> Finding:
        g = f.model_copy(deep=True)
        for name in ("title", "explanation", "suggestion", "acceptance_hint", "critic_note"):
            setattr(g, name, safe(getattr(g, name)))
        for e in g.evidence:
            e.quote, e.location = safe(e.quote), safe(e.location)
        return g

    reqs = [x.model_copy(update={"text": safe(x.text), "section": safe(x.section)}) for x in r.seg.requirements]
    ctx = [(b.model_copy(update={"text": safe(b.text)}), safe(why)) for b, why in r.seg.context]
    seg = dataclasses.replace(r.seg, requirements=reqs, context=ctx)
    return dataclasses.replace(r, seg=seg, findings=[fix(f) for f in r.findings],
                               rejected_by_critic=[fix(f) for f in r.rejected_by_critic],
                               clarifications=[c.model_copy(update={"question": safe(c.question), "answer": safe(c.answer)})
                                               for c in r.clarifications])


def build_markdown(r: RunResult) -> str:
    r = sanitized(r)
    p, sc = dict(r.passport), r.score
    p["title"] = safe(p["title"])
    offline = p["mode"].startswith("offline")
    reqs: list[Requirement] = r.seg.requirements
    by_req: dict[str, list[Finding]] = defaultdict(list)
    for f in r.findings:
        if f.scope == "requirement" and f.req_ids:
            by_req[f.req_ids[0]].append(f)
    set_f = [f for f in r.findings if not (f.scope == "requirement" and f.req_ids)]
    clarification_findings = sorted(
        [f for f in set_f if f.criterion == "set_complete"
         and f.suggestion.partition(":")[0].strip().casefold() == "вопрос заказчику"],
        key=lambda f: (-f.priority, f.id),
    )
    viol = [f for f in r.findings if f.severity != "info"]
    out: list[str] = []
    a = out.append

    a(f"# Отчёт о проверке требований\n\n**Документ:** {p['title']}  \n"
      f"_Отчёт сформирован автоматически агентом `reqvalidator`; вручную не редактировался._\n")
    if offline:
        a("> ⚠️ **Режим offline:** LLM не использовалась. Выполнены только детерминированные проверки (слабые слова, "
          "заглушки, нумерация, ссылки, API-линт, эвристика пропусков). Противоречия, глубокая неполнота и "
          "проверяемость по смыслу оценить без модели невозможно — вердикт предварительный. "
          "Полный прогон: см. README.\n")
    if r.warnings:
        a("> ⚠️ **Частичные сбои LLM:** " + "; ".join(r.warnings) + "\n")

    # 1. passport
    a("## 1. Паспорт запуска\n\n| Поле | Значение |\n| :--- | :--- |")
    rows = [("Документ", f"`{p['document']}` — {p['title']}"), ("SHA-256 документа", f"`{p['sha256']}`"),
            ("Формат / объём", f"{p['format']} / {p['size']}"), ("Дата и время запуска", p["date"]),
            ("Агент (версия, git)", p["agent"]), ("Провайдер", p["provider"]), ("Модель", p["model"]),
            ("Фактически использованные модели", p["models_used"]), ("Версия промптов", p["prompt_version"]),
            ("Режим", p["mode"]),
            ("Запросы к LLM / из кэша / повторы", f"{p['requests']} / {p['cache_hits']} / {p['retries']}"),
            ("Токены", p["tokens"]), ("Время LLM-этапов", p["elapsed"]),
            ("Проверка цитат (находок-цитат всего / дословно / ≈ fuzzy / перепривязано)",
             f"{p['quotes_checked']} / {p['quotes_exact']} / {p['quotes_fuzzy']} / {p['reanchored']}"),
            ("Отброшено как неподтверждённые (метрика анти-галлюцинаций)", str(p["unverified_dropped"])),
            ("Отклонено критиком как ложные", str(p["critic_rejected"])), ("Python", p["python"])]
    for k, v in rows:
        a(f"| {k} | {cell(v)} |")
    a("")

    # 2. executive summary
    crit = [f for f in r.findings if f.severity == "critical"]
    top_crit = sorted([f for f in r.findings if f.severity != "info"], key=lambda f: (-{"critical": 3, "major": 2, "minor": 1, "info": 0}[f.severity], -f.priority))[:5]
    first_fix = sorted(viol, key=lambda f: -f.priority)[:5]
    a("## 2. Краткое резюме для руководителя\n")
    a(f"**Вердикт:** {sc.light_ru}  \n**Индекс качества требований (RQS):** **{sc.rqs} / 100** "
      f"(требования — {int(sc.q_req * 100)}%, набор — {int(sc.q_set * 100)}%)  \n"
      f"**Найдено:** {len(reqs)} требований · {len(viol)} нарушений "
      f"(🔴 {sc.counts['critical']} критичных, 🟠 {sc.counts['major']} существенных, 🟡 {sc.counts['minor']} незначительных) "
      f"+ {sc.counts['info']} замечаний\n")
    a("**Топ-5 самых тяжёлых дефектов:**\n")
    for n, f in enumerate(top_crit, 1):
        loc = f.evidence[0].location if f.evidence else ""
        a(f"{n}. {SEVERITY_ICON[f.severity]} **{f.id}** — {f.title}" + (f" _({loc})_" if loc else ""))
    a("\n**Что исправить в первую очередь** (по тяжести и числу зависимых требований):\n")
    for n, f in enumerate(first_fix, 1):
        a(f"{n}. **{f.id}** — {f.title}. {f.suggestion}")
    if clarification_findings:
        a("\n**Вопросы заказчику, которые блокируют уточнение требований:**\n")
        for n, f in enumerate(clarification_findings[:5], 1):
            question = f.suggestion.partition(":")[2].strip()
            a(f"{n}. **{f.id}** — {question}")
    a("")

    # 3. summary
    a("## 3. Сводка\n")
    a(f"- Требований выделено: **{len(reqs)}** (с собственным ID в документе: {sum(1 for x in reqs if x.doc_id)}, "
      f"с присвоенным агентом ID: {sum(1 for x in reqs if x.id_assigned)}); служебных блоков вне требований: {len(r.seg.context)}.")
    a(f"- Нарушений: **{len(viol)}** (+ {sc.counts['info']} замечаний уровня «info», в число нарушений не входят); "
      f"из них на уровне отдельных требований — {sum(1 for f in viol if f.scope == 'requirement' and f.req_ids)}, "
      f"на уровне набора — {sum(1 for f in viol if not (f.scope == 'requirement' and f.req_ids))}.")
    a(f"- Требований без единого нарушения: {sum(1 for x in reqs if not [f for f in by_req[x.rid] if f.severity != 'info'])} из {len(reqs)}.\n")
    a("**По серьёзности:**\n\n| Серьёзность | Число |\n| :--- | ---: |")
    for s in SEVERITIES:
        a(f"| {SEVERITY_ICON[s]} {SEVERITY_RU[s]} | {sc.counts[s]} |")
    a("\n**По типам дефектов:**\n\n| Тип | Число |\n| :--- | ---: |")
    dt_count: dict[str, int] = defaultdict(int)
    for f in viol:
        dt_count[f.defect_type] += 1
    for k, v in sorted(dt_count.items(), key=lambda kv: -kv[1]):
        a(f"| {DEFECT_TYPES.get(k, k)} | {v} |")
    a("\n**По критериям стандарта:**\n\n| Критерий | Пункт стандарта | Нарушений | Затронуто требований |\n| :--- | :--- | ---: | ---: |")
    for k in REQ_KEYS + SET_KEYS:
        c, bc = CRITERIA[k], sc.by_criterion[k]
        aff = f"{bc['affected']} из {bc['total']}" if c.scope == "requirement" else "— (набор)"
        a(f"| {c.ru} ({c.en}) | {c.ref} | {bc['violations']} | {aff} |")
    a("")

    # 4. segmentation
    a("## 4. Как агент нарезал требования\n")
    a("Таблица: идентификатор в отчёте — идентификатор в документе — место — краткая формулировка. Если в документе у "
      "фрагмента нет номера, агент присвоил свой `R-NNN` (колонка «ID в документе» = «—», поле «присвоен») и сохранил цитату.\n")
    a("| ID отчёта | ID в документе | Тип | Место | Краткая формулировка |\n| :--- | :--- | :--- | :--- | :--- |")
    for x in reqs:
        loc = f"{'стр. ' + str(x.page) + ', ' if x.page else ''}строка {x.line_start}" + (f"–{x.line_end}" if x.line_end != x.line_start else "")
        a(f"| {x.rid} | {x.doc_id or '— (присвоен)'} | {x.kind} | {loc}; {cell(x.section)} | {cell(x.short)} |")
    a(f"\n**Контроль покрытия:** каждый содержательный блок документа либо стал требованием, либо явно исключён с причиной. "
      f"Блоков всего (без заголовков): {sum(1 for b in r.seg.blocks if b.kind != 'heading')}; требований-блоков: "
      f"{len({x.block_idx for x in reqs})}; исключено: {len(r.seg.context)}.\n")
    a("<details><summary>Фрагменты документа, не вошедшие в требования (и причина)</summary>\n")
    a("| Строка | Причина | Фрагмент |\n| ---: | :--- | :--- |")
    for b, why in r.seg.context:
        a(f"| {b.line_start} | {cell(why)} | {cell(q(b.text, 120))} |")
    a("\n</details>\n")

    # 5. per requirement
    a("## 5. Проверка каждого требования\n")
    if offline:
        a("_В режиме offline отмечены только нарушения, найденные правилами; «·» — критерий моделью не оценивался._\n")
    for x in reqs:
        fs = by_req[x.rid]
        n_v = len([f for f in fs if f.severity != "info"])
        mark = "✔" if not n_v else "✖"
        a(f"### {x.rid} · {x.doc_id or 'без ID'} {mark}\n")
        a(f"> {q(x.text, 400)}  \n> _{r.doc.location(x.line_start - 1, x.line_end - 1)}; тип: {x.kind}_\n")
        bad = {f.criterion: [] for f in fs if f.severity != "info"}
        for f in fs:
            if f.severity != "info":
                bad[f.criterion].append(f.id)
        if offline:
            a("**Критерии (29148, п. 5.2.5):** нарушены — " + (", ".join(
                f"**{SHORT[k]}** ({', '.join(bad[k])})" for k in REQ_KEYS if k in bad) or "правилами не выявлено")
              + "; остальные моделью не оценивались.\n")
        else:
            a("**Критерии (29148, п. 5.2.5):** " + " · ".join(
                f"✖ **{SHORT[k]}** ({', '.join(bad[k])})" if k in bad else f"✔ {SHORT[k]}" for k in REQ_KEYS) + "\n")
        if not fs:
            a("Нарушений не выявлено.\n" if not offline else "Детерминированными правилами нарушений не выявлено.\n")
            continue
        for f in fs:
            a(finding_block(f))
        a("")

    # 6. set level
    a("## 6. Проверка набора требований в целом\n")
    a("Критерии: 29148 п. 5.2.6 (полнота, согласованность, реализуемость, понятность, валидируемость) и IEEE 830 п. 4.3 "
      "(ранжирование, модифицируемость, трассируемость).\n")
    contra = [f for f in set_f if f.defect_type == "contradiction"]
    gaps = [f for f in set_f if f.criterion == "set_complete"]
    other = [f for f in set_f if f not in contra and f not in gaps]
    a("### 6.1 Противоречия\n")
    if offline:
        a("_Offline: смысловые противоречия без LLM не выявляются._\n")
    if contra:
        for f in contra:
            a(finding_block(f, with_req=True))
        a("")
    elif not offline:
        a("Противоречий не найдено.\n")
    a("### 6.2 Пропуски (чего нет в документе) и вопросы заказчику\n")
    if gaps:
        a("| ID | Серьёзность | Чего не хватает | Почему важно | Вопрос заказчику | Где (якорь) |\n| :--- | :--- | :--- | :--- | :--- | :--- |")
        for f in gaps:
            e = f.evidence[0] if f.evidence else None
            anchor = f"{cell(q(e.quote, 70))} — {e.location}" if e else "—"
            a(f"| {f.id} | {SEVERITY_ICON[f.severity]} {SEVERITY_RU[f.severity]} | {cell(re.sub(r'^(Пропуск|Не охвачено): ', '', f.title))} | "
              f"{cell(f.explanation)} | {cell(f.suggestion.replace('Вопрос заказчику: ', ''))} | {anchor} |")
        a("")
    else:
        a("Существенных пропусков не найдено.\n")
    if r.clarifications:
        a("### Ответы заказчика (интерактивное уточнение)\n")
        a("Ответы зафиксированы как контекст для команды. Исходная оценка не пересчитана: внесите согласованные решения "
          "в документ требований и запустите агента повторно.\n")
        a("| ID вопроса | Вопрос | Ответ заказчика |\n| :--- | :--- | :--- |")
        for c in r.clarifications:
            a(f"| {cell(c.finding_id)} | {cell(c.question)} | {cell(c.answer)} |")
        a("")
    a("### 6.3 Дубли, терминология, ссылки, трассируемость, ранжирование, версионность, реализуемость\n")
    if other:
        for k in SET_KEYS:
            grp = [f for f in other if f.criterion == k]
            if grp:
                a(f"**{CRITERIA[k].ru}** — {CRITERIA[k].ref}\n")
                for f in grp:
                    a(finding_block(f, with_req=True))
                a("")
        rest = [f for f in other if f.criterion not in SET_KEYS]
        if rest:
            a("**Прочее (дефекты общего характера и API-спецификации)**\n")
            for f in rest:
                a(finding_block(f, with_req=True))
            a("")
    else:
        a("Дефектов этого класса не найдено.\n")
    a("### 6.4 Вердикт по критериям набора\n\n| Критерий | Пункт | Нарушений | Вердикт |\n| :--- | :--- | ---: | :--- |")
    for k in SET_KEYS:
        n = sc.by_criterion[k]["violations"]
        v = "✖" if n else ("·" if offline else "✔")
        a(f"| {CRITERIA[k].ru} | {CRITERIA[k].ref} | {n} | {v} |")
    a("")

    # 7. critical
    a("## 7. Критичные дефекты\n")
    a("Непроверяемые, противоречивые и неполные формулировки уровня «критично» и «существенно» (серьёзность указана у каждого).\n")
    classes = [("Противоречивые", lambda f: f.defect_type == "contradiction"),
               ("Непроверяемые", lambda f: f.defect_type == "unverifiable" or f.criterion in ("verifiable", "set_validatable")),
               ("Неполные", lambda f: f.defect_type in ("incompleteness", "placeholder") or f.criterion in ("complete", "set_complete"))]
    used: set[str] = set()
    for name, pred in classes:
        grp = [f for f in r.findings if f.severity in ("critical", "major") and pred(f) and f.id not in used]
        used.update(f.id for f in grp)
        a(f"### {name} ({len(grp)})\n")
        if not grp:
            a("Нет.\n")
            continue
        a("| ID | Серьёзность | Требования | Дефект | Место |\n| :--- | :--- | :--- | :--- | :--- |")
        for f in sorted(grp, key=lambda f: -f.priority):
            loc = f.evidence[0].location if f.evidence else "—"
            a(f"| {f.id} | {SEVERITY_ICON[f.severity]} {SEVERITY_RU[f.severity]} | {', '.join(f.req_ids) or '—'} | {cell(f.title)} | {cell(loc)} |")
        a("")

    # 8. conclusion
    a("## 8. Заключение\n")
    a(f"**Можно ли начинать разработку и тестирование по этому документу?** {sc.light_ru}.\n")
    reasons = []
    if crit:
        reasons.append(f"{len(crit)} критичных дефектов, при которых реализация и приёмка ключевого поведения неоднозначны")
    if sc.counts["major"]:
        reasons.append(f"{sc.counts['major']} существенных дефектов")
    reasons.append(f"индекс качества {sc.rqs}/100")
    a("Основание: " + "; ".join(reasons) + ".\n")
    if sc.light == "none":
        a("Требования в документе не обнаружены (проверьте формат и текстовый слой файла) — оценить документ невозможно.\n")
    elif sc.light == "red":
        a("Разработку и написание тестов нужно приостановить до устранения пунктов ниже: иначе команда разработки и тестировщики "
          "по-разному поймут поведение, а приёмочные тесты будут спорными.\n")
    elif sc.light == "yellow":
        a("Начинать можно только те части, которых не касаются перечисленные дефекты; остальные — после доработки.\n")
    a("**План доработки по приоритетам:**\n")
    for i, f in enumerate(sorted(viol, key=lambda f: -f.priority)[:10], 1):
        a(f"{i}. **{f.id}** ({SEVERITY_RU[f.severity].lower()}; {', '.join(f.req_ids) or 'документ в целом'}) — {f.title}. {f.suggestion}")
    if offline:
        a("\n_Offline-оценка неполна: после получения ключа выполните полный прогон и повторите вывод._")
    a("")

    # 9. appendices
    a("## 9. Приложения\n")
    a("### A. Методика и критерии\n")
    a("Конвейер: загрузка и нормализация → сегментация (правила + уточнение моделью, контроль покрытия) → детерминированные "
      "детекторы → проверка каждого требования (LLM, структурированный JSON) → проверка набора и пропусков по чек-листу "
      "предметной области → поиск противоречий (отбор пар-кандидатов + вердикт LLM) → **проверка цитат** → независимый "
      "критик («адвокат дьявола») → скоринг и отчёт.\n")
    a("| Критерий | Определение | Пункт стандарта |\n| :--- | :--- | :--- |")
    for k in REQ_KEYS + SET_KEYS:
        c = CRITERIA[k]
        a(f"| {c.ru} ({c.en}) | {cell(c.definition)} | {c.ref} |")
    a(f"\n**Формула индекса:** {FORMULA}  \nСветофор: 🔴 — есть критичный дефект, или ≥ 8 существенных, или RQS < 50; "
      f"🟡 — есть существенные дефекты или RQS < 80; 🟢 — иначе. Бюджеты: {REQ_BUDGET:.0f} (требование), {SET_BUDGET:.0f} (набор).\n")
    a("### B. Статистика проверки цитат\n")
    vs = r.vstats
    a(f"Проверено цитат: {vs.checked}; найдено дословно (после нормализации пробелов, кавычек и разметки): {vs.exact}; "
      f"найдено приблизительно (≥ 88%): {vs.fuzzy}; перепривязано: {vs.reanchored}; **отброшено неподтверждённых находок: {vs.n_dropped}**; "
      f"отклонено критиком: {len(r.rejected_by_critic)}.\n")
    if vs.dropped or r.rejected_by_critic:
        a("<details><summary>Отброшенные находки (прозрачность)</summary>\n")
        for d in vs.dropped:
            a(f"- _{d['source']}_ — {cell(d['title'])}: {cell(d['reason'])}")
        for f in r.rejected_by_critic:
            a(f"- _критик_ — {cell(f.title)}: {cell(f.critic_note)}")
        a("\n</details>\n")
    a("### C. Ограничения метода\n")
    a("- Агент оценивает формулировки статически; предметную правильность (например, верность бизнес-правил банка) он проверяет "
      "только на внутреннюю согласованность текста.\n- LLM может ошибаться: каждая находка снабжена дословной цитатой для быстрой "
      "ручной проверки, неподтверждённые находки отбрасываются.\n- Эвристики пропусков основаны на чек-листе для банковских "
      "мобильных продуктов и могут давать замечания, неприменимые к конкретному проекту.\n- Диаграммы-изображения и вложения "
      "не анализируются (только текстовый слой).\n")
    a("### D. Глоссарий\n")
    a("**RQS** — индекс качества требований; **ID** — идентификатор; **NFR** — нефункциональное требование; **p95** — 95-й процентиль; "
      "**push** — уведомление на устройство; **RPS** — запросов в секунду; **SLA** — соглашение об уровне сервиса.\n")
    return "\n".join(out) + "\n"
