# SPDX-License-Identifier: GPL-3.0-or-later
"""Tunnels on the desktop (docs/tunnels.md): opened with a server's console when its inventory entry declares
them, a question first for any that listens on another address than loopback, each in the audit record, and a
window that lists the open ones with their traffic and closes them."""
from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.list_box import ListBox
from turboframe.ui.dialogs import confirm, information
from turboframe.ui.windows import TVWindow

from turbops import __version__
from turbops.core.audit import Audit, AuditError
from turbops.core.inventory import Host, Tunnel
from turbops.desktop import trust
from turbops.transport.tunnels import OpenTunnel, TunnelError, open_tunnel

CM_TUNNELS = Command.USER + 16
CM_CLOSE_TUNNEL = Command.USER + 17
LOST = "The connection to the server was lost."
EMPTY = "No tunnel is open. A server's tunnels open with its console (docs/tunnels.md)."
REFRESH = 1.0  # seconds between two looks at the traffic


@dataclass
class Entry:
    """What the desktop keeps of an open tunnel: its audit record, the shell channel whose connection it uses,
    and the console that opened it."""

    record: str
    channel: object
    console: object


def open_tunnels(app) -> dict[OpenTunnel, Entry]:
    if not hasattr(app, "_open_tunnels"):
        app._open_tunnels = {}
    return app._open_tunnels


def parameters(tunnel: Tunnel) -> dict:
    return {"name": tunnel.name, "side": tunnel.side, "listen_port": tunnel.listen_port, "to_port": tunnel.to_port,
            "loopback": tunnel.loopback, "keep": tunnel.keep}


def _end(audit: Audit, record: str, result: str, reason: str | None = None, details: dict | None = None) -> None:
    with contextlib.suppress(AuditError):
        audit.end(record, result, reason, details)


async def open_for(app, host: Host, channel, console) -> list[OpenTunnel]:
    """Open ``host``'s tunnels on ``channel``'s connection, for ``console``. Those listening on another address
    than loopback open only after a Yes. Each is recorded before it opens; one whose record cannot be written is
    not opened. What could not be opened is said in one dialog."""
    connection = getattr(channel, "connection", None)
    if not host.tunnels or connection is None:
        return []
    exposed = [t for t in host.tunnels if not t.loopback]
    refused: list[Tunnel] = []
    if exposed:
        names = "\n".join(f"  {t.name}: {t}" for t in exposed)
        question = (f"{host.id}: these tunnels listen on an address other machines may reach, and anyone who can "
                    f"reach it goes through {host.id}:\n{names}\nOpen them too?")
        if await app.run_dialog(confirm("Tunnels", question)) != Command.YES:
            refused = exposed
    audit = Audit(app.home.database, __version__)
    digest = app.inventory.digest if getattr(app, "inventory", None) is not None else None
    problems, opened = [], []
    for tunnel in host.tunnels:
        try:
            record = audit.start("tunnel.open", host=host.id, port=host.port, parameters=parameters(tunnel),
                                 inventory=digest, jumps=trust.jumps(app, host))
        except AuditError:
            problems.append(f"{tunnel.name}: not opened, its audit record could not be written.")
            continue
        if tunnel in refused:
            _end(audit, record, "cancelled", "not_confirmed")
            continue
        try:
            done = await open_tunnel(connection, host.id, tunnel)
        except TunnelError as e:
            _end(audit, record, "failure", "listen_failed")
            problems.append(f"{tunnel.name}: {e}")
            continue
        _register(app, done, Entry(record, channel, console), audit)
        opened.append(done)
    if opened:
        _watch(app, channel)
        refresh(app)
    if problems:
        await app.run_dialog(information("Tunnels", f"{host.id}:\n" + "\n".join(problems)))
    return opened


def _register(app, opened: OpenTunnel, entry: Entry, audit: Audit) -> None:
    open_tunnels(app)[opened] = entry
    if opened.tunnel.keep:
        entry.channel.hold(opened)

    async def closed(tunnel: OpenTunnel) -> None:
        open_tunnels(app).pop(tunnel, None)
        if tunnel.failure:
            _end(audit, entry.record, "failure", "connection_lost", {"stage": "during"})
        else:
            _end(audit, entry.record, "success")
        await entry.channel.release(tunnel)
        refresh(app)
    opened.on_close.append(closed)


