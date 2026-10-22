"""Search public channels for posts that mention keywords in a date window.

The result is a candidates CSV for review by a person. Nothing is downloaded here:
the reviewer marks the posts to keep, and the normal collection run preserves them.
Every search is logged (channels, keywords, window, counts) so the method can be reported.
"""

from __future__ import annotations

import asyncio
import csv
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .custody import CustodyLog, utc_now
from .links import PostRef

CANDIDATE_FIELDS = [
    "keep",
    "channel",
    "message_id",
    "post_url",
    "post_time_utc",
    "media",
    "views",
    "is_forward",
    "matched",
    "text",
]
TEXT_LIMIT = 1000  # characters of post text shown for review; the full text is recorded at collection
PAUSE_BETWEEN_CHANNELS = 1  # seconds, to stay gentle with Telegram
_KEEP_NO = {"", "0", "no", "n", "false", "-", "нет", "ні"}

_CHANNEL_RE = re.compile(
    r"^(?:(?:https?://)?(?:www\.)?(?:t|telegram)\.me/(?:s/)?)?@?(?P<name>[A-Za-z0-9_]{4,64})/?$"
)


def normalize(text: str) -> str:
    return text.lower().replace("ё", "е")


def parse_channel(line: str) -> str | None:
    """'@name', 'name', 't.me/name' or 'https://t.me/s/name' -> 'name'. Private and invite links -> None."""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    m = _CHANNEL_RE.match(s)
    if not m or m.group("name").lower() in {"c", "joinchat", "addlist"}:
        return None
    return m.group("name")


def read_list(path: str | Path) -> list[str]:
    """Non-empty lines without '#' comments, duplicates removed, order kept."""
    out: list[str] = []
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and line not in out:
            out.append(line)
    return out


def compile_keywords(keywords: list[str]) -> list[tuple[str, re.Pattern]]:
    """A keyword matches at the start of a word, so a stem like 'деснян' finds every form of the word."""
    return [(k, re.compile(r"(?<!\w)" + re.escape(normalize(k)))) for k in keywords]


def match_keywords(text: str, compiled: list[tuple[str, re.Pattern]]) -> list[str]:
    t = normalize(text or "")
    return [k for k, pat in compiled if pat.search(t)]


def parse_when(value: str, end: bool = False) -> datetime:
    """'2026-10-07' or an ISO time, read as UTC. A bare date used as the end of a window includes that whole day."""
    v = value.strip()
    if len(v) == 10:
        dt = datetime.strptime(v, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return dt + timedelta(days=1) if end else dt
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def media_kind(message) -> str:
    if getattr(message, "web_preview", None) is not None:
        return ""  # a link preview, not a file
    if getattr(message, "photo", None) is not None:
        return "photo"
    if getattr(message, "video", None) is not None:
        return "video"
    if getattr(message, "document", None) is not None:
        return "file"
    return ""


def group_posts(messages: list) -> list[list]:
    """Album parts share a grouped_id; each album becomes one post. Order of first appearance is kept."""
    groups: dict[object, list] = {}
    order: list[object] = []
    for m in messages:
        key = ("album", m.grouped_id) if getattr(m, "grouped_id", None) else ("single", m.id)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(m)
    return [sorted(groups[k], key=lambda x: x.id) for k in order]


def _media_summary(kinds: list[str]) -> str:
    counts: dict[str, int] = {}
    for k in kinds:
        if k:
            counts[k] = counts.get(k, 0) + 1
    return ", ".join(f"{n} {k}" for k, n in counts.items())


async def search_channel(client, channel: str, since: datetime, until: datetime,
                         compiled: list[tuple[str, re.Pattern]], limit: int = 3000,
                         media_only: bool = False) -> tuple[int, bool, list[dict[str, object]]]:
    """Scan one channel from `until` back to `since`. Returns (messages scanned, window fully scanned, candidates)."""
    msgs = []
    complete = False
    async for m in client.iter_messages(channel, offset_date=until, limit=limit):
        if _utc(m.date) < since:
            complete = True
            break
        msgs.append(m)
    else:
        complete = len(msgs) < limit  # the channel ran out of messages before the limit

    cands: list[dict[str, object]] = []
    for group in group_posts(msgs):
        text = next((x.message for x in group if getattr(x, "message", None)), "") or ""
        hits = match_keywords(text, compiled)
        if not hits:
            continue
        kinds = [media_kind(x) for x in group]
        if media_only and not any(kinds):
            continue
        main = next((x for x in group if getattr(x, "message", None)), group[0])
        ref = PostRef(channel=channel, message_id=main.id)
        cands.append({
            "keep": "",
            "channel": channel,
            "message_id": main.id,
            "post_url": ref.url,
            "post_time_utc": _utc(main.date).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "media": _media_summary(kinds),
            "views": main.views if getattr(main, "views", None) is not None else "",
            "is_forward": "yes" if getattr(main, "fwd_from", None) else "",
            "matched": "; ".join(hits),
            "text": text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT] + "…",
        })
    return len(msgs), complete, cands


