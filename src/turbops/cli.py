# SPDX-License-Identifier: GPL-3.0-or-later
"""The command line. For now it only says what is installed."""
import argparse
from collections.abc import Sequence

from turbops import __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="turbops", description="Infrastructure operations workspace (planning stage).")
    parser.add_argument("--version", action="version", version=f"turbops {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0
