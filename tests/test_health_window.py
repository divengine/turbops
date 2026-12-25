# SPDX-License-Identifier: GPL-3.0-or-later
"""The health window, headless (docs/health.md): its connection (its console's, held, or its own, closed with
it), what it shows, Refresh and Every, a refused connection, the exit, and TurboFrame's interaction contract. The
key check, the shell, the connection and the commands are replaced: no network."""
import asyncio

import pytest
from turboframe.ui import contract

from test_console import connect, dialogs, settle, world  # noqa: F401  (the fixture)
from test_tunnels import TunnelChannel
from turbops.core import health as core
from turbops.desktop import console, health
from turbops.desktop.app import CM_DOCK, TurbopsApp
from turbops.transport import ssh

MEMINFO = b"MemTotal: 4000000 kB\nMemAvailable: 2000000 kB\n"
DF = (b"Filesystem 1024-blocks Used Available Capacity Mounted on\n"
      b"/dev/sda1 41152736 39000000 2152736 96% /\n")


class Connection:
    def __init__(self):
        self.closed = False

    def is_closed(self):
        return self.closed


def answers(argv):
    """What a small Debian server answers: no systemd failures, no docker, no podman."""
    tail = tuple(argv[2:])
    if tail == core.LOAD:
        return ssh.Ran(0, b"0.10 0.20 0.30 1/2 3\n2\n")
    if tail == core.MEMORY:
        return ssh.Ran(0, MEMINFO)
    if tail == core.DISKS:
        return ssh.Ran(0, DF)
    if tail == core.UNITS:
        return ssh.Ran(0, b"")
    if tail == core.JOURNAL:
        return ssh.Ran(0, b"-- No entries --\n")
    return ssh.Ran(127, b"", f"sh: {argv[2]}: not found\n".encode())


@pytest.fixture
def server(world, monkeypatch):  # noqa: F811
    world["connections"], world["closed"], world["ran"], world["channels"] = [], [], [], []

    async def open_connection(address, port, user, host_key, keys, timeout=15, via=None):
        if world["refuse"]:
            raise ssh.NotConnected(world["refuse"])
        world["opened"].append((address, port, user, host_key, list(keys)))
        connection = Connection()
        world["connections"].append(connection)
        return connection

    async def close_connection(connection, grace=2):
        connection.closed = True
        world["closed"].append(connection)

    async def run(connection, argv, timeout, limit=ssh.RUN_LIMIT):
        world["ran"].append((connection, tuple(argv)))
        return answers(argv)

    async def open_shell(address, port, user, host_key, keys, cols, rows, timeout=15, via=None):
        channel = TunnelChannel()
        world["channels"].append(channel)
        return channel
    monkeypatch.setattr(ssh, "open_connection", open_connection)
    monkeypatch.setattr(ssh, "close_connection", close_connection)
    monkeypatch.setattr(ssh, "run", run)
    monkeypatch.setattr(ssh, "open_shell", open_shell)
    return world


def run(world, check, size=(140, 44)):
    async def go():
        app = TurbopsApp(world["home"])
        async with app.run_test(size=size) as pilot:
            await settle(pilot)
            await check(app, pilot)
    asyncio.run(go())


async def open_health(app, pilot, name):
    app.servers.list.focus_item([h.id for h in app.servers.hosts].index(name))
    app.run_command(health.CM_HEALTH)
    await settle(pilot, 25)
    found = [w for w in health.windows(app) if w.host.id == name]
    return found[0] if found else None


def test_without_a_console_it_connects_on_its_own_and_closes_that_connection_with_the_window(server):
    async def check(app, pilot):
        window = await open_health(app, pilot, "web1")
        assert window.title == "Health: web1"
        assert server["checked"] == ["web1"] and server["agent"].closed  # the key checked; the agent let go
        assert server["opened"] == [("web.test", 22, "deploy", server["opened"][0][3], ["agent-key"])]
        [connection] = server["connections"]
        assert {c for c, _ in server["ran"]} == {connection}
        items = window.list._items
        assert items[0] == "   Load: 0.10 0.20 0.30 on 2 CPUs"
        assert "!! Disks: 1 file system" in items and "!!     /: 96% used, 2.1 GiB free of 39.2 GiB" in items
        assert "   Containers: not available: neither docker nor podman" in items
        assert "   Certificates: nothing declared: no tls in the inventory" in items
        assert "deploy@web.test: needs attention. Read at" in str(window.state.render())
        window.close()
        await settle(pilot)
        assert server["closed"] == [connection]
    run(server, check)