def write_candidates(path: str | Path, rows: list[dict[str, object]]) -> None:
    """UTF-8 with BOM so Excel opens Cyrillic correctly."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CANDIDATE_FIELDS, extrasaction="ignore")
        w.writeheader()
        for row in rows:
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in CANDIDATE_FIELDS})


def read_candidates(path: str | Path) -> tuple[list[PostRef], int]:
    """Posts marked to keep (any mark in 'keep' except 0/no/-). Works after saving in Excel (; or , and any encoding).

    Returns (refs in file order, number of rows read).
    """
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    first = text.splitlines()[0] if text else ""
    delim = max([",", ";", "\t"], key=first.count)
    reader = csv.DictReader(text.splitlines(), delimiter=delim)
    refs: list[PostRef] = []
    seen: set[tuple[str, int]] = set()
    n = 0
    for row in reader:
        n += 1
        if (row.get("keep") or "").strip().lower() in _KEEP_NO:
            continue
        try:
            ref = PostRef(channel=row["channel"].strip(), message_id=int(row["message_id"]))
        except (KeyError, ValueError, AttributeError):
            continue
        key = (ref.channel.lower(), ref.message_id)
        if key not in seen:
            seen.add(key)
            refs.append(ref)
    return refs, n


async def search(client, channels: list[str], keywords: list[str], since: datetime, until: datetime,
                 case: str, cases_dir: Path, limit: int = 3000, media_only: bool = False) -> dict[str, object]:
    case_dir = cases_dir / case
    log = CustodyLog(case_dir / "search_log.jsonl", case)
    compiled = compile_keywords(keywords)
    stamp = utc_now().replace("-", "").replace(":", "")
    out = case_dir / f"candidates_{stamp}.csv"
    log.write("search_start", channels=channels, keywords=keywords,
              since_utc=since.strftime("%Y-%m-%dT%H:%M:%SZ"), until_utc=until.strftime("%Y-%m-%dT%H:%M:%SZ"),
              limit_per_channel=limit, media_only=media_only)

    found: list[dict[str, object]] = []
    stats: dict[str, object] = {"channels": 0, "scanned": 0, "candidates": 0, "errors": 0, "incomplete": [], "file": str(out)}
    for ch in channels:
        try:
            scanned, complete, cands = await search_channel(client, ch, since, until, compiled, limit, media_only)
        except Exception as e:  # channel renamed, private, deleted, or network
            stats["errors"] += 1
            log.write("search_channel", result="error", channel=ch, error=str(e))
            print(f"  ! {ch}: {e}")
            continue
        stats["channels"] += 1
        stats["scanned"] += scanned
        if not complete:
            stats["incomplete"].append(ch)
        log.write("search_channel", channel=ch, scanned=scanned, matched=len(cands), window_complete=complete)
        print(f"  {ch}: {scanned} message(s) scanned, {len(cands)} match(es)" + ("" if complete else " — limit reached, window not fully scanned"))
        found.extend(cands)
        await asyncio.sleep(PAUSE_BETWEEN_CHANNELS)

    found.sort(key=lambda r: (str(r["post_time_utc"]), str(r["channel"]).lower(), int(r["message_id"])))
    write_candidates(out, found)
    stats["candidates"] = len(found)
    log.write("search_end", candidates=len(found), file=out.name, errors=stats["errors"], incomplete=stats["incomplete"])
    return stats
