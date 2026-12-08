# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop, headless: Textual's test pilot, no real terminal and no browser."""
import asyncio

from turbops.core.home import Home
from turbops.desktop import console
from turbops.desktop.app import CM_RELOAD, CM_SERVERS, EMPTY, ServersWindow, TurbopsApp

INVENTORY = """\
version = 1
[hosts.web1]
address = "192.0.2.10"
user = "deploy"
description = "front"
[hosts.db1]
address = "db.example.test"
port = 2222
user = "admin"
credential = "file:~/.ssh/id_ed25519"
"""


def run(home, check, size=(110, 30)):
    async def go():
        app = TurbopsApp(home)
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await check(app, pilot)
    asyncio.run(go())


def lines(app):
    return list(app.servers.list.items)


def prepared(tmp_path, text=None):
    home = Home(tmp_path)
    home.prepare()
    if text is not None:
        home.inventory.write_text(text, encoding="utf-8")
    return home


def test_the_servers_window_lists_the_inventory(tmp_path):
    async def check(app, pilot):
        assert isinstance(app.servers, ServersWindow) and app.servers in app.windows()
        assert [line.split()[0] for line in lines(app)] == ["db1", "web1"]
        assert "admin@db.example.test:2222" in lines(app)[0]
        assert str(tmp_path) in app.servers.title
    run(prepared(tmp_path, INVENTORY), check)


def test_an_empty_inventory_says_how_to_add(tmp_path):
    async def check(app, pilot):
        assert lines(app) == [EMPTY]
        assert app.servers.selected() is None
    run(prepared(tmp_path), check)


def test_a_broken_inventory_is_shown_without_its_values(tmp_path):
    async def check(app, pilot):
        text = "\n".join(lines(app))
        assert "problem" in text and "hunter2" not in text
        assert app.servers.hosts == []
    run(prepared(tmp_path, 'version = 1\n[hosts.a]\naddress = "x"\npassword = "hunter2"\n'), check)


def test_reload_reads_the_file_again(tmp_path):
    home = prepared(tmp_path)

    async def check(app, pilot):
        home.inventory.write_text(INVENTORY, encoding="utf-8")
        app.run_command(CM_RELOAD)
        await pilot.pause()
        assert len(lines(app)) == 2
    run(home, check)


def test_a_closed_server_list_opens_again(tmp_path):
    async def check(app, pilot):
        first = app.servers
        first.close()
        await pilot.pause()
        app.run_command(CM_SERVERS)
        await pilot.pause()
        assert app.servers is not first and app.servers in app.windows()
        assert len(lines(app)) == 2
    run(prepared(tmp_path, INVENTORY), check)


def test_enter_connects_to_the_selected_server(tmp_path, monkeypatch):
    asked = []

    async def connect(app, host):
        asked.append(host.id)
    monkeypatch.setattr(console, "connect", connect)

    async def check(app, pilot):
        app.servers.list.focus()
        await pilot.press("enter")
        for _ in range(5):
            await pilot.pause()
        assert asked == [app.servers.hosts[0].id]
    run(prepared(tmp_path, INVENTORY), check)

