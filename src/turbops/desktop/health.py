# SPDX-License-Identifier: GPL-3.0-or-later
"""The health panel on the desktop (docs/health.md): a window per server with what ``turbops.core.health`` reads,
on the connection of the server's open console or on one of its own, read again on demand or at an interval."""
from __future__ import annotations

import asyncio
import time

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.list_box import ListBox
from turboframe.ui.dialogs import information
from turboframe.ui.windows import TVWindow

from turbops.core import health
from turbops.core.inventory import Host

CM_HEALTH = Command.USER + 18
CM_HEALTH_REFRESH = Command.USER + 19
CM_HEALTH_EVERY = Command.USER + 20
INTERVALS = (0, 30, 60, 300)  # seconds between two readings; 0: only on demand
MARK = {health.GOOD: "  ", health.WARN: "! ", health.BAD: "!!"}
CLOSED = "The connection is closed: close this window and open Servers > Health again."


def every_text(seconds: int) -> str:
    if not seconds:
        return "on demand"
    return f"every {seconds} s" if seconds < 60 else f"every {seconds // 60} min"


def lines(sections: list[health.Section]) -> list[str]:
    """The panel as list lines: a section's mark, title and summary, then its lines indented. The mark says how
    it looks without colour: "!" worth a look, "!!" needs attention."""
    out = []
    for s in sections:
        out.append(f"{MARK[s.level]} {s.title}: {s.text}")
        out += [f"{MARK[line.level]}     {line.text}" for line in s.lines]
    return out


class HealthWindow(TVWindow):
    """One server's health. Refresh reads it again; Every changes how often it is read by itself. Its connection
    is its console's, held while the window is open, or its own, closed with the window."""

    def __init__(self, host: Host, connection, channel=None, **kwargs) -> None:
        super().__init__(f"Health: {host.id}", **kwargs)
        self.host, self.connection, self.channel = host, connection, channel
        self.state = Static("", markup=False, classes="health-state")
        self.list = ListBox([])
        self.every = INTERVALS[0]
        self.every_button = Button(f"~E~very: {every_text(self.every)}", CM_HEALTH_EVERY)
        self.sections: list[health.Section] = []
        self.reading: asyncio.Task | None = None
        self.read_at: float | None = None
        self._timer = None
        if channel is not None:
            channel.hold(self)

    DEFAULT_CSS = """
    HealthWindow .health-state { height: 1; }
    HealthWindow ListBox { height: 1fr; }
    """

    def compose_content(self) -> ComposeResult:
        yield self.state
        yield self.list
        with Horizontal(classes="dlg-buttons"):
            yield Button("~R~efresh", CM_HEALTH_REFRESH)
            yield self.every_button

    def on_mount(self) -> None:
        self.refresh_now()

    def on_unmount(self) -> None:
        if self.reading is not None:
            self.reading.cancel()
        if self.channel is not None:
            asyncio.ensure_future(self.channel.release(self))
        elif self.connection is not None:
            from turbops.transport.ssh import close_connection
            asyncio.ensure_future(close_connection(self.connection))

    # ------------------------------------------------------------------ reading
    def refresh_now(self) -> None:
        """Read it again, unless a reading is under way."""
        if self.reading is not None and not self.reading.done():
            return
        self.reading = asyncio.ensure_future(self._read())

    async def _read(self) -> None:
        from turbops.transport.ssh import run

        if self.closed():
            self.show_state(CLOSED)
            return
        self.show_state("Reading...")

        async def through(argv, timeout):
            return await run(self.connection, argv, timeout)
        try:
            self.sections = await health.look(through, self.host)
        except Exception as e:  # a defect, not the server: said once, never its text
            self.show_state(f"Not read ({type(e).__name__}).")
            return
        self.read_at = time.time()
        if self.is_attached:
            chosen = self.list.focused
            self.list.set_list(lines(self.sections))
            self.list.focus_item(max(0, chosen))
        self.show_state(CLOSED if self.closed() else None)

    def closed(self) -> bool:
        connection = self.connection
        return connection is None or bool(getattr(connection, "is_closed", lambda: False)())

    def show_state(self, text: str | None) -> None:
        if not self.is_attached:
            return
        if text is None:
            worst = health.worst([s.level for s in self.sections])
            look = {health.GOOD: "nothing to see", health.WARN: "worth a look", health.BAD: "needs attention"}[worst]
            at = time.strftime("%H:%M:%S", time.localtime(self.read_at))
            text = f"{self.host.user}@{self.host.address}: {look}. Read at {at}, {every_text(self.every)}."
        self.state.update(text)

    def next_interval(self) -> None:
        """Every: on demand, 30 s, 1 min, 5 min, and round again."""
        self.every = INTERVALS[(INTERVALS.index(self.every) + 1) % len(INTERVALS)]
        self.every_button.text = f"~E~very: {every_text(self.every)}"
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self.every:
            self._timer = self.set_interval(self.every, self.refresh_now)
        if self.read_at is not None and self.reading is not None and self.reading.done():
            self.show_state(CLOSED if self.closed() else None)


