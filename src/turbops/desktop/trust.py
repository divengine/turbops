# SPDX-License-Identifier: GPL-3.0-or-later
"""Checking a server's host key from the desktop, and trusting a new one explicitly (docs/hostkeys.md)."""
from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from turboframe.ui.dialogs import TVDialog, information

from turbops import __version__
from turbops.core import hostkeys
from turbops.core.audit import Audit, AuditError
from turbops.core.hostkeys import State, Unreadable, Verdict
from turbops.core.inventory import Host

WHY = {
    State.CHANGED: "The server shows a different key from the one trusted for it. Someone may be in between, or "
                   "the server was reinstalled. Find out which before you connect.",
    State.REVOKED: "The key the server shows is marked revoked. Do not connect.",
    State.CONFLICT: "The known_hosts files trust this key and another of the same type for this server. Remove "
                    "the wrong line first.",
    State.UNSUPPORTED: "A known_hosts line for this server uses a certificate authority, which Turbops does not "
                       "check yet. Turbops does not connect rather than ignore it.",
}


def unreadable_text(lines: tuple[Unreadable, ...], most: int = 3) -> str:
    if not lines:
        return ""
    shown = [str(u) for u in lines[:most]]
    more = f" and {len(lines) - most} more" if len(lines) > most else ""
    return f"Lines of known_hosts not used ({len(lines)}): " + "; ".join(shown) + more + "."


def blocked_text(host: Host, verdict: Verdict, via_id: str | None = None) -> str:
    why = WHY[verdict.state]
    if verdict.state == State.CHANGED and verdict.other_type:
        why = ("The server is known with keys of other types, and shows a " + verdict.key_type + " key. Turbops "
               "does not accept a new type without checking it first.")
    lines = [where(host, via_id), f"Not connected: the host key is {verdict.state.value}.", why,
             f"Shown: {verdict.key_type} {verdict.fingerprint}"]
    if verdict.unreadable:
        lines.append(unreadable_text(verdict.unreadable))
    return "\n".join(lines)


class TrustDialog(TVDialog):
    """An unknown key: its fingerprint, how to check it, and "yes" typed to trust it. Anything else is no."""

    DEFAULT_CSS = """
    TrustDialog { width: 78; height: 22; }
    TrustDialog .dlg-text { height: auto; margin-bottom: 1; }
    TrustDialog InputLine { width: 12; }
    """

    def __init__(self, host: Host, verdict: Verdict, via_id: str | None = None) -> None:
        super().__init__(title="Unknown server key")
        lines = [where(host, via_id),
                 "Turbops has never seen this server's key.", "",
                 f"  {verdict.key_type}", f"  {verdict.fingerprint}", "",
                 "Compare it with the fingerprint you got another way: on the server, "
                 "ssh-keygen -lf /etc/ssh/ssh_host_*_key.pub, or from whoever runs it.",
                 "If they are the same, type yes."]
        if verdict.unreadable:
            lines += ["", unreadable_text(verdict.unreadable)]
        self.text = "\n".join(lines)
        self.answer = InputLine(max_len=8)
        self.value = ""

    def compose_content(self) -> ComposeResult:
        yield Static(self.text, classes="dlg-text", markup=False)
        yield Label("~T~rust it? Type yes", link=self.answer)
        yield self.answer
        with Horizontal(classes="dlg-buttons"):
            yield Button("O~K~", Command.OK, is_default=True, id="ok")
            yield Button("Cancel", Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        super().on_mount()
        self.call_after_refresh(self.answer.focus)

    def valid(self, command: Command) -> bool:
        if command == Command.OK:
            self.value = self.answer.data.strip()
        return True


def files(app) -> tuple[list[hostkeys.Entry], list[Unreadable]]:
    entries, unreadable = [], []
    for path in (app.home.user_known_hosts(), app.home.known_hosts):
        found, bad = hostkeys.read(path)
        entries += found
        unreadable += bad
    return entries, unreadable


def jumps(app, host: Host) -> tuple[str, ...]:
    """The ids of the jump hosts ``host`` is reached through, first first; () when it is reached directly."""
    inventory = getattr(app, "inventory", None)
    if not host.jump or inventory is None:
        return ()
    try:
        return tuple(h.id for h in inventory.chain(host.id)[:-1])
    except (KeyError, ValueError):
        return ()


def where(host: Host, via: str | None = None) -> str:
    """``host`` as the dialogs name it: its id and address, and the jump host it is reached through."""
    return f"{host.id}: {host.address}:{host.port}" + (f" (through {via})" if via else "")


async def fetch(app, host: Host, via=None, via_id: str | None = None, why=None) -> bytes | None:
    """The key the server shows, reached directly or through ``via`` (the connection to the jump host
    ``via_id``), or None after saying why it could not be had (and noting it in ``why``, a
    ``connections.Why``)."""
    from turbops.transport.ssh import NotReached, server_key  # AsyncSSH loads only when needed

    entries, _ = files(app)
    try:
        with app.busy(f"Asking {host.id} for its key"):
            return await server_key(host.address, host.port, hostkeys.known_types(entries, host.address, host.port),
                                    via=via)
    except NotReached as e:
        if why is not None:
            why.error(e)
        await app.run_dialog(information("Not reached", f"{where(host, via_id)}\n{e}"))
        return None


async def check(app, host: Host, via=None, via_id: str | None = None, why=None) -> bytes | None:
    """Check ``host``'s key, reached directly or through ``via``, the connection to its jump host ``via_id``.
    Returns the key when it is trusted (now or before), None when it is not, noting why in ``why`` (a
    ``connections.Why``) when given. The key is looked up in known_hosts under the host's own address and port,
    as OpenSSH does behind a jump host."""
    def note(result: str, reason: str, **details) -> None:
        if why is not None:
            why.set(result, reason, **details)

    blob = await fetch(app, host, via, via_id, why)
    if blob is None:
        return None
    verdict = hostkeys.classify(*files(app), host.address, host.port, blob)
    if verdict.state == State.CORRECT:
        app.hint(f"{host.id}: the host key matches known_hosts ({verdict.fingerprint}).")
        return blob
    if verdict.state.blocks:
        note("failure", f"host_key_{verdict.state.value}", fingerprint=verdict.fingerprint)
        await app.run_dialog(information("STOP", blocked_text(host, verdict, via_id)))
        return None
    dialog = TrustDialog(host, verdict, via_id)
    if await app.run_dialog(dialog) != Command.OK or dialog.value != "yes":
        note("cancelled", "host_key_unknown", fingerprint=verdict.fingerprint)
        app.hint("Not trusted. Nothing was saved.")
        return None
    again = hostkeys.classify(*files(app), host.address, host.port, blob)  # the files may have changed meanwhile
    if again.state != State.UNKNOWN:
        await app.run_dialog(information("Not trusted", "The known_hosts files changed meanwhile. Check again."))
        return None
    try:
        complete = hostkeys.trust(Audit(app.home.database, __version__), app.home.known_hosts, host.id, host.address,
                                  host.port, blob, app.inventory.digest if app.inventory else None, jumps(app, host))
    except AuditError as e:
        await app.run_dialog(information("Not trusted", f"Nothing was saved: {e}."))
        return None
    except (OSError, ValueError) as e:
        await app.run_dialog(information("Not trusted", f"The key could not be saved ({type(e).__name__})."))
        return None
    app.hint(f"Trusted: {host.id} {verdict.fingerprint}" if complete else
             f"Trusted: {host.id}, but its audit record could not be completed (it reads as unknown).")
    return blob
