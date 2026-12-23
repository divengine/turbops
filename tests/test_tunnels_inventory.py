# SPDX-License-Identifier: GPL-3.0-or-later
"""Tunnels declared in the inventory: the format, its checks, and that saving a host keeps them."""
import hashlib
import re
from pathlib import Path

import pytest

from turbops.core.editing import change, put_host
from turbops.core.home import Home
from turbops.core.inventory import MAX_TUNNELS, InventoryError, Tunnel, load, parse

DOCS = Path(__file__).parents[1] / "docs" / "inventory.md"
SECRET = "Zq9-not-a-real-secret-7Kp"

HOST = """\
version = 1
[hosts.db1]
address = "db1.example.test"
user = "ops"
"""


def tunnels(*tables):
    return HOST + "".join("\n[[hosts.db1.tunnels]]\n" + t for t in tables)


def problems(text):
    with pytest.raises(InventoryError) as e:
        parse(text)
    return [str(p) for p in e.value.problems]


def test_the_documented_tunnels_load():
    blocks = re.findall(r"```toml\n(.*?)```", DOCS.read_text(encoding="utf-8"), re.S)
    [example] = [b for b in blocks if "tunnels" in b]
    db1 = parse(example).host("db1")
    by_name = {t.name: t for t in db1.tunnels}
    assert by_name["postgres"] == Tunnel("postgres", "local", "127.0.0.1", 15432, "localhost", 5432)
    assert by_name["odoo"].side == "local" and by_name["odoo"].keep and by_name["odoo"].to_host == "10.0.0.7"
    assert by_name["preview"] == Tunnel("preview", "remote", "localhost", 8080, "localhost", 3000,
                                        description="the server reaches this machine's port 3000")
    assert all(t.loopback for t in db1.tunnels)


def test_a_host_without_tunnels_has_none():
    assert parse(HOST).host("db1").tunnels == ()


@pytest.mark.parametrize("listen, host, port, loopback", [
    (2000, "127.0.0.1", 2000, True), ('"localhost:2001"', "localhost", 2001, True),
    ('"[::1]:2002"', "::1", 2002, True), ('"0.0.0.0:2003"', "0.0.0.0", 2003, False),
    ('"192.0.2.4:2004"', "192.0.2.4", 2004, False), ('"[::]:2005"', "::", 2005, False),
])
def test_where_a_tunnel_listens(listen, host, port, loopback):
    [t] = parse(tunnels(f'name = "t"\nlisten = {listen}\nto = "localhost:80"\n')).host("db1").tunnels
    assert (t.listen_host, t.listen_port, t.loopback) == (host, port, loopback)


def test_a_remote_tunnel_listens_on_the_servers_loopback_by_default():
    [t] = parse(tunnels('name = "r"\nside = "remote"\nlisten = 9000\nto = "localhost:3000"\n')).host("db1").tunnels
    assert (t.side, t.listen_host, t.loopback, str(t)) == ("remote", "localhost", True, "localhost:9000 -> localhost:3000")


@pytest.mark.parametrize("table, where, what", [
    ('listen = 1\nto = "a:1"\n', "tunnels[1]", "needs name"),
    ('name = "Bad Name"\nlisten = 1\nto = "a:1"\n', "tunnels[1].name", "must be an id"),
    ('name = "t"\nto = "a:1"\n', "tunnels[1]", "needs listen"),
    ('name = "t"\nlisten = 0\nto = "a:1"\n', "tunnels[1].listen", "from 1 to 65535"),
    ('name = "t"\nlisten = 70000\nto = "a:1"\n', "tunnels[1].listen", "from 1 to 65535"),
    ('name = "t"\nlisten = "db.example:80"\nto = "a:1"\n', "tunnels[1].listen", "IP address or localhost"),
    ('name = "t"\nlisten = "::1:80"\nto = "a:1"\n', "tunnels[1].listen", "[ADDRESS]:PORT"),
    ('name = "t"\nlisten = true\nto = "a:1"\n', "tunnels[1].listen", "must be a port"),
    ('name = "t"\nlisten = 1\n', "tunnels[1]", "needs to"),
    ('name = "t"\nlisten = 1\nto = "a"\n', "tunnels[1].to", "HOST:PORT"),
    ('name = "t"\nlisten = 1\nto = "a:99999"\n', "tunnels[1].to", "HOST:PORT"),
    ('name = "t"\nlisten = 1\nto = "user@a:80"\n', "tunnels[1].to", "HOST:PORT"),
    ('name = "t"\nlisten = 1\nto = "a:1"\nside = "both"\n', "tunnels[1].side", "\"local\""),
    ('name = "t"\nlisten = 1\nto = "a:1"\nkeep = "yes"\n', "tunnels[1].keep", "true or false"),
    ('name = "t"\nlisten = 1\nto = "a:1"\nbind = 1\n', "tunnels[1].#4", "not a known setting"),
])
def test_a_wrong_tunnel_is_refused_by_place(table, where, what):
    found = problems(tunnels(table))
    assert any(p.startswith(f"hosts.db1.{where}:") and what in p for p in found), found


def test_names_and_listening_places_are_unique_on_a_host():
    found = problems(tunnels('name = "a"\nlisten = 1\nto = "x:1"\n', 'name = "a"\nlisten = 2\nto = "x:1"\n',
                             'name = "b"\nlisten = 1\nto = "x:2"\n'))
    assert any("tunnels[2].name: is the name of another tunnel" in p for p in found), found
    assert any("tunnels[3].listen: another tunnel of this host listens there" in p for p in found), found
    # the same port on each side is two places: here and on the server
    ok = parse(tunnels('name = "a"\nlisten = 1\nto = "x:1"\n', 'name = "b"\nside = "remote"\nlisten = 1\nto = "x:1"\n'))
    assert len(ok.host("db1").tunnels) == 2


def test_tunnels_must_be_tables_and_not_too_many():
    assert any("tunnels: must be a list of tables" in p for p in problems(HOST + 'tunnels = ["a:1"]\n'))
    many = [f'name = "t{n}"\nlisten = {1000 + n}\nto = "x:1"\n' for n in range(MAX_TUNNELS + 1)]
    assert any(f"more than {MAX_TUNNELS} tunnels" in p for p in problems(tunnels(*many)))


def test_values_and_secrets_in_tunnels_are_never_repeated():
    found = problems(tunnels(f'name = "t"\nlisten = "{SECRET}:1"\nto = "{SECRET}"\npassword = "{SECRET}"\n'))
    assert found and not any(SECRET in p for p in found)
    assert any("tunnels[1].#4: looks like a secret" in p for p in found), found  # by its place, not its name


def test_saving_a_host_from_the_dialog_keeps_its_tunnels(tmp_path):
    home = Home(tmp_path)
    home.prepare()
    home.inventory.write_text(tunnels('name = "pg"\nlisten = 15432\nto = "localhost:5432"\nkeep = true\n',
                                      'name = "r"\nside = "remote"\nlisten = "localhost:9000"\nto = "localhost:3000"\n'),
                              encoding="utf-8")
    before = load(home.inventory).host("db1").tunnels
    digest = hashlib.sha256(home.inventory.read_bytes()).hexdigest()
    change(home.inventory, digest, lambda d: put_host(d, "db1", "db2", {"address": "db1.example.test", "user": "admin"}))
    after = load(home.inventory).host("db2")
    assert after.user == "admin" and after.tunnels == before
    assert "[[hosts.db2.tunnels]]" in home.inventory.read_text(encoding="utf-8")
