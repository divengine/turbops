# SPDX-License-Identifier: GPL-3.0-or-later
"""Servers in console windows, headless: the host key check and the shell are replaced, no network."""
import asyncio

import pytest
from textual_vision.constants import Command
from turboframe.console.channel import FakeChannel
from turboframe.ui.dialogs import TVDialog

from test_hostkeys import K1
from turbops.core.home import Home
from turbops.desktop import console, trust
from turbops.desktop.app import CM_CONNECT, TurbopsApp
from turbops.desktop.console import PassphraseDialog, PasswordDialog
from turbops.transport import ssh

INVENTORY = """\
version = 1
[hosts.web1]
address = "web.test"
user = "deploy"
[hosts.db1]
address = "db.test"
port = 2222
user = "admin"
credential = "file:{key}"
[hosts.vault]
address = "vault.test"
user = "ops"
credential = "keyring:turbops/vault"
[hosts.lab]
address = "lab.test"
user = "root"
credential = "password:"
"""
USER_KEY = ssh.asyncssh.generate_private_key("ssh-ed25519")


class Jump:
    def __init__(self, address, via):
        self.address, self.via = address, via


class Agent:
    closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A home with three servers, a trusted key for any of them, an agent with one key, and a shell that
    records how it was opened and hands back a FakeChannel."""
    key = tmp_path / "id_locked"
    USER_KEY.write_private_key(key, passphrase="right")
    home = Home(tmp_path / "t")
    home.prepare()
    home.inventory.write_text(INVENTORY.format(key=key.as_posix()), encoding="utf-8")
    state = {"checked": [], "opened": [], "channels": [], "agent": Agent(), "refuse": None, "jumped": [],
             "closed": [], "refuse_jump": None}

    async def check(app, host, via=None, via_id=None, why=None):
        state["checked"].append(host.id if via_id is None else f"{host.id} through {via_id}")
        return K1

    async def open_connection(address, port, user, host_key, keys, timeout=15, via=None):
        if address == state["refuse_jump"]:
            raise ssh.NotConnected("The server refused the key for ops.")
        connection = Jump(address, via)
        state["jumped"].append(connection)
        return connection

    async def close_connection(connection, grace=2):
        state["closed"].append(connection.address)

    async def agent_keys(fingerprint=""):
        return state["agent"], ["agent-key"]

    async def open_shell(address, port, user, host_key, keys, cols, rows, timeout=15, via=None):
        if isinstance(state["refuse"], Exception):
            raise state["refuse"]
        if state["refuse"]:
            raise ssh.NotConnected(state["refuse"])
        login = keys if isinstance(keys, ssh.Password) else list(keys)
        state["opened"].append((address, port, user, host_key, login, (cols, rows)))
        state["via"] = via
        channel = FakeChannel()
        state["channels"].append(channel)
        return channel
    monkeypatch.setattr(trust, "check", check)
    monkeypatch.setattr(ssh, "agent_keys", agent_keys)
    monkeypatch.setattr(ssh, "open_shell", open_shell)
    monkeypatch.setattr(ssh, "open_connection", open_connection)
    monkeypatch.setattr(ssh, "close_connection", close_connection)
    state["home"] = home
    return state


def run(world, check):
    async def go():
        app = TurbopsApp(world["home"])
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await check(app, pilot)
    asyncio.run(go())


async def settle(pilot, n=15):
    for _ in range(n):
        await pilot.pause()


async def connect(app, pilot, name):
    app.servers.list.focus_item([h.id for h in app.servers.hosts].index(name))
    app.run_command(CM_CONNECT)
    await settle(pilot)


def dialogs(app, kind=TVDialog):
    return list(app.screen.query(kind))


def shown(window):
    emulator = window.view.session.emulator
    return "\n".join("".join(c.char for c in emulator.row(r, 0)) for r in range(emulator.rows))


def test_a_server_opens_in_a_console_window_with_the_checked_key(world):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        windows = console.consoles(app)
        assert len(windows) == 1 and windows[0].title == "web1: deploy@web.test"
        address, port, user, host_key, keys, size = world["opened"][0]
        assert (address, port, user, host_key, keys) == ("web.test", 22, "deploy", K1, ["agent-key"])
        assert world["agent"].closed  # the agent is let go once logged in
        view, channel = windows[0].view, world["channels"][0]
        assert view.session is not None and view.has_focus
        assert channel.sizes and channel.sizes[-1] == (view.size.width, view.size.height)
        channel.give(b"hello from web1")
        await settle(pilot)
        assert "hello from web1" in shown(windows[0])
        await pilot.press("l", "s")
        assert channel.sent == b"ls"
    run(world, check)


def test_several_consoles_at_once_tiled_and_one_closed(world):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await connect(app, pilot, "web1")
        windows = console.consoles(app)
        assert len(windows) == 2 and len({w.number for w in windows}) == 2
        app.desktop.tile()
        await settle(pilot)
        windows[0].close()
        await settle(pilot)
        assert world["channels"][0].closed and not world["channels"][1].closed
        assert console.consoles(app) == [windows[1]]
    run(world, check)


def test_a_refused_shell_says_why_and_leaves_no_window(world):
    world["refuse"] = "The server refused the key for deploy."

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        assert not console.consoles(app)
        assert "refused the key" in str(dialogs(app)[0].query_one("Static").render())
        assert world["agent"].closed
    run(world, check)


def test_a_failed_host_key_check_stops_before_the_credential(world, monkeypatch):
    async def refuse(app, host, via=None, via_id=None, why=None):
        return None
    monkeypatch.setattr(trust, "check", refuse)

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        assert not console.consoles(app) and not world["opened"] and not world["agent"].closed
    run(world, check)


def keyring_holds(monkeypatch, **items):
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda service, name: items.get(f"{service}/{name}"))


def test_a_keyring_password_logs_in_and_a_missing_one_says_so(world, monkeypatch):
    keyring_holds(monkeypatch, **{"turbops/vault": "s3cret"})

    async def check(app, pilot):
        await connect(app, pilot, "vault")
        (_, _, user, _, login, _), = world["opened"]
        assert user == "ops" and isinstance(login, ssh.Password) and login.value == "s3cret"
        assert len(console.consoles(app)) == 1
    run(world, check)


def test_a_keyring_with_nothing_stored_connects_nothing(world, monkeypatch):
    keyring_holds(monkeypatch)

    async def check(app, pilot):
        await connect(app, pilot, "vault")
        assert not world["opened"] and not console.consoles(app)
        assert "no secret for service 'turbops' and name 'vault'" in str(dialogs(app)[0].query_one("Static").render())
    run(world, check)


def test_a_locked_key_file_asks_its_passphrase_again_when_wrong(world):
    async def check(app, pilot):
        await connect(app, pilot, "db1")
        first = dialogs(app, PassphraseDialog)
        assert len(first) == 1 and first[0].answer.password
        first[0].answer.data = "wrong"
        first[0].answer.focus()
        await pilot.press("enter")
        await settle(pilot)
        second = dialogs(app, PassphraseDialog)
        assert len(second) == 1 and second[0] is not first[0] and "not the key's" in second[0].text
        assert first[0].value == "" and first[0].answer.data == ""  # not kept, the line emptied
        second[0].answer.data = "right"
        second[0].answer.focus()
        await pilot.press("enter")
        await settle(pilot)
        (_, port, user, _, keys, _), = world["opened"]
        assert (port, user) == (2222, "admin") and keys[0].public_data == USER_KEY.public_data
        assert second[0].value == "" and second[0].answer.data == "" and len(console.consoles(app)) == 1
    run(world, check)


def test_a_password_is_asked_hidden_used_once_and_not_kept(world):
    async def check(app, pilot):
        await connect(app, pilot, "lab")
        dialog, = dialogs(app, PasswordDialog)
        assert dialog.answer.password and "root@lab.test" in dialog.text
        dialog.answer.data = "s3cret"
        dialog.answer.focus()
        await pilot.press("enter")
        await settle(pilot)
        (_, _, user, _, login, _), = world["opened"]
        assert user == "root" and isinstance(login, ssh.Password) and login.value == "s3cret"
        assert "s3cret" not in repr(login) and dialog.value == "" and dialog.answer.data == ""
        assert len(console.consoles(app)) == 1
    run(world, check)


def test_cancelling_the_password_connects_nothing(world):
    async def check(app, pilot):
        await connect(app, pilot, "lab")
        dialog, = dialogs(app, PasswordDialog)
        await pilot.press("escape")
        await settle(pilot)
        assert not world["opened"] and not console.consoles(app)
    run(world, check)


def test_cancelling_the_passphrase_connects_nothing(world):
    async def check(app, pilot):
        await connect(app, pilot, "db1")
        dialog, = dialogs(app, PassphraseDialog)
        dialog.answer.data = "typed"
        await pilot.press("escape")
        await settle(pilot)
        assert not world["opened"] and not console.consoles(app)
        assert dialog.answer.data == "" and dialog.value == ""
    run(world, check)


def test_exit_asks_with_open_consoles_and_closes_them(world):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        app.run_command(Command.QUIT)
        await settle(pilot)
        assert app.dialog_open() and app.is_running
        await pilot.press("escape")  # no: stays
        await settle(pilot)
        assert app.is_running and not world["channels"][0].closed
        app.run_command(Command.QUIT)
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        assert world["channels"][0].closed
    run(world, check)


def test_an_ended_console_does_not_hold_up_exit(world):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        world["channels"][0].end(0)
        await settle(pilot)
        assert not console.consoles(app)[0].open
        app.run_command(Command.QUIT)
        await settle(pilot)
        assert not app.is_running or not app.dialog_open()
    run(world, check)


def test_a_window_that_cannot_be_placed_closes_the_shell(world, monkeypatch):
    async def check(app, pilot):
        def broken(window):
            raise RuntimeError("no room")
        monkeypatch.setattr(app, "insert_window", broken)
        await connect(app, pilot, "web1")
        assert world["opened"] and world["channels"][0].closed and not console.consoles(app)
        assert app.is_running and "could not be opened" in str(dialogs(app)[0].query_one("Static").render())
    run(world, check)


JUMPS = """
[hosts.inner]
address = "inner.test"
user = "ops"
jump = "web1"
[hosts.deep]
address = "deep.test"
user = "ops"
jump = "inner"
[hosts.locked]
address = "locked.test"
user = "ops"
jump = "vault"
"""


@pytest.fixture
def jumps(world):
    inventory = world["home"].inventory
    inventory.write_text(inventory.read_text(encoding="utf-8") + JUMPS, encoding="utf-8")
    return world


def text(app):
    return str(dialogs(app)[0].query_one("Static").render())


def test_a_server_behind_two_jump_hosts_each_checked_and_logged_in_from_here(jumps):
    async def check(app, pilot):
        await connect(app, pilot, "deep")
        assert [w.host.id for w in console.consoles(app)] == ["deep"] and not app.dialog_open()
    run(jumps, check)
    assert jumps["checked"] == ["web1", "inner through web1", "deep through inner"]
    first, second = jumps["jumped"]
    assert (first.address, first.via, second.address, second.via) == ("web.test", None, "inner.test", first)
    assert jumps["via"] is second and jumps["opened"][0][:3] == ("deep.test", 22, "ops")
    assert jumps["agent"].closed and jumps["closed"] == []  # the shell's connection owns the chain now


def test_a_jump_host_that_refuses_closes_the_hops_before_it(jumps):
    jumps["refuse_jump"] = "inner.test"

    async def check(app, pilot):
        await connect(app, pilot, "deep")
        assert not console.consoles(app)
        assert "inner: ops@inner.test:22 (through web1)" in text(app) and "refused the key" in text(app)
    run(jumps, check)
    assert jumps["checked"] == ["web1", "inner through web1"] and jumps["closed"] == ["web.test"]
    assert not jumps["opened"]


def test_a_refused_shell_behind_a_jump_host_closes_the_jump(jumps):
    jumps["refuse"] = "The server refused to open a shell."

    async def check(app, pilot):
        await connect(app, pilot, "inner")
        assert not console.consoles(app) and "(through web1)" in text(app)
    run(jumps, check)
    assert jumps["closed"] == ["web.test"]


def test_a_jump_host_with_a_keyring_password(jumps, monkeypatch):
    keyring_holds(monkeypatch, **{"turbops/vault": "s3cret"})

    async def check(app, pilot):
        await connect(app, pilot, "locked")
        assert [w.host.id for w in console.consoles(app)] == ["locked"]
    run(jumps, check)
    assert jumps["checked"] == ["vault", "locked through vault"]
    assert [j.address for j in jumps["jumped"]] == ["vault.test"]


def test_a_jump_host_whose_keyring_holds_nothing_stops_the_chain(jumps, monkeypatch):
    keyring_holds(monkeypatch)

    async def check(app, pilot):
        await connect(app, pilot, "locked")
        assert not console.consoles(app) and "vault" in text(app) and "system keyring" in text(app)
    run(jumps, check)
    assert jumps["checked"] == ["vault"] and jumps["jumped"] == []


def test_check_host_key_behind_a_jump_host_goes_through_it_and_closes_it(jumps):
    from turbops.desktop.app import CM_CHECK_KEY

    async def check(app, pilot):
        app.servers.list.focus_item([h.id for h in app.servers.hosts].index("inner"))
        app.run_command(CM_CHECK_KEY)
        await settle(pilot)
        assert not console.consoles(app)
    run(jumps, check)
    assert jumps["checked"] == ["web1", "inner through web1"] and jumps["closed"] == ["web.test"]
    assert not jumps["opened"]


def test_each_attempt_is_recorded_with_why_it_was_not_opened(world):
    from turbops.core.audit import Audit

    world["refuse"] = ssh.NotConnected("The server refused the key for deploy.", "auth_failed")

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        await pilot.press("enter")
        await settle(pilot)
        await connect(app, pilot, "db1")  # its key file is locked: cancel the passphrase
        assert dialogs(app, PassphraseDialog)
        await pilot.press("escape")
        await settle(pilot)
    run(world, check)
    refused, cancelled = Audit(world["home"].database, "x").records()
    assert (refused.operation, refused.host, refused.parameters) == ("connection.open", "web1",
                                                                     {"purpose": "console", "method": "agent"})
    assert (refused.result, refused.reason, refused.details) == ("failure", "auth_failed", {"method": "agent"})
    assert (cancelled.host, cancelled.result, cancelled.reason) == ("db1", "cancelled", "cancelled_by_user")


def test_reconnect_opens_an_ended_console_again_in_its_place(world):
    from turbops.desktop.app import CM_RECONNECT

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        (old,) = console.consoles(app)
        app.run_command(CM_RECONNECT)
        await settle(pilot)
        assert console.consoles(app) == [old] and len(world["opened"]) == 1  # still connected: nothing to do
        old.styles.offset, old.styles.width, old.styles.height = (5, 3), 70, 20
        world["channels"][0].end(0)
        await settle(pilot)
        app.raise_window(old)
        await settle(pilot)
        app.run_command(CM_RECONNECT)
        await settle(pilot)
        (new,) = console.consoles(app)
        assert new is not old and new.open and new.host.id == "web1" and len(world["opened"]) == 2
        assert (new.number, new.region.width, new.region.height) == (old.number, 70, 20)
        assert world["checked"] == ["web1", "web1"]  # its key checked again
    run(world, check)


def test_a_failed_reconnect_leaves_the_ended_console(world):
    from turbops.desktop.app import CM_RECONNECT

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        (old,) = console.consoles(app)
        world["channels"][0].end(0)
        await settle(pilot)
        world["refuse"] = "The server refused to open a shell."
        app.raise_window(old)
        app.run_command(CM_RECONNECT)
        await settle(pilot)
        assert "refused to open a shell" in str(dialogs(app)[0].query_one("Static").render())
        await pilot.press("enter")
        await settle(pilot)
        assert console.consoles(app) == [old] and not old.open
    run(world, check)


def test_close_all_connections_ends_server_sessions_after_a_question(world):
    from turbops.desktop.app import CM_CLOSE_ALL

    async def check(app, pilot):
        app.run_command(CM_CLOSE_ALL)
        await settle(pilot)
        assert not app.dialog_open()  # nothing open: only a hint
        await connect(app, pilot, "web1")
        await connect(app, pilot, "web1")
        app.run_command(CM_CLOSE_ALL)
        await settle(pilot)
        assert "2 console session(s)" in str(dialogs(app)[0].query_one("Static").render())
        await pilot.press("escape")
        await settle(pilot)
        assert not any(c.closed for c in world["channels"])
        app.run_command(CM_CLOSE_ALL)
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        assert all(c.closed for c in world["channels"]) and len(console.consoles(app)) == 2  # windows stay
        assert app.is_running
    run(world, check)


def test_in_web_mode_consoles_open_unless_settings_turn_them_off(world, monkeypatch):
    from turboframe.web import WEB_CHILD_ENV

    from turbops.core.settings import Settings
    monkeypatch.setenv(WEB_CHILD_ENV, "1")  # a browser tab's process

    async def on(app, pilot):
        assert app.console_offered() and app.consoles_allowed()
        await connect(app, pilot, "web1")
        assert len(console.consoles(app)) == 1
    run(world, on)

    Settings(world["home"].settings).save({"web_consoles": False})

    async def off(app, pilot):
        assert not app.console_offered() and not app.consoles_allowed()
        assert app.local_items() == []
        await connect(app, pilot, "web1")
        assert not console.consoles(app) and len(world["opened"]) == 1  # nothing more opened
        assert "Consoles are turned off" in str(dialogs(app)[0].query_one("Static").render())
    run(world, off)

    monkeypatch.delenv(WEB_CHILD_ENV)

    async def native(app, pilot):  # the setting is for the web mode only
        assert app.console_offered() and app.consoles_allowed()
    run(world, native)


def test_in_a_hosted_session_server_consoles_open_and_the_local_one_follows_the_policy(world, monkeypatch, tmp_path):
    from turboframe import hosting
    from turboframe.web import WEB_CHILD_ENV

    monkeypatch.setenv(WEB_CHILD_ENV, "1")
    context = hosting.HostingContext(user=hosting.Identity("alice", "Alice", ("ops",)),
                                     workspace=hosting.HostedWorkspace("ops", "Ops", tmp_path),
                                     home=tmp_path, programs="deny")
    hosting.use(context)
    try:
        async def check(app, pilot):
            assert not app.console_offered()  # no programs on this server: no local console
            assert app.consoles_allowed()
            await connect(app, pilot, "web1")  # SSH starts no program
            assert len(console.consoles(app)) == 1
        run(world, check)
    finally:
        hosting.use()
