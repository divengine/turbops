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
from turbops.desktop import connections, trust, tunnels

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

    TITLE, LABEL = "Passphrase", "~P~assphrase"

    def __init__(self, host: Host, problem: str = "") -> None:
        super().__init__(title=self.TITLE)
        self.text = self.say(host) + (f"\n{problem}" if problem else "")
        self.answer = InputLine(max_len=1024, password=True)
        self.value = ""

    @staticmethod
    def say(host: Host) -> str:
        return f"{host.id}: the key file {host.credential.target} is locked."

    def compose_content(self) -> ComposeResult:
        yield Static(self.text, classes="dlg-text", markup=False)
        yield Label(self.LABEL, link=self.answer)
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


class PasswordDialog(PassphraseDialog):
    """The server's password, typed hidden. It is used to log in once and not kept."""

    DEFAULT_CSS = """
    PasswordDialog { width: 64; height: 11; }
    PasswordDialog .dlg-text { height: auto; margin-bottom: 1; }
    PasswordDialog InputLine { width: 1fr; }
    """
    TITLE, LABEL = "Password", "~P~assword"

    @staticmethod
    def say(host: Host) -> str:
        return f"{host.id}: the password of {host.user}@{host.address}."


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


async def keys(app, host: Host, why=None):
    """``(agent, keys)`` to log in to ``host`` with, or None after saying why not (and noting it in ``why``, a
    ``connections.Why``). A passphrase is asked when the key file needs one, used to read it, and dropped. For a
    ``password:`` credential, ``keys`` is the password, asked here, used for one login and dropped. For
    ``keyring:``, the password, or the key file read with the passphrase, from the system keyring."""
    def note(result: str, reason: str, **details) -> None:
        if why is not None:
            why.set(result, reason, **details)

    from turbops.transport.ssh import NeedsPassphrase, NotConnected, Password, agent_keys, load_key

    credential = host.credential
    if credential.kind == "keyring":
        from turbops.transport import secret

        try:
            with app.busy(f"Reading the system keyring for {host.id}"):
                return None, await secret.login(credential.target, host.key)
        except NotConnected as e:
            note("failure", e.reason, **e.details)
            await app.run_dialog(information("Not connected", f"{host.id}: {e}"))
            return None
    if credential.kind == "password":
        dialog = PasswordDialog(host)
        if await app.run_dialog(dialog) != Command.OK:
            note("cancelled", "cancelled_by_user")
            return None
        password, dialog.value = Password(dialog.value), ""
        return None, password
    if credential.kind == "agent":
        try:
            return await agent_keys(credential.target)
        except NotConnected as e:
            note("failure", e.reason, **e.details)
            await app.run_dialog(information("Not connected", f"{host.id}: {e}"))
            return None
    try:
        return None, [load_key(credential.target)]
    except NeedsPassphrase:
        pass
    except NotConnected as e:
        note("failure", e.reason, **e.details)
        await app.run_dialog(information("Not connected", f"{host.id}: {e}"))
        return None
    problem = ""
    for _ in range(TRIES):
        dialog = PassphraseDialog(host, problem)
        if await app.run_dialog(dialog) != Command.OK:
            note("cancelled", "cancelled_by_user")
            return None
        passphrase, dialog.value = dialog.value, ""
        try:
            return None, [load_key(credential.target, passphrase)]
        except NotConnected as e:
            problem = str(e)
        finally:
            passphrase = None
    note("failure", "credential_unavailable", method="file")
    await app.run_dialog(information("Not connected", f"{host.id}: the passphrase was wrong {TRIES} times."))
    return None


def _named(host: Host, via_id: str | None) -> str:
    return f"{host.id}: {host.user}@{host.address}:{host.port}" + (f" (through {via_id})" if via_id else "")


def hops(app, host: Host) -> tuple[Host, ...] | None:
    """The hosts to log in to for ``host``, first jump first, ending with ``host``; None when its jumps cannot be
    followed in the inventory."""
    if not host.jump:
        return (host,)
    try:
        return (*app.inventory.chain(host.id)[:-1], host)
    except (AttributeError, KeyError, ValueError):
        return None


