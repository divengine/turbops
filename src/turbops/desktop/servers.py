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
AGENT, KEY_FILE, PASSWORD, KEYRING = 1, 2, 3, 4  # the authentication choices, as RadioButtons values
METHODS = {AGENT: "agent", KEY_FILE: "file", PASSWORD: "password", KEYRING: "keyring"}


@dataclass
class Entry:
    """What the dialog shows and gives back, as text, before any check."""

    name: str = ""
    address: str = ""
    port: str = str(DEFAULT_PORT)
    user: str = ""
    method: str = "agent"  # agent, file, password or keyring
    key_file: str = ""  # file: the key; keyring: the key whose passphrase the keyring holds, or "" for a password
    description: str = ""
    credential: str = "agent:"  # the host's credential as it was: an agent fingerprint is kept unless changed
    keyring: str = ""  # keyring: SERVICE/NAME

    @classmethod
    def of(cls, host: Host) -> Entry:
        kind, target = host.credential.kind, host.credential.target
        key_file = target if kind == "file" else (host.key or "") if kind == "keyring" else ""
        return cls(host.id, host.address, str(host.port), host.user, kind, key_file, host.description,
                   str(host.credential), target if kind == "keyring" else "")


def fields(entry: Entry, host: Host | None) -> dict[str, object]:
    """The settings to save. A setting the host takes from its profile (or the built-in value) is left out
    while the dialog still shows that same value, so the host goes on inheriting it."""
    port_text = entry.port.strip()
    if port_text and not port_text.isdigit():
        raise ValueError("The port must be a whole number, such as 22.")
    key_file, key = entry.key_file.strip(), None
    if entry.method == "file":
        if not key_file:
            raise ValueError("Choose the key file, the SSH agent, a password or the keyring.")
        credential = f"file:{key_file}"
    elif entry.method == "password":
        credential = "password:"
    elif entry.method == "keyring":
        service, slash, name = entry.keyring.strip().partition("/")
        if not (slash and service.strip() and name.strip()):
            raise ValueError("The keyring entry is SERVICE/NAME, as you stored it in the system keyring.")
        credential, key = f"keyring:{entry.keyring.strip()}", key_file or None
    else:
        credential = entry.credential if entry.credential.startswith("agent:") else "agent:"
    out: dict[str, object] = {
        "address": entry.address.strip(),
        "port": int(port_text) if port_text else None,
        "user": entry.user.strip(),
        "credential": credential,
        "key": key,
        "description": entry.description.strip(),
    }
    if host is not None:
        resolved = {"port": host.port, "user": host.user, "credential": str(host.credential), "key": host.key}
        for name, value in resolved.items():
            if host.sources.get(name) != "host" and out[name] == value:
                out[name] = None
    elif out["port"] == DEFAULT_PORT:
        out["port"] = None
    return out


class ServerDialog(TVDialog):
    """Add or edit one server. After OK, ``entry`` holds what was typed. Nothing here is a secret: the key file
    is a path, and a passphrase is asked only when connecting, never kept."""

    DEFAULT_CSS = """
    ServerDialog { width: 72; height: 28; }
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
        self.auth = RadioButtons(["SSH ~a~gent", "~K~ey file", "Pass~w~ord", "Key~r~ing"], columns=4)
        self.auth.value = next((v for v, m in METHODS.items() if m == entry.method), AGENT)
        self.key_line = self._line(entry.key_file, 1024)
        self.keyring_line = self._line(entry.keyring, 256)
        self.description_line = self._line(entry.description, 200)
        self.problem = Static(problem or "A key's passphrase, or a password, is asked when you connect, never "
                              "saved. Keyring: a password, or with a key file its passphrase.", classes="dlg-hint",
                              markup=False)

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
        yield Label("Keyring entr~y~ (SERVICE/NAME)", link=self.keyring_line)
        yield self.keyring_line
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
            if self.auth.value != KEYRING:  # with the keyring, the key file is the one whose passphrase it holds
                self.auth.value = KEY_FILE

    def collect(self) -> Entry:
        e = self.entry
        return Entry(self.name_line.data.strip(), self.address_line.data.strip(), self.port_line.data.strip(),
                     self.user_line.data.strip(), METHODS.get(self.auth.value, "agent"), self.key_line.data.strip(),
                     self.description_line.data.strip(), e.credential, self.keyring_line.data.strip())

    def valid(self, command: Command) -> bool:
        if command == Command.OK:
            self.entry = self.collect()
        return True
