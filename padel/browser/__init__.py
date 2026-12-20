"""The browser script that saves a whole match history (every season, every page) in one file.

It runs in the user's own browser on profiel.knltb.nl, so the app itself still never contacts that
site. The Import page offers it to copy, as a bookmark ("bookmarklet") or as plain script.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

SCRIPT_FILE = Path(__file__).with_name("save_history.js")


@lru_cache
def script() -> str:
    return SCRIPT_FILE.read_text(encoding="utf-8")


@lru_cache
def bookmarklet() -> str:
    """The script as one line after `javascript:`: a browser drops the line breaks of a bookmark, so
    comments go and lines are joined with spaces (every statement ends with ; or })."""
    lines = []
    for line in script().splitlines():
        line = re.sub(r"\s+//\s.*$", "", line).strip()     # a comment after code ("https://" is safe)
        if line and not line.startswith("//"):
            lines.append(line)
    return "javascript:" + " ".join(lines)
