# SPDX-License-Identifier: GPL-3.0-or-later
"""The Turbops desktop: the servers of the inventory in a window (docs/desktop.md)."""
from __future__ import annotations

import contextlib
import getpass
import os
import re
import socket
import sys
from pathlib import Path

from textual import work
from textual.app import ComposeResult
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.list_box import ListBox
from textual_vision.list_viewer import ListViewer
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem
from turboframe.ui import layout
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleMixin, ConsoleView
from turboframe.ui.desktop import check_commands
from turboframe.ui.dialogs import confirm, information
from turboframe.ui.windowlist import CM_WINDOW_LIST, choose_window
from turboframe.ui.windows import TVWindow
from turboframe.web import WEB_CHILD_ENV

from turbops import __version__
from turbops.core.audit import RETENTION_DAYS, Audit, AuditError
from turbops.core.editing import change, put_host, remove_host
from turbops.core.home import Home
from turbops.core.inventory import Host, Inventory, InventoryError, load
from turbops.core.settings import Settings
from turbops.desktop import commands, connections, console, health, tunnels
from turbops.desktop.commands import CM_COMMANDS
from turbops.desktop.health import CM_HEALTH, CM_HEALTH_EVERY, CM_HEALTH_REFRESH
from turbops.desktop.tunnels import CM_CLOSE_TUNNEL, CM_TUNNELS
from turbops.desktop.servers import Entry, ServerDialog, fields

CM_SERVERS = Command.USER + 1
CM_RELOAD = Command.USER + 2
CM_TILE = Command.USER + 3
CM_NEXT = Command.USER + 4
CM_CLOSE = Command.USER + 5
CM_KEYS = Command.USER + 6
CM_ABOUT = Command.USER + 7
CM_ADD = Command.USER + 8
CM_EDIT = Command.USER + 9
CM_REMOVE = Command.USER + 10
CM_CHECK_KEY = Command.USER + 11
CM_CONNECT = Command.USER + 12
CM_COLORS = Command.USER + 13
CM_CASCADE = Command.USER + 14
CM_DOCK = Command.USER + 15
CM_RECONNECT = Command.USER + 23
CM_CLOSE_ALL = Command.USER + 24
COMMANDS = (CM_SERVERS, CM_RELOAD, CM_TILE, CM_NEXT, CM_CLOSE, CM_KEYS, CM_ABOUT, CM_ADD, CM_EDIT, CM_REMOVE,
            CM_CHECK_KEY, CM_CONNECT, CM_COLORS, CM_CASCADE, CM_DOCK, CM_TUNNELS, CM_CLOSE_TUNNEL, CM_HEALTH,
            CM_HEALTH_REFRESH, CM_HEALTH_EVERY, CM_RECONNECT, CM_CLOSE_ALL, CM_COMMANDS)
check_commands(COMMANDS)

KEYS = """F10 opens the menu. Alt+number brings that window up; F6 the next one; Alt+0 lists the windows (type to filter).

In the server list: Enter connects to the selected server in a new console window, Insert adds a server,
F4 edits the selected one, Delete removes it. Alt+L opens a local console: a shell on this machine.
Servers > Check host key asks the selected server for its key and compares it with known_hosts.
Alt+R (Servers > Reconnect) opens the active console's server again in the same window, once its session
ended. Servers > Close all connections ends every server session, tunnel and health window; local consoles stay.
A server's tunnels open with its console; Servers > Tunnels lists them with their traffic, Delete closes one.
Servers > Health shows the selected server's load, memory, disks, failed units, journal errors, containers and
certificates, only read; Refresh reads them again, Every reads them by itself.

In a console every key goes to the server but Ctrl+], which gives the keyboard back to the desktop (F10, Alt+number)
until you click the console. Shift+PageUp and Shift+PageDown scroll its history; Shift+drag selects and copies.
Window > Tile arranges the windows side by side, Window > Cascade staggers them, beside the server list when
Window > Dock list keeps it at the left edge; Window > Close (or the window's close box) ends that console's session.
Servers are kept in the inventory file shown in the list's title. Options > Colors changes the theme.
The server list's place (docked or not, its size) is kept for the next start."""

EMPTY = "No servers yet. Insert, or Servers > Add, adds one."

SERVERS_KEY = "servers"  # the server list's key in a layout (its title names the inventory file)
DOCK_SIZE = 40  # columns, the first time the list is docked; a width the user gives it is kept


def describe(host: Host) -> str:
    """One line of the server list. Only checked values: the inventory refuses secrets and control characters."""
    where = f"{host.user}@{host.address}:{host.port}"
    return f"{host.id:<20} {where:<36} {host.description}".rstrip()


