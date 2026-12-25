# SPDX-License-Identifier: GPL-3.0-or-later
"""The server dialog: a server's name, address, port, user and authentication (docs/desktop.md)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.cluster import RadioButtons
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from turboframe.ui.dialogs import TVDialog, browse_into

from turbops.core.inventory import DEFAULT_PORT, Host

CM_BROWSE_KEY = Command.USER + 20
AGENT, KEY_FILE, PASSWORD = 1, 2, 3  # the authentication choices, as RadioButtons values


@dataclass
class Entry:
    """What the dialog shows and gives back, as text, before any check."""

    name: str = ""
    address: str = ""
    port: str = str(DEFAULT_PORT)
    user: str = ""
    agent: bool = True
    key_file: str = ""
    description: str = ""
    credential: str = "agent:"  # the host's credential as it was: an agent fingerprint is kept unless changed
    password: bool = False  # password: asked when connecting, never saved

    @classmethod
    def of(cls, host: Host) -> Entry:
        credential, kind = str(host.credential), host.credential.kind
        agent = kind not in ("file", "password")
        return cls(host.id, host.address, str(host.port), host.user, agent,
                   host.credential.target if kind == "file" else "", host.description, credential,
                   kind == "password")


def fields(entry: Entry, host: Host | None) -> dict[str, object]:
    """The settings to save. A setting the host takes from its profile (or the built-in value) is left out
    while the dialog still shows that same value, so the host goes on inheriting it."""
    port_text = entry.port.strip()
    if port_text and not port_text.isdigit():
        raise ValueError("The port must be a whole number, such as 22.")
    if not entry.agent and not entry.password and not entry.key_file.strip():
        raise ValueError("Choose the key file, the SSH agent, or a password.")
    if entry.password:
        credential = "password:"
    elif entry.agent:
        credential = entry.credential if entry.credential.startswith("agent:") else "agent:"
    else:
        credential = f"file:{entry.key_file.strip()}"
    out: dict[str, object] = {
        "address": entry.address.strip(),
        "port": int(port_text) if port_text else None,
        "user": entry.user.strip(),
        "credential": credential,
        "description": entry.description.strip(),
    }
    if host is not None:
        resolved = {"port": host.port, "user": host.user, "credential": str(host.credential)}
        for key, value in resolved.items():
            if host.sources.get(key) != "host" and out[key] == value:
                out[key] = None
    elif out["port"] == DEFAULT_PORT:
        out["port"] = None
    return out


class ServerDialog(TVDialog):
    """Add or edit one server. After OK, ``entry`` holds what was typed. Nothing here is a secret: the key file
    is a path, and a passphrase is asked only when connecting, never kept."""

    DEFAULT_CSS = """
    ServerDialog { width: 72; height: 26; }
    ServerDialog InputLine { width: 1fr; margin-bottom: 1; }
    ServerDialog .sd-row { height: auto; }
    ServerDialog .sd-col { width: 1fr; height: auto; margin-right: 2; }
    ServerDialog RadioButtons { width: 1fr; margin-bottom: 1; }
    ServerDialog .sd-key { height: auto; }
    ServerDialog .sd-key InputLine { width: 1fr; }
    ServerDialog .dlg-hint { color: $text-muted; background: $surface; height: 2; }
    """

    def __init__(self, title: str, entry: Entry, problem: str = "") -> None:
        super().__init__(title=title)
        self.entry = entry
        self.name_line = self._line(entry.name, 64)
        self.address_line = self._line(entry.address, 253)
        self.port_line = self._line(entry.port, 5)
        self.user_line = self._line(entry.user, 64)
        self.auth = RadioButtons(["SSH ~a~gent", "~K~ey file", "Pass~w~ord"], columns=3)
        self.auth.value = PASSWORD if entry.password else AGENT if entry.agent else KEY_FILE
        self.key_line = self._line(entry.key_file, 1024)
        self.description_line = self._line(entry.description, 200)
        self.problem = Static(problem or "A key's passphrase, or a password, is asked when you connect, never "
                              "saved.", classes="dlg-hint", markup=False)

    @staticmethod
    def _line(text: str, size: int) -> InputLine:
        line = InputLine(max_len=size)
        line.data = text
        return line

    def compose_content(self) -> ComposeResult:
        yield Label("~N~ame (a-z, 0-9, '.', '_', '-')", link=self.name_line)
        yield self.name_line
        with Horizontal(classes="sd-row"):
            with Vertical(classes="sd-col"):
                yield Label("A~d~dress (host name or IP)", link=self.address_line)
                yield self.address_line
            with Vertical(classes="sd-col"):
                yield Label("~P~ort", link=self.port_line)
                yield self.port_line
        yield Label("~U~ser", link=self.user_line)
        yield self.user_line
        yield Label("Authentication", link=self.auth)
        yield self.auth
        yield Label("Key ~f~ile (the private key's path)", link=self.key_line)
        with Horizontal(classes="sd-key"):
            yield self.key_line
            yield Button("~B~rowse...", CM_BROWSE_KEY, id="browse")
        yield Label("D~e~scription", link=self.description_line)
        yield self.description_line
        yield self.problem
        with Horizontal(classes="dlg-buttons"):
            yield Button("O~K~", Command.OK, is_default=True, id="ok")
            yield Button("Cancel", Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.call_after_refresh(self.name_line.focus)

    def on_command_message(self, message) -> None:
        if message.command == CM_BROWSE_KEY:
            message.stop()
            message.prevent_default()
            self.run_worker(self._browse(), exclusive=True)

    async def _browse(self) -> None:
        ssh = Path.home() / ".ssh"
        if await browse_into(self, self.key_line, "Key file", "*", ssh if ssh.is_dir() else Path.home()):
            self.auth.value = KEY_FILE

    def collect(self) -> Entry:
        e = self.entry
        return Entry(self.name_line.data.strip(), self.address_line.data.strip(), self.port_line.data.strip(),
                     self.user_line.data.strip(), self.auth.value == AGENT, self.key_line.data.strip(),
                     self.description_line.data.strip(), e.credential, self.auth.value == PASSWORD)

    def valid(self, command: Command) -> bool:
        if command == Command.OK:
            self.entry = self.collect()
        return True
