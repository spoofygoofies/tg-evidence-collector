# tg-evidence-collector

Collects evidence from **public Telegram posts** with a chain of custody: original media files, SHA-256 hashes, UTC times, Wayback Machine copies of each post page, a CSV of sources and an append-only log of every action.

Built for open-source investigations where footage is posted on Telegram and may be edited or deleted later.

Two steps: **search** a list of channels for posts about an event, review the candidates by hand, then **collect** the ones you keep.

## What it does

For every link in a list (`https://t.me/<channel>/<id>`):

1. Reads the post with your own Telegram account (read-only: no joining, no reactions, no messages).
2. Downloads the original media without re-encoding into `cases/<case>/raw/`. Albums are collected in full.
3. Computes the SHA-256 of every file and makes the file read-only.
4. Records post time and edit time (UTC), collection time (UTC), views, the post text as published, and the source of the post if it was forwarded from another public channel.
5. Saves the post page to the Wayback Machine and stores the archive link.
6. Writes everything to `cases/<case>/sources.csv` and `cases/<case>/custody_log.jsonl`.

Running it again on the same links skips posts that are already collected. If the same file appears in two posts, the second row is marked so you can see where footage was reposted.

## Install

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
```

Get an API ID and hash at https://my.telegram.org → *API development tools* (use a separate research account), and put them in `.env`.

## Search: find the posts first

```bash
python -m tgcollect search --case kyiv-2026-10-07 --channels channels.txt --keywords keywords.txt --since 2026-10-07 --until 2026-10-08 --media-only
```

- `channels.txt`: one public channel per line (`@name`, `name` or `https://t.me/name`). See `channels.example.txt`.
- `keywords.txt`: one keyword or word stem per line. A stem matches every form of a word: `деснян` finds *Деснянський*, *Деснянському*. Case is ignored and ё counts as е. See `keywords.example.txt`.
- `--since` / `--until`: the window in UTC. A bare date as `--until` includes that whole day.
- `--media-only`: skip posts without a photo, video or file. `--limit`: messages read per channel (default 3000); the tool says when a window was not fully scanned.

The search reads posts but downloads nothing. It writes `cases/<case>/candidates_<time>.csv`, one row per post (an album is one row), with the channel, link, time, media, views, whether it is a forward, which keywords matched and the post text. Every search is logged in `cases/<case>/search_log.jsonl`: channels, keywords, window and counts per channel, so the method can be reported.

**Review:** open the CSV in Excel, put `1` (or any mark) in the `keep` column for the posts you want, save. Then collect them:

```bash
python -m tgcollect --case kyiv-2026-10-07 --candidates cases/kyiv-2026-10-07/candidates_20261022T160000Z.csv
```

A person decides what is collected; the search only narrows the list.

## Collect

```bash
python -m tgcollect --case kyiv-2026-10-07 --links links.txt
python -m tgcollect --case kyiv-2026-10-07 --links links.txt --no-archive
```

`links.txt` holds one link per line; lines starting with `#` are ignored. On the first run Telegram asks for the phone number and login code of the account; after that a local session file is used.

## Output

| File | Content |
|---|---|
| `raw/<channel>_<message_id>.<ext>` | Original media, read-only |
| `sources.csv` | One row per file (or per post without media): case, channel, message_id, post_url, post_time_utc, edit_time_utc, collected_utc, file_name, sha256, size_bytes, mime, duration_s, views, forwarded_from, post_text, archived_url, archive_status, tool_version, notes |
| `custody_log.jsonl` | Every action with UTC time, result and tool version. Lines are only ever appended. |
| `candidates_<time>.csv` | Search results for review: keep, channel, message_id, post_url, post_time_utc, media, views, is_forward, matched, text |
| `search_log.jsonl` | Every search: channels, keywords, window, messages scanned and matches per channel. Append-only. |

## Limits

- Public channels only. Private chats and invite links are not supported on purpose.
- Telegram can rate-limit an account; the tool waits when asked to and pauses between posts.
- The Wayback Machine sometimes refuses or delays saves; those rows get `archive_status` = `failed` or an earlier `existing` copy.
- Posts can be edited before collection. The tool records the edit time but cannot recover earlier versions.
- Search matches keywords in post text only. Posts without text, or with wording you did not list, are missed: add stems and local place names, and check a sample of the window by hand.
- Read-only files: to delete a case folder, remove the read-only flag first.

## Ethics and security

- Passive collection only: the account never interacts with channels or people.
- Forwards from private users are not recorded; only public channels are named.
- Collected footage may show identifiable people. Do not publish faces, names, or anything that reveals where a person filmed from; publish locations of events, not of witnesses.
- `.env`, the session file and the `cases/` folder stay out of git (see `.gitignore`). The session file gives full access to the account: keep it on an encrypted machine and out of cloud sync.

## Roadmap

- v0.2 (done): search a list of channels by keywords and dates, review candidates by hand, then collect.
- v0.3: AI-assisted translation, tagging and draft notes, always reviewed by a person.

Built with assistance from Claude.
