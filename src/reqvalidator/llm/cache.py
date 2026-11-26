"""Content-addressed response cache: repeat runs cost zero quota and give identical results.
It doubles as the checkpoint: after a crash, a re-run replays finished calls from disk."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


class ResponseCache:
    def __init__(self, directory: Path | None, enabled: bool = True) -> None:
        self.dir = directory
        self.enabled = enabled and directory is not None
        if self.enabled and self.dir:
            self.dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(*parts: str) -> str:
        h = hashlib.sha256()
        for p in parts:
            h.update(p.encode("utf-8"))
            h.update(b"\x00")
        return h.hexdigest()

    def get(self, key: str) -> dict | None:
        if not self.enabled or not self.dir:
            return None
        f = self.dir / f"{key}.json"
        if f.is_file():
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return None
        return None

    def put(self, key: str, payload: dict) -> None:
        if not self.enabled or not self.dir:
            return
        try:  # a cache write failure must never lose a paid response
            tmp = self.dir / f"{key}.{os.getpid()}.tmp"
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.dir / f"{key}.json")
        except OSError:
            pass
