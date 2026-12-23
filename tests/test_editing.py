# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib
import tomllib

import pytest

from turbops.core.editing import change, dumps, put_host, remove_host
from turbops.core.home import Home
from turbops.core.inventory import InventoryError, load, parse

START = """\
version = 1
# a comment that is not kept
[profiles.ops]
user = "ops"
[groups.prod]
profile = "ops"
[hosts.web1]
address = "192.0.2.10"
groups = ["prod"]
jump = ""
[hosts.db1]
address = "db.example.test"
user = "admin"
port = 2222
"""


@pytest.fixture
def home(tmp_path):
    h = Home(tmp_path)
    h.prepare()
    h.inventory.write_text(START, encoding="utf-8")
    return h


def digest(home):
    return hashlib.sha256(home.inventory.read_bytes()).hexdigest()


def test_add_a_host(home):
    saved = change(home.inventory, digest(home), lambda d: put_host(
        d, None, "app1", {"address": "app.example.test", "user": "deploy", "port": 2200,
                          "credential": "file:~/.ssh/id_ed25519", "description": "the app"}))
    host = load(home.inventory).hosts["app1"]
    assert (host.address, host.user, host.port, str(host.credential)) == (
        "app.example.test", "deploy", 2200, "file:~/.ssh/id_ed25519")
    assert host.description == "the app"
    assert set(saved.hosts) == {"web1", "db1", "app1"}


def test_everything_else_is_kept(home):
    change(home.inventory, digest(home), lambda d: put_host(d, None, "x", {"address": "x.test", "user": "u"}))
    inv = load(home.inventory)
    assert inv.hosts["web1"].user == "ops" and inv.hosts["web1"].groups == ("prod",)
    assert inv.hosts["db1"].port == 2222
    assert set(inv.profiles) == {"ops"} and set(inv.groups) == {"prod"}


def test_edit_keeps_what_the_dialog_does_not_show_and_empties_inherit(home):
    change(home.inventory, digest(home), lambda d: put_host(d, "web1", "web1", {"address": "192.0.2.11", "user": ""}))
    host = load(home.inventory).hosts["web1"]
    assert host.address == "192.0.2.11" and host.user == "ops" and host.groups == ("prod",)
    assert tomllib.loads(home.inventory.read_text(encoding="utf-8"))["hosts"]["web1"]["jump"] == ""


def test_rename_keeps_the_place(home):
    change(home.inventory, digest(home), lambda d: put_host(d, "web1", "web2", {"address": "192.0.2.10"}))
    assert list(load(home.inventory).hosts) == ["web2", "db1"]


def test_remove(home):
    change(home.inventory, digest(home), lambda d: remove_host(d, "db1"))
    assert list(load(home.inventory).hosts) == ["web1"]


def test_the_previous_file_is_kept(home):
    change(home.inventory, digest(home), lambda d: remove_host(d, "db1"))
    assert (home.path / "hosts.toml.bak").read_text(encoding="utf-8") == START


def test_a_file_changed_meanwhile_is_not_overwritten(home):
    before = digest(home)
    home.inventory.write_text(START + "\n", encoding="utf-8")
    with pytest.raises(InventoryError, match="changed since it was read"):
        change(home.inventory, before, lambda d: remove_host(d, "db1"))
    assert home.inventory.read_text(encoding="utf-8") == START + "\n"


@pytest.mark.parametrize("fields, words", [
    ({"address": "user@host", "user": "u"}, "address"),
    ({"address": "h.test"}, "has no user"),
    ({"address": "h.test", "user": "u", "port": 70000}, "port"),
    ({"address": "h.test", "user": "u", "credential": "hunter2"}, "credential"),
    ({"address": "h.test", "user": "u", "description": "-----BEGIN OPENSSH PRIVATE KEY-----"}, "private key"),
])
def test_an_invalid_result_is_never_written(home, fields, words):
    with pytest.raises(InventoryError) as e:
        change(home.inventory, digest(home), lambda d: put_host(d, None, "new1", fields))
    assert words in str(e.value)
    assert "hunter2" not in str(e.value) and "BEGIN" not in str(e.value)
    assert home.inventory.read_text(encoding="utf-8") == START
    assert not (home.path / "hosts.toml.bak").exists()


def test_a_bad_id_and_a_duplicate_are_refused(home):
    with pytest.raises(InventoryError, match="not valid"):
        change(home.inventory, digest(home), lambda d: put_host(d, None, "Bad Id", {"address": "h", "user": "u"}))
    with pytest.raises(InventoryError, match="already exists"):
        change(home.inventory, digest(home), lambda d: put_host(d, None, "db1", {"address": "h", "user": "u"}))
    with pytest.raises(InventoryError, match="already exists"):
        change(home.inventory, digest(home), lambda d: put_host(d, "web1", "db1", {"address": "h"}))


def test_removing_a_jump_target_is_refused(home):
    change(home.inventory, digest(home), lambda d: put_host(d, "web1", "web1", {"address": "192.0.2.10"}))
    text = home.inventory.read_text(encoding="utf-8").replace('jump = ""', 'jump = "db1"')
    home.inventory.write_text(text, encoding="utf-8")
    with pytest.raises(InventoryError):
        change(home.inventory, digest(home), lambda d: remove_host(d, "db1"))
    assert "db1" in load(home.inventory).hosts


def test_a_broken_file_is_not_changed(home):
    home.inventory.write_text("version = 1\n[hosts.a\n", encoding="utf-8")
    with pytest.raises(InventoryError, match="not valid TOML"):
        change(home.inventory, digest(home), lambda d: remove_host(d, "a"))


@pytest.mark.parametrize("text", ['quote " and \\ back', "tab\there", "bell\x07", "ñandú ✓", "new\nline"])
def test_strings_round_trip(text):
    doc = {"version": 1, "hosts": {"h": {"address": "h", "user": "u", "description": text}}}
    assert tomllib.loads(dumps(doc))["hosts"]["h"]["description"] == text


def test_dumps_round_trips_the_starter_and_lists():
    doc = {"version": 1, "groups": {"g": {}}, "hosts": {"h": {"address": "h", "user": "u", "groups": ["g"], "port": 22}}}
    assert {k: v for k, v in tomllib.loads(dumps(doc)).items()} == doc
    assert parse(dumps(doc)).hosts["h"].groups == ("g",)


@pytest.mark.parametrize("bad", [1.5, {"a": 1}, [{"a": 1.5}]])
def test_dumps_refuses_what_an_inventory_does_not_hold(bad):
    with pytest.raises(ValueError):
        dumps({"version": 1, "hosts": {"h": {"address": bad}}})
