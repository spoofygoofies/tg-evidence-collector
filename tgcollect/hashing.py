"""File hashing and write protection."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

_CHUNK = 1024 * 1024


def sha256_file(path: str | Path) -> str:
    """SHA-256 of a file, read in chunks so large videos do not fill memory."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def make_read_only(path: str | Path) -> None:
    """Remove write permission (works on Linux, macOS and Windows)."""
    os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
