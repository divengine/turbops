# SPDX-License-Identifier: GPL-3.0-or-later
"""Operations (docs/operations.md): saved commands in the inventory, the confirmation each effect asks for, the
typed result of a command, its audit record, and commands run through an SSH server started in this process on
127.0.0.1."""
import asyncio
import shlex

import pytest

from test_shell import HOST, USER_KEY, Server
from turbops.core import operations as op
from turbops.core.audit import Audit, AuditError
from turbops.core.editing import change, put_host, remove_host
from turbops.core.home import Home
from turbops.core.inventory import InventoryError, parse
from turbops.hosts import describe
from turbops.transport import ssh

asyncssh = ssh.asyncssh

HOSTS = """\
version = 1
[groups.web]
[hosts.web1]
address = "web1.test"
user = "ops"
groups = ["web"]
[hosts.web2]
address = "web2.test"
user = "ops"
groups = ["web"]
[hosts.db1]
address = "db1.test"
user = "ops"
"""


def inventory(commands):
    return parse(HOSTS + commands)


def problems(commands):
    with pytest.raises(InventoryError) as e:
        inventory(commands)
    return [str(p) for p in e.value.problems]


# ---------------------------------------------------------------------------------------------- the inventory
def test_a_saved_command_is_a_list_of_words_with_an_effect_and_its_servers():
    inv = inventory("""
[commands.restart-nginx]
argv = ["systemctl", "restart", "nginx"]
effect = "change"
hosts = ["db1"]
groups = ["web"]
timeout = 30
description = "Restart nginx"

[commands.disk]
argv = ["df", "-h", "/srv/my data"]
effect = "read"
groups = ["web"]
""")
    restart, disk = inv.commands["restart-nginx"], inv.commands["disk"]
    assert restart.argv == ("systemctl", "restart", "nginx") and restart.effect == "change"
    assert restart.hosts == ("db1", "web1", "web2") and restart.timeout == 30
    assert disk.timeout == 60 and str(disk) == "df -h '/srv/my data'"
    assert [c.id for c in inv.commands_for("web1")] == ["restart-nginx", "disk"]
    assert [c.id for c in inv.commands_for("db1")] == ["restart-nginx"]
    assert describe(inv.hosts["db1"], inv)["commands"] == [
        {"id": "restart-nginx", "argv": ["systemctl", "restart", "nginx"], "effect": "change", "timeout": 30,
         "description": "Restart nginx"}]


@pytest.mark.parametrize("table, problem", [
    ('effect = "read"\nhosts = ["web1"]', "commands.c: needs argv"),
    ('argv = "systemctl restart nginx"\neffect = "read"\nhosts = ["web1"]', "commands.c.argv: must be a list of words"),
    ('argv = []\neffect = "read"\nhosts = ["web1"]', "commands.c.argv: must start with the program to run"),
    ('argv = ["ls", "a\\nb"]\neffect = "read"\nhosts = ["web1"]', "commands.c.argv[2]: has control characters"),
    ('argv = ["ls"]\nhosts = ["web1"]', "commands.c: must say what it does to a server"),
    ('argv = ["ls"]\neffect = "write"\nhosts = ["web1"]', "commands.c.effect: must say what it does"),
    ('argv = ["ls"]\neffect = "read"', "commands.c: is for no server"),
    ('argv = ["ls"]\neffect = "read"\nhosts = ["nope"]', "commands.c.hosts[1]: names no host of this inventory"),
    ('argv = ["ls"]\neffect = "read"\ngroups = ["nope"]', "commands.c.groups[1]: names no group of this inventory"),
    ('argv = ["ls"]\neffect = "read"\nhosts = ["web1"]\ntimeout = 0', "commands.c.timeout: must be a whole number"),
    ('argv = ["ls"]\neffect = "read"\nhosts = ["web1"]\nshell = true', "commands.c.#4: is not a known setting here"),
])
def test_a_saved_command_written_wrong_is_refused_without_repeating_it(table, problem):
    found = problems(f"[commands.c]\n{table}\n")
    assert any(p.startswith(problem) for p in found), found
    assert not any("systemctl restart" in p or "a\nb" in p for p in found)


def test_a_group_without_servers_leaves_a_command_for_no_server():
    assert any("is for no server" in p for p in problems('[groups.empty]\n[commands.c]\nargv = ["ls"]\n'
                                                         'effect = "read"\ngroups = ["empty"]\n'))


def test_a_secret_in_a_command_table_is_refused_like_anywhere():
    found = problems('[commands.c]\nargv = ["ls"]\neffect = "read"\nhosts = ["web1"]\npassword = "x"\n')
    assert any("looks like a secret" in p for p in found)


@pytest.fixture
def home(tmp_path):
    h = Home(tmp_path)
    h.prepare()
    h.inventory.write_text(HOSTS + '[commands.c]\nargv = ["ls", "-l"]\neffect = "read"\nhosts = ["web1", "db1"]\n',
                           encoding="utf-8")
    return h


def test_saving_a_host_keeps_the_commands_and_they_follow_a_renamed_or_removed_host(home):
    def current():
        return parse(home.inventory.read_bytes())

    inv = change(home.inventory, current().digest, lambda doc: put_host(doc, "web1", "front", {
        "address": "web1.test", "user": "ops"}))
    assert inv.commands["c"].argv == ("ls", "-l") and inv.commands["c"].hosts == ("front", "db1")
    inv = change(home.inventory, inv.digest, lambda doc: remove_host(doc, "db1"))
    assert inv.commands["c"].hosts == ("front",)
    with pytest.raises(InventoryError, match="problem"):  # the last server it names: not saved
        change(home.inventory, inv.digest, lambda doc: remove_host(doc, "front"))
    assert "front" in current().hosts


