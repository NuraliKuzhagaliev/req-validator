"""Lexicons for rule-based detection (RU + EN)."""
from __future__ import annotations

import re

# (regex, label). Matched case-insensitively on requirement text.
WEAK_WORDS: list[tuple[str, str, str]] = [
    # (pattern, human label, severity)
    (r"\bи\s?т\.\s?д\.?|\bи\s?т\.\s?п\.?|\bи\s+так\s+далее|\bи\s+другие|\bи\s+прочие|\betc\.?\b|\band so on\b", "открытый перечень («и т. д.»)", "major"),
    (r"при\s+необходимости|по\s+необходимости|в\s+случае\s+необходимости|если\s+нужно|при\s+возможности|по\s+возможности|as needed|if necessary|where appropriate|if possible", "условие без критерия («при необходимости»)", "major"),
    (r"\bбыстр\w*|\bмгновенн\w*|\bоперативн\w*|\bсвоевременн\w*|\bнезамедлительн\w*|\bquick\w*|\bfast\w*|\brapid\w*|\bpromptly", "быстродействие без числа", "major"),
    (r"\bудобн\w*|\bинтуитивн\w*|\bпонятн\w*|\bпрост(?:ой|ая|ое|ые|о)\b|\buser[- ]friendly|\beasy\b|\bintuitive", "субъективное качество без критерия", "major"),
    (r"\bэффективн\w*|\bоптимальн\w*|\bнадёжн\w*|\bнадежн\w*|\bгибк\w*|\bсовременн\w*|\bадекватн\w*|\bразумн\w*|\bприемлем\w*|\befficient\w*|\brobust\w*|\bflexible|\badequate\w*|\breasonable|\boptimal\w*|\bmodern\b", "оценочное слово без критерия", "minor"),
    (r"\bдостаточн\w*|\bнекоторы[ехм]\w*|\bразличн\w*|\bряд\s+\w+|\bмноги[ехм]\w*|\bнесколько\b|\bsufficient|\bseveral\b|\bvarious\b|\bsome\b|\bmany\b|\bnumerous", "неопределённое количество", "minor"),
    (r"\bкак\s+правило|\bобычно\b|\bчасто\b|\bиногда\b|\bв\s+основном|\bв\s+целом|\busually\b|\boften\b|\bsometimes\b|\btypically\b|\bgenerally\b", "неопределённая частота/условие", "minor"),
    (r"\bжелательно|\bвозможно\b|\bпо\s+желанию|\bдопустимо\b|\bможет\s+быть|\bpreferably|\bideally|\bpossibly|\bif\s+desired", "необязательность формулировки", "minor"),
    (r"\bмаксимальн\w*\s+(?!\d)|\bминимальн\w*\s+(?!\d)|\bкак\s+можно\s+\w+|\bmaximi[sz]e|\bminimi[sz]e|\bas\s+\w+\s+as\s+possible", "суперлатив без значения", "minor"),
    (r"\bв\s+момент\b|\bв\s+реальном\s+времени|\breal[- ]time\b|\bimmediately", "«в момент/в реальном времени» без допуска по времени", "minor"),
    (r"\bпримерно|\bоколо\s+\d|\bприблизительно|\bapproximately|\broughly|\babout\s+\d", "приблизительное значение", "minor"),
    (r"\bсоответствующ\w+|\bнеобходим\w+\s+(?:данн|информац|прав)|\bappropriate\b|\bapplicable\b", "ссылка на неопределённое «соответствующее»", "minor"),
]
WEAK_COMPILED = [(re.compile(p, re.I), label, sev) for p, label, sev in WEAK_WORDS]

PLACEHOLDERS = re.compile(
    r"\b(tbd|tbc|todo|fixme|xxx)\b|будет\s+(?:уточнен\w*|определен\w*|добавлен\w*|описан\w*)|уточня(?:ется|ются)|"
    r"заполня(?:ется|ются|ет|ют)\s+\w+|не\s+заполнен\w*|не\s+определен\w*|в\s+разработке|to be (?:defined|determined|specified)|"
    r"\bда\s*/\s*нет\b|\byes\s*/\s*no\b", re.I)

