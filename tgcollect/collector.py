"""Collection run: links → original files, hashes, archive copies, sources.csv, custody log."""

from __future__ import annotations

import asyncio
from pathlib import Path

from telethon import TelegramClient

from . import __version__, archive, records
from .custody import CustodyLog, utc_now
from .hashing import make_read_only, sha256_file
from .links import PostRef
from .telegram import describe_forward, download, fetch_post, fmt_utc, has_file, media_name

PAUSE_BETWEEN_POSTS = 2  # seconds, to stay gentle with Telegram
PAUSE_AFTER_ARCHIVE = 15  # seconds, to stay gentle with the Wayback Machine


async def collect(client: TelegramClient, refs: list[PostRef], case: str, cases_dir: Path,
                  do_archive: bool = True) -> dict[str, int]:
    case_dir = cases_dir / case
    raw_dir = case_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    csv_path = case_dir / "sources.csv"
    log = CustodyLog(case_dir / "custody_log.jsonl", case)

    done = records.collected_posts(csv_path)
    hashes = records.known_hashes(csv_path)
    stats = {"posts": 0, "files": 0, "skipped": 0, "not_found": 0, "errors": 0}

    log.write("run_start", links=len(refs), archive=do_archive)
    for ref in refs:
        key = (ref.channel.lower(), ref.message_id)
        if key in done:
            stats["skipped"] += 1
            log.write("skip_already_collected", post_url=ref.url)
            continue
        try:
            messages = await fetch_post(client, ref)
        except Exception as e:  # network, access, deleted channel
            stats["errors"] += 1
            log.write("fetch_post", result="error", post_url=ref.url, error=str(e))
            print(f"  ! {ref.url}: {e}")
            continue
        if not messages:
            stats["not_found"] += 1
            log.write("fetch_post", result="not_found", post_url=ref.url)
            print(f"  ? {ref.url}: not found (deleted or not public)")
            continue

        main = next((m for m in messages if m.id == ref.message_id), messages[0])
        text = next((m.message for m in messages if m.message), "") or ""
        base = {
            "case": case,
            "channel": ref.channel,
            "message_id": ref.message_id,
            "post_url": ref.url,
            "post_time_utc": fmt_utc(main.date),
            "edit_time_utc": fmt_utc(main.edit_date),
            "views": main.views if main.views is not None else "",
            "forwarded_from": await describe_forward(client, main),
            "post_text": text,
            "tool_version": __version__,
        }
        log.write("fetch_post", post_url=ref.url, parts=len(messages))

        rows: list[dict[str, object]] = []
        for m in messages:
            if not has_file(m):
                continue
            name = media_name(ref.channel, m)
            target = raw_dir / name
            notes = ""
            try:
                if target.exists():
                    notes = "file already present in raw/, not downloaded again"
                else:
                    await download(client, m, target)
                    make_read_only(target)
                digest = sha256_file(target)
            except Exception as e:
                stats["errors"] += 1
                log.write("download", result="error", post_url=ref.url, file=name, error=str(e))
                print(f"  ! {ref.url} part {m.id}: {e}")
                continue
            if digest in hashes:
                notes = (notes + "; " if notes else "") + "same file already collected from another post"
            hashes.add(digest)
            collected = utc_now()
            log.write("download", post_url=ref.url, file=name, sha256=digest, size_bytes=target.stat().st_size)
            rows.append({
                **base,
                "collected_utc": collected,
                "file_name": name,
                "sha256": digest,
                "size_bytes": target.stat().st_size,
                "mime": m.file.mime_type or "",
                "duration_s": getattr(m.file, "duration", "") or "",
                "notes": notes,
            })

        if not rows:  # text-only post (or every download failed): still record the post
            rows.append({**base, "collected_utc": utc_now(), "notes": "no media in post"})

        status, archived_url = "skipped", ""
        if do_archive:
            res = archive.save(ref.url)
            status, archived_url = res.status, res.archived_url
            log.write("archive", result=res.status, post_url=ref.url, archived_url=res.archived_url)
            await asyncio.sleep(PAUSE_AFTER_ARCHIVE)
        for r in rows:
            r["archive_status"] = status
            r["archived_url"] = archived_url

        records.append_rows(csv_path, rows)
        done.add(key)
        done.update((ref.channel.lower(), m.id) for m in messages)  # other links to the same album are skipped
        stats["posts"] += 1
        stats["files"] += sum(1 for r in rows if r.get("file_name"))
        print(f"  + {ref.url}: {sum(1 for r in rows if r.get('file_name'))} file(s), archive: {status}")
        await asyncio.sleep(PAUSE_BETWEEN_POSTS)

    log.write("run_end", **stats)
    return stats
