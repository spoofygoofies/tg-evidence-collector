"""sources.csv — one row per collected file (or per post without media)."""

from __future__ import annotations

import csv
from pathlib import Path

FIELDS = [
    "case",
    "channel",
    "message_id",
    "post_url",
    "post_time_utc",
    "edit_time_utc",
    "collected_utc",
    "file_name",
    "sha256",
    "size_bytes",
    "mime",
    "duration_s",
    "views",
    "forwarded_from",
    "post_text",
    "archived_url",
    "archive_status",
    "tool_version",
    "notes",
]


def load_rows(path: str | Path) -> list[dict[str, str]]:
    p = Path(path)
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def collected_posts(path: str | Path) -> set[tuple[str, int]]:
    """(channel, message_id) pairs already in the CSV — used to skip them on a rerun."""
    out: set[tuple[str, int]] = set()
    for row in load_rows(path):
        try:
            out.add((row["channel"].lower(), int(row["message_id"])))
        except (KeyError, ValueError):
            continue
    return out


def known_hashes(path: str | Path) -> set[str]:
    return {row["sha256"] for row in load_rows(path) if row.get("sha256")}


def append_rows(path: str | Path, rows: list[dict[str, object]]) -> None:
    """Append rows; writes the header once. UTF-8 with BOM so Excel opens Cyrillic correctly."""
    p = Path(path)
    new_file = not p.exists() or p.stat().st_size == 0
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", newline="", encoding="utf-8-sig" if new_file else "utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        if new_file:
            w.writeheader()
        for row in rows:
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in FIELDS})