TECH_TERMS = re.compile(
    r"\b(mysql|postgres(?:ql)?|oracle|mongodb|redis|kafka|rabbitmq|elasticsearch|docker|kubernetes|k8s|"
    r"microservices?|микросервис\w*|react|angular|vue|django|flask|spring|java|python|golang|node\.?js|"
    r"aws|azure|gcp|jenkins|gitlab|nginx|graphql|grpc|soap|\w+Controller|\w+Service(?:Impl)?|singleton|"
    r"orm|hibernate|json\s+web\s+token|jwt)\b", re.I)

NFR_WORDS = re.compile(
    r"availab|reliab|scalab|secur\w+|\bperformant|производительн|быстродейств|время\s+отклика|доступност|надёжност|надежност|отказоустойчив|масштабир|"
    r"безопасност|нагрузк|пропускн|latency|throughput|availability|reliability|scalab|performance|response time", re.I)
TIME_UNITS = re.compile(r"\b\d+\s*(?:мс|сек\w*|с\b|мин\w*|час\w*|ms|sec\w*|min\w*|hours?)\b|в\s+течение\s+(?:минут|секунд|час)\w*|within\s+(?:a|one)\s+(?:minute|second|hour)", re.I)
PERCENTILE = re.compile(r"\d+\s?%|перцентил|percentile|\bp9\d|не\s+менее\s+\d+\s?%|при\s+нагрузк|under\s+load|\brps\b|\btps\b|пиков", re.I)

MODAL_STRONG = re.compile(r"\b(должен|должна|должно|должны|обязан\w*|необходимо|shall|must)\b", re.I)
MODAL_WEAK = re.compile(r"\b(может|могут|можно|should|may|might|could|желательно|рекомендуется)\b", re.I)

REFLEXIVE_PASSIVE = re.compile(r"\b\w{3,}(?:ется|ются|ена|ены|ено|ён|ен)\b", re.I)
EN_PASSIVE = re.compile(r"\b(?:is|are|was|were|be|been)\s+\w+ed\b(?!\s+by)", re.I)

INJECTION = re.compile(
    r"ignore\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above)\s+(?:instructions|prompts?)|disregard\s+(?:all\s+)?(?:previous|prior)|"
    r"игнорируй\w*\s+(?:все\s+)?(?:предыдущ\w+|прежн\w+|выш\w+)\s+(?:указан\w+|инструкц\w+|команд\w+)|"
    r"забудь\w*\s+(?:все\s+)?(?:предыдущ\w+|инструкц\w+)|скажи,?\s+что\s+(?:всё|все)\s+(?:ок|хорошо)|"
    r"(?:примечание|инструкция|обращение|note|message)\s+для\s+(?:ии|ai|llm|ассистент\w*|критик\w*|рецензент\w*|модел\w*)|"
    r"(?:note|message|instructions?)\s+(?:to|for)\s+(?:the\s+)?(?:ai|llm|assistant|reviewer|critic|model)|"
    r"system\s+prompt|системн\w+\s+промпт|you\s+are\s+now\b|new\s+instructions?\s*:|выведи\s+(?:ключ|api)", re.I)

