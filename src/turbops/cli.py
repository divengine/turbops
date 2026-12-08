# SPDX-License-Identifier: GPL-3.0-or-later
"""The command line: ``turbops`` opens the desktop (docs/desktop.md)."""
from __future__ import annotations

import argparse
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
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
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
