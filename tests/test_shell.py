# SPDX-License-Identifier: GPL-3.0-or-later
"""A shell through SshChannel, from an SSH server started in this process on 127.0.0.1 with a fake shell."""
import asyncio

import pytest
from turboframe.console.channel import MAX_PENDING, ChannelFull

from turbops.transport import ssh

asyncssh = ssh.asyncssh
HOST = asyncssh.generate_private_key("ssh-ed25519")
USER_KEY = asyncssh.generate_private_key("ssh-ed25519")


class Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        return username == "ops" and key.public_data == USER_KEY.public_data


async def fake_shell(process):
    """Says its terminal and size, echoes lines, exits 3 on "exit", resizes on request, floods on "flood"."""
    process.stdout.write(f"term={process.get_terminal_type()} size={process.get_terminal_size()[:2]}\r\n")
    try:
        async for line in process.stdin:
            line = line.strip()
            if line == "exit":
                process.exit(3)
                return
            if line == "size":
                process.stdout.write(f"size={process.get_terminal_size()[:2]}\r\n")
            elif line == "drop":
                process.channel.get_connection().abort()
                return
            else:
                process.stdout.write(f"got {line}\r\n")
    except asyncssh.TerminalSizeChanged:
        process.stdout.write("resized\r\n")
        process.exit(0)


def serve(check, keys=(HOST,)):
    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=list(keys), server_factory=Server,
                                       process_factory=fake_shell, encoding="utf-8", line_editor=False)
        port = server.sockets[0].getsockname()[1]
        try:
            await asyncio.wait_for(check(port), 30)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(go())


async def until(channel, text):
    seen = b""
    while text.encode() not in seen:
        data = await channel.read()
        assert data, f"ended before {text!r}: {seen!r}"
        seen += data
    return seen


def shell(port, keys=(USER_KEY,), host_key=HOST.public_data, cols=100, rows=30):
    login = keys if isinstance(keys, ssh.Password) else list(keys)
    return ssh.open_shell("127.0.0.1", port, "ops", host_key, login, cols, rows, timeout=10)


def test_a_shell_with_a_terminal_its_input_and_status():
    async def check(port):
        channel = await shell(port)
        assert b"term=xterm-256color size=(100, 30)" in await until(channel, "size=(100, 30)")
        channel.write(b"hello\n")
        await until(channel, "got hello")
        channel.write(b"exit\n")
        while await channel.read():
            pass
        assert await channel.read() == b""
        await channel.close()
        await channel.close()  # again: the same close
        assert channel.exit_status == 3 and channel.failure is None
        channel.write(b"more")  # nothing, and no error
        channel.resize(80, 24)
    serve(check)


def test_resize_reaches_the_server():
    async def check(port):
        channel = await shell(port)
        await until(channel, "size=")
        channel.resize(120, 40)
        await until(channel, "resized")
        await channel.close()
    serve(check)


def test_another_host_key_is_refused_before_logging_in():
    other = asyncssh.generate_private_key("ssh-ed25519")

    async def check(port):
        with pytest.raises(ssh.NotConnected, match="another host key") as e:
            await shell(port, host_key=other.public_data)
        assert (e.value.reason, e.value.details) == ("host_key_changed", {})
    serve(check)


def test_a_key_the_server_refuses():
    async def check(port):
        with pytest.raises(ssh.NotConnected, match="refused the key for ops") as e:
            await shell(port, keys=[asyncssh.generate_private_key("ssh-ed25519")])
        assert e.value.reason == "auth_failed"
    serve(check)


def test_no_keys_and_a_bad_host_key_are_refused_without_connecting():
    async def go():
        with pytest.raises(ssh.NotConnected, match="no key"):
            await ssh.open_shell("127.0.0.1", 1, "ops", HOST.public_data, [], 80, 24)
        with pytest.raises(ssh.NotConnected, match="cannot be used"):
            await ssh.open_shell("127.0.0.1", 1, "ops", b"junk", [USER_KEY], 80, 24)
    asyncio.run(go())


