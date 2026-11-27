"""Self-contained HTML report: collapsible sections, severity filter, highlighted quotes."""
from __future__ import annotations

from html import escape as e

from ..criteria import SEVERITIES, SEVERITY_ICON, SEVERITY_RU, criterion_label
from ..models import Finding
from ..pipeline import RunResult

CSS = """
:root{--bg:#fff;--fg:#1d2330;--mut:#667085;--bd:#e4e7ec;--card:#f9fafb;--q:#fff4cc;--critical:#d92d20;--major:#f79009;--minor:#eab308;--info:#98a2b3}
@media (prefers-color-scheme:dark){:root{--bg:#10141c;--fg:#e6e9f0;--mut:#98a2b3;--bd:#2a3140;--card:#171c27;--q:#4a3f12}}
body{font:15px/1.55 system-ui,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg);max-width:1100px;margin:0 auto;padding:24px 16px}
h1{font-size:26px}h2{margin-top:36px;border-bottom:1px solid var(--bd);padding-bottom:6px}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid var(--bd);padding:6px 8px;text-align:left;vertical-align:top}th{background:var(--card)}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:12px 14px;margin:12px 0}
.f{border-left:5px solid var(--info);padding:8px 12px;margin:10px 0;background:var(--bg);border-radius:6px}
.f.critical{border-color:var(--critical)}.f.major{border-color:var(--major)}.f.minor{border-color:var(--minor)}
mark{background:var(--q);color:inherit;padding:0 2px;border-radius:3px}.mut{color:var(--mut)}
.light{font-size:20px;font-weight:700}.bar{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0;position:sticky;top:0;background:var(--bg);padding:8px 0;z-index:5}
button{border:1px solid var(--bd);background:var(--card);color:var(--fg);padding:4px 10px;border-radius:999px;cursor:pointer}button.on{outline:2px solid var(--major)}
details>summary{cursor:pointer;font-weight:600}code{background:var(--card);padding:1px 4px;border-radius:4px}
"""
JS = """
const on=new Set(['critical','major','minor','info']);
document.querySelectorAll('button[data-s]').forEach(b=>b.onclick=()=>{const s=b.dataset.s;on.has(s)?on.delete(s):on.add(s);b.classList.toggle('on',on.has(s));
document.querySelectorAll('.f').forEach(f=>f.style.display=on.has(f.dataset.s)?'':'none');});
document.querySelectorAll('button[data-s]').forEach(b=>b.classList.add('on'));
"""


def _f(f: Finding) -> str:
    ev = "".join(f"<div class='mut'>Цитата: <mark>{e(x.quote)}</mark> — {e(x.location or 'место не определено')}</div>" for x in f.evidence)
    return (f"<div class='f {f.severity}' data-s='{f.severity}'><b>{e(f.id)}</b> {SEVERITY_ICON[f.severity]} {e(SEVERITY_RU[f.severity])} · "
            f"<span class='mut'>{e(criterion_label(f.criterion))}</span><br><b>{e(f.title)}</b>"
            f"{'<br>Требования: ' + e(', '.join(f.req_ids)) if f.req_ids else ''}{ev}"
            f"<div>Почему: {e(f.explanation)}</div>"
            f"{'<div>Исправление: ' + e(f.suggestion) + '</div>' if f.suggestion else ''}"
            f"{'<div>Критерий приёмки: ' + e(f.acceptance_hint) + '</div>' if f.acceptance_hint else ''}"
            f"{'<div class=mut>Критик: ' + e(f.critic_note) + '</div>' if f.critic_note else ''}</div>")


def build_html(r: RunResult) -> str:
    p, sc = r.passport, r.score
    questions = sorted(
        [f for f in r.findings if f.scope == "set" and f.criterion == "set_complete"
         and f.suggestion.partition(":")[0].strip().casefold() == "вопрос заказчику"],
        key=lambda f: (-f.priority, f.id),
    )[:5]
    parts = [f"<h1>Отчёт о проверке требований</h1><p class='mut'>{e(p['title'])} · сформировано агентом {e(p['agent'])}</p>",
             f"<div class='card'><div class='light'>{e(sc.light_ru)}</div>Индекс качества RQS: <b>{sc.rqs}/100</b> · "
             f"требований: {len(r.seg.requirements)} · "
             + " · ".join(f"{SEVERITY_ICON[s]} {sc.counts[s]}" for s in SEVERITIES) + "</div>",
             "<h2>Паспорт запуска</h2><table>" + "".join(
                 f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in [
                     ("Документ", p["document"]), ("SHA-256", p["sha256"]), ("Дата", p["date"]), ("Агент", p["agent"]),
                     ("Модель", p["model"]), ("Режим", p["mode"]), ("Промпты", p["prompt_version"]),
                     ("Запросы/кэш", f"{p['requests']}/{p['cache_hits']}"), ("Токены", p["tokens"]),
                     ("Отброшено неподтверждённых", p["unverified_dropped"]), ("Отклонено критиком", p["critic_rejected"])]) + "</table>",
             "<h2>Таблица сегментации</h2><table><tr><th>ID отчёта</th><th>ID в документе</th><th>Место</th><th>Формулировка</th></tr>"
             + "".join(f"<tr><td>{e(x.rid)}</td><td>{e(x.doc_id or '— (присвоен)')}</td><td>строка {x.line_start}</td><td>{e(x.short)}</td></tr>"
                       for x in r.seg.requirements) + "</table>",
             "<div class='bar'>" + "".join(f"<button data-s='{s}'>{SEVERITY_ICON[s]} {e(SEVERITY_RU[s])}</button>" for s in SEVERITIES) + "</div>",
             "<h2>Проверка требований</h2>"]
    if questions:
        parts.insert(2, "<div class='card'><b>Вопросы заказчику для уточнения</b><ol>"
                     + "".join(f"<li><b>{e(f.id)}</b> — {e(f.suggestion.partition(':')[2].strip())}</li>"
                              for f in questions) + "</ol></div>")
    by_req: dict[str, list[Finding]] = {}
    for f in r.findings:
        if f.scope == "requirement" and f.req_ids:
            by_req.setdefault(f.req_ids[0], []).append(f)
    for x in r.seg.requirements:
        fs = by_req.get(x.rid, [])
        parts.append(f"<details class='card'{' open' if any(f.severity in ('critical', 'major') for f in fs) else ''}>"
                     f"<summary>{e(x.rid)} · {e(x.doc_id or 'без ID')} — {e(x.short)} {'✖' if fs else '✔'}</summary>"
                     f"<p class='mut'>{e(x.text[:500])}</p>{''.join(_f(f) for f in fs) or '<p>Нарушений не выявлено.</p>'}</details>")
    parts.append("<h2>Проверка набора в целом</h2>")
    parts.extend(_f(f) for f in r.findings if not (f.scope == "requirement" and f.req_ids))
    if r.clarifications:
        parts.append("<h2>Ответы заказчика (интерактивное уточнение)</h2>"
                     "<p>Ответы зафиксированы как контекст для команды. Исходная оценка не пересчитана: "
                     "внесите согласованные решения в документ требований и запустите агента повторно.</p>"
                     "<table><tr><th>ID вопроса</th><th>Вопрос</th><th>Ответ заказчика</th></tr>"
                     + "".join(f"<tr><td>{e(c.finding_id)}</td><td>{e(c.question)}</td><td>{e(c.answer)}</td></tr>"
                              for c in r.clarifications) + "</table>")
    return (f"<!doctype html><html lang='ru'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Отчёт: {e(p['title'])}</title><style>{CSS}</style></head><body>{''.join(parts)}<script>{JS}</script></body></html>")
