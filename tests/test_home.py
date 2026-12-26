# SPDX-License-Identifier: GPL-3.0-or-later
import os
import sys
from pathlib import Path, PureWindowsPath

import pytest

from turbops.core.home import INVENTORY, STARTER, Home, folder
from turbops.core.inventory import load

HOME = Path("/home/u")


def test_linux_default():
    assert folder({}, "linux", HOME) == HOME / ".config" / "turbops"


def test_linux_xdg_absolute_only():
    assert folder({"XDG_CONFIG_HOME": "/x/conf"}, "linux", HOME) == Path("/x/conf/turbops")
    assert folder({"XDG_CONFIG_HOME": "relative"}, "linux", HOME) == HOME / ".config" / "turbops"


def test_windows_appdata():
    got = folder({"APPDATA": "C:\\Users\\u\\AppData\\Roaming"}, "win32", HOME)
    assert PureWindowsPath(str(got)).parts[-1] == "turbops"
    assert str(got).startswith("C:\\Users\\u\\AppData\\Roaming")


def test_windows_without_appdata():
    assert folder({}, "win32", HOME) == HOME / "AppData" / "Roaming" / "turbops"


@pytest.mark.parametrize("platform, value", [("linux", "/srv/turbops"), ("win32", "D:\\turbops")])
def test_turbops_home_wins_when_absolute(platform, value):
    assert folder({"TURBOPS_HOME": value, "XDG_CONFIG_HOME": "/x", "APPDATA": "C:\\a"}, platform, HOME) == Path(value)


def test_turbops_home_relative_is_ignored():
    assert folder({"TURBOPS_HOME": "here"}, "linux", HOME) == HOME / ".config" / "turbops"


def test_prepare_creates_a_starter_inventory_once(tmp_path):
    home = Home(tmp_path / "a" / "turbops")
    assert home.prepare() is True
    assert home.inventory.name == INVENTORY
    assert home.inventory.read_text(encoding="utf-8") == STARTER
    assert load(home.inventory).hosts == {}
    home.inventory.write_text("version = 1\n# mine\n", encoding="utf-8")
    assert home.prepare() is False
    assert home.inventory.read_text(encoding="utf-8") == "version = 1\n# mine\n"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_prepare_keeps_the_files_private(tmp_path):
    home = Home(tmp_path / "t")
    home.prepare()
    assert os.stat(home.path).st_mode & 0o077 == 0
    assert os.stat(home.inventory).st_mode & 0o077 == 0


def test_a_hosted_session_has_the_accounts_own_folder_and_not_the_servers_agent(tmp_path):
    """TurboFrame's session environment, as Turbops relies on it (docs/web.md, "The hosted mode")."""
    from turboframe import hosting

    folders = hosting.Folders.of(tmp_path / "state", "alice")
    env = hosting.session_env(folders, platform="linux", base={
        "PATH": "/usr/bin", "SSH_AUTH_SOCK": "/run/agent.sock", "TURBOPS_HOME": "/home/server/turbops",
        "XDG_CONFIG_HOME": "/home/server/.config"})
    assert "SSH_AUTH_SOCK" not in env and "TURBOPS_HOME" not in env
    assert folder(env, "linux", Path(env["HOME"])) == tmp_path / "state" / "alice" / "home" / ".config" / "turbops"
