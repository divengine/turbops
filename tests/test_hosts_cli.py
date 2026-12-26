# SPDX-License-Identifier: GPL-3.0-or-later
"""turbops hosts list, show and check (docs/cli.md): the JSON documents, the text, the exit codes. check runs
against SSH servers started in this process on 127.0.0.1."""
import asyncio
import json

import pytest

from turbops import cli, hosts
from turbops.core import hostkeys
from turbops.core.audit import Audit
from turbops.core.home import Home
from turbops.transport import ssh

asyncssh = ssh.asyncssh
HOST = asyncssh.generate_private_key("ssh-ed25519")
JUMP = asyncssh.generate_private_key("ssh-ed25519")
USER_KEY = asyncssh.generate_private_key("ssh-ed25519")

INVENTORY = """\
version = 1
[profiles.ops]
user = "ops"
[hosts.web]
address = "10.0.0.5"
user = "deploy"
groups = ["prod"]
description = "The web server"
tls = [443]
[[hosts.web.tunnels]]
name = "db"
side = "local"
listen = "127.0.0.1:5432"
to = "127.0.0.1:5432"
[hosts.inner]
address = "10.0.0.6"
profile = "ops"
jump = "web"
[groups.prod]
description = "Production"
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Home, "user_known_hosts", staticmethod(lambda: tmp_path / "user_known_hosts"))
    (tmp_path / "t").mkdir()
    return Home(tmp_path / "t")


def main(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_list_and_show_as_json(home, capsys):
    home.inventory.write_text(INVENTORY)
    code, out, _ = main(capsys, "--home", str(home.path), "hosts", "list", "--json")
    document = json.loads(out)
    assert code == 0
    assert (document["kind"], document["version"]) == ("turbops.hosts", 1)
    assert document["inventory"]["path"] == str(home.inventory) and len(document["inventory"]["digest"]) == 64
    assert [h["id"] for h in document["hosts"]] == ["inner", "web"]
    inner, web = document["hosts"]
    assert inner == {"id": "inner", "address": "10.0.0.6", "port": 22, "user": "ops", "credential": "agent:",
                     "jump": "web", "groups": [], "profile": "ops", "description": "",
                     "sources": {"user": "profile:ops", "port": "built-in", "credential": "built-in", "jump": "host",
                                 "key": "built-in"},
                     "tunnels": [], "tls": [], "key": None, "jumps": ["web"], "commands": []}
    assert web["tunnels"] == [{"name": "db", "side": "local", "listen_host": "127.0.0.1", "listen_port": 5432,
                               "to_host": "127.0.0.1", "to_port": 5432, "keep": False, "description": ""}]
    assert web["tls"] == [{"name": "", "port": 443}] and web["groups"] == ["prod"] and web["jumps"] == []

    code, out, _ = main(capsys, "hosts", "show", "inner", "--json", "--home", str(home.path))  # --home after too
    document = json.loads(out)
    assert code == 0 and document["kind"] == "turbops.host" and document["host"] == inner


def test_list_and_show_as_text(home, capsys):
    home.inventory.write_text(INVENTORY)
    code, out, _ = main(capsys, "--home", str(home.path), "hosts", "list")
    assert code == 0
    assert out.splitlines()[0].split() == ["ID", "ADDRESS", "USER", "CREDENTIAL", "JUMP", "GROUPS"]
    assert out.splitlines()[2].split() == ["web", "10.0.0.5:22", "deploy", "agent:", "-", "prod"]
    code, out, _ = main(capsys, "--home", str(home.path), "hosts", "show", "web")
    assert "address     10.0.0.5:22" in out and "tunnel      db: local 127.0.0.1:5432 -> 127.0.0.1:5432" in out
    home.inventory.write_text("version = 1\n")
    assert "No hosts in" in main(capsys, "--home", str(home.path), "hosts", "list")[1]


def test_errors_are_documents_too_and_nothing_is_created(home, capsys, tmp_path):
    missing = tmp_path / "none"
    code, out, _ = main(capsys, "--home", str(missing), "hosts", "list", "--json")
    assert code == 1 and json.loads(out)["reason"] == "inventory_missing"
    assert not missing.exists()  # hosts never prepares the folder

    home.inventory.write_text('version = 1\n[hosts.a]\naddress = "x y"\npassword = "s3cret"\n')
    code, out, _ = main(capsys, "--home", str(home.path), "hosts", "list", "--json")
    document = json.loads(out)
    assert code == 1 and document["kind"] == "turbops.error" and document["reason"] == "inventory_invalid"
    assert document["problems"] and "s3cret" not in out
    code, out, err = main(capsys, "--home", str(home.path), "hosts", "list")
    assert code == 1 and out == "" and "problem(s)" in err and "s3cret" not in err

    home.inventory.write_text(INVENTORY)
    code, out, _ = main(capsys, "--home", str(home.path), "hosts", "show", "nope", "--json")
    assert code == 1 and json.loads(out)["reason"] == "no_such_host"
    with pytest.raises(SystemExit) as stop:
        cli.main(["hosts", "show"])
    assert stop.value.code == 2


# ---------------------------------------------------------------------------------------------- check
class Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        return username == "ops" and key.public_data == USER_KEY.public_data

    def connection_requested(self, dest_host, dest_port, orig_host, orig_port):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return username == "ops" and password == "s3cret"


def servers(check):
    """A jump host and a server behind it, both on 127.0.0.1."""
    async def go():
        jump = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[JUMP], server_factory=Server)
        target = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=Server)
        try:
            await asyncio.wait_for(check(jump.sockets[0].getsockname()[1], target.sockets[0].getsockname()[1]), 30)
        finally:
            for server in (jump, target):
                server.close()
                await server.wait_closed()
    asyncio.run(go())


def write(home, tmp_path, jump_port, target_port, passphrase=None, jump_credential=None, jump_key=False):
    key = tmp_path / "id"
    key.write_bytes(USER_KEY.export_private_key(passphrase=passphrase))
    jump_credential = jump_credential or f"file:{key}"
    home.inventory.write_text(f"""\