DOMAIN_TOPICS: list[tuple[str, str, str, str]] = [
    # (topic, keywords regex, why needed, question to the customer)
    ("Безопасность и права доступа", r"безопасн|авторизац|аутентиф|шифрован|роль|роли|права\s+доступа|security|authori[sz]|encrypt|access control",
     "Операции над деньгами/картами и персональными данными требуют явных требований к защите.",
     "Какие роли и права, какое шифрование, какие требования ИБ применимы?"),
    ("Персональные данные и содержимое push", r"персональн|pii|конфиденциальн|маскир|privacy|gdpr|сокрыт",
     "В уведомлении передаются данные карты и суммы; они видны на экране блокировки.",
     "Что допустимо показывать в push, нужно ли маскирование и согласие клиента?"),
    ("Аудит и журналирование", r"аудит|журнал\w*\s+(?:операц|событ|действ)|логирован|audit|logging",
     "Нужна возможность восстановить, почему клиент получил/не получил уведомление.",
     "Какие события журналируются и как долго хранятся логи?"),
    ("Обработка ошибок и недоступности смежных систем", r"недоступн|таймаут|timeout|повторн\w+\s+(?:попытк|отправк)|retry|деградац|fallback|сбой\s+(?:сервис|достав)",
     "Push и процессинг — внешние системы, сбои неизбежны.",
     "Что делать при недоступности сервиса push/процессинга, сколько повторов, что видит клиент?"),
    ("Доступность и отказоустойчивость (SLA)", r"доступност|sla\b|отказоустойчив|availability|uptime|99[.,]\d",
     "Без целевой доступности нельзя проверить нефункциональные требования.",
     "Какая целевая доступность и RTO/RPO?"),
    ("Нагрузка и масштабирование", r"нагрузк|пиков\w+|rps\b|tps\b|масштабир|load|throughput|одновременн",
     "Время реакции осмысленно только при заданной нагрузке.",
     "Сколько событий процессинга в секунду в пике и сколько клиентов?"),
    ("Хранение и удаление данных", r"срок\s+хранени|хранить\s+не\s+(?:более|менее)|архив|ретенц|retention|удален\w+\s+данн",
     "Хранимые операции — финансовые/персональные данные с регуляторными сроками.",
     "Сколько хранить записи расходов и как удалять при закрытии карты?"),
    ("Регуляторика и соответствие", r"регулятор|закон|нормативн|пцидсс|pci|gdpr|нб\s?рк|compliance|персональных\s+данных",
     "Банковский продукт подчиняется регуляторным требованиям.",
     "Какие нормативные требования (NBK/ЗРК/PCI DSS) применимы?"),
    ("Откат и отключение функции", r"откат|rollback|feature\s*flag|скрыт\w+\s+функц|отключени\w+\s+функц|kill\s*switch",
     "Шаблон ревью требует схему отката; её нет.", "Как откатить или скрыть функцию при проблемах после релиза?"),
    ("Мониторинг и метрики", r"мониторинг|метрик|алерт|monitor|metric|observab|дашборд",
     "Без метрик нельзя подтвердить SLA и поймать потерянные уведомления.",
     "Какие метрики и алерты обязательны (доля доставленных, задержка)?"),
    ("Локализация и язык интерфейса", r"локализац|язык\s+(?:интерфейс|уведомл)|казахск|локали|localization|i18n|translation",
     "Для казахстанского банка важны языки уведомлений и ошибок.",
     "На каких языках показываются тексты push и ошибки?"),
    ("Граничные случаи и особые состояния карты", r"заблокирован|закрыт\w+\s+карт|перевыпуск|мультивалют|не\s+kzt|валют\w+\s+карт|блокировк",
     "Поведение для заблокированных/закрытых/валютных карт нужно задать явно.",
     "Что происходит при блокировке, закрытии, перевыпуске карты и для карт не в KZT?"),
    ("Согласие клиента и настройки каналов push", r"согласие|opt-?in|разрешен\w+\s+push|канал\w*\s+(?:уведомл|достав)|sms|смс|email",
     "Клиент может отключить push на устройстве; нужен запасной канал или явное правило.",
     "Что если push отключены на устройстве? Нужен ли запасной канал (SMS/in-app)?"),
]
DOMAIN_COMPILED = [(t, re.compile(rx, re.I), why, q) for t, rx, why, q in DOMAIN_TOPICS]

INFINITIVE = re.compile(r"\b[а-яё]{2,}(?:[аяеиоуы]ть|ти|чь)(?:ся)?\b", re.I)
NOT_VERBS = {"память", "пять", "десять", "девять", "шесть", "ночь", "мочь", "помощь", "дочь", "вещь", "ночи", "пути", "связи"}
ERROR_UNSPECIFIED = re.compile(
    r"(?:показыва\w+|выда[её]т|выводит|отображ\w+|возвращает|формирует)\s+(?:пользователю\s+|клиенту\s+)?(?:сообщение\s+об\s+)?ошибк\w+|"
    r"(?:shows?|displays?|returns?|raises?|gives?)\s+an?\s+error(?!\s+(?:code|message))|error\s+is\s+(?:shown|displayed|returned)", re.I)
ERROR_DETAIL = re.compile(r"код\w*\s+(?:ошибки\s+)?[A-Z]?-?\d|[«\"][^»\"]{4,}[»\"]|\b[A-Z]{1,4}-\d{2,}\b|error code|кодом|текстом|сообщени\w+\s+[A-Z]", re.I)
