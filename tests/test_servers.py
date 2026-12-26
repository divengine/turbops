# SPDX-License-Identifier: GPL-3.0-or-later
"""The server dialog: the settings it saves, and the desktop's add, edit and remove, headless."""
import asyncio

import pytest

from turbops.core.home import Home
from turbops.core.inventory import load, parse
from turbops.desktop.app import CM_ADD, CM_EDIT, CM_REMOVE, TurbopsApp
from turbops.desktop.servers import Entry, ServerDialog, fields

INVENTORY = """\
version = 1
[profiles.default]
user = "ops"
[hosts.web1]
address = "192.0.2.10"
[hosts.db1]
address = "db.example.test"
user = "admin"
port = 2222
credential = "file:~/.ssh/db_key"
"""
FP = "agent:SHA256:" + "A" * 42 + "E"


def host(text, name):
    return parse(text).hosts[name]


# ---------------------------------------------------------------- fields()
def test_a_new_server_with_the_agent():
    got = fields(Entry("app1", "app.test", "22", "deploy", "agent", "", "the app"), None)
    assert got == {"address": "app.test", "port": None, "user": "deploy", "credential": "agent:", "key": None,
                   "description": "the app"}


def test_a_new_server_with_a_key_file_and_a_port():
    got = fields(Entry("app1", "app.test", "2200", "deploy", "file", "~/.ssh/id_ed25519"), None)
    assert got["port"] == 2200 and got["credential"] == "file:~/.ssh/id_ed25519"


def test_inherited_values_shown_unchanged_stay_inherited():
    web1 = host(INVENTORY, "web1")
    got = fields(Entry.of(web1), web1)
    assert got["user"] is None and got["port"] is None and got["credential"] is None


def test_an_inherited_value_changed_becomes_the_hosts_own():
    web1 = host(INVENTORY, "web1")
    entry = Entry.of(web1)
    entry.user = "root"
    assert fields(entry, web1)["user"] == "root"


def test_own_values_are_kept_even_when_equal_to_the_default():
    db1 = host(INVENTORY.replace("port = 2222", "port = 22"), "db1")
    got = fields(Entry.of(db1), db1)
    assert got["port"] == 22 and got["user"] == "admin" and got["credential"] == "file:~/.ssh/db_key"


def test_an_agent_fingerprint_is_kept_while_the_agent_stays_chosen():
    text = INVENTORY.replace('credential = "file:~/.ssh/db_key"', f'credential = "{FP}"')
    db1 = host(text, "db1")
    entry = Entry.of(db1)
    assert entry.method == "agent" and fields(entry, db1)["credential"] == FP


def test_from_a_key_file_back_to_the_agent():
    db1 = host(INVENTORY, "db1")
    entry = Entry.of(db1)
    assert entry.key_file == "~/.ssh/db_key"
    entry.method = "agent"
    assert fields(entry, db1)["credential"] == "agent:"


@pytest.mark.parametrize("entry, words", [
    (Entry("a", "h", "twenty", "u"), "port"),
    (Entry("a", "h", "22", "u", "file", ""), "key file"),
    (Entry("a", "h", "22", "u", "keyring", "", keyring="no-slash"), "SERVICE/NAME"),
])
def test_the_dialogs_own_checks(entry, words):
    with pytest.raises(ValueError, match=words):
        fields(entry, None)


# ---------------------------------------------------------------- the desktop
def run(tmp_path, check, text=INVENTORY):
    home = Home(tmp_path)
    home.prepare()
    home.inventory.write_text(text, encoding="utf-8")

    async def go():
        app = TurbopsApp(home)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await check(app, pilot, home)
    asyncio.run(go())


async def dialog(app, pilot):
    for _ in range(20):
        await pilot.pause()
        found = list(app.screen.query(ServerDialog))
        if found and found[0].ready:
            return found[0]
    raise AssertionError("no server dialog")


async def ok(pilot, d):
    d.name_line.focus()
    await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


def test_insert_adds_a_server(tmp_path):
    async def check(app, pilot, home):
        app.servers.list.focus()
        await pilot.press("insert")
        d = await dialog(app, pilot)
        d.name_line.data, d.address_line.data, d.user_line.data = "app1", "app.example.test", "deploy"
        await ok(pilot, d)
        assert not app.dialog_open()
        saved = load(home.inventory).hosts["app1"]
        assert (saved.address, saved.user, saved.port, str(saved.credential)) == ("app.example.test", "deploy", 22, "agent:")
        assert app.servers.selected().id == "app1"
    run(tmp_path, check)


def test_a_problem_keeps_the_dialog_with_what_was_typed(tmp_path):
    async def check(app, pilot, home):
        app.run_command(CM_ADD)
        d = await dialog(app, pilot)
        d.name_line.data, d.address_line.data, d.user_line.data = "app1", "deploy@app.test", "deploy"
        await ok(pilot, d)
        again = await dialog(app, pilot)
        assert again is not d and again.address_line.data == "deploy@app.test"
        assert "address" in str(again.problem.render())
        assert "app1" not in load(home.inventory).hosts
        await pilot.press("escape")
    run(tmp_path, check)


