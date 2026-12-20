"""Idle-tab safeguard for the online version.

Every open tab keeps a live connection to the server, and Cloud Run counts the
time a connection is open. A tab forgotten in the background would keep the
app awake (and billed) for hours. With ``IDLE_MINUTES`` set, a tab without any
mouse, keyboard or touch activity for that long moves to a tiny static
``/paused`` page, which closes the connection. One tap brings you back to
where you were.

The same script also reloads a page whose connection has been lost for a while
(after a new version was deployed, or once the Google sign-in needs a refresh),
instead of leaving a "connection lost" message on screen.

Locally ``IDLE_MINUTES`` is not set, so nothing changes there.
"""
from __future__ import annotations

import html
import os

from fastapi.responses import HTMLResponse
from nicegui import Client, app, ui

PAUSED_PATH = "/paused"
CHECK_EVERY_MS = 5_000
RELOAD_AFTER_LOST_MS = 20_000


def minutes_from_env() -> float:
    """``IDLE_MINUTES`` as a number; 0 (off) when unset or empty."""
    raw = (os.environ.get("IDLE_MINUTES") or "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"IDLE_MINUTES must be a number, not {raw!r}") from None
    return max(value, 0.0)


def safe_next(value: str | None) -> str:
    """Only allow going back to a path on this same site."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/"
    return value


def script(minutes: float) -> str:
    """The ``<script>`` added to every page."""
    limit_ms = int(minutes * 60_000)
    return f"""<script>
(function () {{
  var limit = {limit_ms}, last = Date.now(), lostSince = 0;
  function active() {{ last = Date.now(); }}
  ['pointerdown', 'pointermove', 'keydown', 'wheel', 'scroll', 'touchstart'].forEach(function (e) {{
    window.addEventListener(e, active, {{passive: true, capture: true}});
  }});
  document.addEventListener('visibilitychange', function () {{ if (!document.hidden) active(); }});
  setInterval(function () {{
    var now = Date.now();
    if (now - last > limit) {{
      var back = location.pathname + location.search + location.hash;
      location.replace('{PAUSED_PATH}?next=' + encodeURIComponent(back));
      return;
    }}
    var s = window.socket;   // NiceGUI's connection; did_handshake: it was connected once
    if (!s || s.connected || !window.did_handshake || document.hidden || navigator.onLine === false) {{
      lostSince = 0;
      return;
    }}
    if (!lostSince) lostSince = now;
    else if (now - lostSince > {RELOAD_AFTER_LOST_MS}) location.reload();
  }}, {CHECK_EVERY_MS});
}})();
</script>"""


def paused_html(next_url: str) -> str:
    """The static page an idle tab moves to. It has no live connection."""
    href = html.escape(safe_next(next_url), quote=True)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Paused</title>
<style>
  html, body {{ height: 100%; margin: 0; }}
  body {{ display: flex; align-items: center; justify-content: center; cursor: pointer;
         font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         background: #f4f4f5; color: #18181b; }}
  @media (prefers-color-scheme: dark) {{ body {{ background: #18181b; color: #f4f4f5; }} }}
  main {{ text-align: center; padding: 24px; }}
  h1 {{ font-size: 22px; margin: 0 0 8px; }}
  p {{ margin: 0 0 20px; opacity: .7; }}
  a {{ display: inline-block; padding: 12px 28px; border-radius: 999px; background: #18181b;
       color: #fff; text-decoration: none; font-weight: 600; }}
  @media (prefers-color-scheme: dark) {{ a {{ background: #f4f4f5; color: #18181b; }} }}
</style>
</head>
<body>
<main>
  <h1>Paused</h1>
  <p>This tab was idle, so it took a break.</p>
  <a id="continue" href="{href}">Continue</a>
</main>
<script>
  function go() {{ location.replace(document.getElementById('continue').getAttribute('href')); }}
  document.body.addEventListener('click', go);
  document.addEventListener('keydown', go);
</script>
</body>
</html>"""


def _paused(next: str = "/") -> HTMLResponse:  # noqa: A002 - the query parameter is called next
    return HTMLResponse(paused_html(next), headers={"Cache-Control": "no-store"})


def install(minutes: float | None = None) -> bool:
    """Turn the safeguard on when ``minutes`` (default ``IDLE_MINUTES``) is
    above 0. Call it before ``ui.run``; calling it again changes nothing.
    Returns whether it is on."""
    if minutes is None:
        minutes = minutes_from_env()
    if minutes <= 0:
        return False
    if not any(getattr(route, "path", None) == PAUSED_PATH for route in app.routes):
        app.add_api_route(PAUSED_PATH, _paused, methods=["GET"], include_in_schema=False)
    code = script(minutes)
    if code not in Client.shared_head_html:
        ui.add_head_html(code, shared=True)
    return True
