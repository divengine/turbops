# SPDX-License-Identifier: GPL-3.0-or-later
"""A demonstration for testing by hand: SSH terminals in TurboFrame windows. Not the product.

    python demo.py --key FILE user@host[:port] [user@host[:port] ...]
    python demo.py --agent user@host[:port]

It keeps no password and no key. Trusted host keys go in a file of its own.
"""
import argparse
import asyncio
import sys
from pathlib import Path

import asyncssh
from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import check_commands
from turboframe.ui.dialogs import InputDialog, confirm, information

from channels import SshChannel
from emulator import Emulator
from hostkeys import Recorder, classify
from view import TerminalView, TerminalWindow
from vt import VtAdapter

CM_NEW = Command.USER + 1  # + the number of the server
CM_CLOSE = Command.USER + 50
CM_NEXT = Command.USER + 51
CM_TILE = Command.USER + 52
CM_HELP = Command.USER + 53
MAX_SERVERS = 20
check_commands([*range(CM_NEW, CM_NEW + MAX_SERVERS), CM_CLOSE, CM_NEXT, CM_TILE, CM_HELP])

HELP = """Every key goes to the server, but Ctrl+].

Ctrl+] opens this menu.
Drag selects and copies. If a program uses the mouse, hold Shift.
The wheel shows earlier lines.
A paste with several lines asks first, unless the program handles it."""


class Target:
    def __init__(self, text):
        user, at, rest = text.rpartition("@")
        host, colon, port = rest.rpartition(":")
        self.user, self.host, self.port = user, host if colon else rest, int(port) if colon else 22
        if not (user and at and self.host and 0 < self.port < 65536):
            raise ValueError(text)

    def __str__(self):
        return f"{self.user}@{self.host}:{self.port}"