def _watch(app, channel) -> None:
    """When the connection ends without Turbops closing it, its tunnels end, recorded as lost."""
    if getattr(channel, "_tunnels_watched", False):
        return
    channel._tunnels_watched = True

    async def watch() -> None:
        with contextlib.suppress(Exception):
            await channel.connection.wait_closed()
        lost = None if getattr(channel, "connection_closed_by_turbops", False) else LOST
        for tunnel, entry in list(open_tunnels(app).items()):
            if entry.channel is channel:
                await tunnel.close(lost)
    asyncio.ensure_future(watch())


def console_closed(app, console) -> None:
    """``console``'s window is closing: its tunnels close too, but those with ``keep``."""
    for tunnel, entry in list(open_tunnels(app).items()):
        if entry.console is console and not tunnel.tunnel.keep:
            asyncio.ensure_future(tunnel.close())


async def close_all(app) -> None:
    tunnels = list(open_tunnels(app))
    if tunnels:
        await asyncio.gather(*(t.close() for t in tunnels), return_exceptions=True)


# ---------------------------------------------------------------------------------------------- the window
def size(count: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if count < 1024 or unit == "GB":
            return f"{count:.0f} {unit}" if unit == "B" else f"{count:.1f} {unit}"
        count /= 1024
    return str(count)


def describe(tunnel: OpenTunnel) -> str:
    t = tunnel.tunnel
    kept = " keep" if t.keep else ""
    return (f"{str(tunnel):<28} {t.side:<6} {str(t):<44} {tunnel.active} now, {tunnel.total} in all, "
            f"out {size(tunnel.sent)}, in {size(tunnel.received)}{kept}")


class TunnelList(ListBox):
    """Delete closes the selected tunnel."""

    can_focus = True

    def tv_handle_key(self, event) -> bool:
        if event.key == "delete":
            self.app.run_command(CM_CLOSE_TUNNEL)
            return True
        return super().tv_handle_key(event)


class TunnelsWindow(TVWindow):
    """The open tunnels, one a line: which host and tunnel, its side, where it listens and where it goes, the
    connections now and in all, and the bytes each way. Close (or Delete) closes the selected one."""

    def __init__(self, **kwargs) -> None:
        super().__init__("Tunnels", **kwargs)
        self.list = TunnelList([])
        self.shown: list[OpenTunnel] = []

    def compose_content(self) -> ComposeResult:
        yield self.list
        with Horizontal(classes="dlg-buttons"):
            yield Button("~C~lose tunnel", CM_CLOSE_TUNNEL)

    def on_mount(self) -> None:
        self.show()
        self.set_interval(REFRESH, self.show)

    def show(self) -> None:
        chosen = self.selected()
        self.shown = sorted(open_tunnels(self.app), key=str)
        index = self.shown.index(chosen) if chosen in self.shown else self.list.focused
        self.list.set_list([describe(t) for t in self.shown] or [EMPTY])
        self.list.focus_item(index)

    def selected(self) -> OpenTunnel | None:
        index = self.list.focused
        return self.shown[index] if 0 <= index < len(self.shown) else None


def window(app) -> TunnelsWindow | None:
    found = [w for w in app.windows() if isinstance(w, TunnelsWindow)]
    return found[0] if found else None


def refresh(app) -> None:
    shown = window(app)
    if shown is not None and shown.is_attached:
        shown.show()


def open_window(app) -> TunnelsWindow:
    shown = window(app)
    if shown is None:
        shown = TunnelsWindow(number=app.free_number())
        app.insert_window(shown)
    app.raise_window(shown)
    app.call_after_refresh(shown.list.focus)
    return shown


async def close_selected(app) -> None:
    shown = window(app)
    tunnel = shown.selected() if shown is not None else None
    if tunnel is None:
        app.hint("Select an open tunnel first.")
        return
    await tunnel.close()
    app.hint(f"Tunnel {tunnel} closed.")