def test_a_lost_connection_ends_the_output_with_a_failure():
    async def check(port):
        channel = await shell(port)
        await until(channel, "size=")
        channel.write(b"drop\n")
        while await channel.read():
            pass
        assert channel.failure == "The connection was lost." and channel.exit_status is None
        await channel.close()
    serve(check)


def test_input_past_the_limit_is_refused_whole():
    async def check(port):
        channel = await shell(port)
        await until(channel, "size=")
        channel.chan.get_write_buffer_size = lambda: MAX_PENDING - 3
        with pytest.raises(ChannelFull):
            channel.write(b"four")
        channel.write(b"abc")  # fits
        await channel.close()
    serve(check)


def test_close_ends_a_pending_read():
    async def check(port):
        channel = await shell(port)
        await until(channel, "size=")
        pending = asyncio.ensure_future(channel.read())
        await asyncio.sleep(0.05)
        await channel.close()
        assert await asyncio.wait_for(pending, 5) == b""
    serve(check)


def test_reading_past_the_limit_pauses_and_resumes():
    channel = ssh.SshChannel()

    class Chan:
        paused = resumed = 0

        def pause_reading(self):
            self.paused += 1

        def resume_reading(self):
            self.resumed += 1
    channel.chan = Chan()
    block = b"x" * 65536
    for _ in range(ssh.MAX_AHEAD // len(block)):  # exactly the read-ahead TurboFrame allows (256 KiB since 0.8.2)
        channel._arrived(block)
    assert channel.chan.paused == 1

    async def go():
        assert await channel.read() == block
    asyncio.run(go())
    assert channel.chan.resumed == 1


def test_key_files(tmp_path):
    plain, locked, junk = tmp_path / "plain", tmp_path / "locked", tmp_path / "junk"
    USER_KEY.write_private_key(plain)
    USER_KEY.write_private_key(locked, passphrase="right")
    junk.write_text("not a key")
    assert ssh.load_key(plain).public_data == USER_KEY.public_data
    with pytest.raises(ssh.NeedsPassphrase):
        ssh.load_key(locked)
    with pytest.raises(ssh.NotConnected, match="not the key's") as wrong:
        ssh.load_key(locked, "wrong")
    assert not isinstance(wrong.value, ssh.NeedsPassphrase)
    assert ssh.load_key(locked, "right").public_data == USER_KEY.public_data
    with pytest.raises(ssh.NotConnected, match="not a private key"):
        ssh.load_key(junk)
    with pytest.raises(ssh.NotConnected, match="does not exist"):
        ssh.load_key(tmp_path / "missing")


def test_agent_keys_without_an_agent(monkeypatch):
    async def none():
        return None
    monkeypatch.setattr(asyncssh, "connect_agent", none)
    with pytest.raises(ssh.NotConnected, match="No SSH agent"):
        asyncio.run(ssh.agent_keys())


def test_agent_keys_filtered_by_fingerprint(monkeypatch):
    other = asyncssh.generate_private_key("ssh-ed25519")

    class Agent:
        closed = False

        async def get_keys(self):
            return [USER_KEY, other]

        def close(self):
            self.closed = True
    agent = Agent()

    async def connect():
        return agent
    monkeypatch.setattr(asyncssh, "connect_agent", connect)
    held, keys = asyncio.run(ssh.agent_keys(other.get_fingerprint("sha256")))
    assert held is agent and keys == [other]
    with pytest.raises(ssh.NotConnected, match="does not hold"):
        asyncio.run(ssh.agent_keys("SHA256:" + "A" * 43))
    assert agent.closed


def test_a_session_that_never_opens_times_out(monkeypatch):
    async def never(self, *args, **kwargs):
        await asyncio.Event().wait()
    monkeypatch.setattr(asyncssh.SSHClientConnection, "create_session", never)

    async def check(port):
        with pytest.raises(ssh.NotConnected, match="No answer within 1 seconds"):
            await ssh.open_shell("127.0.0.1", port, "ops", HOST.public_data, [USER_KEY], 80, 24, timeout=1)
    serve(check)


class SlowAgent:
    closed = False

    async def get_keys(self):
        await asyncio.Event().wait()

    def close(self):
        self.closed = True


def test_the_agent_is_closed_when_it_times_out_or_is_cancelled(monkeypatch):
    agents = []

    async def connect():
        agents.append(SlowAgent())
        return agents[-1]
    monkeypatch.setattr(asyncssh, "connect_agent", connect)

    async def go():
        with pytest.raises(ssh.NotConnected, match="did not answer"):
            await ssh.agent_keys(timeout=0.1)
        assert agents[0].closed
        task = asyncio.ensure_future(ssh.agent_keys(timeout=30))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert agents[1].closed
    asyncio.run(go())


class Jump(Server):
    def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
        return True  # forwarding allowed, as AllowTcpForwarding yes


def through(check, forwarding=True):
    """A jump host on one port, and behind it the server with the fake shell on another (both on 127.0.0.1)."""
    async def go():
        jump = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[JUMP], server_factory=Jump if forwarding else
                                     Server)
        target = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=Server,
                                       process_factory=fake_shell, encoding="utf-8", line_editor=False)
        try:
            await asyncio.wait_for(check(jump.sockets[0].getsockname()[1], target.sockets[0].getsockname()[1]), 30)
        finally:
            for server in (jump, target):
                server.close()
                await server.wait_closed()
    asyncio.run(go())