# ---------------------------------------------------------------------------------------------- opening it
def windows(app) -> list[HealthWindow]:
    return [w for w in app.windows() if isinstance(w, HealthWindow)]


def active(app) -> HealthWindow | None:
    window = app.active_window()
    return window if isinstance(window, HealthWindow) else None


async def open_for(app, host: Host) -> HealthWindow | None:
    """``host``'s health window: the one open for it, raised; else a new one on the connection of its open
    console, or on a connection of its own (its key checked and its credential read as for a console). Each
    refusal is said in a dialog."""
    from turbops.desktop import console

    for window in windows(app):
        if window.host.id == host.id and window.is_attached:
            app.raise_window(window)
            return window
    shell = next((w for w in console.consoles(app) if w.host.id == host.id and w.open
                  and getattr(w.channel, "connection", None) is not None), None)
    if shell is not None:
        return _show(app, HealthWindow(host, shell.channel.connection, shell.channel, number=app.free_number()))
    connection = await _connect(app, host)
    if connection is None:
        return None
    try:
        return _show(app, HealthWindow(host, connection, number=app.free_number()))
    except BaseException:
        from turbops.transport.ssh import close_connection
        await close_connection(connection)
        raise


def _show(app, window: HealthWindow) -> HealthWindow:
    app.insert_window(window)
    app.raise_window(window)
    app.call_after_refresh(window.list.focus)
    return window


async def _connect(app, host: Host):
    """A connection to ``host`` with no shell, or None after saying why not."""
    from turbops.desktop import console, trust
    from turbops.transport.ssh import NotConnected, open_connection

    if host.credential.kind == "keyring":
        await console.keys(app, host)  # says why not
        return None
    blob = await trust.check(app, host)
    if blob is None:
        return None
    found = await console.keys(app, host)
    if found is None:
        return None
    agent, login = found
    try:
        with app.busy(f"Connecting to {host.id}"):
            connection = await open_connection(host.address, host.port, host.user, blob, login)
    except NotConnected as e:
        connection, problem = None, str(e)
    finally:
        login = None
        if agent is not None:
            agent.close()  # connected or not: the agent is let go before anything else
    if connection is None:
        await app.run_dialog(information("Not connected", f"{host.id}: {host.user}@{host.address}:{host.port}\n"
                                                          f"{problem}"))
    return connection


async def close_all(app) -> None:
    """On exit: every health window's reading stopped and its own connection closed."""
    from turbops.transport.ssh import close_connection

    owned = []
    for window in windows(app):
        if window.reading is not None:
            window.reading.cancel()
        if window.channel is None and window.connection is not None:
            owned.append(close_connection(window.connection))
            window.connection = None
        elif window.channel is not None:
            await window.channel.release(window)
            window.channel = None
    if owned:
        await asyncio.gather(*owned, return_exceptions=True)
