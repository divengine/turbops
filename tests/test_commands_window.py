# SPDX-License-Identifier: GPL-3.0-or-later
"""Saved commands on the desktop, headless (docs/operations.md): the list a server offers, the question each effect
asks, the run apart on the console's connection or one of its own, its result and output, and its audit record.
The key check, the connection and the command are replaced: no network."""
import asyncio

import pytest
from textual_vision.constants import Command as Cmd
from turboframe.ui.dialogs import MessageBox

from test_console import connect, dialogs, settle, world  # noqa: F401  (the fixture)
from test_health_window import run, server  # noqa: F401  (the fixture)
from turbops.core.audit import Audit, AuditError
from turbops.desktop import commands
from turbops.desktop.commands import CM_COMMANDS, CommandsDialog, TypeHostDialog
from turbops.transport import ssh

COMMANDS = """
[commands.uptime]
argv = ["uptime"]
effect = "read"
hosts = ["web1"]
description = "Load and time up"

[commands.restart]
argv = ["systemctl", "restart", "nginx"]
effect = "change"
hosts = ["web1", "db1"]

[commands.wipe]
argv = ["rm", "-rf", "/srv/cache dir"]
effect = "destroy"
hosts = ["web1"]
"""


@pytest.fixture
def saved(server, monkeypatch):  # noqa: F811
    home = server["home"]
    home.inventory.write_text(home.inventory.read_text(encoding="utf-8") + COMMANDS, encoding="utf-8")
    server["gives"] = ssh.Ran(0, b"\x1b[31m up 3 days\x1b[0m\r\n", started=True)
    server["wait"] = None

    async def run_command(connection, argv, timeout, limit=ssh.RUN_LIMIT, keep_reading=False):
        server["ran"].append((connection, tuple(argv), timeout, keep_reading))
        if server["wait"] is not None:
            await server["wait"].wait()
        return server["gives"]
    monkeypatch.setattr(ssh, "run", run_command)
    return server


async def one(app, pilot, kind):
    """The dialog of ``kind`` once it is open: a slow machine may need more than a few refreshes."""
    for _ in range(100):
        found = dialogs(app, kind)
        if found:
            return found[0]
        await pilot.pause()
    raise AssertionError(f"no {kind.__name__} opened")


def records(world, operation="command.run"):  # noqa: F811
    return [r for r in Audit(world["home"].database, "x").records() if r.operation == operation]


async def choose(app, pilot, host, command):
    app.servers.list.focus_item([h.id for h in app.servers.hosts].index(host))
    app.run_command(CM_COMMANDS)
    await settle(pilot, 6)
    dialog = await one(app, pilot, CommandsDialog)
    dialog.list.focus_item([c.id for c in dialog.offered].index(command))
    text = str(dialog.text.render())
    dialog.end_modal(Cmd.OK)
    await settle(pilot, 8)
    return text


def window(app):
    found = commands.windows(app)
    return found[-1] if found else None


def test_the_dialog_offers_the_servers_commands_and_shows_the_line_that_runs(saved):
    async def check(app, pilot):
        app.servers.list.focus_item([h.id for h in app.servers.hosts].index("web1"))
        app.run_command(CM_COMMANDS)
        await settle(pilot)
        dialog = await one(app, pilot, CommandsDialog)
        assert [c.id for c in dialog.offered] == ["uptime", "restart", "wipe"]
        assert dialog.list._items[0].split() == ["uptime", "read", "Load", "and", "time", "up"]
        dialog.list.focus_item(2)
        assert "deploy@web.test$ rm -rf '/srv/cache dir'" in str(dialog.text.render())
        assert "Effect: destroy, asks you to type the server's name first" in str(dialog.text.render())
        dialog.end_modal(Cmd.CANCEL)
        await settle(pilot)
        app.servers.list.focus_item([h.id for h in app.servers.hosts].index("vault"))
        app.run_command(CM_COMMANDS)
        await settle(pilot)
        dialog = await one(app, pilot, CommandsDialog)
        assert dialog.offered == () and dialog.list._items == [commands.EMPTY]
        dialog.end_modal(Cmd.OK)  # nothing chosen: nothing runs
        await settle(pilot)
        assert not saved["ran"] and not records(saved)
    run(saved, check)


