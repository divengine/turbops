# SPDX-License-Identifier: GPL-3.0-or-later
"""Local consoles, headless: TurboFrame's ConsoleMixin, with the program replaced by a FakeChannel."""
import asyncio
import getpass
import socket
import sys
from pathlib import Path

import pytest
from textual_vision.constants import Command
from turboframe.console.channel import FakeChannel
from turboframe.console.session import ConsoleSession
from turboframe.ui import console as tf_console
from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleWindow
from turboframe.web import WEB_CHILD_ENV

from test_console import connect, settle, world  # noqa: F401  (the fixture)
from turbops.desktop import console
from turbops.desktop.app import TurbopsApp


@pytest.fixture
def local(world, monkeypatch):  # noqa: F811
    """What a local console was asked to run, and its channels: no program is started."""
    world["local"], world["local_channels"] = [], []

    def local_session(argv=None, *, cwd=None, env=None, scrollback=1000):
        world["local"].append({"argv": argv, "cwd": cwd, "env": env})

        async def factory(cols, rows):
            from turboframe.console.avt import AvtEmulator

            channel = FakeChannel()
            world["local_channels"].append(channel)
            return ConsoleSession(channel, AvtEmulator(cols, rows, scrollback))
        return factory
    monkeypatch.setattr(tf_console, "local_session", local_session)
    monkeypatch.delenv(WEB_CHILD_ENV, raising=False)
    return world


def run(world, check):
    async def go():
        app = TurbopsApp(world["home"])
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await check(app, pilot)
    asyncio.run(go())


def servers_menu(app):
    return [i for i in app.init_menu_bar().items[0].sub_menu.items if hasattr(i, "command")]


def status_keys(app):
    return [item.key_code for d in app.init_status_line() for item in d.items]


def screen(app):
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


def test_the_menu_offers_it_with_alt_l(local):
    async def check(app, pilot):
        found = [i for i in servers_menu(app) if i.command == CM_NEW_CONSOLE]
        assert len(found) == 1 and found[0].key_code == "Alt+L" and found[0].plain_name == "Local console"
        shown = [i.key_code for i in servers_menu(app) if i.key_code]
        assert len(shown) == len(set(shown))  # no key shown twice in the menu
        keys = status_keys(app)
        assert "alt+l" in keys and len(keys) == len(set(keys))
    run(local, check)


def test_alt_l_opens_a_local_console_titled_as_local(local):
    async def check(app, pilot):
        await pilot.press("alt+l")
        await settle(pilot)
        [window] = [w for w in console.all_consoles(app) if not isinstance(w, console.ServerConsole)]
        assert window.title == f"Local: {getpass.getuser()}@{socket.gethostname()}"
        assert local["local"] == [{"argv": None, "cwd": Path.home(), "env": None}]  # the user's own shell
        assert window.view.session is not None and console.running(window)
    run(local, check)


def test_local_and_server_consoles_together(local):
    async def check(app, pilot):
        app.run_command(CM_NEW_CONSOLE)
        await settle(pilot)
        await connect(app, pilot, "web1")
        app.run_command(CM_NEW_CONSOLE)
        await settle(pilot)
        windows = console.all_consoles(app)
        assert len(windows) == 3 and len(console.consoles(app)) == 1
        assert len({w.number for w in windows}) == 3
        windows[0].close()  # closing a local console ends only its session
        await settle(pilot)
        assert local["local_channels"][0].closed and not local["local_channels"][1].closed
        assert not local["channels"][0].closed
    run(local, check)


def test_exit_asks_for_local_consoles_and_closes_them(local):
    async def check(app, pilot):
        app.run_command(CM_NEW_CONSOLE)
        await settle(pilot)
        app.run_command(Command.QUIT)
        await settle(pilot)
        assert "1 console(s) still open" in screen(app)
        await console.close_all(app)
        assert local["local_channels"][0].closed
    run(local, check)


def test_offered_in_web_mode_unless_web_consoles_is_false(local, monkeypatch):
    from turbops.core.settings import Settings
    monkeypatch.setenv(WEB_CHILD_ENV, "1")

    async def offered(app, pilot):
        assert any(i.command == CM_NEW_CONSOLE for i in servers_menu(app))
        assert "alt+l" in status_keys(app)
    run(local, offered)
    Settings(local["home"].settings).save({"web_consoles": False})

    async def check(app, pilot):
        assert not any(i.command == CM_NEW_CONSOLE for i in servers_menu(app))
        assert "alt+l" not in status_keys(app)
        app.run_command(CM_NEW_CONSOLE)
        await settle(pilot)
        assert not local["local"] and not console.all_consoles(app)
    run(local, check)


def test_the_executable_gives_the_shell_its_own_library_path(local, monkeypatch):
    app = TurbopsApp(local["home"])
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert app.console_env() is None  # from source: the environment as it is
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI123")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/opt/lib")
    env = app.console_env()
    assert env["LD_LIBRARY_PATH"] == "/opt/lib" and "LD_LIBRARY_PATH_ORIG" not in env
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    assert "LD_LIBRARY_PATH" not in app.console_env()  # it had none before the executable set it
