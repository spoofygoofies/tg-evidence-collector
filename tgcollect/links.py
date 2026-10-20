"""Parse Telegram post links."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# Accepts t.me/<channel>/<id>, t.me/s/<channel>/<id>, with or without https://, www., query strings.
_LINK_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(?:s/)?(?P<channel>[A-Za-z0-9_]{4,64})/(?P<id>\d+)(?:[/?#].*)?$"
)


@dataclass(frozen=True)
class PostRef:
    channel: str
    message_id: int

    @property
    def url(self) -> str:
        return f"https://t.me/{self.channel}/{self.message_id}"


def parse_link(text: str) -> PostRef | None:
    """Return a PostRef for a public post link, or None if the line is not one.

    Private links (t.me/c/...) and invite links are not supported on purpose:
    the tool only reads public channels.
    """
    line = text.strip()
    if not line or line.startswith("#"):
        return None
    m = _LINK_RE.match(line)
    if not m or m.group("channel").lower() == "c":
        return None
    return PostRef(channel=m.group("channel"), message_id=int(m.group("id")))


def read_links(path: str | Path) -> tuple[list[PostRef], list[str]]:
    """Read a links file. Returns (unique post refs in file order, lines that could not be parsed)."""
    refs: list[PostRef] = []
    bad: list[str] = []
    seen: set[tuple[str, int]] = set()
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ref = parse_link(line)
        if ref is None:
            bad.append(line)
            continue
        key = (ref.channel.lower(), ref.message_id)
        if key not in seen:
            seen.add(key)
            refs.append(ref)
    return refs, bad
