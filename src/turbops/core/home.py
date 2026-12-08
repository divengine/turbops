# SPDX-License-Identifier: GPL-3.0-or-later
"""Where Turbops keeps its files on each system (docs/configuration.md).

Linux and other POSIX systems: ``$XDG_CONFIG_HOME/turbops``, else ``~/.config/turbops``.
Windows: ``%APPDATA%\\turbops``. ``TURBOPS_HOME`` replaces both when it is an absolute path.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

INVENTORY = "hosts.toml"
KNOWN_HOSTS = "known_hosts"
DATABASE = "turbops.db"
SETTINGS = "settings.json"

STARTER = """\
# Turbops inventory. Servers added in Turbops are saved here; you may edit it by hand too.
# Never put a password or a private key here: only references, such as credential = "file:~/.ssh/id_ed25519".
# The format: https://github.com/divengine/turbops/blob/main/docs/inventory.md
version = 1
"""


def folder(environ: Mapping[str, str] | None = None, platform: str | None = None,
           home: Path | None = None) -> Path:
    """The folder for this system. The arguments are for tests; by default the real ones."""
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    home = Path.home() if home is None else home
    chosen = environ.get("TURBOPS_HOME", "")
    if chosen and _absolute(chosen, platform):
        return Path(chosen)
    if platform == "win32":
        base = environ.get("APPDATA", "")
        return Path(base if base and _absolute(base, platform) else home / "AppData" / "Roaming") / "turbops"
    base = environ.get("XDG_CONFIG_HOME", "")  # a relative value is ignored, as the XDG specification says
    return Path(base if base.startswith("/") else home / ".config") / "turbops"


def _absolute(text: str, platform: str) -> bool:
    if platform == "win32":
        return len(text) > 2 and text[1] == ":" and text[2] in "\\/" or text.startswith("\\\\")
    return text.startswith("/")


@dataclass(frozen=True)
class Home:
    """The files in Turbops's folder."""

    path: Path

    @property
    def inventory(self) -> Path:
        return self.path / INVENTORY

    @property
    def known_hosts(self) -> Path:
        """Turbops's own known_hosts: the only one it writes."""
        return self.path / KNOWN_HOSTS

    @property
    def database(self) -> Path:
        return self.path / DATABASE

    @property
    def settings(self) -> Path:
        """The desktop's settings: the colours only (docs/desktop.md)."""
        return self.path / SETTINGS

    @staticmethod
    def user_known_hosts() -> Path:
        """The user's ~/.ssh/known_hosts: read, never written."""
        return Path.home() / ".ssh" / "known_hosts"

    def prepare(self) -> bool:
        """Create the folder (private to the user) and a starter inventory if there is none. True if created."""
        self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            fd = os.open(self.inventory, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, "wb") as f:
            f.write(STARTER.encode("utf-8"))
        return True