version = 1
[hosts.bastion]
address = "127.0.0.1"
port = {jump_port}
user = "ops"
credential = '{jump_credential}'
{f"key = '{key}'" if jump_key else ""}
[hosts.app]
address = "127.0.0.1"
port = {target_port}
user = "ops"
credential = 'file:{key}'
[hosts.inner]
address = "127.0.0.1"
port = {target_port}
user = "ops"
jump = "bastion"
""")


def trust(home, port, key):
    with open(home.known_hosts, "ab") as f:
        f.write(hostkeys.trust_line("127.0.0.1", port, key.public_data))


def test_check_a_direct_host_unknown_then_correct_then_changed(home, tmp_path):
    async def check(jump_port, target_port):
        write(home, tmp_path, jump_port, target_port)
        out = await hosts.check_host(home, "app")
        assert (out["result"], out["state"], out["fingerprint"]) == ("checked", "unknown",
                                                                     hostkeys.fingerprint(HOST.public_data))
        assert hosts.exit_code(out) == hosts.UNKNOWN and out["key_type"] == "ssh-ed25519"
        assert not home.known_hosts.exists()  # never trusted here
        trust(home, target_port, HOST)
        out = await hosts.check_host(home, "app")
        assert out["state"] == "correct" and hosts.exit_code(out) == hosts.OK and out["jumps"] == []
        home.known_hosts.write_bytes(hostkeys.trust_line("127.0.0.1", target_port, JUMP.public_data))
        out = await hosts.check_host(home, "app")
        assert out["state"] == "changed" and hosts.exit_code(out) == hosts.BLOCKED
        assert "Do not connect" in hosts.text(out)
    servers(check)
    assert Audit(home.database, "t").records() == []  # a key asked for: no login, no record


def test_check_through_a_jump_host_records_its_login(home, tmp_path):
    async def check(jump_port, target_port):
        write(home, tmp_path, jump_port, target_port)
        out = await hosts.check_host(home, "inner")
        assert (out["result"], out["at"], out["reason"]) == ("not_checked", "bastion", "host_key_unknown")
        assert "must be trusted first" in out["message"] and hosts.exit_code(out) == hosts.FAILED
        trust(home, jump_port, JUMP)
        out = await hosts.check_host(home, "inner")
        assert (out["result"], out["state"], out["jumps"]) == ("checked", "unknown", ["bastion"])
        assert "(through bastion)" in hosts.text(out)
    servers(check)
    first, second = Audit(home.database, "t").records()
    assert (first.host, first.result, first.reason, first.details["fingerprint"]) == (
        "bastion", "failure", "host_key_unknown", hostkeys.fingerprint(JUMP.public_data))
    assert (second.operation, second.host, second.result, second.jumps) == ("connection.open", "bastion",
                                                                            "success", ())
    assert second.parameters == {"purpose": "check", "method": "file"}


def test_a_locked_key_of_a_jump_host_asks_or_says_there_is_no_terminal(home, tmp_path):
    asked = []

    async def check(jump_port, target_port):
        write(home, tmp_path, jump_port, target_port, passphrase="right")
        trust(home, jump_port, JUMP)
        out = await hosts.check_host(home, "inner", ask=lambda host, problem: None)
        assert (out["at"], out["reason"], out["details"]) == ("bastion", "credential_unavailable", {"method": "file"})
        assert "no terminal" in out["message"]
        answers = iter(["wrong", "right"])
        out = await hosts.check_host(home, "inner", ask=lambda host, problem: asked.append(problem) or next(answers))
        assert out["result"] == "checked"
    servers(check)
    assert asked == ["", "The passphrase is not the key's."]


def test_check_json_and_an_unreachable_host(home, tmp_path, capsys):
    home.inventory.write_text('version = 1\n[hosts.gone]\naddress = "127.0.0.1"\nport = 1\nuser = "me"\n')
    code, out, _ = main(capsys, "--home", str(home.path), "hosts", "check", "gone", "--json")
    document = json.loads(out)
    assert code == 1
    assert (document["kind"], document["result"], document["at"], document["reason"]) == (
        "turbops.host.check", "not_checked", "gone", "unreachable")
    assert set(document) == {"kind", "version", "inventory", "host", "address", "port", "jumps", "result", "state",
                             "fingerprint", "key_type", "other_type", "at", "reason", "details", "message",
                             "unreadable"}


def test_a_jump_host_with_a_password_asks_it_on_the_terminal(home, tmp_path):
    asked = []

    async def check(jump_port, target_port):
        write(home, tmp_path, jump_port, target_port, jump_credential="password:")
        trust(home, jump_port, JUMP)
        out = await hosts.check_host(home, "inner", ask=lambda host, problem, password=False: None)
        assert (out["at"], out["reason"], out["details"]) == ("bastion", "credential_unavailable",
                                                             {"method": "password"})
        out = await hosts.check_host(home, "inner", ask=lambda host, problem, password=False:
                                     asked.append(password) or "s3cret")
        assert out["result"] == "checked"
    servers(check)
    assert asked == [True]


def test_a_jump_host_with_its_key_passphrase_in_the_keyring(home, tmp_path, monkeypatch):
    import keyring

    monkeypatch.setattr(keyring, "get_password", lambda service, name: {("turbops", "b"): "right"}.get((service, name)))

    async def check(jump_port, target_port):
        write(home, tmp_path, jump_port, target_port, passphrase="right", jump_credential="keyring:turbops/b",
              jump_key=True)
        trust(home, jump_port, JUMP)
        out = await hosts.check_host(home, "inner", ask=lambda *a, **k: pytest.fail("nothing is asked"))
        assert out["result"] == "checked"
        monkeypatch.setattr(keyring, "get_password", lambda service, name: None)
        out = await hosts.check_host(home, "inner")
        assert (out["at"], out["reason"], out["details"]) == ("bastion", "credential_unavailable",
                                                             {"method": "keyring"})
    servers(check)
