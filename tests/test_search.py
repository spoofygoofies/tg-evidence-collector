import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace

from tgcollect import search as s


def msg(id, when, text="", grouped_id=None, photo=None, video=None, document=None, web_preview=None, views=10, fwd_from=None):
    return SimpleNamespace(id=id, date=datetime.fromisoformat(when).replace(tzinfo=timezone.utc), message=text,
                           grouped_id=grouped_id, photo=photo, video=video, document=document,
                           web_preview=web_preview, views=views, fwd_from=fwd_from)


class FakeClient:
    """iter_messages like Telethon: newest first, only messages before offset_date."""

    def __init__(self, by_channel):
        self.by_channel = by_channel

    async def iter_messages(self, channel, offset_date=None, limit=None):
        if channel not in self.by_channel:
            raise ValueError("No user has that username")
        rows = sorted(self.by_channel[channel], key=lambda m: m.date, reverse=True)
        n = 0
        for m in rows:
            if offset_date and m.date >= offset_date:
                continue
            if limit is not None and n >= limit:
                return
            n += 1
            yield m


def test_parse_channel():
    assert s.parse_channel("@kyivoperat") == "kyivoperat"
    assert s.parse_channel("https://t.me/s/kyivtv/") == "kyivtv"
    assert s.parse_channel("t.me/dsns_telegram") == "dsns_telegram"
    assert s.parse_channel("kievreal1") == "kievreal1"
    assert s.parse_channel("https://t.me/c/123456") is None
    assert s.parse_channel("https://t.me/joinchat/abc") is None
    assert s.parse_channel("# comment") is None
    assert s.parse_channel("https://t.me/kyivtv/153236") is None  # a post link, not a channel


def test_keywords_match_word_starts_in_any_form():
    kw = s.compile_keywords(["деснян", "прилет", "БпЛА", "Троєщин", "ракетный удар"])
    assert s.match_keywords("У Деснянському районі пожежа", kw) == ["деснян"]
    assert s.match_keywords("ПРИЛЁТЫ в городе", kw) == ["прилет"]
    assert s.match_keywords("Ворожий БпЛА влучив", kw) == ["БпЛА"]
    assert s.match_keywords("на Троєщині вибух", kw) == ["Троєщин"]
    assert s.match_keywords("Ракетный удар по городу", kw) == ["ракетный удар"]
    assert s.match_keywords("недеснянський", kw) == []  # not at a word start
    assert s.match_keywords("", kw) == []


def test_parse_when_end_date_includes_whole_day():
    assert s.parse_when("2026-10-07") == datetime(2026, 10, 7, tzinfo=timezone.utc)
    assert s.parse_when("2026-10-07", end=True) == datetime(2026, 10, 8, tzinfo=timezone.utc)
    assert s.parse_when("2026-10-07T19:00:00Z") == datetime(2026, 10, 7, 19, tzinfo=timezone.utc)


def test_media_kind_ignores_link_previews():
    assert s.media_kind(msg(1, "2026-10-07T20:00:00", photo=object())) == "photo"
    assert s.media_kind(msg(1, "2026-10-07T20:00:00", video=object(), document=object())) == "video"
    assert s.media_kind(msg(1, "2026-10-07T20:00:00", web_preview=object(), photo=object())) == ""
    assert s.media_kind(msg(1, "2026-10-07T20:00:00")) == ""


def _channel():
    return [
        msg(100, "2026-10-06T23:00:00", "Деснянський район, вибух"),                     # before the window
        msg(101, "2026-10-07T19:24:00", "У Деснянському районі пожежа", photo=object()),
        msg(102, "2026-10-07T19:30:00", "Погода на завтра"),                              # no keyword
        msg(103, "2026-10-07T21:08:00", "Деснянський район: 4 постраждалих", grouped_id=7, photo=object()),
        msg(104, "2026-10-07T21:08:00", "", grouped_id=7, photo=object()),
        msg(105, "2026-10-07T21:08:00", "", grouped_id=7, video=object()),
        msg(106, "2026-10-07T22:00:00", "Деснянський: подробиці у статті", web_preview=object()),
        msg(107, "2026-10-08T03:00:00", "Деснянський район, двоє загиблих", video=object()),  # after the window
    ]


def test_search_channel_window_albums_and_media_only():
    client = FakeClient({"kyivoperat": _channel()})
    kw = s.compile_keywords(["деснян"])
    since, until = s.parse_when("2026-10-07"), s.parse_when("2026-10-07T23:59:59Z")
    scanned, complete, cands = asyncio.run(s.search_channel(client, "kyivoperat", since, until, kw))
    assert complete and scanned == 6
    assert [c["message_id"] for c in cands] == [106, 103, 101]  # album 103–105 is one post
    album = next(c for c in cands if c["message_id"] == 103)
    assert album["media"] == "2 photo, 1 video"
    assert album["post_url"] == "https://t.me/kyivoperat/103"

    _, _, only_media = asyncio.run(s.search_channel(client, "kyivoperat", since, until, kw, media_only=True))
    assert [c["message_id"] for c in only_media] == [103, 101]  # the link-preview post is dropped


def test_search_channel_reports_incomplete_window():
    client = FakeClient({"kyivoperat": _channel()})
    kw = s.compile_keywords(["деснян"])
    scanned, complete, _ = asyncio.run(s.search_channel(client, "kyivoperat", s.parse_when("2026-10-01"),
                                                        s.parse_when("2026-10-07", end=True), kw, limit=3))
    assert scanned == 3 and not complete


def test_search_writes_candidates_and_log(tmp_path, monkeypatch):
    monkeypatch.setattr(s, "PAUSE_BETWEEN_CHANNELS", 0)
    client = FakeClient({"kyivoperat": _channel()})
    stats = asyncio.run(s.search(client, ["kyivoperat", "gone_channel"], ["деснян"],
                                 s.parse_when("2026-10-07"), s.parse_when("2026-10-07", end=True), "t", tmp_path))
    assert stats["candidates"] == 3 and stats["errors"] == 1
    refs, n = s.read_candidates(stats["file"])
    assert n == 3 and refs == []  # nothing marked to keep yet
    log = [json.loads(l) for l in (tmp_path / "t" / "search_log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["action"] for e in log] == ["search_start", "search_channel", "search_channel", "search_end"]
    assert log[0]["keywords"] == ["деснян"] and log[2]["result"] == "error"


def test_read_candidates_after_excel(tmp_path):
    p = tmp_path / "c.csv"
    s.write_candidates(p, [
        {"keep": "1", "channel": "kyivoperat", "message_id": 103, "text": "Деснянський"},
        {"keep": "", "channel": "kyivoperat", "message_id": 101},
        {"keep": "x", "channel": "kyivtv", "message_id": 153236},
        {"keep": "0", "channel": "kyivtv", "message_id": 153237},
        {"keep": "1", "channel": "kyivoperat", "message_id": 103},  # duplicate
    ])
    refs, n = s.read_candidates(p)
    assert n == 5 and [r.url for r in refs] == ["https://t.me/kyivoperat/103", "https://t.me/kyivtv/153236"]

    # Dutch Excel saves with ';' and in the local code page
    q = tmp_path / "excel.csv"
    q.write_bytes("keep;channel;message_id;text\r\nja;kyivtv;153262;caf\xe9\r\n;kyivtv;1;x\r\n".encode("cp1252"))
    refs, n = s.read_candidates(q)
    assert n == 2 and [r.url for r in refs] == ["https://t.me/kyivtv/153262"]
