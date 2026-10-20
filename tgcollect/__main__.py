"""Command line: python -m tgcollect --case NAME --links links.txt [--no-archive]"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from . import __version__
from .links import read_links


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tgcollect", description="Collect evidence from public Telegram posts with a chain of custody.")
    p.add_argument("--case", required=True, help="case name, e.g. kyiv-2026-10-07 (folder under cases/)")
    p.add_argument("--links", required=True, help="text file with one t.me/<channel>/<id> link per line")
    p.add_argument("--cases-dir", default="cases", help="where case folders are created (default: cases)")
    p.add_argument("--no-archive", action="store_true", help="do not save post pages to the Wayback Machine")
    p.add_argument("--env", default=".env", help="path to .env with TG_API_ID, TG_API_HASH, TG_SESSION")
    p.add_argument("--version", action="version", version=f"tgcollect {__version__}")
    args = p.parse_args(argv)

    if not args.case.replace("-", "").replace("_", "").isalnum():
        print("Case name: letters, digits, - and _ only.", file=sys.stderr)
        return 2

    refs, bad = read_links(args.links)
    for line in bad:
        print(f"  skipped line (not a public post link): {line}")
    if not refs:
        print("No valid links found.", file=sys.stderr)
        return 2

    load_dotenv(args.env)
    api_id, api_hash = os.getenv("TG_API_ID"), os.getenv("TG_API_HASH")
    session = os.getenv("TG_SESSION", "tgcollect")
    if not api_id or not api_hash:
        print("Set TG_API_ID and TG_API_HASH in .env (see .env.example).", file=sys.stderr)
        return 2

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