def target(text):
    try:
        return Target(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not user@host or user@host:port") from None


async def look(t):
    """The key the server shows. Nothing is trusted and nobody logs in."""
    seen = Recorder()
    try:
        await asyncssh.connect(t.host, t.port, username=t.user, client_factory=lambda: seen, known_hosts=([], [], []),
                               config=None, agent_path=None, client_keys=None, login_timeout=15)
    except asyncssh.HostKeyNotVerifiable:
        pass
    if seen.shown is None:
        raise asyncssh.HostKeyNotVerifiable("the server showed no usable key")
    return seen.shown


class Demo(DesktopApp):
    TITLE = "Turbops terminal demo"
    colors_store = None

    def __init__(self, targets, known_hosts, key=None, agent=False):
        self.targets, self.known_hosts, self.key, self.agent = targets, Path(known_hosts), key, agent
        super().__init__()

    def init_menu_bar(self):
        return Menu([
            SubMenu("~S~ession", *(MenuItem(f"New: {t}", CM_NEW + i) for i, t in enumerate(self.targets)),
                    MenuItem("~C~lose window", CM_CLOSE), Separator(), MenuItem("E~x~it", Command.QUIT)),
            SubMenu("~W~indow", MenuItem("~N~ext", CM_NEXT), MenuItem("~T~ile", CM_TILE)),
            SubMenu("~H~elp", MenuItem("~K~eys", CM_HELP)),
        ])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Ctrl+]~ Menu", "", Command.MENU)])]

    def on_mount(self):
        super().on_mount()
        self.open_session(self.targets[0])

    def on_command_message(self, message):
        c = message.command
        if CM_NEW <= c < CM_NEW + len(self.targets):
            self.open_session(self.targets[c - CM_NEW])
        elif c == CM_CLOSE:
            if w := self.active_window():
                w.close()
        elif c == CM_NEXT:
            self.cycle_windows(forward=True)
        elif c == CM_TILE:
            self.desktop.tile()
        elif c == CM_HELP:
            self.show_help()
        elif c == Command.QUIT:
            self.leave()
        else:
            super().on_command_message(message)

    async def action_quit(self):
        """Textual takes Ctrl+Q for itself; in a terminal it belongs to the server."""
        if isinstance(self.focused, TerminalView):
            self.focused.channel.write(b"\x11")
        else:
            self.leave()

    @work
    async def leave(self):
        live = [v for v in self.query(TerminalView) if not v.ended]
        if not live or await self.run_dialog(confirm("Exit", f"Close {len(live)} open session(s)?")) == Command.YES:
            self.exit()

    @work
    async def show_help(self):
        await self.run_dialog(information("Keys", HELP))

    def on_terminal_view_release(self, message):
        self._menu_bar.open_first()

    def on_terminal_view_ended(self, message):
        if message.view.is_mounted:
            self.hint(f"Session ended: {message.view.parent_title}")

    @work
    async def open_session(self, t):
        try:
            if not await self.trusted(t):
                return
            channel = await SshChannel.open(t.host, t.port, t.user, self.key, str(self.known_hosts), agent=self.agent)
        except (asyncssh.Error, OSError, ValueError, asyncio.TimeoutError) as e:
            await self.run_dialog(information("Not connected", f"{t}\n{type(e).__name__}: {e}"[:400]))
            return
        self.add_window(channel, str(t))

    def add_window(self, channel, title):
        view = TerminalView(channel, VtAdapter(Emulator(80, 24)))
        view.confirm = lambda text: self.ask_paste(view, text) and False
        view.parent_title = title
        window = TerminalWindow(title, view, number=self.free_number())
        n = len(self.windows())
        window.styles.offset = (2 * (n % 8), n % 8)
        window.styles.width, window.styles.height = 84, 27
        self.insert_window(window)
        self._focus_when_active(window, view)
        return view

    @work
    async def ask_paste(self, view, text):
        lines = len(text.splitlines())
        if await self.run_dialog(confirm("Paste", f"Paste {lines} line(s)? The server may run them at once.")) == Command.YES:
            view.channel.write(view.adapter.paste(text))
        view.focus()

    async def trusted(self, t):
        key = await look(t)
        known = self.known_hosts.read_bytes() if self.known_hosts.exists() else b""
        state, shown = classify(known, t.host, t.host, t.port, key), key.get_fingerprint()
        if state == "correct":
            return True
        if state != "unknown":
            await self.run_dialog(information("STOP", f"{t}\nThe server's key is {state}.\n{shown}\nNot connected. Find out why first."))
            return False
        dialog = InputDialog("Unknown server", f"{t}  {key.get_algorithm()}", hint=shown, allow_empty=True)
        dialog.styles.width = 74
        self.hint("Compare the fingerprint with one you got another way. Then type: yes")
        if await self.run_dialog(dialog) != Command.OK or dialog.value != "yes":
            return False
        self.known_hosts.parent.mkdir(parents=True, exist_ok=True)
        name = t.host if t.port == 22 else f"[{t.host}]:{t.port}"
        line = f"{name} {key.export_public_key().decode().strip()}\n".encode()
        with open(self.known_hosts, "ab") as f:
            f.write(line if not known or known.endswith(b"\n") else b"\n" + line)
        return True


def main(argv=None):
    p = argparse.ArgumentParser(description="Terminal demo, for testing by hand. Use test servers only.")
    p.add_argument("targets", nargs="+", type=target, metavar="user@host[:port]")
    how = p.add_mutually_exclusive_group(required=True)
    how.add_argument("--key", help="private key file without a passphrase, made for the test")
    how.add_argument("--agent", action="store_true", help="use the SSH agent (Linux)")
    p.add_argument("--known-hosts", default=str(Path.home() / ".turbops-demo" / "known_hosts"), help="the demo's own file (default: %(default)s)")
    a = p.parse_args(argv)
    if len(a.targets) > MAX_SERVERS:
        p.error(f"at most {MAX_SERVERS} servers")
    if a.key and not Path(a.key).is_file():
        p.error(f"no such key file: {a.key}")
    Demo(a.targets, a.known_hosts, a.key, a.agent).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
