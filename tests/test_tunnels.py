# SPDX-License-Identifier: GPL-3.0-or-later
"""Tunnels: through an SSH server started in this process on 127.0.0.1 (the bytes, their counts, the refusals,
a kept connection), and on the desktop with the network replaced (the question, the record, the window, the
console that closes and the exit)."""
import asyncio
import socket

import pytest
from textual_vision.constants import Command
from turboframe.console.channel import FakeChannel

from test_console import connect, dialogs, settle, world  # noqa: F401  (the fixture)
from test_shell import HOST, USER_KEY, Server, fake_shell
from turbops.core.audit import Audit
from turbops.core.inventory import Tunnel
from turbops.desktop import tunnels as desk
from turbops.desktop.app import TurbopsApp
from turbops.transport import ssh
from turbops.transport import tunnels as tt

asyncssh = ssh.asyncssh
REFUSED_PORT = 1  # the test server refuses to listen there


class ForwardingServer(Server):
    def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
        return True  # AsyncSSH opens the connection to dest_host:dest_port

    def server_requested(self, listen_host, listen_port):
        return listen_port != REFUSED_PORT


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def echo_server():
    async def echo(reader, writer):
        while data := await reader.read(1024):
            writer.write(data)
            await writer.drain()
        writer.close()
    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def through(port, data=b"hello"):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    await writer.drain()
    answer = await asyncio.wait_for(reader.readexactly(len(data)), 10)
    writer.close()
    return answer


def serve(check):
    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=ForwardingServer,
                                       process_factory=fake_shell, encoding="utf-8", line_editor=False)
        echo, echo_port = await echo_server()
        port = server.sockets[0].getsockname()[1]
        try:
            channel = await ssh.open_shell("127.0.0.1", port, "ops", HOST.public_data, [USER_KEY], 80, 24, timeout=10)
            try:
                await asyncio.wait_for(check(channel, echo_port), 30)
            finally:
                await channel.close()
        finally:
            echo.close()
            server.close()
            await server.wait_closed()
    asyncio.run(go())


async def until(condition, seconds=5):
    for _ in range(int(seconds / 0.05)):
        if condition():
            return True
        await asyncio.sleep(0.05)
    return condition()


# ---------------------------------------------------------------------------------------------- the transport
def test_a_local_tunnel_carries_bytes_counts_them_and_stops_listening_when_closed():
    async def check(channel, echo_port):
        listen = free_port()
        opened = await tt.open_tunnel(channel.connection, "db1",
                                      Tunnel("t", "local", "127.0.0.1", listen, "127.0.0.1", echo_port))
        assert await through(listen) == b"hello"
        assert await until(lambda: (opened.sent, opened.received, opened.total) == (5, 5, 1))
        assert await until(lambda: opened.active == 0)
        await opened.close()
        with pytest.raises(OSError):
            await through(listen)
    serve(check)


def test_a_remote_tunnel_listens_on_the_server_and_comes_back_here():
    async def check(channel, echo_port):
        listen = free_port()  # the test server is this machine: it listens on 127.0.0.1 too
        opened = await tt.open_tunnel(channel.connection, "db1",
                                      Tunnel("r", "remote", "127.0.0.1", listen, "127.0.0.1", echo_port))
        assert await through(listen, b"from the server") == b"from the server"
        assert await until(lambda: (opened.sent, opened.received) == (15, 15))
        await opened.close()
    serve(check)


def test_a_port_in_use_or_refused_by_the_server_is_a_fixed_text():
    async def check(channel, echo_port):
        with socket.socket() as taken:
            taken.bind(("127.0.0.1", 0))
            taken.listen()
            port = taken.getsockname()[1]
            with pytest.raises(tt.TunnelError, match="cannot listen on 127.0.0.1:.* here"):
                await tt.open_tunnel(channel.connection, "db1", Tunnel("t", "local", "127.0.0.1", port, "a", 1))
        with pytest.raises(tt.TunnelError, match="refused to listen on 127.0.0.1:1 "):
            await tt.open_tunnel(channel.connection, "db1",
                                 Tunnel("r", "remote", "127.0.0.1", REFUSED_PORT, "127.0.0.1", echo_port))
    serve(check)


def test_a_far_end_that_cannot_be_reached_is_counted_and_the_tunnel_stays():
    async def check(channel, echo_port):
        listen = free_port()
        opened = await tt.open_tunnel(channel.connection, "db1",
                                      Tunnel("t", "local", "127.0.0.1", listen, "127.0.0.1", free_port()))
        reader, writer = await asyncio.open_connection("127.0.0.1", listen)
        assert await asyncio.wait_for(reader.read(), 10) == b""  # closed: nothing behind it
        writer.close()
        assert await until(lambda: opened.refused == 1) and not opened.closed
        await opened.close()
    serve(check)


def test_a_held_connection_outlives_the_shell_until_it_is_released():
    async def check(channel, echo_port):
        listen = free_port()
        opened = await tt.open_tunnel(channel.connection, "db1",
                                      Tunnel("t", "local", "127.0.0.1", listen, "127.0.0.1", echo_port, keep=True))
        channel.hold(opened)
        await channel.close()  # the console ended
        assert await through(listen) == b"hello"  # the tunnel still works
        await opened.close()
        await channel.release(opened)
        await asyncio.wait_for(channel.connection.wait_closed(), 5)
        assert channel.connection_closed_by_turbops
    serve(check)


