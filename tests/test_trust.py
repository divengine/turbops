# SPDX-License-Identifier: GPL-3.0-or-later
"""The host key check in the desktop, headless; the server's key is given, no network."""
import asyncio

import pytest

from test_hostkeys import K1, K2, line
from turbops.core.audit import Audit
from turbops.core.home import Home
from turbops.desktop import trust
from turbops.desktop.app import CM_CHECK_KEY, TurbopsApp
from turbops.desktop.trust import TrustDialog

INVENTORY = """\
version = 1
[hosts.web1]
address = "web.test"
user = "u"
[hosts.inner]
address = "inner.test"
user = "u"
jump = "web1"
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = Home(tmp_path / "t")
    h.prepare()
    h.inventory.write_text(INVENTORY, encoding="utf-8")
    user = tmp_path / "ssh_known_hosts"
    monkeypatch.setattr(Home, "user_known_hosts", staticmethod(lambda: user))
    async def fetch(app, host, via=None, via_id=None, why=None):
        return K1
    monkeypatch.setattr(trust, "fetch", fetch)
    object.__setattr__(h, "user_file", user)  # a test's note on a frozen dataclass
    return h


def run(home, check):
    async def go():
        app = TurbopsApp(home)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await check(app, pilot)
    asyncio.run(go())


async def settle(pilot, n=15):
    for _ in range(n):
        await pilot.pause()


async def select(app, pilot, name):
    index = [h.id for h in app.servers.hosts].index(name)
    app.servers.list.focus_item(index)
    app.run_command(CM_CHECK_KEY)
    await settle(pilot)


def dialogs(app, kind):
    return list(app.screen.query(kind))


def test_unknown_key_trusted_after_yes(home):
    async def check(app, pilot):
        await select(app, pilot, "web1")
        (d,) = dialogs(app, TrustDialog)
        assert "SHA256:" in d.text and "web.test:22" in d.text
        await pilot.press("y", "e", "s", "enter")
        await settle(pilot)
        assert not app.dialog_open()
    run(home, check)
    assert home.known_hosts.read_text().startswith("web.test ssh-ed25519 ")
    assert not home.user_file.exists()  # ~/.ssh/known_hosts is never written
    (record,) = Audit(home.database, "x").records()
    assert record.operation == "host.trust" and record.result == "success" and record.host == "web1"


@pytest.mark.parametrize("answer", ["no", "YES", "y", ""])
def test_anything_but_yes_trusts_nothing(home, answer):
    async def check(app, pilot):
        await select(app, pilot, "web1")
        await pilot.press(*answer, "enter")
        await settle(pilot)
    run(home, check)
    assert not home.known_hosts.exists() and not home.database.exists()


def test_a_known_key_needs_no_question(home):
    home.user_file.write_text(line("web.test", K1) + "\n")
    async def check(app, pilot):
        await select(app, pilot, "web1")
        assert not app.dialog_open()
    run(home, check)
    assert not home.known_hosts.exists()


def test_a_changed_key_stops_and_saves_nothing(home):
    home.user_file.write_text(line("web.test", K2) + "\n")
    before = home.user_file.read_bytes()
    async def check(app, pilot):
        await select(app, pilot, "web1")
        assert app.dialog_open() and not dialogs(app, TrustDialog)
        await pilot.press("enter")
        await settle(pilot)
    run(home, check)
    assert home.user_file.read_bytes() == before and not home.known_hosts.exists()


def test_a_key_behind_a_jump_host_is_trusted_with_its_jump_in_the_record(home):
    async def check(app, pilot):
        inner = app.inventory.hosts["inner"]
        assert trust.jumps(app, inner) == ("web1",) and trust.jumps(app, app.inventory.hosts["web1"]) == ()
        worker = app.run_worker(trust.check(app, inner, object(), "web1"))
        await settle(pilot)
        (d,) = dialogs(app, TrustDialog)
        assert "inner: inner.test:22 (through web1)" in d.text
        await pilot.press("y", "e", "s", "enter")
        await settle(pilot)
        await worker.wait()
        assert worker.result == K1
    run(home, check)
    assert home.known_hosts.read_text().startswith("inner.test ssh-ed25519 ")  # under its own address
    (record,) = Audit(home.database, "x").records()
    assert (record.operation, record.host, record.jumps, record.result) == ("host.trust", "inner", ("web1",),
                                                                            "success")


def test_texts_name_the_state_and_unreadable_lines():
    from turbops.core.hostkeys import parse, classify
    from turbops.core.inventory import parse as inventory
    host = inventory(INVENTORY).hosts["web1"]
    entries, bad = parse(f"{line('web.test', K2)}\nbroken\n".encode(), "kh")
    text = trust.blocked_text(host, classify(entries, bad, "web.test", 22, K1))
    assert "changed" in text and "kh, line 2" in text and "broken" not in text