def test_with_its_console_open_it_reads_on_that_connection_and_holds_it(server):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        [channel] = server["channels"]
        window = await open_health(app, pilot, "web1")
        assert not server["connections"] and window.channel is channel and window in channel.held
        assert {c for c, _ in server["ran"]} == {channel.connection}
        window.close()
        await settle(pilot)
        assert window not in channel.held and not server["closed"]  # the console's: not closed by the panel
    run(server, check)


def test_from_a_console_on_top_it_opens_that_server(server):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        app.servers.list.focus_item([h.id for h in app.servers.hosts].index("db1"))
        app.run_command(health.CM_HEALTH)  # the web1 console is on top
        await settle(pilot, 25)
        assert [w.host.id for w in health.windows(app)] == ["web1"]
    run(server, check)


def test_a_second_time_raises_the_same_window(server):
    async def check(app, pilot):
        first = await open_health(app, pilot, "web1")
        again = await open_health(app, pilot, "web1")
        assert again is first and len(health.windows(app)) == 1 and len(server["connections"]) == 1
    run(server, check)


def test_refresh_reads_again_and_every_cycles(server):
    async def check(app, pilot):
        window = await open_health(app, pilot, "web1")
        before = len(server["ran"])
        app.run_command(health.CM_HEALTH_REFRESH)
        await settle(pilot, 25)
        assert len(server["ran"]) > before
        texts = []
        for _ in health.INTERVALS:
            app.run_command(health.CM_HEALTH_EVERY)
            await settle(pilot)
            texts.append(window.every_button.text)
        assert texts == ["~E~very: every 30 s", "~E~very: every 1 min", "~E~very: every 5 min",
                         "~E~very: on demand"]
        assert window._timer is None
    run(server, check)


def test_a_refused_connection_says_why_and_opens_no_window(server):
    server["refuse"] = "The server refused the key for deploy."

    async def check(app, pilot):
        assert await open_health(app, pilot, "web1") is None
        [dialog] = dialogs(app)
        assert "The server refused the key for deploy." in dialog._text and server["agent"].closed
    run(server, check)


def test_a_keyring_server_with_nothing_stored_opens_no_window(server, monkeypatch):
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda service, name: None)

    async def check(app, pilot):
        assert await open_health(app, pilot, "vault") is None
        assert "system keyring" in dialogs(app)[0]._text
    run(server, check)


def test_a_closed_connection_is_said_and_not_used(server):
    async def check(app, pilot):
        window = await open_health(app, pilot, "web1")
        server["connections"][0].closed = True
        before = len(server["ran"])
        app.run_command(health.CM_HEALTH_REFRESH)
        await settle(pilot, 25)
        assert len(server["ran"]) == before and str(window.state.render()) == health.CLOSED
    run(server, check)


def test_exit_closes_its_own_connections(server):
    async def check(app, pilot):
        await open_health(app, pilot, "web1")
        await health.close_all(app)
        assert server["closed"] == server["connections"]
    run(server, check)


def test_the_window_keeps_the_contract_at_every_size(server):
    async def check(app, pilot):
        await open_health(app, pilot, "web1")
        app.run_command(CM_DOCK)
        await settle(pilot)
        assert contract.contract_problems(app) == []
        assert await contract.resize_problems(pilot) == []
        [window] = health.windows(app)
        assert contract.hotkey_problems(window) == [] and contract.mouse_problems(window) == []
    run(server, check, size=(120, 40))


def test_close_all_connections_closes_health_windows_and_their_own_connections(server):
    from turbops.desktop.app import CM_CLOSE_ALL

    async def check(app, pilot):
        await open_health(app, pilot, "web1")
        [connection] = server["connections"]
        app.run_command(CM_CLOSE_ALL)
        await settle(pilot)
        assert "1 health window(s)" in str(dialogs(app)[0].query_one("Static").render())
        await pilot.press("y")
        await settle(pilot)
        assert not health.windows(app) and server["closed"] == [connection]
    run(server, check)
