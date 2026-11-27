"""Report renderers: Markdown (primary, RU), self-contained HTML, JSON."""
from __future__ import annotations

import json
from pathlib import Path

from ..pipeline import RunResult
from .html import build_html
from .markdown import build_markdown


def build_json(r: RunResult) -> str:
    data = {
        "passport": r.passport,
        "score": {"rqs": r.score.rqs, "light": r.score.light, "verdict": r.score.verdict, "counts": r.score.counts,
                  "q_req": r.score.q_req, "q_set": r.score.q_set, "by_criterion": r.score.by_criterion},
        "requirements": [x.model_dump() for x in r.seg.requirements],
        "excluded_blocks": [{"line": b.line_start, "reason": why, "text": b.text} for b, why in r.seg.context],
        "findings": [f.model_dump() for f in r.findings],
        "clarifications": [c.model_dump() for c in r.clarifications],
        "rejected_by_critic": [f.model_dump() for f in r.rejected_by_critic],
        "dropped_unverified": r.vstats.dropped,
        "warnings": r.warnings,
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def write_reports(r: RunResult, output: Path, fmt: str) -> list[Path]:
    """`md`/`html`/`json` write exactly to `output`; `all` writes md to `output` plus .html/.json beside it."""
    output.parent.mkdir(parents=True, exist_ok=True)
    renderers = {"md": build_markdown, "html": build_html, "json": build_json}
    targets = {fmt: output} if fmt != "all" else {"md": output, "html": output.with_suffix(".html"),
                                                  "json": output.with_suffix(".json")}
    for f, path in targets.items():
        path.write_text(renderers[f](r), encoding="utf-8")
    return list(targets.values())
