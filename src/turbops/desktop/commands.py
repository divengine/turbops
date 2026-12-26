# SPDX-License-Identifier: GPL-3.0-or-later
"""Saved commands on the desktop (docs/operations.md): Servers > Saved commands lists the commands the inventory
offers for a server, shows each as the line the server will run, and, after the confirmation its effect asks for,
runs the chosen one apart, without a terminal, in a window of its own (``command.run``), or types it into the
server's open console without pressing Enter (``command.send``). A change or a destroy whose record cannot be
written does neither."""
from __future__ import annotations

import asyncio
import contextlib
import re

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.constants import Command as Cmd
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from textual_vision.list_box import ListBox
from turboframe.ui.dialogs import MessageBox, TVDialog, information
from turboframe.ui.windows import TVWindow

from turbops import __version__
from turbops.core import operations
from turbops.core.audit import Audit, AuditError
from turbops.core.inventory import Command, Host
from turbops.desktop import connections

CM_COMMANDS = Cmd.USER + 25
EMPTY = "No saved command is offered for this server. They are declared in hosts.toml (docs/inventory.md)."
_CSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)?|\x1b.?")


def line(command: Command) -> str:
    """A command in the list: its id, its effect and its description."""
    return f"{command.id:<24} {command.effect:<8} {command.description}"


def preview(host: Host, command: Command) -> str:
    """What will run, where, and what it does: the line exactly as the server's shell will get it."""
    ask = {operations.NONE: "runs without a question", operations.YES_NO: "asks Yes or No first",
           operations.TYPE_HOST: "asks you to type the server's name first"}[operations.confirmation(command.effect)]
    return (f"{host.user}@{host.address}$ {command}\n"
            f"Effect: {command.effect}, {ask}. Time limit: {command.timeout} s.")


def shown(data: bytes) -> list[str]:
    """A command's output as lines to show: decoded, its terminal sequences dropped and any other control
    character made visible, so nothing a server prints can steer the screen."""
    text = _CSI.sub("", data.decode("utf-8", "replace"))
    out = []
    for raw in text.split("\n"):
        raw = raw.rstrip("\r").rsplit("\r", 1)[-1].expandtabs(8)
        out.append("".join(c if c.isprintable() else "?" for c in raw))
    if out and out[-1] == "":
        out.pop()
    return out


# ---------------------------------------------------------------------------------------------- the dialogs
class CommandList(ListBox):
    """The commands; the one under the cursor is shown below the list."""

    def __init__(self, items: list[str], moved) -> None:
        super().__init__(items)
        self._moved = moved

    def focus_item(self, item: int) -> None:
        super().focus_item(item)
        self._moved(self.focused)


class CommandsDialog(TVDialog):
    """A server's saved commands. Run (OK) runs the one under the cursor apart; Type in console (YES) types it in
    the server's open console, without Enter."""

    DEFAULT_CSS = """
    CommandsDialog { width: 90; height: 22; }
    CommandsDialog CommandList { height: 1fr; }
    CommandsDialog .dlg-text { height: 3; margin-top: 1; }
    """

    def __init__(self, host: Host, offered: tuple[Command, ...]) -> None:
        super().__init__(title=f"Saved commands: {host.id}")
        self.host, self.offered = host, offered
        self.text = Static("", classes="dlg-text", markup=False)
        self.list = CommandList([line(c) for c in offered] or [EMPTY], self.moved)

    def compose_content(self) -> ComposeResult:
        yield self.list
        yield self.text
        with Horizontal(classes="dlg-buttons"):
            yield Button("~R~un", Cmd.OK, is_default=True, id="run")
            yield Button("~T~ype in console", Cmd.YES, id="type")
            yield Button("Cancel", Cmd.CANCEL, id="cancel")

    def on_mount(self) -> None:
        super().on_mount()
        self.moved(0)
        self.call_after_refresh(self.list.focus)

    def moved(self, index: int) -> None:
        chosen = self.offered[index] if 0 <= index < len(self.offered) else None
        self.text.update(preview(self.host, chosen) if chosen else "")

    @property
    def chosen(self) -> Command | None:
        index = self.list.focused
        return self.offered[index] if 0 <= index < len(self.offered) else None


def ask_yes_no(host: Host, command: Command, typed: bool = False) -> MessageBox:
    """For a change: Yes or No, with No pressed by Enter."""
    verb = f"Type {command.id} in the console of" if typed else f"Run {command.id} on"
    text = f"{verb} {host.id}? It changes the server.\n$ {command}"
    return MessageBox("Run a saved command", text, [("~Y~es", Cmd.YES, "yes"), ("~N~o", Cmd.NO, "no")],
                      width=max(48, min(90, len(text) + 8)), default=1)


