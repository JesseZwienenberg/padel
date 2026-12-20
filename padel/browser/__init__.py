"""The browser script that collects a whole match history (every season, every page) and brings it here.

It runs in the user's own browser on profiel.knltb.nl, so the app itself still never contacts that
site. The Import page offers it to copy, as a bookmark ("bookmarklet") or as plain script. Its button
"Send to padel app" opens the Import page (`/import?from=knltb`), where `receiver` takes the matches.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

SCRIPT_FILE = Path(__file__).with_name("save_history.js")
RECEIVER_FILE = Path(__file__).with_name("receive_history.js")
NO_APP = "const APP = '';"      # the line in the script that gets the app's address


@lru_cache
def script(app_url: str = "") -> str:
    """The script for the app at `app_url` (`https://host`, without a path). Without an address it
    only offers the download."""
    text = SCRIPT_FILE.read_text(encoding="utf-8")
    return text.replace(NO_APP, f"const APP = {json.dumps(app_url)};", 1) if app_url else text


@lru_cache
def bookmarklet(app_url: str = "") -> str:
    """The script as one line after `javascript:`: a browser drops the line breaks of a bookmark, so
    comments go and lines are joined with spaces (every statement ends with ; or })."""
    lines = []
    for line in script(app_url).splitlines():
        line = re.sub(r"\s+//\s.*$", "", line).strip()     # a comment after code ("https://" is safe)
        if line and not line.startswith("//"):
            lines.append(line)
    return "javascript:" + " ".join(lines)


def receiver(uploader_id: int) -> str:
    """The script for the Import page that takes the matches from the MijnKNLTB tab that opened it
    and gives them to the uploader element with this id."""
    return RECEIVER_FILE.read_text(encoding="utf-8").replace("UPLOADER_ID", str(int(uploader_id)), 1)