def test_f4_edits_the_selected_server(tmp_path):
    async def check(app, pilot, home):
        app.servers.list.focus()
        await pilot.press("f4")  # db1 is first
        d = await dialog(app, pilot)
        assert d.name_line.data == "db1" and d.port_line.data == "2222" and d.auth.value == 2
        d.port_line.data = "2223"
        await ok(pilot, d)
        assert load(home.inventory).hosts["db1"].port == 2223
    run(tmp_path, check)


def test_cancel_changes_nothing(tmp_path):
    async def check(app, pilot, home):
        app.run_command(CM_EDIT)
        d = await dialog(app, pilot)
        d.port_line.data = "1"
        await pilot.press("escape")
        await pilot.pause()
        assert home.inventory.read_text(encoding="utf-8") == INVENTORY
    run(tmp_path, check)


def test_delete_removes_after_yes(tmp_path):
    async def check(app, pilot, home):
        app.servers.list.focus()
        await pilot.press("delete")
        for _ in range(10):
            await pilot.pause()
        assert app.dialog_open()
        await pilot.press("y")
        for _ in range(10):
            await pilot.pause()
        assert list(load(home.inventory).hosts) == ["web1"]
        assert [h.id for h in app.servers.hosts] == ["web1"]
    run(tmp_path, check)


def test_a_broken_inventory_is_not_edited(tmp_path):
    async def check(app, pilot, home):
        app.run_command(CM_ADD)
        await pilot.pause()
        assert not app.dialog_open()
    run(tmp_path, check, "version = 1\n[hosts.a\n")


def test_remove_without_a_selection_does_nothing(tmp_path):
    async def check(app, pilot, home):
        app.run_command(CM_REMOVE)
        await pilot.pause()
        assert not app.dialog_open()
    run(tmp_path, check, "version = 1\n")


def test_a_password_is_chosen_and_kept_as_a_reference_only():
    got = fields(Entry("a", "h", "22", "u", "password"), None)
    assert got["credential"] == "password:"
    text = INVENTORY.replace('credential = "file:~/.ssh/db_key"', 'credential = "password:"')
    db1 = host(text, "db1")
    entry = Entry.of(db1)
    assert entry.method == "password" and entry.key_file == ""
    assert fields(entry, db1)["credential"] == "password:"
    entry.method = "agent"
    assert fields(entry, db1)["credential"] == "agent:"


def test_a_keyring_server_is_kept_as_it_is_and_takes_an_optional_key_file():
    text = INVENTORY.replace('credential = "file:~/.ssh/db_key"', 'credential = "keyring:turbops/db"\nkey = "~/.ssh/db"')
    db1 = host(text, "db1")
    entry = Entry.of(db1)
    assert (entry.method, entry.keyring, entry.key_file) == ("keyring", "turbops/db", "~/.ssh/db")
    got = fields(entry, db1)
    assert (got["credential"], got["key"]) == ("keyring:turbops/db", "~/.ssh/db")  # not turned into agent:
    entry.key_file = ""
    assert fields(entry, db1)["key"] is None  # the keyring then holds the password
    entry.method = "agent"
    got = fields(entry, db1)
    assert (got["credential"], got["key"]) == ("agent:", None)


def edits(home):
    from turbops.core.audit import Audit
    return [(r.host, dict(r.parameters), r.result, r.reason) for r in Audit(home.database, "x").records()
            if r.operation == "inventory.edit"]


def test_each_change_to_the_inventory_is_recorded(tmp_path):
    async def check(app, pilot, home):
        app.run_command(CM_ADD)
        d = await dialog(app, pilot)
        d.name_line.data, d.address_line.data, d.user_line.data = "app1", "deploy@app.test", "deploy"
        await ok(pilot, d)  # refused by the inventory's rules: recorded, nothing saved
        again = await dialog(app, pilot)
        again.address_line.data = "app.example.test"
        await ok(pilot, again)
        app.servers.list.focus_item([h.id for h in app.servers.hosts].index("app1"))
        app.run_command(CM_EDIT)
        d = await dialog(app, pilot)
        d.name_line.data = "app2"
        await ok(pilot, d)
        app.servers.list.focus_item([h.id for h in app.servers.hosts].index("app2"))
        app.run_command(CM_REMOVE)
        for _ in range(10):
            await pilot.pause()
        await pilot.press("y")
        for _ in range(10):
            await pilot.pause()
        assert edits(home) == [
            ("app1", {"action": "add"}, "failure", "inventory_refused"),
            ("app1", {"action": "add"}, "success", None),
            ("app2", {"action": "edit", "previous": "app1"}, "success", None),
            ("app2", {"action": "remove"}, "success", None)]
    run(tmp_path, check)


def test_a_change_whose_record_cannot_be_written_is_not_saved(tmp_path, monkeypatch):
    from turbops.core.audit import Audit, AuditError

    def refuse(self, operation, **kwargs):
        raise AuditError("the audit record cannot be written (OperationalError)")

    async def check(app, pilot, home):
        monkeypatch.setattr(Audit, "start", refuse)
        app.run_command(CM_ADD)
        d = await dialog(app, pilot)
        d.name_line.data, d.address_line.data, d.user_line.data = "app1", "app.example.test", "deploy"
        await ok(pilot, d)
        again = await dialog(app, pilot)
        assert "Not saved: its audit record could not be written." in str(again.problem.render())
        assert home.inventory.read_text(encoding="utf-8") == INVENTORY
        await pilot.press("escape")
    run(tmp_path, check)
