# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo, with a local AsyncSSH server: the same keys a person would press."""

import asyncssh
import pytest
from textual import events

from demo import Demo, Target
from test_windows import go, until
from view import TerminalView


class Server(asyncssh.SSHServer):
    def begin_auth(self, username): return True
    def public_key_auth_supported(self): return True
    def validate_public_key(self, username, key): return True


async def talk(process):
    process.stdout.write(b"READY\r\n")
    while True:
        try:
            data = await process.stdin.read(100)
        except (asyncssh.TerminalSizeChanged, asyncssh.BreakReceived):
            continue
        if not data:
            return
        process.stdout.write(b"<" + data.hex().encode() + b">")


async def serve(tmp_path):
    host, user = (asyncssh.generate_private_key("ssh-ed25519") for _ in "ab")
    (tmp_path / "user").write_bytes(user.export_private_key())
    server = await asyncssh.create_server(Server, "127.0.0.1", 0, server_host_keys=[host], process_factory=talk,
                                          encoding=None, line_editor=False)
    return server, host, Target(f"me@127.0.0.1:{server.get_port()}")


async def type_in(pilot, text):
    for c in text:
        await pilot.press(c)


def test_unknown_key_needs_yes_then_windows_work(tmp_path):
    async def run():
        server, host, t = await serve(tmp_path)
        known = tmp_path / "own" / "known_hosts"
        app = Demo([t], known, str(tmp_path / "user"))
        async with app.run_test(size=(120, 40)) as pilot:
            await until(pilot, app.dialog_open, "no question")
            assert not known.exists()
            await type_in(pilot, "yes"); await pilot.press("enter")
            await until(pilot, lambda: app.query(TerminalView) and "READY" in app.query_one(TerminalView).emulator.text(), "no session")
            assert known.read_text().startswith(f"[127.0.0.1]:{t.port} ssh-ed25519 ")
            v = app.query_one(TerminalView)
            await until(pilot, lambda: v.has_focus, "no focus")
            await pilot.press("f10"); await until(pilot, lambda: "1b5b32317e" in v.emulator.text(), v.emulator.text)
            await pilot.press("ctrl+q"); await until(pilot, lambda: "<11>" in v.emulator.text(), v.emulator.text)
            await pilot.press("ctrl+c"); await until(pilot, lambda: "<03>" in v.emulator.text(), v.emulator.text)
            v.post_message(events.Paste("a\nb")); await until(pilot, app.dialog_open, "no paste question")
            await pilot.press("n"); await until(pilot, lambda: not app.dialog_open(), "still asking")
            assert "610d62" not in v.emulator.text()
            v.post_message(events.Paste("a\nb")); await until(pilot, app.dialog_open, "no paste question")
            await pilot.press("y"); await until(pilot, lambda: "610d62" in v.emulator.text().replace("\n", ""), v.emulator.text)
            app.open_session(t)  # trusted now: no question
            await until(pilot, lambda: len(app.query(TerminalView)) == 2, "no second window")
            await pilot.press("ctrl+right_square_bracket"); await pilot.pause()
            assert not isinstance(app.focused, TerminalView) or app.query("MenuBox")
            channels = [x.channel for x in app.query(TerminalView)]
        assert all(c.process.is_closing() for c in channels)
        server.close(); await server.wait_closed()
    go(run(), 60)


@pytest.mark.parametrize("answer", ["", "no", "YES!"])
def test_anything_but_yes_trusts_nothing(tmp_path, answer):
    async def run():
        server, host, t = await serve(tmp_path)
        known = tmp_path / "known_hosts"
        app = Demo([t], known, str(tmp_path / "user"))
        async with app.run_test(size=(120, 40)) as pilot:
            await until(pilot, app.dialog_open, "no question")
            await type_in(pilot, answer.replace("!", "")); await pilot.press("enter")
            await until(pilot, lambda: not app.dialog_open(), "still asking")
            await pilot.pause(0.3)
            assert not known.exists() and not app.query(TerminalView)
        server.close(); await server.wait_closed()
    go(run(), 60)


@pytest.mark.parametrize("state", ["changed", "revoked"])
def test_a_wrong_key_stops(tmp_path, state):
    async def run():
        server, host, t = await serve(tmp_path)
        other = asyncssh.generate_private_key("ssh-ed25519")
        line = f"[127.0.0.1]:{t.port} " + (other if state == "changed" else host).export_public_key().decode()
        known = tmp_path / "known_hosts"; known.write_text(("@revoked " if state == "revoked" else "") + line)
        before = known.read_bytes()
        app = Demo([t], known, str(tmp_path / "user"))
        async with app.run_test(size=(120, 40)) as pilot:
            await until(pilot, app.dialog_open, "no message")
            await pilot.press("enter"); await pilot.pause(0.3)
            assert known.read_bytes() == before and not app.query(TerminalView)
        server.close(); await server.wait_closed()
    go(run(), 60)


def test_targets():
    assert str(Target("a@h")) == "a@h:22" and str(Target("a@h:2299")) == "a@h:2299"
    for bad in ("h", "@h", "a@", "a@h:x", "a@h:0"):
        with pytest.raises(ValueError):
            Target(bad)
