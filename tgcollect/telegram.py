"""Read-only access to public Telegram posts via Telethon."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.tl.types import MessageMediaWebPage, PeerChannel

from .links import PostRef

ALBUM_WINDOW = 10  # messages on each side of the link to look for other parts of an album


def fmt_utc(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def has_file(message) -> bool:
    return message.file is not None and not isinstance(message.media, MessageMediaWebPage)


async def _with_flood_wait(coro_factory):
    """Run a Telethon call; if Telegram asks us to slow down, wait once and retry."""
    try:
        return await coro_factory()
    except FloodWaitError as e:
        await asyncio.sleep(e.seconds + 1)
        return await coro_factory()


async def fetch_post(client: TelegramClient, ref: PostRef) -> list:
    """Return the linked message plus the other messages of its album, in id order. Empty list if not found."""
    msg = await _with_flood_wait(lambda: client.get_messages(ref.channel, ids=ref.message_id))
    if msg is None:
        return []
    if not msg.grouped_id:
        return [msg]
    ids = list(range(max(1, msg.id - ALBUM_WINDOW), msg.id + ALBUM_WINDOW + 1))
    around = await _with_flood_wait(lambda: client.get_messages(ref.channel, ids=ids))
    album = [m for m in around if m is not None and m.grouped_id == msg.grouped_id]
    return sorted(album, key=lambda m: m.id) or [msg]


async def describe_forward(client: TelegramClient, message) -> str:
    """Where a forwarded post came from. Only public channels are named; private users are not recorded."""
    fwd = message.fwd_from
    if fwd is None:
        return ""
    if isinstance(fwd.from_id, PeerChannel):
        post = f"/{fwd.channel_post}" if fwd.channel_post else ""
        try:
            entity = await client.get_entity(fwd.from_id)
            username = getattr(entity, "username", None)
            if username:
                return f"https://t.me/{username}{post}"
            title = getattr(entity, "title", "") or ""
            return f"channel_id:{fwd.from_id.channel_id}{post} ({title})".strip()
        except Exception:  # entity not accessible to this account
            return f"channel_id:{fwd.from_id.channel_id}{post}"
    return "forwarded from a non-channel source (not recorded)"


async def download(client: TelegramClient, message, target: Path) -> Path:
    """Download media to `target` via a temporary file, so a broken download never looks complete."""
    tmp = target.with_name(target.name + ".part")
    result = await _with_flood_wait(lambda: client.download_media(message, file=str(tmp)))
    if result is None:
        raise RuntimeError("download returned nothing")
    os.replace(result, target)
    return target


def media_name(channel: str, message) -> str:
    ext = (message.file.ext if message.file else "") or ".bin"
    return f"{channel}_{message.id}{ext}"