class ServerList(ListBox):
    """The list's own keys, plus Insert (add), F4 (edit) and Delete (remove). Its colours are its window's: the
    chosen server is drawn as focused (cyan on black in the cyan palette) only while the list has the focus."""

    can_focus = True  # as TurboFrame's FileList: Textual's focus too, not only Turbo Vision's

    def tv_handle_key(self, event) -> bool:
        command = {"insert": CM_ADD, "f4": CM_EDIT, "delete": CM_REMOVE}.get(event.key)
        if command:
            self.app.run_command(command)
            return True
        return super().tv_handle_key(event)


class ServersWindow(TVWindow):
    """The servers of the inventory, one a line. Enter connects, Insert adds, F4 edits, Delete removes.
    TurboFrame's cyan window palette: in Turbo Pascal's colours, black on cyan, a white frame while active and
    the chosen server cyan on black; every theme draws it in its own colours."""

    PALETTE = "cyan"
    layout_key = SERVERS_KEY

    def __init__(self, **kwargs) -> None:
        super().__init__("Servers", **kwargs)
        self.list = ServerList([])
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
        self.app.run_command(CM_CONNECT)


class TurbopsApp(ConsoleMixin, DesktopApp):
    TITLE = "Turbops"
    CONSOLE_IN_WEB = True  # in web mode too, unless settings.json says web_consoles false (docs/web.md)

    # Defined once with TurboFrame's commands (menu item, key, hint); the other commands keep their menu items.
    COMMAND_DEFS = [
        CommandDef(CM_WINDOW_LIST, "window.list", "~L~ist...", "alt+0", "Every window, the one on top first"),
        CommandDef(CM_CASCADE, "window.cascade", "C~a~scade", "", "The windows staggered, the one on top in front"),
        CommandDef(CM_DOCK, "window.dock", "~D~ock list", "", "The server list at the left edge, or free again"),
        CommandDef(CM_RECONNECT, "servers.reconnect", "Reconnec~t~", "alt+r",
                   "The active console's server again, in the same window, once its session ended"),
        CommandDef(CM_CLOSE_ALL, "servers.close_all", "Close all connect~i~ons", "",
                   "Every server console's session, tunnel and health window; local consoles stay"),
        CommandDef(CM_TUNNELS, "servers.tunnels", "T~u~nnels", "", "The open tunnels, their traffic; close them"),
        CommandDef(CM_HEALTH, "servers.health", "~H~ealth", "", "The server's load, memory, disks, units, journal, "
                                                                "containers and certificates; only read"),
        CommandDef(CM_COMMANDS, "servers.commands", "Sa~v~ed commands...", "",
                   "The server's saved commands from hosts.toml; run one apart or type it in its console, after "
                   "the question its effect asks"),
    ]

    def __init__(self, home: Home) -> None:
        self.home = home
        self.colors_store = Settings(home.settings)  # Options > Colors: the theme, kept for the next start
        self.inventory: Inventory | None = None
        self.problem: str | None = None
        self.servers: ServersWindow | None = None
        saved = self.colors_store.load()
        self.dock = saved.get("dock")  # Window > Dock list: "left", or None (free)
        self.dock_size = saved.get("dock_size", DOCK_SIZE)
        self.saved_layout = saved.get("layout")  # where the list was, when it was not docked
        self.audit_days = saved.get("audit_days", RETENTION_DAYS)  # set by hand in settings.json
        self.CONSOLE_IN_WEB = saved.get("web_consoles", True)  # set by hand: false turns them off in web mode
        super().__init__()

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~S~ervers", MenuItem("C~o~nnect", CM_CONNECT, "Enter"), *self.local_items(), Separator(),
                    MenuItem("~A~dd...", CM_ADD, "Ins"), MenuItem("~E~dit...", CM_EDIT, "F4"),
                    MenuItem("Re~m~ove", CM_REMOVE, "Del"), Separator(),
                    MenuItem("~C~heck host key...", CM_CHECK_KEY), self.menu_item(CM_HEALTH),
                    self.menu_item(CM_COMMANDS),
                    self.menu_item(CM_TUNNELS), Separator(),
                    self.menu_item(CM_RECONNECT), self.menu_item(CM_CLOSE_ALL), Separator(),
                    MenuItem("~L~ist", CM_SERVERS),
                    MenuItem("~R~eload", CM_RELOAD), Separator(), MenuItem("E~x~it", Command.QUIT, "Alt+X")),
            SubMenu("~W~indow", self.menu_item(CM_WINDOW_LIST), Separator(), MenuItem("~T~ile", CM_TILE),
                    self.menu_item(CM_CASCADE), MenuItem("~N~ext", CM_NEXT, "F6"), MenuItem("~C~lose", CM_CLOSE),
                    Separator(), self.menu_item(CM_DOCK)),
            SubMenu("~O~ptions", MenuItem("~C~olors...", CM_COLORS)),
            SubMenu("~H~elp", MenuItem("~K~eys", CM_KEYS), MenuItem("~A~bout", CM_ABOUT)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        local = [StatusItem("~Alt+L~ Local console", "alt+l", CM_NEW_CONSOLE)] if self.console_offered() else []
        return [StatusDef(0, 0xFFFF, [StatusItem("~F10~ Menu", "f10", Command.MENU), *local,
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    # ------------------------------------------------------------ local consoles (TurboFrame's ConsoleMixin)
    def local_items(self) -> list[MenuItem]:
        return [MenuItem("Local co~n~sole", CM_NEW_CONSOLE, "Alt+L")] if self.console_offered() else []

    def consoles_allowed(self) -> bool:
        """Whether a server console may open: always natively; in web mode unless settings.json says
        ``web_consoles`` false (docs/web.md)."""
        return self.CONSOLE_IN_WEB or not os.environ.get(WEB_CHILD_ENV)

    def console_title(self) -> str:
        """A local console says so, and whose shell on which machine it is."""
        return f"Local: {getpass.getuser()}@{socket.gethostname()}"

    def console_cwd(self) -> Path | None:
        return Path.home()

    def console_env(self) -> dict[str, str] | None:
        """Turbops's own environment, but for what the Linux executable changed for itself: PyInstaller points
        LD_LIBRARY_PATH at its unpacked folder, so programs in the shell would load Turbops's libraries."""
        if not getattr(sys, "frozen", False):
            return None
        env = dict(os.environ)
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is None:
            env.pop("LD_LIBRARY_PATH", None)
        else:
            env["LD_LIBRARY_PATH"] = original
        return env

    def on_mount(self) -> None:
        super().on_mount()
        self.prune_audit()
        self.reload()
        self.open_servers()
        if self.dock is None:  # docked, open_servers put it there; free, where it was at the last exit
            self.call_after_refresh(layout.restore, self, self.saved_layout)

    def open_servers(self) -> ServersWindow:
        """The server list, opened again if it was closed."""
        if self.servers is None or not self.servers.is_attached:
            self.servers = ServersWindow(number=self.free_number())
            self.servers.title = f"Servers: {self.home.inventory}"
            self.servers.show(self.inventory, self.problem)
            self.insert_window(self.servers)
            if self.dock is not None:
                self.call_after_refresh(self.desktop.dock, self.servers, self.dock, self.dock_size)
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

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Alt+0 is the window list's key only while the desktop has the keyboard: in a console that has it, the
        key goes on to the program, as every key but Ctrl+] does. The menu offers the list all the same."""
        if action == "command" and parameters == (CM_WINDOW_LIST,):
            focused = self.focused
            if isinstance(focused, ConsoleView) and not focused.released:
                return False
        return super().check_action(action, parameters)

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in (*COMMANDS, CM_WINDOW_LIST, CM_NEW_CONSOLE, Command.QUIT):
            message.stop()
            message.prevent_default()
            self.run_command(message.command)

    @work(group="command")
    async def run_command(self, command: int) -> None:
        if command == Command.QUIT:
            await self.quit()
        elif command == CM_NEW_CONSOLE:
            await self.open_console()  # nothing where it is not offered (web mode with web_consoles false)
        elif command == CM_SERVERS:
            self.open_servers()
        elif command == CM_RELOAD:
            self.reload()
        elif command == CM_WINDOW_LIST:
            await choose_window(self)
        elif command == CM_TILE:
            self.desktop.tile()
        elif command == CM_CASCADE:
            self.desktop.cascade()
        elif command == CM_DOCK:
            self.toggle_dock()
        elif command == CM_TUNNELS:
            tunnels.open_window(self)
        elif command == CM_CLOSE_TUNNEL:
            await tunnels.close_selected(self)
        elif command == CM_HEALTH:
            host = self.chosen_host()
            if host is None:
                self.hint("Select a server in the list, or bring up its console, first.")
            else:
                await health.open_for(self, host)
        elif command == CM_COMMANDS:
            host = self.chosen_host()
            if host is None:
                self.hint("Select a server in the list, or bring up its console, first.")
            elif self.usable():
                await commands.choose(self, host)
        elif command in (CM_HEALTH_REFRESH, CM_HEALTH_EVERY):
            if window := health.active(self):
                window.refresh_now() if command == CM_HEALTH_REFRESH else window.next_interval()
        elif command == CM_RECONNECT:
            await console.reconnect(self, self.active_window())
        elif command == CM_CLOSE_ALL:
            await self.close_connections()
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        elif command == CM_CLOSE:
            if window := self.active_window():
                window.close()
        elif command == CM_COLORS:
            await self.choose_colors()
        elif command == CM_KEYS:
            await self.run_dialog(information("Keys", KEYS))
        elif command == CM_ABOUT:
            await self.run_dialog(information("About", f"Turbops {__version__}\nInventory: {self.home.inventory}"))
        elif command == CM_ADD:
            await self.edit_server(None)
        elif command in (CM_EDIT, CM_REMOVE, CM_CHECK_KEY, CM_CONNECT):
            host = self.servers.selected() if self.servers is not None and self.servers.is_attached else None
            if host is None:
                self.hint("Select a server in the list first.")
            elif command == CM_EDIT:
                await self.edit_server(host)
            elif command == CM_CHECK_KEY:
                await console.check_key(self, host)
            elif command == CM_CONNECT:
                await console.connect(self, host)
            else:
                await self.remove_server(host)

    async def close_connections(self) -> None:
        """Servers > Close all connections, after a question when anything is open."""
        shells = sum(1 for w in console.consoles(self) if w.open)
        count = len(tunnels.open_tunnels(self))
        panels = len(health.windows(self))
        runs = len(commands.running(self))
        if not (shells or count or panels or runs):
            self.hint("No connection is open.")
            return
        parts = ([f"{shells} console session(s)"] * bool(shells) + [f"{count} tunnel(s)"] * bool(count)
                 + [f"{panels} health window(s)"] * bool(panels)
                 + [f"{runs} running command(s), whose result will be unknown"] * bool(runs))
        question = f"Close {', '.join(parts)}? Local consoles stay open."
        if await self.run_dialog(confirm("Close all connections", question)) != Command.YES:
            return
        await commands.close_all(self)
        closed = await console.close_connections(self)
        self.hint(f"Closed {closed[0]} console session(s), {closed[1]} tunnel(s), {closed[2]} health window(s). "
                  "Alt+R in a console reconnects it.")

    async def quit(self) -> None:
        """Exit, closing every tunnel and console first; with consoles or tunnels still open, after a question."""
        open_ = [w for w in console.all_consoles(self) if console.running(w)]
        open_tunnels = len(tunnels.open_tunnels(self))
        runs = len(commands.running(self))
        if open_ or open_tunnels or runs:
            parts = ([f"{len(open_)} console(s)"] * bool(open_) + [f"{open_tunnels} tunnel(s)"] * bool(open_tunnels)
                     + [f"{runs} running command(s)"] * bool(runs))
            question = f"{' and '.join(parts)} still open. Close them and exit?"
            if runs:
                question += " A command stopped now has an unknown result."
            if await self.run_dialog(confirm("Exit", question)) != Command.YES:
                return
        await commands.close_all(self)
        await health.close_all(self)
        await tunnels.close_all(self)  # kept ones too: nothing outlives Turbops
        await console.close_all(self)
        await connections.settle(self)  # the records of the connections just closed end before the exit
        self.keep_place()
        self.exit()

    # ------------------------------------------------------------ the server list's place
    def toggle_dock(self) -> None:
        """Window > Dock list: the server list at the left edge, as tall as the desktop, the other windows tiled and
        cascaded beside it; again, free where it is. A closed list opens docked."""
        servers = self.servers if self.servers is not None and self.servers.is_attached else None
        if self.dock is None:
            self.dock = "left"
            if servers is None:
                self.open_servers()  # docks it
            else:
                self.desktop.dock(servers, self.dock, self.dock_size)
                self.raise_window(servers)
            self.hint("The server list is docked at the left edge.")
        else:
            self.dock_size = self.docked_width()
            self.dock = None
            if servers is not None:
                self.desktop.undock(servers)
            self.hint("The server list is free again.")

    def docked_width(self) -> int:
        """The docked list's width now: the one given, or the one the user dragged it to."""
        servers = self.servers
        if servers is not None and servers.is_attached and self.desktop.docked_side(servers):
            width = servers.outer_size.width
            if width >= 10:
                return width
        return self.dock_size

    def keep_place(self) -> None:
        """On exit: whether the server list is docked and how wide, or, free, where it is and its size. A list
        closed at exit keeps the place it had before. Never stops the exit: a file that cannot be written means
        the default place next time."""
        data = self.colors_store.load()
        servers = self.servers if self.servers is not None and self.servers.is_attached else None
        if self.dock is not None:
            data["dock"], data["dock_size"] = self.dock, self.docked_width()
        else:
            data.pop("dock", None)
            data["dock_size"] = self.dock_size
            if servers is not None:
                captured = layout.capture(self)
                captured["windows"] = [w for w in captured["windows"] if w.get("key") == SERVERS_KEY]
                data["layout"] = captured
        try:
            self.colors_store.save(data)
        except OSError:
            pass

    # ------------------------------------------------------------ servers
    def chosen_host(self) -> Host | None:
        """The server of the console on top, or else the one selected in the list."""
        window = self.active_window()
        if isinstance(window, console.ServerConsole):
            return window.host
        return self.servers.selected() if self.servers is not None and self.servers.is_attached else None

    def usable(self) -> bool:
        if self.inventory is None:
            self.hint("Fix the inventory file first, then Servers > Reload.")
        return self.inventory is not None

    def prune_audit(self) -> None:
        """At start: the audit records that ended more than ``audit_days`` ago are deleted (docs/audit.md,
        "Retention"); those never ended stay."""
        try:
            Audit(self.home.database, __version__).prune(self.audit_days)
        except AuditError:
            self.hint("The audit record could not be pruned; it is kept whole.")

    def change_inventory(self, action: str, host_id: str, previous: str | None, edit) -> Inventory:
        """``edit`` applied to the inventory and saved, recorded first as ``inventory.edit``: a change whose
        record cannot be written is not saved (AuditError). InventoryError and OSError are raised as they come,
        after the record says so."""
        audit = Audit(self.home.database, __version__)
        parameters = {"action": action, **({"previous": previous} if previous and previous != host_id else {})}
        record = audit.start("inventory.edit", host=host_id if _ID.match(host_id) else None,
                             parameters=parameters, inventory=self.inventory.digest)
        try:
            saved = change(self.home.inventory, self.inventory.digest, edit)
        except InventoryError:
            _end(audit, record, "failure", "inventory_refused")
            raise
        except OSError:
            _end(audit, record, "failure", "write_failed")
            raise
        except BaseException:
            _end(audit, record, "failure", "internal")
            raise
        _end(audit, record, "success")
        return saved

    async def edit_server(self, host: Host | None) -> None:
        """The server dialog until it is saved or cancelled. A problem keeps the dialog open with what was typed."""
        if not self.usable():
            return
        entry, problem = (Entry.of(host) if host else Entry()), ""
        title = f"Edit server: {host.id}" if host else "Add a server"
        while True:
            dialog = ServerDialog(title, entry, problem)
            if await self.run_dialog(dialog) != Command.OK:
                return
            entry = dialog.entry
            try:
                values = fields(entry, host)
                old = host.id if host else None
                self.saved(self.change_inventory("edit" if host else "add", entry.name, old,
                                                 lambda doc: put_host(doc, old, entry.name, values)), entry.name)
                return
            except AuditError:
                problem = "Not saved: its audit record could not be written."
            except ValueError as e:  # the dialog's own checks: fixed texts
                problem = str(e)
            except InventoryError as e:  # safe: places and setting names, never values
                problem = "; ".join(f"{p.where}: {p.what}" for p in e.problems)[:300]
            except OSError as e:
                problem = f"Cannot save the inventory ({type(e).__name__})."

    async def remove_server(self, host: Host) -> None:
        if not self.usable():
            return
        if await self.run_dialog(confirm("Remove", f"Remove the server {host.id}?")) != Command.YES:
            return
        try:
            self.saved(self.change_inventory("remove", host.id, None, lambda doc: remove_host(doc, host.id)), None)
        except AuditError:
            await self.run_dialog(information("Not removed", "Its audit record could not be written."))
        except InventoryError as e:
            await self.run_dialog(information("Not removed", str(e)[:400]))
        except OSError as e:
            await self.run_dialog(information("Not removed", f"Cannot save the inventory ({type(e).__name__})."))

    def saved(self, inventory: Inventory, selected: str | None) -> None:
        self.inventory, self.problem = inventory, None
        servers = self.open_servers()
        servers.show(inventory, None)
        if selected is not None:
            index = next((n for n, h in enumerate(servers.hosts) if h.id == selected), 0)
            servers.list.focus_item(index)
        self.hint("Saved.")


_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")


def _end(audit: Audit, record: str, result: str, reason: str | None = None) -> None:
    with contextlib.suppress(AuditError):
        audit.end(record, result, reason)
