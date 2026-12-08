# SPDX-License-Identifier: GPL-3.0-or-later
"""The Turbops desktop: the servers of the inventory in a window (docs/desktop.md)."""
from __future__ import annotations

from textual import work
from textual.app import ComposeResult
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.list_box import ListBox
from textual_vision.list_viewer import ListViewer
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import check_commands
from turboframe.ui.dialogs import information
from turboframe.ui.windows import TVWindow

from turbops import __version__
from turbops.core.home import Home
from turbops.core.inventory import Host, Inventory, InventoryError, load

CM_SERVERS = Command.USER + 1
CM_RELOAD = Command.USER + 2
CM_TILE = Command.USER + 3
CM_NEXT = Command.USER + 4
CM_CLOSE = Command.USER + 5
CM_KEYS = Command.USER + 6
CM_ABOUT = Command.USER + 7
COMMANDS = (CM_SERVERS, CM_RELOAD, CM_TILE, CM_NEXT, CM_CLOSE, CM_KEYS, CM_ABOUT)
check_commands(COMMANDS)

KEYS = """F10 opens the menu. Alt+number brings that window up; F6 the next one.

In the server list, Enter shows the selected server.
Servers are kept in the inventory file shown in the list's title."""

EMPTY = "No servers yet. Add them to the inventory file, then Servers > Reload."


def describe(host: Host) -> str:
    """One line of the server list. Only checked values: the inventory refuses secrets and control characters."""
    where = f"{host.user}@{host.address}:{host.port}"
    return f"{host.id:<20} {where:<36} {host.description}".rstrip()


def details(host: Host) -> str:
    lines = [f"Address: {host.address}", f"Port: {host.port}", f"User: {host.user}",
             f"Credential: {host.credential}"]
    if host.jump:
        lines.append(f"Through: {host.jump}")
    if host.groups:
        lines.append(f"Groups: {', '.join(host.groups)}")
    if host.description:
        lines.append(host.description)
    return "\n".join(lines)


class ServersWindow(TVWindow):
    """The servers of the inventory, one a line. Enter on one shows it."""

    def __init__(self, **kwargs) -> None:
        super().__init__("Servers", **kwargs)
        self.list = ListBox([])
        self.hosts: list[Host] = []

    def compose_content(self) -> ComposeResult:
        yield self.list

    def show(self, inventory: Inventory | None, problem: str | None = None) -> None:
        self.hosts = sorted(inventory.hosts.values(), key=lambda h: h.id) if inventory else []
        if problem:
            lines = ["The inventory has a problem; nothing is shown until it is fixed:", *problem.splitlines()]
        else:
            lines = [describe(h) for h in self.hosts] or [EMPTY]
        self.list.set_list(lines)

    def selected(self) -> Host | None:
        index = self.list.focused
        return self.hosts[index] if 0 <= index < len(self.hosts) else None

    def on_list_viewer_item_selected(self, message: ListViewer.ItemSelected) -> None:
        message.stop()
        if 0 <= message.index < len(self.hosts):
            self.app.show_host(self.hosts[message.index])


class TurbopsApp(DesktopApp):
    TITLE = "Turbops"
    colors_store = None  # the theme is not saved yet

    def __init__(self, home: Home) -> None:
        self.home = home
        self.inventory: Inventory | None = None
        self.problem: str | None = None
        self.servers: ServersWindow | None = None
        super().__init__()

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~S~ervers", MenuItem("~L~ist", CM_SERVERS), MenuItem("~R~eload", CM_RELOAD),
                    Separator(), MenuItem("E~x~it", Command.QUIT, "Alt+X")),
            SubMenu("~W~indow", MenuItem("~T~ile", CM_TILE), MenuItem("~N~ext", CM_NEXT, "F6"),
                    MenuItem("~C~lose", CM_CLOSE)),
            SubMenu("~H~elp", MenuItem("~K~eys", CM_KEYS), MenuItem("~A~bout", CM_ABOUT)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~F10~ Menu", "f10", Command.MENU),
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        super().on_mount()
        self.reload()
        self.open_servers()

    def open_servers(self) -> ServersWindow:
        """The server list, opened again if it was closed."""
        if self.servers is None or not self.servers.is_attached:
            self.servers = ServersWindow(number=self.free_number())
            self.servers.title = f"Servers: {self.home.inventory}"
            self.servers.show(self.inventory, self.problem)
            self.insert_window(self.servers)
        self.raise_window(self.servers)
        self._focus_when_active(self.servers, self.servers.list)
        return self.servers

    def reload(self) -> None:
        """Read the inventory again. Its errors name places and settings, never values (docs/inventory.md)."""
        try:
            self.inventory, self.problem = load(self.home.inventory), None
        except InventoryError as e:
            self.inventory, self.problem = None, str(e)
        if self.servers is not None and self.servers.is_attached:
            self.servers.show(self.inventory, self.problem)

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in (*COMMANDS, Command.QUIT):
            message.stop()
            message.prevent_default()
            self.run_command(message.command)

    @work(group="command")
    async def run_command(self, command: int) -> None:
        if command == Command.QUIT:
            self.exit()
        elif command == CM_SERVERS:
            self.open_servers()
        elif command == CM_RELOAD:
            self.reload()
        elif command == CM_TILE:
            self.desktop.tile()
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        elif command == CM_CLOSE:
            if window := self.active_window():
                window.close()
        elif command == CM_KEYS:
            await self.run_dialog(information("Keys", KEYS))
        elif command == CM_ABOUT:
            await self.run_dialog(information("About", f"Turbops {__version__}\nInventory: {self.home.inventory}"))

    @work(group="command")
    async def show_host(self, host: Host) -> None:
        await self.run_dialog(information(host.id, details(host)))