# ---------------------------------------------------------------------------------------------- confirmation
def test_the_question_follows_the_effect_and_is_never_weaker():
    assert op.confirmation("read") == op.NONE
    assert op.confirmation("change") == op.YES_NO
    assert op.confirmation("destroy") == op.TYPE_HOST
    assert op.confirmation("something else") == op.TYPE_HOST


# ---------------------------------------------------------------------------------------------- the result
@pytest.mark.parametrize("ran, result, reason, details", [
    (ssh.Ran(0, started=True), "success", None, {}),
    (ssh.Ran(2, started=True), "failure", "command_failed", {"status": 2}),
    (ssh.Ran(None, started=True, signal="KILL"), "failure", "command_failed", {"signal": "KILL"}),
    (ssh.Ran(None, started=True, signal="weird; text"), "failure", "command_failed", {}),
    (ssh.Ran(None, started=True, timed_out=True), "unknown", "timeout", {"seconds": 5}),
    (ssh.Ran(None, started=True, failure="The connection was lost."), "unknown", "connection_lost",
     {"stage": "during"}),
    (ssh.Ran(0, started=True, timed_out=True), "success", None, {}),  # it ended: its status says how
    (ssh.Ran(None, refused=True, failure="The server refused to run a command."), "failure", "command_refused", {}),
    (ssh.Ran(None, timed_out=True), "unknown", "timeout", {"seconds": 5}),
    (ssh.Ran(None, failure="The connection failed (OSError)."), "unknown", "connection_lost", {"stage": "before"}),
])
def test_a_command_whose_end_was_not_seen_is_unknown_never_failed_or_done(ran, result, reason, details):
    found = op.judge(ran, 5)
    assert (found.result, found.reason, found.details) == (result, reason, details)
    if result == "unknown":
        assert "does not run it again" in found.text


def test_what_the_audit_takes_from_a_result(tmp_path):
    audit = Audit(tmp_path / "turbops.db", "0.0.8")
    for ran in (ssh.Ran(0, started=True), ssh.Ran(255, started=True), ssh.Ran(None, started=True, signal="TERM"),
                ssh.Ran(None, started=True, timed_out=True), ssh.Ran(None, refused=True)):
        outcome = op.judge(ran, 60)
        record = audit.start("command.run", host="web1", port=22, parameters={"command": "restart-nginx"},
                             effect="change")
        audit.end(record, outcome.result, outcome.reason, outcome.details)
    found = audit.records()
    assert [(r.result, r.reason, dict(r.details)) for r in found] == [
        ("success", None, {}), ("failure", "command_failed", {"status": 255}),
        ("failure", "command_failed", {"signal": "TERM"}), ("unknown", "timeout", {"seconds": 60}),
        ("failure", "command_refused", {})]
    assert {r.effect for r in found} == {"change"} and {r.operation for r in found} == {"command.run"}


def test_a_command_record_must_say_its_effect_and_only_that_one(tmp_path):
    audit = Audit(tmp_path / "turbops.db", "0.0.8")
    with pytest.raises(AuditError):
        audit.start("command.run", host="web1", parameters={"command": "c"})
    with pytest.raises(AuditError):
        audit.start("command.run", host="web1", parameters={"command": "c"}, effect="delete")
    with pytest.raises(AuditError):  # its effect is fixed
        audit.start("host.trust", host="web1", effect="read")
    with pytest.raises(AuditError):  # never the command line
        audit.start("command.run", host="web1", parameters={"command": "rm -rf /"}, effect="destroy")
    with pytest.raises(AuditError):
        audit.start("command.send", host="web1", parameters={"command": "c"})
    assert audit.records() == []
    sent = audit.start("command.send", host="web1", parameters={"command": "c"}, effect="destroy")
    audit.end(sent, "failure", "input_refused")
    [record] = audit.records()
    assert (record.operation, record.effect, record.result, record.reason) == \
        ("command.send", "destroy", "failure", "input_refused")


# ---------------------------------------------------------------------------------------------- the transport
async def answers(process):
    argv = shlex.split(process.command or "")
    if argv == ["true"]:
        process.exit(0)
    elif argv == ["false"]:
        process.stderr.write(b"no\n")
        process.exit(3)
    elif argv == ["killed"]:
        process.exit_with_signal("TERM")
    elif argv == ["flood"]:  # more than the limit, then the end: read to the end all the same
        process.stdout.write(b"x" * 50_000)
        await asyncio.sleep(0.1)
        process.stdout.write(b"y" * 50_000)
        process.exit(0)
    else:
        process.exit(127)


def serve(check):
    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=Server,
                                       process_factory=answers, encoding=None)
        port = server.sockets[0].getsockname()[1]
        try:
            connection = await ssh.open_connection("127.0.0.1", port, "ops", HOST.public_data, [USER_KEY], 10)
            try:
                await asyncio.wait_for(check(connection), 30)
            finally:
                await ssh.close_connection(connection)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(go())


def test_status_signal_and_long_output_through_ssh():
    async def check(connection):
        assert op.judge(await ssh.run(connection, ["true"], 10, keep_reading=True), 10).result == "success"
        failed = await ssh.run(connection, ["false"], 10, keep_reading=True)
        assert (failed.status, failed.stderr, op.judge(failed, 10).details) == (3, b"no\n", {"status": 3})
        killed = await ssh.run(connection, ["killed"], 10, keep_reading=True)
        assert killed.signal == "TERM" and not killed.unknown
        assert op.judge(killed, 10).details == {"signal": "TERM"}
        flood = await ssh.run(connection, ["flood"], 10, limit=1000, keep_reading=True)
        assert flood.cut and len(flood.stdout) == 1000 and flood.status == 0 and flood.failure is None
        assert op.judge(flood, 10).result == "success"  # its output was cut, never the command
    serve(check)
