"""Quality criteria from ISO/IEC/IEEE 29148:2018 (5.2.5, 5.2.6) and IEEE Std 830-1998 (4.3)."""
from __future__ import annotations

from dataclasses import dataclass

DEFECT_TYPES = {
    "ambiguity": "Неоднозначность",
    "unverifiable": "Непроверяемость",
    "contradiction": "Противоречие",
    "incompleteness": "Неполнота / пропуск",
    "design_decision": "Проектное решение вместо «что»",
    "non_atomic": "Неатомарность",
    "placeholder": "Незаполненный шаблон / заглушка",
    "terminology": "Терминология",
    "traceability": "Трассируемость / версионность",
    "other": "Прочее",
}


@dataclass(frozen=True)
class Criterion:
    key: str
    ru: str
    en: str
    ref: str
    scope: str  # "requirement" | "set"
    defect_type: str
    definition: str


CRITERIA: dict[str, Criterion] = {c.key: c for c in [
    Criterion("necessary", "Необходимое", "Necessary", "29148 п. 5.2.5", "requirement", "other",
              "Требование нужно для цели системы; без него чего-то существенного не хватает."),
    Criterion("appropriate", "Уместное (без проектных решений)", "Appropriate / implementation-free",
              "29148 п. 5.2.5", "requirement", "design_decision",
              "Требование говорит «что», а не «как»: не диктует технологию, структуру или алгоритм без необходимости."),
    Criterion("unambiguous", "Однозначное", "Unambiguous", "29148 п. 5.2.5; IEEE 830 п. 4.3.2",
              "requirement", "ambiguity", "Допускает единственное толкование; нет расплывчатых слов и неопределённых ссылок."),
    Criterion("complete", "Полное", "Complete", "29148 п. 5.2.5; IEEE 830 п. 4.3.3", "requirement",
              "incompleteness", "Содержит всё нужное для реализации и проверки: условия, значения, границы, ошибки."),
    Criterion("singular", "Единичное (атомарное)", "Singular", "29148 п. 5.2.5", "requirement",
              "non_atomic", "Содержит одно требование; несколько обязательств разнесены."),
    Criterion("feasible", "Реализуемое", "Feasible", "29148 п. 5.2.5", "requirement", "other",
              "Можно выполнить в рамках ограничений проекта, технологий и бюджета."),
    Criterion("verifiable", "Проверяемое", "Verifiable", "29148 п. 5.2.5; IEEE 830 п. 4.3.6",
              "requirement", "unverifiable", "Можно объективно проверить (тест, анализ, осмотр) по измеримому критерию."),
    Criterion("correct", "Корректное", "Correct", "29148 п. 5.2.5; IEEE 830 п. 4.3.1", "requirement",
              "other", "Точно отражает потребность заинтересованных сторон и не содержит фактических ошибок."),
    Criterion("conforming", "Соответствует шаблону", "Conforming", "29148 п. 5.2.5 и 5.2.4", "requirement",
              "placeholder", "Оформлено по шаблону («Система должна …»), содержит атрибуты (ID, приоритет и т. п.)."),
    Criterion("set_complete", "Полнота набора", "Complete (set)", "29148 п. 5.2.6; IEEE 830 п. 4.3.3",
              "set", "incompleteness", "Набор покрывает все потребности, режимы, ошибки и нефункциональные аспекты."),
    Criterion("set_consistent", "Согласованность набора", "Consistent (set)", "29148 п. 5.2.6; IEEE 830 п. 4.3.4",
              "set", "contradiction", "Требования не противоречат друг другу; термины и единицы едины."),
    Criterion("set_feasible", "Реализуемость набора", "Feasible (set)", "29148 п. 5.2.6", "set", "other",
              "Весь набор можно реализовать вместе в заданных ограничениях."),
    Criterion("set_comprehensible", "Понятность набора", "Comprehensible (set)", "29148 п. 5.2.6", "set",
              "terminology", "Набор понятен целевой аудитории; термины определены и используются единообразно."),
    Criterion("set_validatable", "Возможность валидации набора", "Validatable (set)", "29148 п. 5.2.6", "set",
              "unverifiable", "Можно подтвердить, что набор удовлетворяет потребностям заказчика (критерии приёмки)."),
    Criterion("ranked", "Ранжирование по важности/стабильности", "Ranked", "IEEE 830 п. 4.3.5", "set",
              "traceability", "Требования имеют приоритет и/или признак стабильности."),
    Criterion("modifiable", "Модифицируемость и версионность", "Modifiable", "IEEE 830 п. 4.3.7", "set",
              "traceability", "Структура позволяет изменять документ; зафиксированы версия и история изменений."),
    Criterion("traceable", "Трассируемость", "Traceable", "IEEE 830 п. 4.3.8; 29148 п. 5.2.6", "set",
              "traceability", "Есть уникальные ID и связи с источником (бизнес-требование, задача, тест)."),
]}

SEVERITIES = ("critical", "major", "minor", "info")
SEVERITY_RU = {"critical": "Критично", "major": "Существенно", "minor": "Незначительно", "info": "Замечание"}
SEVERITY_ICON = {"critical": "🔴", "major": "🟠", "minor": "🟡", "info": "⚪"}
SEVERITY_WEIGHT = {"critical": 10, "major": 5, "minor": 2, "info": 0}
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}


def criterion_label(key: str) -> str:
    c = CRITERIA.get(key)
    return f"{c.ru} ({c.en}; {c.ref})" if c else key


def defect_type_for(criterion: str) -> str:
    c = CRITERIA.get(criterion)
    return c.defect_type if c else "other"