class TypeHostDialog(TVDialog):
    """For a destroy: the server's id, typed, before it runs."""

    DEFAULT_CSS = """
    TypeHostDialog { width: 80; height: 13; }
    TypeHostDialog .dlg-text { height: auto; margin-bottom: 1; }
    TypeHostDialog InputLine { width: 1fr; }
    """

    def __init__(self, host: Host, command: Command, typed: bool = False) -> None:
        super().__init__(title="Run a destructive command")
        self.text = (f"{command.id} destroys something on {host.id}, and cannot be undone by Turbops.\n"
                     f"$ {command}\nType {host.id} to {'type it in the console' if typed else 'run it'}.")
        self.answer = InputLine(max_len=64)
        self.value = ""

    def compose_content(self) -> ComposeResult:
        yield Static(self.text, classes="dlg-text", markup=False)
        yield Label("~S~erver", link=self.answer)
        yield self.answer
        with Horizontal(classes="dlg-buttons"):
            yield Button("~R~un", Cmd.OK, is_default=True, id="ok")
            yield Button("Cancel", Cmd.CANCEL, id="cancel")

    def on_mount(self) -> None:
        super().on_mount()
        self.call_after_refresh(self.answer.focus)

    def end_modal(self, command: Cmd) -> None:
        if command == Cmd.OK:
            self.value = self.answer.data
        super().end_modal(command)


async def confirmed(app, host: Host, command: Command, typed: bool = False) -> bool:
    """The question the command's effect asks for, never weaker (core.operations.confirmation)."""
    asked = operations.confirmation(command.effect)
    if asked == operations.NONE:
        return True
    if asked == operations.YES_NO:
        return await app.run_dialog(ask_yes_no(host, command, typed)) == Cmd.YES
    dialog = TypeHostDialog(host, command, typed)
    if await app.run_dialog(dialog) != Cmd.OK:
        return False
    if dialog.value.strip() != host.id:
        app.hint(f"Not {'typed' if typed else 'run'}: what was typed is not {host.id}.")
        return False
    return True


# ---------------------------------------------------------------------------------------------- the run
class RunWindow(TVWindow):
    """One run of a saved command: what runs and where, its state, then its result and its output. Its connection
    is its console's, held while it runs, or its own, closed when it ends. Closing the window while it runs stops
    waiting for it: its result is then unknown."""

    DEFAULT_CSS = """
    RunWindow .run-state { height: auto; }
    RunWindow ListBox { height: 1fr; }
    """

    def __init__(self, host: Host, command: Command, connection, record: connections.Record | None,
                 channel=None, **kwargs) -> None:
        super().__init__(f"Run: {command.id} on {host.id}", **kwargs)
        self.host, self.command, self.connection, self.record, self.channel = host, command, connection, record, channel
        self.state = Static("", markup=False, classes="run-state")
        self.list = ListBox([])
        self.job: asyncio.Task | None = None
        self.outcome: operations.Outcome | None = None
        if channel is not None:
            channel.hold(self)

    def compose_content(self) -> ComposeResult:
        yield self.state
        yield self.list

    def on_mount(self) -> None:
        self.state.update(f"{self.host.user}@{self.host.address}$ {self.command}\nRunning...")
        self.job = asyncio.ensure_future(self._run())

    def on_unmount(self) -> None:
        self.stop()

    @property
    def running(self) -> bool:
        return self.job is not None and not self.job.done()

    async def _run(self) -> None:
        from turbops.transport.ssh import run

        try:
            ran = await run(self.connection, self.command.argv, self.command.timeout, keep_reading=True)
        finally:
            await self._let_go()
        self.outcome = operations.judge(ran, self.command.timeout)
        if self.record is not None:
            self.record.end(self.outcome.result, self.outcome.reason, self.outcome.details)
        if not self.is_attached:
            return
        output = shown(ran.stdout)
        if ran.stderr:
            output += ["", "-- error output --", *shown(ran.stderr)]
        if ran.cut:
            output += ["", "-- the output was longer: only its start is shown --"]
        self.state.update(f"{self.host.user}@{self.host.address}$ {self.command}\n{self.outcome.text}")
        self.list.set_list(output or ["(no output)"])

    def stop(self) -> None:
        """Stop waiting for the command: its record ends unknown, and the connection is let go."""
        if not self.running:
            return
        self.job.cancel()
        self.outcome = operations.stopped()
        if self.record is not None:
            self.record.end(self.outcome.result, self.outcome.reason, self.outcome.details)
        asyncio.ensure_future(self._let_go())

    async def _let_go(self) -> None:
        channel, connection = self.channel, self.connection
        self.channel = self.connection = None
        if channel is not None:
            await channel.release(self)
        elif connection is not None:
            from turbops.transport.ssh import close_connection
            await close_connection(connection)


# ---------------------------------------------------------------------------------------------- opening it
def windows(app) -> list[RunWindow]:
    return [w for w in app.windows() if isinstance(w, RunWindow)]


def running(app) -> list[RunWindow]:
    return [w for w in windows(app) if w.running]


