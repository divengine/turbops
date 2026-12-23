# SPDX-License-Identifier: GPL-3.0-or-later
"""A server in a console window: host key, credentials, then a shell in TurboFrame's console (docs/console.md)."""
from __future__ import annotations

import asyncio

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from turboframe.console.channel import CLOSE_GRACE
from turboframe.console.session import ConsoleSession
from turboframe.ui.console import ConsoleWindow
from turboframe.ui.dialogs import TVDialog, information

from turbops.core.inventory import Host
from turbops.desktop import trust, tunnels

SCROLLBACK = 5000
TRIES = 3  # passphrases asked before giving up
START = (80, 24)  # the terminal's size until the window knows its own


class PassphraseDialog(TVDialog):
    """A key file's passphrase, typed hidden. It is used to read the key and not kept."""

    DEFAULT_CSS = """
    PassphraseDialog { width: 64; height: 11; }
    PassphraseDialog .dlg-text { height: auto; margin-bottom: 1; }
    PassphraseDialog InputLine { width: 1fr; }
    """

    def __init__(self, host: Host, problem: str = "") -> None:
        super().__init__(title="Passphrase")
        self.text = f"{host.id}: the key file {host.credential.target} is locked." + (f"\n{problem}" if problem else "")
        self.answer = InputLine(max_len=1024, password=True)
        self.value = ""

    def compose_content(self) -> ComposeResult:
        yield Static(self.text, classes="dlg-text", markup=False)
        yield Label("~P~assphrase", link=self.answer)
        yield self.answer
        with Horizontal(classes="dlg-buttons"):
            yield Button("O~K~", Command.OK, is_default=True, id="ok")
            yield Button("Cancel", Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        super().on_mount()
        self.call_after_refresh(self.answer.focus)

    def end_modal(self, command: Command) -> None:
        """OK takes the passphrase; OK or not, the line is emptied before the dialog closes."""
        if command == Command.OK:
            self.value = self.answer.data
        self.answer.data = ""
        super().end_modal(command)


class ServerConsole(ConsoleWindow):
    """A console on a server. The shell is open before the window is; closing the window closes it, even if the
    console never started."""

    def __init__(self, host: Host, channel, **kwargs) -> None:
        self.host, self.channel = host, channel

        async def factory(cols: int, rows: int) -> ConsoleSession:
            from turboframe.console.avt import AvtEmulator

            if (cols, rows) != START:
                channel.resize(cols, rows)
            return ConsoleSession(channel, AvtEmulator(cols, rows, SCROLLBACK))

        super().__init__(f"{host.id}: {host.user}@{host.address}", factory, **kwargs)

    @property
    def open(self) -> bool:
        return not self.view.ended

    async def close_shell(self) -> None:
        """End the shell (idempotent): the session's close, or the channel's if the console never started."""
        if self.view.session is not None:
            await self.view.close_session()
        else:
            await self.channel.close()

    def on_unmount(self) -> None:
        tunnels.console_closed(self.app, self)  # but those with keep
        if self.view.session is None:
            asyncio.ensure_future(self.channel.close())


async def keys(app, host: Host):
    """``(agent, keys)`` to log in to ``host`` with, or None after saying why not. A passphrase is asked when
    the key file needs one, used to read it, and dropped."""
    from turbops.transport.ssh import NeedsPassphrase, NotConnected, agent_keys, load_key

    credential = host.credential
    if credential.kind == "keyring":
        await app.run_dialog(information("Not yet", f"{host.id} logs in with a keyring credential. Keyring "
                                                    "credentials come in a later version of Turbops: use the SSH "
                                                    "agent or a key file."))
        return None
    if credential.kind == "agent":
        try:
            return await agent_keys(credential.target)
        except NotConnected as e:
            await app.run_dialog(information("Not connected", f"{host.id}: {e}"))
            return None
    try:
        return None, [load_key(credential.target)]
    except NeedsPassphrase:
        pass
    except NotConnected as e:
        await app.run_dialog(information("Not connected", f"{host.id}: {e}"))
        return None
    problem = ""
    for _ in range(TRIES):
        dialog = PassphraseDialog(host, problem)
        if await app.run_dialog(dialog) != Command.OK:
            return None
        passphrase, dialog.value = dialog.value, ""
        try:
            return None, [load_key(credential.target, passphrase)]
        except NotConnected as e:
            problem = str(e)
        finally:
            passphrase = None
    await app.run_dialog(information("Not connected", f"{host.id}: the passphrase was wrong {TRIES} times."))
    return None


async def connect(app, host: Host) -> ServerConsole | None:
    """Open ``host`` in a new console window: its key checked (and trusted, if new and you say so), the
    credential read, the shell opened. Each refusal is said in a dialog, and no window is left behind."""
    from turbops.transport.ssh import NotConnected, open_shell

    if host.credential.kind == "keyring":
        await keys(app, host)  # says why not, before asking the server anything
        return None
    blob = await trust.check(app, host)  # jump hosts are refused there
    if blob is None:
        return None
    found = await keys(app, host)
    if found is None:
        return None
    agent, login = found
    try:
        with app.busy(f"Connecting to {host.id}"):
            channel = await open_shell(host.address, host.port, host.user, blob, login, *START)
    except NotConnected as e:
        channel, problem = None, str(e)
    finally:
        login = None
        if agent is not None:
            agent.close()  # logged in or not: the agent is let go before anything else
    if channel is None:
        await app.run_dialog(information("Not connected", f"{host.id}: {host.user}@{host.address}:{host.port}\n"
                                                          f"{problem}"))
        return None
    try:
        window = ServerConsole(host, channel, number=app.free_number())
        app.insert_window(window)
        app.raise_window(window)
        app.call_after_refresh(window.view.focus)
    except Exception as e:  # no window to close it: the shell is closed here, and the desktop goes on
        await channel.close()
        await app.run_dialog(information("Not opened", f"{host.id}: the console window could not be opened "
                                                       f"({type(e).__name__}). The session was closed."))
        return None
    except BaseException:  # cancelled: closed all the same
        await channel.close()
        raise
    await tunnels.open_for(app, host, channel, window)  # the ones its inventory entry declares
    return window


def consoles(app) -> list[ServerConsole]:
    """The consoles on servers."""
    return [w for w in app.windows() if isinstance(w, ServerConsole)]


def all_consoles(app) -> list[ConsoleWindow]:
    """Every console window: on servers, and local ones (TurboFrame's, from Servers > Local console)."""
    return [w for w in app.windows() if isinstance(w, ConsoleWindow)]


def running(window: ConsoleWindow) -> bool:
    return not window.view.ended


async def close_all(app) -> None:
    """End every shell, on servers and local, each within its channel's grace, all at once."""
    shells = [w.close_shell() if isinstance(w, ServerConsole) else w.view.close_session() for w in all_consoles(app)]
    if shells:
        try:
            await asyncio.wait_for(asyncio.gather(*shells, return_exceptions=True), CLOSE_GRACE + 1)
        except (asyncio.TimeoutError, TimeoutError):
            pass
