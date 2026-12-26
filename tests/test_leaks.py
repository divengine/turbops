# SPDX-License-Identifier: GPL-3.0-or-later
"""The leak test (docs/audit.md, "Tests"): a known fake secret goes through every step that records, and is then
searched for in every file of Turbops's folder but the inventory, in ``turbops audit list --json``, in the logs
and in what was printed. It must not be found anywhere.

Its paths: a password typed in the dialog and a keyring's secret, each refused by a server whose words repeat
it; a saved command whose words hold it, run apart with an output and an error output that hold it; and the same
command typed in a console. The network is replaced."""
import json
import logging

from test_commands_window import choose, one, records, saved, type_in  # noqa: F401  (the fixture)
from test_console import PasswordDialog, connect, dialogs, keyring_holds, settle, world  # noqa: F401
from test_health_window import run, server  # noqa: F401
from textual_vision.constants import Command as Cmd
from turboframe.ui.dialogs import TVDialog

from turbops import cli
from turbops.desktop import commands
from turbops.transport import ssh

SECRET = "Fake-Secret-7f3a91c2"
LEAKY = f"""
[commands.leaky]
argv = ["mysql", "--password={SECRET}", "-e", "select 1"]
effect = "change"
hosts = ["web1", "lab", "vault"]
"""


def found_in(home, text: str) -> list[str]:
    """Where the secret is: any file of the folder but the inventory itself, which holds the command's words."""
    needle = SECRET.encode()
    hits = [p.name for p in home.path.rglob("*") if p.is_file() and not p.name.startswith("hosts.toml")
            and needle in p.read_bytes()]
    return hits + (["output"] if SECRET in text else [])


def test_a_fake_secret_never_reaches_the_record_the_logs_or_the_screen_output(saved, monkeypatch, caplog,  # noqa: F811
                                                                             capsys):
    home = saved["home"]
    home.inventory.write_text(home.inventory.read_text(encoding="utf-8") + LEAKY, encoding="utf-8")
    keyring_holds(monkeypatch, **{"turbops/vault": SECRET})
    caplog.set_level(logging.DEBUG)
    refusal = ssh.NotConnected(f"Permission denied for {SECRET}", "auth_failed", method="password")
    shell = ssh.open_shell

    async def open_shell(address, port, user, host_key, keys, cols, rows, timeout=15, via=None):
        if saved["refuse"] is not None:
            raise saved["refuse"]
        return await shell(address, port, user, host_key, keys, cols, rows, timeout, via)
    monkeypatch.setattr(ssh, "open_shell", open_shell)

    async def check(app, pilot):
        # a password typed, then refused by a server whose words repeat it
        saved["refuse"] = refusal
        await connect(app, pilot, "lab")
        dialog = await one(app, pilot, PasswordDialog)
        dialog.answer.data = SECRET
        dialog.answer.focus()
        await pilot.press("enter")
        await settle(pilot)
        (await one(app, pilot, TVDialog)).end_modal(Cmd.OK)  # the refusal, said once
        await settle(pilot)
        # a keyring's secret, refused the same way
        await connect(app, pilot, "vault")
        (await one(app, pilot, TVDialog)).end_modal(Cmd.OK)  # the refusal, said once
        await settle(pilot)
        saved["refuse"] = None
        # a saved command whose words, output and error output hold it, run apart
        saved["gives"] = ssh.Ran(1, f"{SECRET}\n".encode(), f"error: {SECRET}\n".encode(), started=True)
        await choose(app, pilot, "web1", "leaky")
        (await one(app, pilot, TVDialog)).end_modal(Cmd.YES)
        await settle(pilot)
        assert commands.windows(app)[-1].list._items[0] == SECRET  # it went through: shown once, on the screen
        # and typed in a console
        await connect(app, pilot, "web1")
        await type_in(app, pilot, "web1", "leaky")
        (await one(app, pilot, TVDialog)).end_modal(Cmd.YES)
        await settle(pilot)
        assert [r.operation for r in records(saved, "command.run")] == ["command.run"]
        assert [r.result for r in records(saved, "command.send")] == ["success"]
        assert {r.reason for r in records(saved, "connection.open") if r.host in ("lab", "vault")} == {"auth_failed"}
    run(saved, check)

    assert cli.main(["audit", "list", "--json", "--all", "--home", str(home.path)]) == 0
    printed = capsys.readouterr()
    document = json.loads(printed.out)
    assert len(document["records"]) >= 4
    assert found_in(home, printed.out + printed.err + caplog.text) == []
    control = home.path / "control.txt"  # the search finds it where it is
    control.write_text(f"x{SECRET}x", encoding="utf-8")
    assert found_in(home, "") == ["control.txt"]