# ---------------------------------------------------------------------------------------------- the desktop
TUNNELS = """
[[hosts.web1.tunnels]]
name = "pg"
listen = 15432
to = "localhost:5432"

[[hosts.web1.tunnels]]
name = "wide"
listen = "0.0.0.0:18069"
to = "localhost:8069"

[[hosts.web1.tunnels]]
name = "kept"
listen = 16000
to = "localhost:6000"
keep = true
"""


class Connection:
    def __init__(self):
        self.closed = asyncio.Event()

    async def wait_closed(self):
        await self.closed.wait()


class TunnelChannel(FakeChannel):
    """The console's channel, with a connection tunnels can use and hold."""

    def __init__(self):
        super().__init__()
        self.connection, self.held = Connection(), set()
        self.connection_closed_by_turbops = False

    def hold(self, holder):
        self.held.add(holder)

    async def release(self, holder):
        self.held.discard(holder)


@pytest.fixture
def desktop(world, monkeypatch):  # noqa: F811
    """web1 declares three tunnels; opening one only makes its OpenTunnel, without listening."""
    inventory = world["home"].inventory
    inventory.write_text(inventory.read_text(encoding="utf-8") + TUNNELS, encoding="utf-8")
    world["channels"], world["tunnels"] = [], []

    async def open_shell(address, port, user, host_key, keys, cols, rows, timeout=15, via=None):
        channel = TunnelChannel()
        world["channels"].append(channel)
        return channel

    async def open_tunnel(connection, host_id, tunnel):
        opened = tt.OpenTunnel(host_id, tunnel, connection)
        world["tunnels"].append(opened)
        return opened
    monkeypatch.setattr(ssh, "open_shell", open_shell)
    monkeypatch.setattr(desk, "open_tunnel", open_tunnel)
    return world


def run(world, check):
    async def go():
        app = TurbopsApp(world["home"])
        async with app.run_test(size=(160, 40)) as pilot:
            await pilot.pause()
            await check(app, pilot)
    asyncio.run(go())


def records(world):
    return {r.parameters["name"]: r for r in Audit(world["home"].database, "t").records()
            if r.operation == "tunnel.open"}


async def answer(app, pilot, button):
    [dialog] = dialogs(app)
    assert "wide: 0.0.0.0:18069 -> localhost:8069" in dialog._text and "pg" not in dialog._text
    dialog.end_modal(Command.YES if button == "yes" else Command.NO)
    await settle(pilot)


def test_loopback_tunnels_open_with_the_console_and_another_address_only_after_yes(desktop):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await answer(app, pilot, "no")
        assert sorted(t.tunnel.name for t in desk.open_tunnels(app)) == ["kept", "pg"]
        found = records(desktop)
        assert found["wide"].result == "cancelled" and found["wide"].reason == "not_confirmed"
        assert found["pg"].result == "unknown" and found["pg"].ended is None  # started: open now
        assert found["pg"].parameters == {"name": "pg", "side": "local", "listen_port": 15432, "to_port": 5432,
                                          "loopback": True, "keep": False}
        assert found["pg"].host == "web1" and found["pg"].effect == "change"
        [channel] = desktop["channels"]
        assert [t.tunnel.name for t in channel.held] == ["kept"]
    run(desktop, check)


def test_yes_opens_the_wide_one_too(desktop):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await answer(app, pilot, "yes")
        assert sorted(t.tunnel.name for t in desk.open_tunnels(app)) == ["kept", "pg", "wide"]
    run(desktop, check)


def test_the_window_lists_them_and_closes_the_selected_one(desktop):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await answer(app, pilot, "no")
        app.run_command(desk.CM_TUNNELS)
        await settle(pilot)
        window = desk.window(app)
        assert [t.tunnel.name for t in window.shown] == ["kept", "pg"]
        assert "web1/pg" in window.list._items[1] and "127.0.0.1:15432 -> localhost:5432" in window.list._items[1]
        window.list.focus_item(1)
        await pilot.press("delete")
        await settle(pilot)
        assert [t.tunnel.name for t in desk.open_tunnels(app)] == ["kept"]
        assert records(desktop)["pg"].result == "success"
        assert [t.tunnel.name for t in window.shown] == ["kept"]
    run(desktop, check)


def test_closing_the_console_closes_its_tunnels_but_kept_ones_and_exit_closes_all(desktop):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await answer(app, pilot, "no")
        [window] = [w for w in app.windows() if w.title.startswith("web1:")]
        window.close()
        await settle(pilot)
        assert [t.tunnel.name for t in desk.open_tunnels(app)] == ["kept"]
        assert records(desktop)["pg"].result == "success"
        await desk.close_all(app)
        assert not desk.open_tunnels(app) and records(desktop)["kept"].result == "success"
        assert not desktop["channels"][0].held
    run(desktop, check)


def test_a_lost_connection_ends_them_recorded_as_lost(desktop):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await answer(app, pilot, "no")
        desktop["channels"][0].connection.closed.set()  # the server went away
        await settle(pilot)
        assert not desk.open_tunnels(app)
        found = records(desktop)["pg"]
        assert (found.result, found.reason, found.details) == ("failure", "connection_lost", {"stage": "during"})
    run(desktop, check)


def test_a_tunnel_whose_record_cannot_be_written_is_not_opened(desktop, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise desk.AuditError("no")
    monkeypatch.setattr(desk.Audit, "start", refuse)

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await answer(app, pilot, "yes")
        assert not desk.open_tunnels(app) and not desktop["tunnels"]
        [dialog] = dialogs(app)
        assert "pg: not opened, its audit record could not be written." in dialog._text
    run(desktop, check)
