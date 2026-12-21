"""The browser script that collects a whole match history (every season, every page) and brings it here.

It runs in the user's own browser on profiel.knltb.nl (and on a MijnKNLTB tournament category page, for
the Scouting page), so the app itself still never contacts those sites. The Import page offers it to copy, as a bookmark or as plain script. Its button "Send to padel
app" opens the Import page (`/import?from=knltb`), where `receiver` takes the matches.

The bookmark is a short loader (`loader`): Chrome on Android runs a bookmark from the address bar, but
not a long one (7,800 characters did nothing, 300 worked). It loads `save_history.js` from this
public repository through jsDelivr, pinned to the deployed commit (PADEL_COMMIT, set by the deploy
workflow) with the file's hash, so the browser runs exactly this file or nothing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

SCRIPT_FILE = Path(__file__).with_name("save_history.js")
RECEIVER_FILE = Path(__file__).with_name("receive_history.js")
NO_APP = "const APP = ''"       # the line in the script that gets the app's address
REPO = "JesseZwienenberg/padel"
CDN = "https://cdn.jsdelivr.net/gh/{repo}@{ref}/padel/browser/save_history.js"


@lru_cache
def script(app_url: str = "") -> str:
    """The script for the app at `app_url` (`https://host`, without a path). Without an address it
    only offers the download."""
    text = SCRIPT_FILE.read_text(encoding="utf-8")
    return text.replace(NO_APP, f"const APP = {json.dumps(app_url)}", 1) if app_url else text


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


def loader(app_url: str = "", commit: str | None = None) -> str:
    """The bookmark: a few hundred characters that load the script and pass it the app's address.
    Pinned to `commit` (default: the deployed one) with the file's hash; without a commit (running
    locally) it loads the newest version on main, unchecked."""
    commit = commit if commit is not None else os.environ.get("PADEL_COMMIT", "")
    pinned = bool(re.fullmatch(r"[0-9a-f]{40}", commit))
    src = CDN.format(repo=REPO, ref=commit if pinned else "main")
    check = ""
    if pinned:
        digest = base64.b64encode(hashlib.sha384(SCRIPT_FILE.read_bytes()).digest()).decode()
        check = f's.integrity="sha384-{digest}";s.crossOrigin="anonymous";'
    return ("javascript:(()=>{" + f"window.padelAppOptions={{app:{json.dumps(app_url)}}};"
            'const s=document.createElement("script");' + f"s.src={json.dumps(src)};" + check
            + 's.onerror=()=>alert("Padel app: the script could not be loaded on this page.");'
            "document.body.append(s);})();")


HISTORY_SITE = "https://profiel.knltb.nl"
TOURNAMENT_SITE = "https://mijnknltb.toernooi.nl"


def receiver(uploader_id: int, site: str = HISTORY_SITE) -> str:
    """The script for an upload page that takes the file from the KNLTB tab that opened it (profiel.knltb.nl
    for the Import page, MijnKNLTB for a tournament category on the Scouting page) and gives it to the
    uploader element with this id."""
    if site not in (HISTORY_SITE, TOURNAMENT_SITE):
        raise ValueError(f"not a KNLTB site: {site}")
    text = RECEIVER_FILE.read_text(encoding="utf-8").replace("UPLOADER_ID", str(int(uploader_id)), 1)
    return text.replace(f"const SITE = '{HISTORY_SITE}';", f"const SITE = '{site}';", 1)
