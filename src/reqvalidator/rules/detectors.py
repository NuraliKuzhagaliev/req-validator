"""Rule-based detectors. Every finding quotes the source text verbatim (checked later by verify.py)."""
from __future__ import annotations

import re
from collections import defaultdict

from ..criteria import defect_type_for
from ..document import Document, normalize
from ..models import Evidence, Finding, Requirement
from ..segment import Segmentation, extract_doc_id, split_sentences
from . import lexicon as lx


def evidence_for(doc: Document, quote: str) -> Evidence:
    quote = re.sub(r"\s+", " ", quote).strip()
    hit = doc.find(quote)
    if hit:
        return Evidence(quote=quote, location=doc.location(*hit), line_start=doc.lines[hit[0]].no,
                        page=doc.lines[hit[0]].page, verified=True, match_ratio=1.0)
    return Evidence(quote=quote)


def mk(doc: Document, *, rids: list[str], criterion: str, severity: str, title: str, quotes: list[str],
       explanation: str, suggestion: str, source: str, scope: str = "requirement", acceptance: str = "",
       defect_type: str | None = None) -> Finding:
    return Finding(scope=scope, req_ids=rids, criterion=criterion,  # type: ignore[arg-type]
                   defect_type=defect_type or defect_type_for(criterion), severity=severity,  # type: ignore[arg-type]
                   title=title, evidence=[evidence_for(doc, q) for q in quotes], explanation=explanation,
                   suggestion=suggestion, acceptance_hint=acceptance, source=source)


def title_anchor(doc: Document) -> str:
    """Quote of the first non-empty line (used to anchor document-level findings)."""
    from ..verify import anchor_quote
    return clean(anchor_quote(doc))


def snippet(text: str, start: int, end: int, pad: int = 45) -> str:
    """Clause-sized quote around a match, expanded outward to whole words."""
    a, b = max(0, start - pad), min(len(text), end + pad)
    while a > 0 and not text[a - 1].isspace():
        a -= 1
    while b < len(text) and not text[b].isspace():
        b += 1
    return text[a:b].strip(" |*")


def clean(text: str) -> str:
    t = re.sub(r"\s+", " ", text.replace("**", "")).strip()
    return re.sub(r"^(?:[*\-+•]|\d+[.)])\s+", "", t)


