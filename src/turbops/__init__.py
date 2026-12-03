# SPDX-License-Identifier: GPL-3.0-or-later
"""Turbops: an infrastructure operations workspace for the terminal."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("turbops")
except PackageNotFoundError:
    __version__ = "0+unknown"