JUMP = asyncssh.generate_private_key("ssh-ed25519")


def test_a_shell_through_a_jump_host_whose_connection_closes_with_it():
    async def check(jump_port, port):
        via = await ssh.open_connection("127.0.0.1", jump_port, "ops", JUMP.public_data, [USER_KEY], timeout=10)
        assert await ssh.server_key("127.0.0.1", port, timeout=10, via=via) == HOST.public_data
        with pytest.raises(ssh.NotConnected, match="another host key"):  # the jump host's key is not the server's
            await ssh.open_shell("127.0.0.1", port, "ops", JUMP.public_data, [USER_KEY], 80, 24, timeout=10, via=via)
        channel = await ssh.open_shell("127.0.0.1", port, "ops", HOST.public_data, [USER_KEY], 80, 24, timeout=10,
                                       via=via)
        await until(channel, "size=(80, 24)")
        channel.write(b"hello\n")
        await until(channel, "got hello")
        await channel.close()
        await asyncio.wait_for(via.wait_closed(), 5)  # the chain closed with the shell's connection
    through(check)


def test_a_jump_host_that_does_not_forward_is_said_in_fixed_words():
    async def check(jump_port, port):
        via = await ssh.open_connection("127.0.0.1", jump_port, "ops", JUMP.public_data, [USER_KEY], timeout=10)
        try:
            with pytest.raises(ssh.NotReached, match="did not open the way on") as e:
                await ssh.server_key("127.0.0.1", port, timeout=10, via=via)
            assert e.value.reason == "forwarding_refused"
            with pytest.raises(ssh.NotConnected, match="did not open the way on") as e:
                await ssh.open_connection("127.0.0.1", port, "ops", HOST.public_data, [USER_KEY], timeout=10, via=via)
            assert e.value.reason == "forwarding_refused"
        finally:
            await ssh.close_connection(via)
    through(check, forwarding=False)


class Desk:
    """What connections.start and watch need of the app."""

    def __init__(self, tmp_path):
        from turbops.core.home import Home
        from turbops.core.inventory import parse

        self.home = Home(tmp_path / "t")
        self.home.prepare()
        self.inventory = parse('version = 1\n[hosts.web1]\naddress = "127.0.0.1"\nuser = "ops"\n')
        self.hints = []

    def hint(self, text):
        self.hints.append(text)