async def reach(app, host: Host, last, purpose: str = "console"):
    """Log in to ``host``, through its jump hosts first when it has any (docs/console.md, "Jump hosts"), and
    return what ``last(hop, host_key, keys, via)`` opens on it: a shell, or a connection with no shell. Or None,
    after saying why not, with nothing left open.

    Every hop is a server like any other: its key checked against known_hosts (and trusted, if new and you say
    so), its own credential read, then a login through the hop before it. No agent is forwarded: the agent, or
    the key file, stays on this machine and signs each login from here. Each connection owns the one it goes
    through, so closing the last closes the whole chain.

    The attempt is recorded as ``connection.open`` for ``purpose`` (docs/audit.md, "Connections"): started
    before the first server is asked, ended with the reason it was not opened, or, once open, when it closes."""
    from turbops.transport.ssh import NotConnected, close_connection, open_connection

    chain = hops(app, host)
    if chain is None:
        await app.run_dialog(information("Not connected", f"{host.id}: its jump hosts are not all in the "
                                                          "inventory. Check hosts.toml, then Servers > Reload."))
        return None
    record = connections.start(app, host, tuple(h.id for h in chain[:-1]), purpose)
    why = connections.Why()
    via, via_id = None, None
    try:
        for hop in chain:
            final = hop is chain[-1]
            blob = await trust.check(app, hop, via, via_id, why=why)
            if blob is None:
                break
            found = await keys(app, hop, why)
            if found is None:
                break
            agent, login = found
            opened, problem = None, ""
            try:
                with app.busy(f"Connecting to {hop.id}" + (f" through {via_id}" if via_id else "")):
                    opened = await (last(hop, blob, login, via) if final else
                                    open_connection(hop.address, hop.port, hop.user, blob, login, via=via))
            except NotConnected as e:
                problem = str(e)
                why.error(e, **({"method": hop.credential.kind} if e.reason == "auth_failed" else {}))
            finally:
                login = None
                if agent is not None:
                    agent.close()  # logged in or not: the agent is let go before anything else
            if opened is None:
                await app.run_dialog(information("Not connected", f"{_named(hop, via_id)}\n{problem}"))
                break
            if final:
                connections.watch(app, record, opened)
                return opened
            via, via_id = opened, hop.id
    except BaseException:  # cancelled: what was opened is closed all the same
        why.set("cancelled", "cancelled_by_user")
        connections.not_opened(record, why)
        if via is not None:
            await close_connection(via)
        raise
    connections.not_opened(record, why)
    if via is not None:
        await close_connection(via)
    return None


async def connect(app, host: Host, replacing: ServerConsole | None = None) -> ServerConsole | None:
    """Open ``host`` in a new console window, through its jump hosts if it has any: each key checked (and
    trusted, if new and you say so), each credential read, the shell opened. Each refusal is said in a dialog,
    and no window is left behind. With ``replacing``, an ended console, the new one takes its place, size and
    number once the shell is open; if it cannot be opened, the old window stays as it was."""
    from turbops.transport.ssh import open_shell

    if not app.consoles_allowed():
        await app.run_dialog(information("Consoles off", "Consoles are turned off in the web mode (web_consoles in "
                                                         "settings.json), and the tunnels that open with "
                                                         "them. The health panel and saved commands run apart "
                                                         "still work."))
        return None

    def shell(hop, blob, login, via):
        return open_shell(hop.address, hop.port, hop.user, blob, login, *START, via=via)

    channel = await reach(app, host, shell)
    if channel is None:
        return None
    try:
        if replacing is not None and replacing.is_attached:
            place = (replacing.styles.offset, replacing.styles.width, replacing.styles.height, replacing.number)
            replacing.close()
            window = ServerConsole(host, channel, number=place[3])
            window.styles.offset, window.styles.width, window.styles.height = place[:3]
        else:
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


async def check_key(app, host: Host) -> bytes | None:
    """Servers > Check host key: ``host``'s key checked, and trusted if new and you say so. Behind a jump host,
    the jump hosts are logged in to first (their keys checked too), and closed after."""
    if not host.jump:
        return await trust.check(app, host)
    from turbops.transport.ssh import close_connection, open_connection

    chain = hops(app, host)
    if chain is None:
        await app.run_dialog(information("Not checked", f"{host.id}: its jump hosts are not all in the inventory."))
        return None

    def connection(hop, blob, login, via):
        return open_connection(hop.address, hop.port, hop.user, blob, login, via=via)

    via = await reach(app, chain[-2], connection, "check")
    if via is None:
        return None
    try:
        return await trust.check(app, host, via, chain[-2].id)
    finally:
        await close_connection(via)


async def reconnect(app, window) -> ServerConsole | None:
    """Servers > Reconnect: the active console, whose session ended (the connection was lost, the shell exited,
    or Close all connections), opened again on its server in the same place. Its key is checked and its
    credential read again, as for any connection."""
    if not isinstance(window, ServerConsole):
        app.hint("Bring up the console of a server whose session ended, then Servers > Reconnect.")
        return None
    if window.open:
        app.hint(f"{window.host.id}: this console is still connected.")
        return None
    host = app.inventory.hosts.get(window.host.id) if app.inventory is not None else None
    if host is None:
        await app.run_dialog(information("Not reconnected", f"{window.host.id} is no longer in the inventory."))
        return None
    return await connect(app, host, replacing=window)


async def close_connections(app) -> tuple[int, int, int]:
    """Servers > Close all connections: every server console's session ended (its window stays, ready for
    Reconnect), every tunnel closed (those with keep too), every health window closed with its connection.
    Local consoles are not connections and stay. Returns how many of each were closed."""
    from turbops.desktop import health

    shells = [w for w in consoles(app) if w.open]
    open_tunnels = list(tunnels.open_tunnels(app))
    panels = health.windows(app)
    await health.close_all(app)
    for panel in panels:
        panel.close()
    await tunnels.close_all(app)
    if shells:
        try:
            await asyncio.wait_for(asyncio.gather(*(w.close_shell() for w in shells), return_exceptions=True),
                                   CLOSE_GRACE + 1)
        except (asyncio.TimeoutError, TimeoutError):
            pass
    return len(shells), len(open_tunnels), len(panels)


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
