# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo's two changes to Turbops, for the wiki's pictures only (tools/wiki_shots.py).

- The demo servers' names (``web-01.example.com``...) lead to SSH servers on this machine: TURBOPS_DEMO_ROUTES
  maps each name to a local port. Everything else, the host key check included, is Turbops's own.
- The server list's title shows the inventory's path as it would be for a user called ``demo``
  (TURBOPS_DEMO_SHOWN: "real prefix=shown prefix"), not the temporary folder the demo lives in.

``install()`` does both, in the process that runs the shots and, through a ``sitecustomize`` module, in a
Turbops started inside a demo console.
"""
from __future__ import annotations

import json
import os
from pathlib import PurePosixPath


def install() -> None:
    routes = json.loads(os.environ.get("TURBOPS_DEMO_ROUTES", "{}"))
    if routes:
        import asyncssh

        real = asyncssh.connect

        def connect(host="", port=(), *args, **kwargs):
            if host in routes:
                host, port = "127.0.0.1", routes[host]
            return real(host, port, *args, **kwargs)

        asyncssh.connect = connect
    shown = os.environ.get("TURBOPS_DEMO_SHOWN", "")
    if "=" in shown:
        prefix, instead = shown.split("=", 1)
        from turbops.desktop import app

        opened = app.TurbopsApp.open_servers

        class Shown:
            """The app's home, but for the inventory's path as the list's title shows it."""

            def __init__(self, home) -> None:
                self.home = home

            def __getattr__(self, name):
                return getattr(self.home, name)

            @property
            def inventory(self):
                return PurePosixPath(str(self.home.inventory).replace(prefix, instead, 1))

        def open_servers(self):
            home, self.home = self.home, Shown(self.home)
            try:
                return opened(self)
            finally:
                self.home = home

        app.TurbopsApp.open_servers = open_servers