async def choose(app, host: Host) -> RunWindow | None:
    """Servers > Saved commands: the dialog, then the chosen command run apart or typed in the console."""
    offered = app.inventory.commands_for(host.id) if app.inventory is not None else ()
    dialog = CommandsDialog(host, offered)
    answer = await app.run_dialog(dialog)
    if answer not in (Cmd.OK, Cmd.YES) or dialog.chosen is None:
        return None
    if answer == Cmd.YES:
        await send_saved(app, host, dialog.chosen)
        return None
    return await run_saved(app, host, dialog.chosen)


def console_of(app, host: Host):
    """The server's open console: the one on top if it is this server's, else the first one open."""
    from turbops.desktop import console

    open_ = [w for w in console.consoles(app) if w.host.id == host.id and w.open
             and getattr(w.view, "session", None) is not None]
    top = app.active_window()
    return top if top in open_ else (open_[0] if open_ else None)


async def send_saved(app, host: Host, command: Command) -> bool:
    """Type ``command`` in ``host``'s open console, without Enter: you read it at the prompt and run it, or not.
    Confirmed as its effect asks and recorded first, as ``command.send``: a change or a destroy whose record
    cannot be written is not typed. The record says it was typed, never whether it ran."""
    shell = console_of(app, host)
    if shell is None:
        app.hint(f"Open {host.id}'s console first (Enter in the server list), then Type in console.")
        return False
    audit = Audit(app.home.database, __version__)
    digest = app.inventory.digest if app.inventory is not None else None
    if not await confirmed(app, host, command, typed=True):
        with contextlib.suppress(AuditError):
            audit.end(_start(audit, app, host, command, digest, "command.send"), "cancelled", "not_confirmed")
        return False
    if shell is not console_of(app, host):  # closed while asking
        app.hint(f"{host.id}'s console closed meanwhile: nothing was typed.")
        return False
    try:
        record = connections.Record(audit, _start(audit, app, host, command, digest, "command.send"))
    except AuditError:
        if command.effect != "read":
            await app.run_dialog(information("Not typed", f"{command.id} changes {host.id}, and its audit record "
                                                          "could not be written, so it was not typed."))
            return False
        app.hint(f"{host.id}: the audit record of {command.id} could not be written.")
        record = None
    typed = shell.view.session.send_paste(str(command))
    if record is not None:
        record.end("success") if typed else record.end("failure", "input_refused")
    app.raise_window(shell)
    app.call_after_refresh(shell.view.focus)
    if typed:
        app.hint(f"{command.id} typed in {host.id}'s console, not run: read it, then press Enter to run it.")
    else:
        app.hint(f"{host.id}'s console did not take {command.id}: nothing was typed.")
    return typed


async def run_saved(app, host: Host, command: Command) -> RunWindow | None:
    """Run ``command`` on ``host`` apart: confirmed as its effect asks, recorded before it runs (a change or a
    destroy whose record cannot be written does not run), on the connection of the server's open console or on
    one of its own."""
    from turbops.desktop import console
    from turbops.transport.ssh import close_connection, open_connection

    audit = Audit(app.home.database, __version__)
    digest = app.inventory.digest if app.inventory is not None else None
    if not await confirmed(app, host, command):
        with contextlib.suppress(AuditError):
            audit.end(_start(audit, app, host, command, digest), "cancelled", "not_confirmed")
        return None
    shell = next((w for w in console.consoles(app) if w.host.id == host.id and w.open
                  and getattr(w.channel, "connection", None) is not None), None)
    channel, connection = (shell.channel, shell.channel.connection) if shell is not None else (None, None)
    if connection is None:
        def last(hop, blob, login, via):
            return open_connection(hop.address, hop.port, hop.user, blob, login, via=via)
        connection = await console.reach(app, host, last, "command")
        if connection is None:
            return None
    try:
        record = connections.Record(audit, _start(audit, app, host, command, digest))
    except AuditError:
        if command.effect != "read":
            if channel is None:
                await close_connection(connection)
            await app.run_dialog(information("Not run", f"{command.id} changes {host.id}, and its audit record "
                                                        "could not be written, so it was not run."))
            return None
        app.hint(f"{host.id}: the audit record of {command.id} could not be written.")
        record = None
    window = RunWindow(host, command, connection, record, channel, number=app.free_number())
    try:
        app.insert_window(window)
        app.raise_window(window)
    except BaseException:  # not placed: nothing was sent to the server
        if record is not None:
            record.end("failure", "internal")
        if not window.running:
            await window._let_go()
        raise
    return window


def _start(audit: Audit, app, host: Host, command: Command, digest: str | None,
           operation: str = "command.run") -> str:
    from turbops.desktop import console

    chain = console.hops(app, host) or (host,)
    return audit.start(operation, host=host.id, port=host.port, jumps=tuple(h.id for h in chain[:-1]),
                       parameters={"command": command.id}, inventory=digest, effect=command.effect)


async def close_all(app) -> None:
    """On exit, or Close all connections: every run still waited for is stopped, its result unknown."""
    for window in running(app):
        window.stop()
    await asyncio.sleep(0)
