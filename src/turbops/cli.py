# SPDX-License-Identifier: GPL-3.0-or-later
"""The command line: ``turbops`` opens the desktop (docs/desktop.md), and ``turbops --web`` or ``--web-config`` the
same desktop in a browser, ``turbops web`` the accounts of the latter (docs/web.md); ``turbops hosts`` reads the inventory and checks host keys, and ``turbops audit list`` reads
the audit record, for scripts too (docs/cli.md)."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from turbops import __version__
from turbops.core import home


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="turbops", description="Infrastructure operations workspace: your servers in "
                                "terminal windows. Without options it opens the desktop.")
    p.add_argument("--version", action="version", version=f"turbops {__version__}")
    p.add_argument("--home", metavar="FOLDER", type=Path,
                   help=f"Turbops's folder, with the inventory (default: {home.folder()})")
    p.add_argument("--check", action="store_true",
                   help="check that the desktop, SSH, the console and the web server load, then exit; touches no "
                        "folder")
    p.add_argument("--web", metavar="ADDRESS", nargs="?", const="",
                   help="open the desktop in a browser instead: served on this machine only (default "
                        "127.0.0.1:8000), at a URL with a secret token, printed once (docs/web.md)")
    p.add_argument("--web-config", metavar="FILE", help="open the desktop in a browser to the accounts of FILE, each "
                                                        "signing in, each with a Turbops folder of its own (the "
                                                        "hosted mode; turbops web writes FILE; docs/web.md)")
    p.add_argument("--res", metavar="SIZE", help="with --web or --web-config: the terminal's size in the browser, "
                                                 "COLSxROWS (such as 120x40), or auto to follow the window (the "
                                                 "default)")
    commands = p.add_subparsers(dest="command", metavar="COMMAND")
    hosts = commands.add_parser("hosts", help="the servers in the inventory (docs/cli.md)",
                                description="The servers in the inventory. Nothing here changes a file or "
                                "trusts a key.")
    actions = hosts.add_subparsers(dest="action", metavar="ACTION", required=True)
    for name, text in (("list", "every host, resolved"), ("show", "one host, resolved, with its jump hosts"),
                       ("check", "ask the server for its key and compare it with known_hosts, without logging in "
                                 "to it; exit 0 correct, 3 unknown, 4 blocked, 1 not checked")):
        a = actions.add_parser(name, help=text, description=text[0].upper() + text[1:] + ".")
        if name != "list":
            a.add_argument("host", metavar="ID", help="the host's id in the inventory")
        a.add_argument("--json", action="store_true", help="print a JSON document (docs/cli.md)")
        a.add_argument("--home", metavar="FOLDER", type=Path, default=argparse.SUPPRESS,
                       help="Turbops's folder, with the inventory")
    commands.add_parser("web", help="the hosted mode's file: accounts, workspaces, the server (docs/web.md)",
                        description="TurboFrame's tool for the hosted mode's file (turbops web --help for its "
                        "commands).", add_help=False)
    audit = commands.add_parser("audit", help="the audit record (docs/audit.md)",
                                description="The audit record. Nothing here changes it.")
    audit_actions = audit.add_subparsers(dest="action", metavar="ACTION", required=True)
    listing = audit_actions.add_parser("list", help="the newest records, oldest first",
                                       description="The newest records that match, oldest first.")
    listing.add_argument("--host", metavar="ID", help="only this host's records, or those through it as a jump host")
    listing.add_argument("--operation", metavar="OP", help="only this operation, such as command.run")
    listing.add_argument("--result", metavar="RESULT", help="only success, failure, cancelled or unknown")
    listing.add_argument("--since", metavar="DATE", help="only those started on DATE (YYYY-MM-DD, UTC) or later")
    listing.add_argument("--limit", metavar="N", type=int, default=50, help="at most the newest N (default 50)")
    listing.add_argument("--all", action="store_true", help="every record that matches, with no limit")
    listing.add_argument("--json", action="store_true", help="print a JSON document (docs/cli.md)")
    listing.add_argument("--home", metavar="FOLDER", type=Path, default=argparse.SUPPRESS,
                         help="Turbops's folder, with the audit record")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    given = list(sys.argv[1:] if argv is None else argv)
    if "web" in given and given.index("web") == _command_at(given):
        return admin(given[given.index("web") + 1:])
    args = parser().parse_args(given)
    if args.web is not None or args.res is not None or args.web_config is not None:
        if args.command or args.check:
            parser().error("--web opens the desktop in a browser; it does not go with --check or a command")
        if args.web_config is not None and args.home is not None:
            parser().error("--web-config gives each account a Turbops folder of its own; it does not go with --home")
        return web(given)
    if args.check:
        return check()
    if args.command == "hosts":
        from turbops import hosts  # SSH loads only for check

        where = home.Home((args.home or home.folder()).expanduser().absolute())
        return hosts.run(where, args.action, getattr(args, "host", None), args.json)
    if args.command == "audit":
        from turbops import audits

        where = home.Home((args.home or home.folder()).expanduser().absolute())
        return audits.run(where, args.json, args.host, args.operation, args.result, args.since,
                          None if args.all else args.limit)
    where = home.Home((args.home or home.folder()).expanduser().absolute())
    try:
        where.prepare()
    except OSError as e:
        parser().exit(1, f"turbops: cannot prepare {where.path} ({type(e).__name__})\n")
    return start(where)


def start(where: home.Home) -> int:
    from turbops.desktop.app import TurbopsApp  # the desktop's libraries only when it opens

    TurbopsApp(where).run()
    return 0


def web(given: list[str]) -> int:
    """Serve the desktop to a browser until Ctrl+C, through TurboFrame (docs/web.md): each tab starts Turbops again,
    with the same arguments less the web ones, and the same folder. A wrong address or size, or a port in use,
    ends with a message and exit status 2."""
    from turboframe import web as tf_web

    tf_web.launch(["turbops", *given], title="Turbops", hosted=True)  # Turbops starts no program itself
    return 0


def _command_at(given: list[str]) -> int:
    """Where the command word is in ``given``: after the options before it (``--home FOLDER`` takes a value)."""
    i = 0
    while i < len(given) and given[i].startswith("-"):
        i += 2 if given[i] in ("--home", "--web-config", "--res") else 1
    return i


def admin(rest: list[str]) -> int:
    """``turbops web ...``: TurboFrame's tool for the hosted mode's file, as ``turboframe web`` (docs/web.md)."""
    from turboframe.web import admin as tf_admin

    return tf_admin.run(rest, prog="turbops web")


def check() -> int:
    """Load what the desktop, SSH and the console need, and run the emulator once: a quick sign that an
    installation, or an executable, carries everything. No network, no folder, no window."""
    import platform
    from importlib.metadata import version

    from turboframe.console.avt import AvtEmulator

    import turboframe.console.local  # noqa: F401  (the local console)
    import turbops.desktop.app  # noqa: F401
    import turbops.desktop.console  # noqa: F401
    if sys.platform == "win32":
        import winpty  # noqa: F401  (ConPTY, for the local console)
    from turbops.transport import ssh

    from importlib.metadata import entry_points

    import turboframe.web.server  # noqa: F401  (turbops --web)
    import turboframe.web.hosted  # noqa: F401  (turbops --web-config)
    import turboframe.web.admin  # noqa: F401  (turbops web)
    if getattr(sys, "frozen", False) and not getattr(sys, "_turboframe_login_hook", False):
        print("turbops: this executable lacks TurboFrame's login hook (the hosted mode)")
        return 1
    import keyring  # noqa: F401  (keyring: credentials)
    if not entry_points(group="keyring.backends"):
        print("turbops: the keyring's backends are missing")
        return 1
    emulator = AvtEmulator(20, 2)
    emulator.feed(b"turbops")
    if "".join(c.char for c in emulator.row(0, 0)).strip() != "turbops":
        print("turbops: the console's emulator does not work")
        return 1
    print(f"turbops {__version__}: ok (Python {platform.python_version()}, {platform.system()}; "
          f"TurboFrame {_version(version, 'turboframe')}, AsyncSSH {ssh.asyncssh.__version__}, "
          f"aiohttp {_aiohttp()})")
    return 0


def _aiohttp() -> str:
    import aiohttp

    return aiohttp.__version__


def _version(version, name: str) -> str:
    try:
        return version(name)
    except Exception:  # a frozen executable may not carry the package's metadata
        return "?"
