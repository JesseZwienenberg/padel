"""Silence a harmless Windows asyncio log message.

On Windows, asyncio's Proactor loop logs "ConnectionResetError: [WinError 10054]"
from ``_call_connection_lost`` when a browser drops a connection abruptly (tab
closed, reload, websocket reconnect). The connection is already gone, so nothing
is lost. This is a long-standing CPython quirk; we drop just that one exception.
"""
from __future__ import annotations

import asyncio

from nicegui import app


def _handler(loop: asyncio.AbstractEventLoop, context: dict) -> None:
    if isinstance(context.get("exception"), ConnectionResetError):
        return
    loop.default_exception_handler(context)


def install() -> None:
    """Register the quiet exception handler on the app's event loop at startup."""
    app.on_startup(lambda: asyncio.get_running_loop().set_exception_handler(_handler))
