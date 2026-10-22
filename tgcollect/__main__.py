"""Command line.

Collect:  python -m tgcollect --case NAME --links links.txt [--no-archive]
          python -m tgcollect --case NAME --candidates cases/NAME/candidates_....csv
Search:   python -m tgcollect search --case NAME --channels channels.txt --keywords keywords.txt
                                     --since 2026-10-07 --until 2026-10-08 [--media-only]
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from . import __version__
from .links import read_links


def _valid_case(name: str) -> bool:
    return bool(name) and name.replace("-", "").replace("_", "").isalnum()


def _telegram_settings(env: str) -> tuple[str, str, str] | None:
    load_dotenv(env)
    api_id, api_hash = os.getenv("TG_API_ID"), os.getenv("TG_API_HASH")
    if not api_id or not api_hash:
        print("Set TG_API_ID and TG_API_HASH in .env (see .env.example).", file=sys.stderr)
        return None
    return api_id, api_hash, os.getenv("TG_SESSION", "tgcollect")


def search_main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="tgcollect search",
                                description="Find posts that mention keywords in a list of public channels within a date window.")
    p.add_argument("--case", required=True, help="case name (folder under cases/)")
    p.add_argument("--channels", required=True, help="text file: one public channel per line (@name, name or t.me/name)")
    p.add_argument("--keywords", required=True, help="text file: one keyword or word stem per line, e.g. деснян")
    p.add_argument("--since", required=True, help="start of the window, UTC: YYYY-MM-DD or ISO time")
    p.add_argument("--until", required=True, help="end of the window, UTC; a bare date includes that whole day")
    p.add_argument("--media-only", action="store_true", help="only posts with a photo, video or file")
    p.add_argument("--limit", type=int, default=3000, help="max messages read per channel (default 3000)")
    p.add_argument("--cases-dir", default="cases")
    p.add_argument("--env", default=".env")
    args = p.parse_args(argv)

    if not _valid_case(args.case):
        print("Case name: letters, digits, - and _ only.", file=sys.stderr)
        return 2

    from .search import parse_channel, parse_when, read_list

    channels, bad = [], []
    for line in read_list(args.channels):
        name = parse_channel(line)
        (channels if name else bad).append(name or line)
    for line in bad:
        print(f"  skipped line (not a public channel): {line}")
    keywords = read_list(args.keywords)
    if not channels or not keywords:
        print("Need at least one channel and one keyword.", file=sys.stderr)
        return 2
    try:
        since, until = parse_when(args.since), parse_when(args.until, end=True)
    except ValueError:
        print("Dates: YYYY-MM-DD or an ISO time like 2026-10-07T18:00:00Z.", file=sys.stderr)
        return 2
    if since >= until:
        print("--since must be before --until.", file=sys.stderr)
        return 2

    settings = _telegram_settings(args.env)
    if settings is None:
        return 2
    api_id, api_hash, session = settings

    from telethon import TelegramClient

    from .search import search

    async def run() -> dict:
        client = TelegramClient(session, int(api_id), api_hash)
        await client.start()
        try:
            return await search(client, channels, keywords, since, until, args.case, Path(args.cases_dir),
                                limit=args.limit, media_only=args.media_only)
        finally:
            await client.disconnect()

    print(f"tgcollect {__version__}: search in {len(channels)} channel(s) for {len(keywords)} keyword(s), "
          f"{since:%Y-%m-%d %H:%M} – {until:%Y-%m-%d %H:%M} UTC")
    stats = asyncio.run(run())
    print(f"Done: {stats['candidates']} candidate post(s) from {stats['scanned']} message(s); {stats['errors']} channel error(s).")
    if stats["incomplete"]:
        print("  Window not fully scanned (raise --limit): " + ", ".join(stats["incomplete"]))
    print(f"Review {stats['file']}: put 1 in the 'keep' column for posts to collect, then run")
    print(f"  python -m tgcollect --case {args.case} --candidates \"{stats['file']}\"")
    return 0 if stats["errors"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "search":
        return search_main(argv[1:])

    p = argparse.ArgumentParser(prog="tgcollect", description="Collect evidence from public Telegram posts with a chain of custody.",
                                epilog="To find posts first: python -m tgcollect search --help")
    p.add_argument("--case", required=True, help="case name, e.g. kyiv-2026-10-07 (folder under cases/)")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--links", help="text file with one t.me/<channel>/<id> link per line")
    src.add_argument("--candidates", help="candidates CSV from a search; rows with a mark in 'keep' are collected")
    p.add_argument("--cases-dir", default="cases", help="where case folders are created (default: cases)")
    p.add_argument("--no-archive", action="store_true", help="do not save post pages to the Wayback Machine")
    p.add_argument("--env", default=".env", help="path to .env with TG_API_ID, TG_API_HASH, TG_SESSION")
    p.add_argument("--version", action="version", version=f"tgcollect {__version__}")
    args = p.parse_args(argv)

    if not _valid_case(args.case):
        print("Case name: letters, digits, - and _ only.", file=sys.stderr)
        return 2

    if args.candidates:
        from .search import read_candidates

        refs, n = read_candidates(args.candidates)
        print(f"  {len(refs)} of {n} candidate row(s) marked to keep")
    else:
        refs, bad = read_links(args.links)
        for line in bad:
            print(f"  skipped line (not a public post link): {line}")
    if not refs:
        print("No posts to collect.", file=sys.stderr)
        return 2

    settings = _telegram_settings(args.env)
    if settings is None:
        return 2
    api_id, api_hash, session = settings

    from telethon import TelegramClient  # imported here so --help works without Telegram set up

    from .collector import collect

    async def run() -> dict[str, int]:
        client = TelegramClient(session, int(api_id), api_hash)
        await client.start()  # asks for phone and code on first run only
        try:
            return await collect(client, refs, args.case, Path(args.cases_dir), do_archive=not args.no_archive)
        finally:
            await client.disconnect()

    print(f"tgcollect {__version__}: case '{args.case}', {len(refs)} post(s)")
    stats = asyncio.run(run())
    print(f"Done: {stats['posts']} post(s), {stats['files']} file(s), {stats['skipped']} already collected, "
          f"{stats['not_found']} not found, {stats['errors']} error(s).")
    print(f"See {Path(args.cases_dir) / args.case / 'sources.csv'} and custody_log.jsonl")
    return 0 if stats["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