def test_a_read_runs_without_a_question_on_its_own_connection_closed_when_it_ends(saved):
    async def check(app, pilot):
        preview = await choose(app, pilot, "web1", "uptime")
        assert "deploy@web.test$ uptime" in preview and "runs without a question" in preview
        await settle(pilot)
        shown = window(app)
        assert shown.title == "Run: uptime on web1" and not dialogs(app, MessageBox)
        [connection] = saved["connections"]
        assert saved["ran"] == [(connection, ("uptime",), 60, True)]
        assert saved["closed"] == [connection]  # let go once it ended
        assert "Done: exit status 0." in str(shown.state.render())
        assert shown.list._items == [" up 3 days"]  # its terminal sequences dropped
        [record] = records(saved)
        assert (record.effect, record.host, dict(record.parameters), record.result) == \
            ("read", "web1", {"command": "uptime"}, "success")
        [login] = records(saved, "connection.open")
        assert dict(login.parameters)["purpose"] == "command"
    run(saved, check)


def test_a_change_asks_yes_or_no_with_no_first_and_no_runs_nothing(saved):
    async def check(app, pilot):
        await choose(app, pilot, "web1", "restart")
        question = await one(app, pilot, MessageBox)
        assert "Run restart on web1? It changes the server." in question._text
        assert question._default == 1  # Enter says No
        question.end_modal(Cmd.NO)
        await settle(pilot)
        assert not saved["ran"] and not saved["connections"] and window(app) is None
        [record] = records(saved)
        assert (record.effect, record.result, record.reason) == ("change", "cancelled", "not_confirmed")
        await choose(app, pilot, "web1", "restart")
        (await one(app, pilot, MessageBox)).end_modal(Cmd.YES)
        await settle(pilot)
        assert [r[1] for r in saved["ran"]] == [("systemctl", "restart", "nginx")]
        assert [r.result for r in records(saved)] == ["cancelled", "success"]
    run(saved, check)


def test_a_destroy_runs_only_when_the_servers_name_is_typed(saved):
    async def check(app, pilot):
        for typed, runs in (("web", False), ("web1", True)):
            await choose(app, pilot, "web1", "wipe")
            dialog = await one(app, pilot, TypeHostDialog)
            assert "Type web1 to run it." in dialog.text
            dialog.answer.data = typed
            dialog.end_modal(Cmd.OK)
            await settle(pilot)
            assert bool(saved["ran"]) is runs
        assert [(r.effect, r.result) for r in records(saved)] == [("destroy", "cancelled"), ("destroy", "success")]
    run(saved, check)


@pytest.mark.parametrize("gives, text, result, reason, details", [
    (ssh.Ran(3, b"", b"nginx: failed\n", started=True), "Failed: exit status 3.", "failure", "command_failed",
     {"status": 3}),
    (ssh.Ran(None, started=True, failure="The connection was lost."), "Unknown: the connection was lost while it ran",
     "unknown", "connection_lost", {"stage": "during"}),
    (ssh.Ran(None, started=True, timed_out=True), "Unknown: it did not end within 60 seconds", "unknown", "timeout",
     {"seconds": 60}),
    (ssh.Ran(None, failure="The server refused to run a command.", refused=True), "Not run: the server refused",
     "failure", "command_refused", {}),
])
def test_each_result_is_said_once_and_recorded_with_its_typed_reason(saved, gives, text, result, reason, details):
    saved["gives"] = gives

    async def check(app, pilot):
        await choose(app, pilot, "web1", "uptime")
        assert text in str(window(app).state.render())
        [record] = records(saved)
        assert (record.result, record.reason, dict(record.details)) == (result, reason, details)
        if gives.stderr:
            assert window(app).list._items == ["", "-- error output --", "nginx: failed"]
    run(saved, check)


def test_with_its_console_open_it_runs_on_that_connection_and_lets_it_go(saved):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        [channel] = saved["channels"]
        await choose(app, pilot, "web1", "uptime")
        assert not saved["connections"] and saved["ran"][0][0] is channel.connection
        assert window(app) not in channel.held and not saved["closed"]  # the console's: held only while it ran
    run(saved, check)


def test_a_change_whose_record_cannot_be_written_does_not_run(saved, monkeypatch):
    def refuse(self, operation, **kwargs):
        raise AuditError("the audit record cannot be written (OperationalError)")
    monkeypatch.setattr(Audit, "start", refuse)

    async def check(app, pilot):
        await choose(app, pilot, "web1", "restart")
        (await one(app, pilot, MessageBox)).end_modal(Cmd.YES)
        await settle(pilot)
        said = [await one(app, pilot, MessageBox)]
        assert said and "could not be written, so it was not run" in said[0]._text
        assert not saved["ran"] and window(app) is None
        said[0].end_modal(Cmd.OK)
        await settle(pilot)
        await choose(app, pilot, "web1", "uptime")  # a read still runs: it changes nothing
        await settle(pilot)
        assert [r[1] for r in saved["ran"]] == [("uptime",)]
    run(saved, check)


