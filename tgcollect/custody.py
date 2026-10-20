"""custody_log.jsonl — append-only log of every action."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import __version__


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class CustodyLog:
    def __init__(self, path: str | Path, case: str):
        self.path = Path(path)
        self.case = case
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, action: str, result: str = "ok", **details: object) -> None:
        entry = {
            "ts_utc": utc_now(),
            "case": self.case,
            "action": action,
            "result": result,
            "tool_version": __version__,
            **details,
        }
        # Opened in append mode only; earlier lines are never rewritten.
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