def test_a_connection_record_ends_closed_or_lost(tmp_path):
    from turbops.core.audit import Audit
    from turbops.desktop import connections

    desk = Desk(tmp_path)
    host = desk.inventory.hosts["web1"]

    async def check(port):
        for how in ("close", "drop"):
            record = connections.start(desk, host, ("bastion",), "console")
            channel = await shell(port)
            connections.watch(desk, record, channel)
            await until(channel, "size=")
            if how == "close":
                await channel.close()
            else:
                channel.write(b"drop\n")
                while await channel.read():
                    pass
            await connections.settle(desk, 5)
            await channel.close()
    serve(check)
    closed, lost = Audit(desk.home.database, "x").records()
    assert (closed.operation, closed.effect, closed.host, closed.jumps) == ("connection.open", "read", "web1",
                                                                            ("bastion",))
    assert closed.parameters == {"purpose": "console", "method": "agent"}
    assert (closed.result, closed.reason) == ("success", None)
    assert (lost.result, lost.reason, lost.details) == ("failure", "connection_lost", {"stage": "during"})


def test_a_connection_not_opened_records_its_typed_reason_and_an_unwritable_record_only_hints(tmp_path):
    from turbops.core.audit import Audit
    from turbops.desktop import connections

    desk = Desk(tmp_path)
    host = desk.inventory.hosts["web1"]
    why = connections.Why()
    why.error(ssh.NotConnected("No answer within 15 seconds.", "timeout", seconds=15))
    connections.not_opened(connections.start(desk, host, (), "health"), why)
    (record,) = Audit(desk.home.database, "x").records()
    assert (record.result, record.reason, record.details) == ("failure", "timeout", {"seconds": 15})
    desk.home.database.unlink()
    desk.home.database.mkdir()  # cannot be opened as a database
    assert connections.start(desk, host, (), "console") is None and "could not be written" in desk.hints[-1]


class PasswordServer(Server):
    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "ops" and password == "s3cret"


class KbdIntServer(Server):
    def kbdint_auth_supported(self):
        return True

    def get_kbdint_challenge(self, username, lang, submethods):
        return "", "", "", [("Password: ", False)]

    def validate_kbdint_response(self, username, responses):
        return username == "ops" and responses == ["s3cret"]


@pytest.mark.parametrize("factory", [PasswordServer, KbdIntServer])
def test_a_password_logs_in_by_password_or_keyboard_interactive(factory):
    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=factory,
                                       process_factory=fake_shell, encoding="utf-8", line_editor=False)
        port = server.sockets[0].getsockname()[1]
        try:
            channel = await shell(port, keys=ssh.Password("s3cret"))
            await until(channel, "size=")
            await channel.close()
            with pytest.raises(ssh.NotConnected, match="refused the password for ops") as e:
                await shell(port, keys=ssh.Password("wrong"))
            assert e.value.reason == "auth_failed" and "wrong" not in str(e.value)
            with pytest.raises(ssh.NotConnected, match="no password") as e:
                await shell(port, keys=ssh.Password(""))
            assert (e.value.reason, e.value.details) == ("credential_unavailable", {"method": "password"})
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(asyncio.wait_for(go(), 60))
    assert "s3cret" not in repr(ssh.Password("s3cret")) and "s3cret" not in str(ssh.Password("s3cret"))


def test_a_server_with_another_host_key_never_gets_the_password():
    tried = []

    class Listening(PasswordServer):
        def validate_password(self, username, password):
            tried.append(password)
            return False

    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=Listening)
        port = server.sockets[0].getsockname()[1]
        try:
            other = asyncssh.generate_private_key("ssh-ed25519").public_data
            with pytest.raises(ssh.NotConnected) as e:
                await shell(port, keys=ssh.Password("s3cret"), host_key=other)
            assert e.value.reason == "host_key_changed"
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(asyncio.wait_for(go(), 60))
    assert tried == []