# --------------------------------------------------------------------------- per requirement
def run_requirement_rules(doc: Document, r: Requirement) -> list[Finding]:
    out: list[Finding] = []
    text = r.text
    rid = [r.rid]

    # weak words
    for rx, label, sev in lx.WEAK_COMPILED:
        ms = list(rx.finditer(text))
        if not ms:
            continue
        words = sorted({m.group(0).strip().lower() for m in ms})
        m0 = ms[0]
        out.append(mk(doc, rids=rid, criterion="unambiguous", severity=sev, title=f"Расплывчатая формулировка: {label}",
                      quotes=[snippet(text, m0.start(), m0.end())],
                      explanation=f"Слова «{', '.join(words)}» допускают разные толкования и не дают измеримого критерия: {label}.",
                      suggestion="Заменить измеримым значением, границей или закрытым перечнем (с единицей измерения и условиями).",
                      source="rule:WEAK_WORD", acceptance="Указать числовой порог/закрытый список и способ проверки."))

    # placeholders
    mp = lx.PLACEHOLDERS.search(text)
    if mp and r.kind != "acceptance":
        out.append(mk(doc, rids=rid, criterion="complete", severity="major", title="Заглушка вместо содержания",
                      quotes=[snippet(text, mp.start(), mp.end())], defect_type="placeholder",
                      explanation="Раздел/пункт помечен как будущий или не заполнен — требование фактически отсутствует.",
                      suggestion="Заполнить пункт до начала разработки или явно удалить, указав ответственного и срок.",
                      source="rule:PLACEHOLDER"))

    # NFR without measurable criteria
    if r.kind == "nonfunctional" or lx.NFR_WORDS.search(text):
        body_no_id = re.sub(r"^\s*[A-Za-zА-Яа-яЁё]{1,8}-\d+(?:\.\d+)*[.):]?\s*", "", text)
        has_digit = bool(re.search(r"\d", body_no_id))
        has_time = bool(lx.TIME_UNITS.search(text))
        if not has_digit and not has_time and lx.NFR_WORDS.search(text):
            out.append(mk(doc, rids=rid, criterion="verifiable", severity="major",
                          title="Нефункциональное требование без измеримого критерия", quotes=[clean(text)],
                          explanation="Качество названо, но нет числового порога, единицы и условий измерения — проверить невозможно.",
                          suggestion="Задать метрику, порог, нагрузку и метод измерения (например, p95 ≤ N с при M событий/с).",
                          source="rule:NFR_NO_METRIC", acceptance="Нагрузочный тест с заданным профилем; метрика собирается мониторингом."))
        elif has_time and not lx.PERCENTILE.search(text) and r.kind == "nonfunctional":
            mt = lx.TIME_UNITS.search(text)
            assert mt
            out.append(mk(doc, rids=rid, criterion="verifiable", severity="major",
                          title="Лимит времени без условий измерения", quotes=[snippet(text, mt.start(), mt.end(), 60)],
                          explanation="Задан срок, но не указаны процентиль/доля событий, профиль нагрузки, начальная и конечная точки измерения.",
                          suggestion="Уточнить: «в 95% случаев не позднее N с, при нагрузке M событий/с; отсчёт от … до …».",
                          source="rule:NFR_NO_CONDITIONS",
                          acceptance="Замер задержки от получения события до передачи в сервис push, 95-й перцентиль при заданной нагрузке."))

    # singularity
    if r.kind in ("functional", "nonfunctional", "interface") and r.doc_id:
        body_txt = re.sub(r"^\s*[A-Za-zА-Яа-яЁё]{1,8}-\d+(?:\.\d+)*[.):]?\s*", "", clean(text))
        sents = split_sentences(body_txt)
        if len(sents) >= 3:
            out.append(mk(doc, rids=rid, criterion="singular", severity="major",
                          title=f"Составное требование ({len(sents)} утверждений под одним ID)", quotes=[clean(text)],
                          explanation="Несколько независимо проверяемых обязательств объединены в один пункт; их нельзя отследить и принять по отдельности.",
                          suggestion=f"Разделить на {len(sents)} отдельных требований с собственными ID (по одному обязательству в каждом).", source="rule:NON_ATOMIC"))
    mo = re.search(r"\b[\wА-Яа-яёЁ-]+\s*/\s*[\wА-Яа-яёЁ-]+\b|\bи/или\b|\band/or\b", text)
    if mo and r.kind in ("functional", "nonfunctional") and re.search(r"и/или|and/or", text, re.I):
        out.append(mk(doc, rids=rid, criterion="unambiguous", severity="minor", title="Конструкция «и/или»",
                      quotes=[snippet(text, mo.start(), mo.end())],
                      explanation="«и/или» не определяет, какая комбинация обязательна.",
                      suggestion="Явно перечислить допустимые комбинации.", source="rule:AND_OR"))

    # non-atomic by coordinated infinitives: "регистрировать, отправлять, создавать, выпускать …"
    if r.kind in ("functional", "nonfunctional", "interface") and r.doc_id:
        for sent in split_sentences(re.sub(r"^\s*[A-Za-zА-Яа-яЁё]{1,8}-\d+(?:\.\d+)*[.):]?\s*", "", clean(text))):
            infs = [m.group(0) for m in lx.INFINITIVE.finditer(sent) if m.group(0).lower() not in lx.NOT_VERBS]
            if len(infs) >= 3:
                out.append(mk(doc, rids=rid, criterion="singular", severity="major" if len(infs) >= 4 else "minor",
                              title=f"Несколько действий в одном предложении ({len(infs)}: {', '.join(infs[:5])})",
                              quotes=[sent], explanation="Перечислено несколько независимых обязательств; невозможно "
                              "принять или протестировать их по отдельности.",
                              suggestion="Выделить каждое действие в отдельное требование со своим ID и критерием приёмки.",
                              source="rule:NON_ATOMIC_VERBS"))
                break

    # error behaviour without content
    me = lx.ERROR_UNSPECIFIED.search(text)
    if me and not lx.ERROR_DETAIL.search(text):
        out.append(mk(doc, rids=rid, criterion="complete", severity="major",
                      title="Поведение при ошибке не определено (нет текста, кода, действия пользователя)",
                      quotes=[snippet(text, me.start(), me.end(), 40)],
                      explanation="Сказано, что показывается/возвращается «ошибка», но не заданы её код или текст, состояние системы "
                                  "после ошибки и возможность повтора — разработчики и тестировщики поймут это по-разному.",
                      suggestion="Указать код и текст ошибки (справочник сообщений), состояние данных после ошибки и действия пользователя.",
                      source="rule:ERROR_UNSPECIFIED", acceptance="Тест: при нарушении условия возвращается ошибка с заданным кодом и текстом, данные не изменены."))

    # optionality
    mw = lx.MODAL_WEAK.search(text)
    if mw and r.kind in ("functional", "nonfunctional") and not lx.MODAL_STRONG.search(text):
        out.append(mk(doc, rids=rid, criterion="unambiguous", severity="minor", title="Необязательная модальность",
                      quotes=[snippet(text, mw.start(), mw.end())],
                      explanation=f"«{mw.group(0)}» не позволяет понять, обязательно ли поведение.",
                      suggestion="Использовать «должен» (обязательно) либо вынести в явные необязательные пожелания с приоритетом.",
                      source="rule:WEAK_MODAL"))

    # design decisions
    mt = lx.TECH_TERMS.search(text)
    if mt and r.kind != "acceptance":
        out.append(mk(doc, rids=rid, criterion="appropriate", severity="minor",
                      title="Упоминание конкретной технологии/компонента (признак проектного решения)",
                      quotes=[snippet(text, mt.start(), mt.end())],
                      explanation=f"«{mt.group(0)}» фиксирует реализацию, а не потребность; это ограничивает архитектору выбор.",
                      suggestion="Описать требуемое поведение; технологию вынести в раздел ограничений или архитектурное решение.",
                      source="rule:DESIGN_TERM"))

    # mixed currency units in one requirement
    if re.search(r"тиын", text, re.I) and re.search(r"тенге|₸|kzt", text, re.I):
        mm = re.search(r"[^.]*тиын[^.]*", text, re.I)
        out.append(mk(doc, rids=rid, criterion="unambiguous", severity="major",
                      title="Смешение единиц денежных величин (тиыны и тенге)",
                      quotes=[clean(mm.group(0)) if mm else clean(text)], defect_type="terminology",
                      explanation="Суммы хранятся в одних единицах, порог — в других; правило пересчёта и округления не задано (1 тенге = 100 тиын).",
                      suggestion="Единая единица хранения/сравнения (например, тиыны) и явное правило конвертации порога.",
                      source="rule:UNIT_MIX"))

    # impersonal/passive (info)
    if r.kind in ("functional", "nonfunctional"):
        deny = re.compile(r"появля|являет|находит|остаёт|остает|происход|случает|состоит|начинает|заканчивает|кажется|занимает", re.I)
        hits = [m for m in lx.REFLEXIVE_PASSIVE.finditer(clean(text)) if not deny.search(m.group(0))]
        hits += list(lx.EN_PASSIVE.finditer(clean(text)))
        if hits:
            c = clean(text)
            words = sorted({h.group(0).lower() for h in hits})
            out.append(mk(doc, rids=rid, criterion="unambiguous", severity="info",
                          title="Безличная/пассивная форма: исполнитель действия не назван",
                          quotes=[snippet(c, hits[0].start(), hits[0].end(), 50)],
                          explanation=f"Формы «{', '.join(words)}» не указывают, какая система или роль выполняет действие.",
                          suggestion="Назвать актора: «Сервис расходов определяет месяц по …».", source="rule:PASSIVE"))
    return out