def test_closing_the_window_while_it_runs_leaves_it_unknown(saved):
    saved["wait"] = asyncio.Event()

    async def check(app, pilot):
        await choose(app, pilot, "web1", "uptime")
        shown = window(app)
        assert shown.running and "Running..." in str(shown.state.render())
        shown.close()
        await settle(pilot)
        [record] = records(saved)
        assert (record.result, record.reason) == ("unknown", "cancelled_by_user")
        assert saved["closed"] == saved["connections"]
    run(saved, check)


def test_exit_stops_a_running_command_after_saying_its_result_will_be_unknown(saved):
    saved["wait"] = asyncio.Event()

    async def check(app, pilot):
        await choose(app, pilot, "web1", "uptime")
        from turbops.desktop.app import Command
        app.run_command(Command.QUIT)
        await settle(pilot)
        question = await one(app, pilot, MessageBox)
        assert "1 running command(s) still open" in question._text and "unknown result" in question._text
        question.end_modal(Cmd.YES)
        await settle(pilot)
        [record] = records(saved)
        assert record.result == "unknown"
    run(saved, check)


def test_output_is_shown_without_terminal_sequences_or_control_characters():
    data = b"\x1b[2J\x1b]0;title\x07ok\tdone\r\nprogress 10%\rprogress 100%\n\x07bell\n"
    assert commands.shown(data) == ["ok      done", "progress 100%", "?bell"]


# ---------------------------------------------------------------------------------------------- typed in the console
async def type_in(app, pilot, host, command):
    app.servers.list.focus_item([h.id for h in app.servers.hosts].index(host))
    app.run_command(CM_COMMANDS)
    await settle(pilot, 6)
    dialog = await one(app, pilot, CommandsDialog)
    dialog.list.focus_item([c.id for c in dialog.offered].index(command))
    dialog.end_modal(Cmd.YES)
    await settle(pilot, 8)


def test_type_in_console_needs_the_servers_console_open_and_types_nothing_without_it(saved):
    async def check(app, pilot):
        hints = []
        app.hint = hints.append
        await type_in(app, pilot, "web1", "uptime")
        assert hints and "Open web1's console first" in hints[-1]
        assert not records(saved, "command.send") and not saved["ran"]
    run(saved, check)


def test_a_read_is_typed_in_the_console_without_enter_and_recorded_as_sent(saved):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        [channel] = saved["channels"]
        hints = []
        app.hint = hints.append
        await type_in(app, pilot, "web1", "wipe")  # a destroy: the server's id typed first
        dialog = await one(app, pilot, TypeHostDialog)
        assert "Type web1 to type it in the console." in dialog.text
        dialog.answer.data = "web1"
        dialog.end_modal(Cmd.OK)
        await settle(pilot, 8)
        sent = channel.sent
        assert b"rm -rf '/srv/cache dir'" in sent and b"\r" not in sent and b"\n" not in sent  # never Enter
        assert not saved["ran"] and not saved["connections"]  # nothing run apart
        [record] = records(saved, "command.send")
        assert (record.effect, record.host, dict(record.parameters), record.result) == \
            ("destroy", "web1", {"command": "wipe"}, "success")
        assert "typed in web1's console, not run" in hints[-1]
    run(saved, check)


def test_a_change_answered_no_is_not_typed(saved):
    async def check(app, pilot):
        await connect(app, pilot, "web1")
        [channel] = saved["channels"]
        before = channel.sent
        await type_in(app, pilot, "web1", "restart")
        question = await one(app, pilot, MessageBox)
        assert "Type restart in the console of web1? It changes the server." in question._text
        question.end_modal(Cmd.NO)
        await settle(pilot)
        assert channel.sent == before
        [record] = records(saved, "command.send")
        assert (record.result, record.reason) == ("cancelled", "not_confirmed")
    run(saved, check)


def test_a_change_whose_record_cannot_be_written_is_not_typed(saved, monkeypatch):
    def refuse(self, operation, **kwargs):
        raise AuditError("the audit record cannot be written (OperationalError)")

    async def check(app, pilot):
        await connect(app, pilot, "web1")
        [channel] = saved["channels"]
        before = channel.sent
        monkeypatch.setattr(Audit, "start", refuse)
        await type_in(app, pilot, "web1", "restart")
        (await one(app, pilot, MessageBox)).end_modal(Cmd.YES)
        await settle(pilot)
        said = [await one(app, pilot, MessageBox)]
        assert said and "could not be written, so it was not typed" in said[0]._text
        assert channel.sent == before
    run(saved, check)
