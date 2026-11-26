"""Self-evaluation of the agent on synthetic documents with known defects (precision / recall / F1).

    python -m reqvalidator.evaluation               # offline (rules only), no key needed
    python -m reqvalidator.evaluation --llm         # full pipeline with Gemini (needs GEMINI_API_KEY)
    python -m reqvalidator.evaluation --write docs-internal/EVAL.md

Scope of the metric: per-requirement defects and contradictions/injections. Document-structure findings
(missing IDs, priorities, version, keyword gap hints) are not annotated in the fixtures and are excluded.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

from .document import normalize
from .loaders import load_document
from .models import Finding
from .pipeline import run_pipeline

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "synthetic"
STRUCTURAL = {"rule:NO_ID", "rule:NO_MODAL", "rule:NO_PRIORITY", "rule:NO_VERSION", "rule:DOMAIN_GAP", "rule:DUP_ID",
              "rule:ID_GAP", "rule:TEMPLATE_UNFILLED", "rule:EMPTY_APPROVAL", "rule:PLACEHOLDER_CTX", "llm:gap"}
TYPES = ["ambiguity", "unverifiable", "contradiction", "incompleteness", "design_decision", "non_atomic",
         "placeholder", "other"]


def _tok(s: str) -> set[str]:
    return set(re.findall(r"\w{3,}", normalize(s)))


def overlaps(finding_text: str, quote: str) -> bool:
    a, b = normalize(finding_text), normalize(quote)
    if b in a or (len(a) > 12 and a in b):
        return True
    ta, tb = _tok(finding_text), _tok(quote)
    return bool(ta and tb) and len(ta & tb) / len(tb) >= 0.6 and len(ta & tb) / len(ta | tb) >= 0.5


def in_scope(f: Finding) -> bool:
    if f.severity == "info" or f.source in STRUCTURAL:
        return False
    return bool(f.scope == "requirement" and f.req_ids) or f.defect_type == "contradiction" or \
        f.source == "rule:PROMPT_INJECTION"


def evaluate(llm=None) -> dict:
    import yaml
    truth = yaml.safe_load((FIXTURES / "expected_defects.yaml").read_text(encoding="utf-8"))["documents"]
    tp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    details: list[str] = []
    for name, spec in truth.items():
        res = run_pipeline(load_document(FIXTURES / name), llm, critic=llm is not None)
        scoped = [f for f in res.findings if in_scope(f)]
        used: set[str] = set()
        for d in spec["defects"]:
            hit = next((f for f in scoped if f.defect_type in d["types"]
                        and any(overlaps(e.quote, d["quote"]) for e in f.evidence)), None)
            t = d["types"][0]
            if hit:
                tp[t] += 1
                used.add(hit.id)
            else:
                fn[t] += 1
                details.append(f"- MISS {name}:{d['id']} ({'/'.join(d['types'])}) «{d['quote'][:60]}»")
        annotated = [d["quote"] for d in spec["defects"]]
        for f in scoped:
            if f.id in used:
                continue
            # a finding that overlaps an annotated defect with a different (acceptable-alias) type is not a false alarm
            if any(overlaps(e.quote, q) for e in f.evidence for q in annotated):
                continue
            fp[f.defect_type] += 1
            details.append(f"- FALSE-POSITIVE {name}: {f.source} {f.title[:70]} «{f.evidence[0].quote[:60]}»")
    rows = []
    for t in TYPES:
        a, b, c = tp[t], fn[t], fp[t]
        if a + b + c == 0:
            continue
        p = a / (a + c) if a + c else 0.0
        r = a / (a + b) if a + b else 0.0
        rows.append((t, a, b, c, p, r, 2 * p * r / (p + r) if p + r else 0.0))
    A, B, C = sum(tp.values()), sum(fn.values()), sum(fp.values())
    P = A / (A + C) if A + C else 0.0
    R = A / (A + B) if A + B else 0.0
    return {"rows": rows, "total": (A, B, C, P, R, 2 * P * R / (P + R) if P + R else 0.0), "details": details}


def expert_recall(llm=None) -> tuple[list[tuple[str, bool, str]], float, int]:
    """How many of the team's manual expert findings for the organisers' document did the agent locate?
    A finding 'locates' an item when its evidence overlaps any item quote (type-agnostic)."""
    import yaml
    root = Path(__file__).resolve().parents[2]
    items = yaml.safe_load((root / "tests" / "fixtures" / "expert_reference.yaml").read_text(encoding="utf-8"))["items"]
    res = run_pipeline(load_document(root / "docs" / "requirements.md"), llm, critic=llm is not None)
    found = [f for f in res.findings if f.severity != "info"]
    rows = []
    for it in items:
        hit = next((f for f in found if any(overlaps(e.quote, q) for e in f.evidence for q in it["quotes"])), None)
        rows.append((it["id"], hit is not None, it["note"]))
    n = sum(1 for _i, ok, _n in rows if ok)
    return rows, n / len(rows), len(found)


def expert_markdown(mode: str, rows: list, rec: float, n_found: int) -> str:
    hit = sum(1 for _i, ok, _n in rows if ok)
    head = [f"## Экспертный эталон по docs/requirements.md ({mode})", "",
            f"Охвачено {hit} из {len(rows)} (**{rec:.0%}**); всего нарушений в отчёте: {n_found}.", "",
            "| ID | Найдено | Суть |", "| :--- | :--- | :--- |"]
    body = [f"| {i} | {'✔' if ok else '✖'} | {n} |" for i, ok, n in rows]
    nl = chr(10)
    return nl + nl.join(head + body) + nl


def to_markdown(res: dict, mode: str) -> str:
    out = [f"# Оценка качества агента ({mode})", "", f"Дата: {dt.date.today()} · фикстуры: `tests/fixtures/synthetic/` "
           "(4 документа, разметка `expected_defects.yaml`)", "",
           "| Тип дефекта | TP | FN | FP | Precision | Recall | F1 |", "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for t, a, b, c, p, r, f in res["rows"]:
        out.append(f"| {t} | {a} | {b} | {c} | {p:.2f} | {r:.2f} | {f:.2f} |")
    A, B, C, P, R, F = res["total"]
    out.append(f"| **Итого** | **{A}** | **{B}** | **{C}** | **{P:.2f}** | **{R:.2f}** | **{F:.2f}** |")
    out += ["", "Пропуски и ложные срабатывания:", ""] + (res["details"] or ["- нет"])
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="использовать Gemini (нужен GEMINI_API_KEY)")
    ap.add_argument("--write", help="записать таблицу в файл")
    ap.add_argument("--expert", action="store_true", help="охват экспертного эталона по документу организаторов")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    llm = None
    mode = "offline: только правила"
    if args.llm:
        from dotenv import load_dotenv

        from .llm.cache import ResponseCache
        from .llm.gemini import GeminiClient
        load_dotenv()
        key = os.environ.get("GEMINI_API_KEY", "")
        if not key:
            print("Нет GEMINI_API_KEY", file=sys.stderr)
            return 3
        llm = GeminiClient(key, os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
                           os.environ.get("GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"),
                           rpm=float(os.environ.get("GEMINI_RPM", 8)), cache=ResponseCache(Path(".reqvalidator_cache")))
        mode = f"полный прогон: {llm.primary_model}"
    text = to_markdown(evaluate(llm), mode)
    if args.expert:
        rows, rec, n_found = expert_recall(llm)
        text += expert_markdown(mode, rows, rec, n_found)
    print(text)
    if args.write:
        Path(args.write).write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