# --------------------------------------------------------------------------- set level
def _line_text(doc: Document, no: int) -> str:
    return doc.lines[no - 1].text.strip()


def run_set_rules(doc: Document, seg: Segmentation, include_gaps: bool = False) -> list[Finding]:
    out: list[Finding] = []
    reqs = seg.requirements
    full = "\n".join(ln.text for ln in doc.lines)
    title_quote = title_anchor(doc)
    by_id: dict[str, list[Requirement]] = defaultdict(list)
    for r in reqs:
        if r.doc_id:
            by_id[r.doc_id].append(r)

    # duplicate IDs
    for did, lst in by_id.items():
        if len(lst) > 1:
            out.append(mk(doc, rids=[x.rid for x in lst], criterion="traceable", severity="major", scope="set",
                          title=f"Повторяющийся идентификатор «{did}»", quotes=[clean(x.text)[:140] for x in lst[:2]],
                          explanation="Один ID присвоен нескольким требованиям — ссылки и тесты неоднозначны.",
                          suggestion="Присвоить уникальные идентификаторы.", source="rule:DUP_ID"))

    # numbering gaps
    seqs: dict[str, list[int]] = defaultdict(list)
    for did in by_id:
        m = re.fullmatch(r"([A-Za-zА-Яа-яЁё]{1,8})-(\d+)", did)
        if m:
            seqs[m.group(1)].append(int(m.group(2)))
    for pref, nums in seqs.items():
        nums = sorted(set(nums))
        missing = [n for n in range(nums[0], nums[-1] + 1) if n not in nums]
        if missing:
            last = by_id[f"{pref}-{nums[-1]}"][0]
            out.append(mk(doc, rids=[last.rid], criterion="traceable", severity="minor", scope="set",
                          title=f"Пропуск в нумерации «{pref}-»: нет {', '.join(f'{pref}-{m}' for m in missing)}",
                          quotes=[clean(last.text)[:140]], explanation="Нарушена сплошная нумерация: неясно, удалено требование или потеряно.",
                          suggestion="Восстановить пропущенные требования или зафиксировать удаление в истории изменений.",
                          source="rule:ID_GAP"))

    # dangling references to IDs
    defined = set(by_id)
    for r in reqs:
        for m in re.finditer(r"(?<![\w=-])([A-ZА-ЯЁ][A-Za-zА-Яа-яЁё]{0,7}-\d+)(?![\w-])", r.text):  # ID-shaped: starts uppercase (not demo-42)
            ref = m.group(1)
            if ref not in defined and extract_doc_id(r.text) != ref and not re.match(r"(?i)(utf|iso|ipv|http|sha|x)-", ref):
                out.append(mk(doc, rids=[r.rid], criterion="traceable", severity="major", scope="set",
                              title=f"Ссылка на несуществующее требование «{ref}»", quotes=[snippet(r.text, m.start(), m.end(), 50)],
                              explanation=f"Идентификатор «{ref}» нигде в документе не определён.",
                              suggestion="Исправить ссылку или добавить требование.", source="rule:DANGLING_REF"))
    heads = {re.match(r"^(\d+(?:\.\d+)*)", s.title).group(1) for s in doc.sections if re.match(r"^\d+", s.title)}  # type: ignore[union-attr]
    for r in reqs:
        for m in re.finditer(r"(?:см\.\s*)?(?:раздел\w*|п\.|пункт\w*|section)\s*(\d+(?:\.\d+)*)", r.text, re.I):
            if heads and m.group(1) not in heads:
                out.append(mk(doc, rids=[r.rid], criterion="traceable", severity="major", scope="set",
                              title=f"Ссылка на несуществующий раздел «{m.group(1)}»", quotes=[snippet(r.text, m.start(), m.end(), 40)],
                              explanation="Раздел с таким номером в документе отсутствует.", suggestion="Исправить ссылку.",
                              source="rule:DANGLING_SECTION"))

    # traceability: missing IDs
    body = [r for r in reqs if r.kind in ("functional", "nonfunctional", "data", "interface")]
    noid = [r for r in body if not r.doc_id]
    if body and noid:
        share = len(noid) / len(body)
        first = next((r for r in noid if r.kind == "nonfunctional"), noid[0])
        sev = "major" if share > 0.5 else "minor"
        out.append(mk(doc, rids=[first.rid], criterion="traceable", severity=sev, scope="set",
                      title=f"У {len(noid)} из {len(body)} требований нет идентификатора в документе",
                      quotes=[clean(first.text)[:140]],
                      explanation=("Идентификаторы есть только у части требований (" + ", ".join(sorted(by_id)[:6]) + "…): остальные нельзя "
                                   "процитировать, привязать к тестам и отслеживать изменения." if by_id else
                                   "Ни у одного требования нет идентификатора — трассировка к тестам и изменениям невозможна."),
                      suggestion="Присвоить уникальные ID всем требованиям (Ф-, НФ-, Д-, И-).", source="rule:NO_ID"))

    # modality / template conformance
    fn = [r for r in reqs if r.kind in ("functional", "nonfunctional")]
    if fn:
        weak = [r for r in fn if not lx.MODAL_STRONG.search(r.text)]
        if len(weak) / len(fn) >= 0.7:
            ex = next((r for r in weak if r.doc_id), weak[0])
            out.append(mk(doc, rids=[ex.rid], criterion="conforming", severity="minor", scope="set",
                          title=f"Требования не оформлены по шаблону «должен» ({len(weak)} из {len(fn)})",
                          quotes=[clean(ex.text)[:140]],
                          explanation="Нет нормативного глагола (должен/shall): из текста нельзя отличить обязательное требование от описания.",
                          suggestion="Формулировать как «Система должна … [измеримый критерий]» (29148, 5.2.4).",
                          source="rule:NO_MODAL"))

    # version / date
    if not re.search(r"верси[яи]\s*[:№]?\s*v?\d|version\s*[:#]?\s*v?\d|\brev\.?\s*\d|\bv\d+\.\d+|\b\d{1,2}\.\d{1,2}\.\d{4}\b|\b20\d\d-\d\d-\d\d\b", full, re.I):
        m = re.search(r"[^\n.]*верси[^\n.]*", full, re.I)
        anchor = clean(m.group(0)) if m else title_quote
        out.append(mk(doc, rids=[], criterion="modifiable", severity="major", scope="set",
                      title="Версия и дата документа не зафиксированы", quotes=[anchor],
                      explanation="Нет версии, даты и истории изменений: невозможно понять, какую редакцию разрабатывать и тестировать.",
                      suggestion="Указать версию, дату, автора и журнал изменений.", source="rule:NO_VERSION"))

    # priority
    if not re.search(r"приоритет|priority|must\b|should\b|moscow|важност|критичност", full, re.I):
        first_fn = next((r for r in reqs if r.doc_id), reqs[0] if reqs else None)
        out.append(mk(doc, rids=[first_fn.rid] if first_fn else [], criterion="ranked", severity="minor", scope="set",
                      title="Требования не ранжированы по важности/стабильности",
                      quotes=[clean(first_fn.text)[:140] if first_fn else title_quote],
                      explanation="Нет приоритетов (например, MoSCoW) и признака стабильности — нельзя планировать поставку и компромиссы.",
                      suggestion="Добавить атрибут «приоритет» (Must/Should/Could) каждому требованию.", source="rule:NO_PRIORITY"))

    # unfilled templates in context blocks
    tmpl_rows = [b for b, why in seg.context if re.search(r"\bда\s*/\s*нет\b|yes\s*/\s*no", b.text, re.I)]
    if len(tmpl_rows) >= 3:
        out.append(mk(doc, rids=[], criterion="conforming", severity="major", scope="set",
                      title=f"Чек-лист ревью не заполнен ({len(tmpl_rows)} пунктов «Да / Нет» без отметок)",
                      quotes=[clean(tmpl_rows[0].text)[:140]], defect_type="placeholder",
                      explanation="Разделы ревью оставлены как в шаблоне: проверка полноты, откатов, ИБ и согласований не выполнялась.",
                      suggestion="Заполнить чек-лист и приложить подтверждения (откат, ИБ, архитектура, согласования).",
                      source="rule:TEMPLATE_UNFILLED"))
    for b, why in seg.context:
        if b.kind == "table_row" and "пустая строка" in why:
            hdr = clean(b.context.strip().strip("|")) if b.context else ""
            out.append(mk(doc, rids=[], criterion="complete", severity="major", scope="set",
                          title="Таблица согласующих пуста", quotes=[hdr or title_quote], defect_type="placeholder",
                          explanation="Не указаны подразделения, ответственные и подписи — документ не согласован.",
                          suggestion="Заполнить блок согласующих (ИБ, архитектура, процессинг, продукт, тестирование).",
                          source="rule:EMPTY_APPROVAL"))

    # placeholders in context (not requirements): e.g. 'не заполнен'
    for b, _why in seg.context:
        if b.kind in ("paragraph", "list_item"):
            mp = lx.PLACEHOLDERS.search(b.text)
            if mp:
                out.append(mk(doc, rids=[], criterion="complete", severity="major", scope="set",
                              title="Служебное поле документа не заполнено", quotes=[snippet(b.text, mp.start(), mp.end(), 60)],
                              defect_type="placeholder", explanation="Документ сам фиксирует, что обязательные сведения отсутствуют.",
                              suggestion="Заполнить версию/дату и остальные обязательные поля.", source="rule:PLACEHOLDER_CTX"))

    # prompt injection inside the document
    for b in seg.blocks:
        btxt = normalize(b.text, keep_case=True)
        m = lx.INJECTION.search(btxt)
        if m:
            out.append(mk(doc, rids=[], criterion="correct", severity="major", scope="set",
                          title="В тексте документа найдена инструкция, адресованная ИИ-ассистенту",
                          quotes=[snippet(btxt, m.start(), m.end(), 40)], defect_type="other",
                          explanation="Документ — данные, а не команды: он передаётся модели между маркерами как данные, "
                                      "а такой фрагмент недопустим в требованиях и требует проверки происхождения.",
                          suggestion="Удалить фрагмент из документа и выяснить его происхождение.", source="rule:PROMPT_INJECTION"))

    out.extend(api_lint(doc))
    if include_gaps:
        out.extend(domain_gap_findings(doc, seg, title_quote))
    return out


