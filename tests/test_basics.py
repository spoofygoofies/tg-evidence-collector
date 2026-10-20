import json
import os
import stat

import requests

from tgcollect import archive, records
from tgcollect.custody import CustodyLog
from tgcollect.hashing import make_read_only, sha256_file
from tgcollect.links import parse_link, read_links


def test_parse_link_variants():
    assert parse_link("https://t.me/kyivtv/153236").url == "https://t.me/kyivtv/153236"
    assert parse_link("t.me/s/kyivoperat/198147?single").message_id == 198147
    assert parse_link("https://telegram.me/dsns_telegram/76916/").channel == "dsns_telegram"
    assert parse_link("https://t.me/c/123456/7") is None  # private links are not supported
    assert parse_link("# comment") is None
    assert parse_link("not a link") is None


def test_read_links_dedup_and_bad(tmp_path):
    f = tmp_path / "links.txt"
    f.write_text("https://t.me/a_chan/1\nt.me/a_chan/1\n\nhello\nhttps://t.me/b_chan/2\n", encoding="utf-8")
    refs, bad = read_links(f)
    assert [r.url for r in refs] == ["https://t.me/a_chan/1", "https://t.me/b_chan/2"]
    assert bad == ["hello"]


def test_sha256_and_read_only(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"abc")
    assert sha256_file(f) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    make_read_only(f)
    assert not os.stat(f).st_mode & stat.S_IWUSR


def test_csv_append_and_reload(tmp_path):
    p = tmp_path / "sources.csv"
    records.append_rows(p, [{"channel": "Kyivtv", "message_id": 5, "sha256": "aa", "post_text": "рядок 1\nрядок 2"}])
    records.append_rows(p, [{"channel": "other", "message_id": 6, "sha256": "bb"}])
    rows = records.load_rows(p)
    assert len(rows) == 2
    assert rows[0]["post_text"] == "рядок 1\nрядок 2"
    assert records.collected_posts(p) == {("kyivtv", 5), ("other", 6)}
    assert records.known_hashes(p) == {"aa", "bb"}
    assert p.read_text(encoding="utf-8-sig").count("case,channel,message_id") == 1  # header written once


def test_custody_log_appends(tmp_path):
    log = CustodyLog(tmp_path / "custody_log.jsonl", "test")
    log.write("a")
    log.write("b", result="error", error="x")
    lines = (tmp_path / "custody_log.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(l)["action"] for l in lines] == ["a", "b"]
    assert json.loads(lines[1])["result"] == "error"


class _Resp:
    def __init__(self, status, headers=None, url="", payload=None):
        self.status_code, self.headers, self.url, self._payload = status, headers or {}, url, payload

    def json(self):
        return self._payload


class _Session:
    def __init__(self, responses):
        self.responses, self.headers = list(responses), {}

    def get(self, url, **kw):
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_archive_saved_from_header():
    s = _Session([_Resp(200, {"Content-Location": "/web/20261019180000/https://t.me/a_chan/1"})])
    res = archive.save("https://t.me/a_chan/1", session=s, sleep=lambda _: None)
    assert res.status == "saved"
    assert res.archived_url == "https://web.archive.org/web/20261019180000/https://t.me/a_chan/1"


def test_archive_falls_back_to_existing_copy():
    s = _Session([
        _Resp(429), requests.ConnectionError("boom"), _Resp(520),
        _Resp(200, payload={"archived_snapshots": {"closest": {"available": True, "url": "http://web.archive.org/web/2025/x"}}}),
    ])
    res = archive.save("https://t.me/a_chan/1", session=s, sleep=lambda _: None)
    assert res.status == "existing" and res.archived_url.startswith("https://")


def test_archive_failed():
    s = _Session([_Resp(520), _Resp(520), _Resp(520), _Resp(200, payload={"archived_snapshots": {}})])
    assert archive.save("https://t.me/a_chan/1", session=s, sleep=lambda _: None).status == "failed"
