"""Save a page to the Wayback Machine (Save Page Now)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import requests

SAVE_URL = "https://web.archive.org/save/"
AVAILABLE_URL = "https://archive.org/wayback/available"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
_WEB_RE = re.compile(r"/web/(\d{14})/")


@dataclass
class ArchiveResult:
    status: str  # saved | existing | failed | skipped
    archived_url: str = ""


def _archived_from_response(resp: requests.Response, original: str) -> str:
    """Find the /web/<timestamp>/ URL in headers or in the final URL after redirects."""
    for value in (resp.headers.get("Content-Location", ""), resp.headers.get("Location", ""), resp.url or ""):
        m = _WEB_RE.search(value)
        if m:
            return f"https://web.archive.org/web/{m.group(1)}/{original}"
    return ""


def _existing_copy(url: str, session: requests.Session) -> str:
    try:
        r = session.get(AVAILABLE_URL, params={"url": url}, timeout=60)
        snap = r.json().get("archived_snapshots", {}).get("closest", {})
        if snap.get("available") and snap.get("url"):
            return snap["url"].replace("http://", "https://", 1)
    except (requests.RequestException, ValueError):
        pass
    return ""


def save(url: str, attempts: int = 3, wait_error: int = 60, session: requests.Session | None = None,
         sleep=time.sleep) -> ArchiveResult:
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", UA)
    for i in range(attempts):
        try:
            r = s.get(SAVE_URL + url, timeout=120, allow_redirects=True)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            archived = _archived_from_response(r, url)
            if archived:
                return ArchiveResult("saved", archived)
        except requests.RequestException:
            pass
        if i < attempts - 1:
            sleep(wait_error)
    existing = _existing_copy(url, s)
    if existing:
        return ArchiveResult("existing", existing)
    return ArchiveResult("failed", "")
