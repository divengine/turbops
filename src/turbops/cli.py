# SPDX-License-Identifier: GPL-3.0-or-later
"""The command line: ``turbops`` opens the desktop (docs/desktop.md)."""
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
                   help="check that the desktop, SSH and the console load, then exit; touches no folder")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.check:
        return check()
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

    emulator = AvtEmulator(20, 2)
    emulator.feed(b"turbops")
    if "".join(c.char for c in emulator.row(0, 0)).strip() != "turbops":
        print("turbops: the console's emulator does not work")
        return 1
    print(f"turbops {__version__}: ok (Python {platform.python_version()}, {platform.system()}; "
          f"TurboFrame {_version(version, 'turboframe')}, AsyncSSH {ssh.asyncssh.__version__})")
    return 0


def _version(version, name: str) -> str:
    try:
        return version(name)
    except Exception:  # a frozen executable may not carry the package's metadata
        return "?"