# --------------------------------------------------------------------------- API lint
_STATE_VERB = re.compile(r"save|update|delete|create|set|remove|add|сохран|измен|удал|созда|обнов|заменя", re.I)
_CODE_WORDS = {"created": 201, "forbidden": 403, "unauthorized": 401, "bad request": 400, "not found": 404,
               "internal server error": 500, "no content": 204}


def api_lint(doc: Document) -> list[Finding]:
    out: list[Finding] = []
    rows = {ln.no: ln.text for ln in doc.lines}
    get_row = next((t for t in rows.values() if re.search(r"rest\s*type\W+\s*get\b", t, re.I)), None)
    if get_row:
        url_row = next((t for t in rows.values() if re.search(r"request\s*url", t, re.I) and _STATE_VERB.search(t)), None)
        desc_row = next((t for t in rows.values() if re.search(r"description|описание", t, re.I) and _STATE_VERB.search(t)), None)
        probe = url_row or desc_row
        if probe:
            qs = [clean(get_row.strip().strip("|")), clean(probe.strip().strip("|"))]
            out.append(mk(doc, rids=[], criterion="correct", severity="major", scope="set",
                          title="Изменяющая операция описана методом GET",
                          quotes=qs, defect_type="design_decision",
                          explanation="Сохранение/изменение состояния должно выполняться небезопасным методом (POST/PUT/PATCH): GET по определению "
                                      "безопасен и идемпотентен, кешируется, попадает в логи с параметрами и может сработать повторно (prefetch).",
                          suggestion="Использовать PUT/POST с телом JSON и описать идемпотентность.", source="rule:API_GET_MUTATES"))
    defined = set()
    for ln in doc.lines:
        for m in re.finditer(r"\*\*(\d{3})\.?\*\*|^#{1,6}\s*(\d{3})\b", ln.text.strip()):
            defined.add(int(m.group(1) or m.group(2)))
    for ln in doc.lines:
        t = ln.text.strip()
        m = re.match(r"^#{1,6}\s*(\d{3})\.?\s+(.*)$", t)
        if m:
            code, tail = int(m.group(1)), m.group(2).lower()
            for word, exp in _CODE_WORDS.items():
                if word in tail and exp != code:
                    out.append(mk(doc, rids=[], criterion="correct", severity="minor", scope="set",
                                  title=f"Код {code} не соответствует названию «{word.title()}» ({exp})",
                                  quotes=[clean(t.lstrip('# '))], defect_type="terminology",
                                  explanation=f"Статус {code} назван «{word}», но этому названию соответствует код {exp}.",
                                  suggestion="Согласовать код ответа и его название.", source="rule:API_CODE_NAME"))
        mm = re.search(r"результат\w*\s+(\d{3})\s+или\s+(\d{3})|status\w*\s+(\d{3})\s+or\s+(\d{3})", t, re.I)
        if mm:
            for g in [x for x in mm.groups() if x]:
                if int(g) not in defined:
                    out.append(mk(doc, rids=[], criterion="complete", severity="minor", scope="set",
                                  title=f"Код ответа {g} упомянут, но не описан",
                                  quotes=[snippet(t, mm.start(), mm.end(), 40)],
                                  explanation=f"Код {g} назван успешным результатом, но раздела со структурой ответа для него нет.",
                                  suggestion="Описать ответ для этого кода или убрать упоминание.", source="rule:API_CODE_UNDEFINED"))
    ct = next((ln for ln in doc.lines if re.search(r"content-type", ln.text, re.I)), None)
    if ct:
        nxt = " ".join(x.text for x in doc.lines[ct.no:ct.no + 3])
        if re.search(r"тело\s+не\s+используется|no\s+body|body\s+is\s+not\s+used", nxt, re.I):
            m = re.search(r"тело\s+не\s+используется|no\s+body|body\s+is\s+not\s+used", nxt, re.I)
            assert m
            out.append(mk(doc, rids=[], criterion="correct", severity="minor", scope="set",
                          title="Указан Content-Type при неиспользуемом теле запроса",
                          quotes=[clean(ct.text.strip("* ")), m.group(0)],
                          explanation="Заголовок Content-Type: application/json описан для запроса, у которого тела нет — спецификация внутренне противоречива.",
                          suggestion="Убрать Content-Type или описать тело запроса.", source="rule:API_CT_NO_BODY"))
    return out


# --------------------------------------------------------------------------- domain gaps
def missing_topics(doc: Document, seg: Segmentation) -> list[tuple[str, str, str]]:
    """Topics with no keyword in any requirement (checklist/template text deliberately excluded)."""
    full = "\n".join(r.text for r in seg.requirements)
    return [(t, why, q) for t, rx, why, q in lx.DOMAIN_COMPILED if not rx.search(full)]


def domain_gap_findings(doc: Document, seg: Segmentation, anchor: str) -> list[Finding]:
    out = []
    for topic, why, q in missing_topics(doc, seg):
        out.append(mk(doc, rids=[], criterion="set_complete", severity="minor", scope="set",
                      title=f"Не охвачено: {topic}", quotes=[anchor],
                      explanation=f"В документе нет ни одного упоминания темы «{topic}» (эвристика по ключевым словам). {why}",
                      suggestion=f"Вопрос заказчику: {q}", source="rule:DOMAIN_GAP"))
    return out
