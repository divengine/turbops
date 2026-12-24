# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's interaction contract (since 0.7.0, docs/interaction-contract.md there) on the Turbops desktop:
every command reachable from the keyboard, no hotkey twice, nothing only the mouse reaches, the focus where it
can be seen, the windows kept inside at every size; and the theme under NO_COLOR."""
import asyncio

from turboframe.ui import contract, themes

from turbops.core.home import Home
from turbops.core.settings import Settings
from turbops.desktop import tunnels
from turbops.desktop.app import CM_ADD, CM_DOCK, TurbopsApp
from turbops.desktop.servers import ServerDialog


async def settle(pilot, n=15):
    for _ in range(n):
        await pilot.pause()


def run(home, check, size=(120, 40)):
    async def go():
        app = TurbopsApp(home)
        async with app.run_test(size=size) as pilot:
            await settle(pilot)
            await check(app, pilot)
    asyncio.run(go())


def fresh(tmp_path):
    home = Home(tmp_path / "t")
    home.prepare()
    return home


def test_the_desktop_keeps_the_contract_and_its_windows_at_every_size(tmp_path):
    async def check(app, pilot):
        assert contract.contract_problems(app) == []
        assert await contract.resize_problems(pilot) == []
        app.run_command(CM_DOCK)  # the server list docked, and the Tunnels window open beside it
        app.run_command(tunnels.CM_TUNNELS)
        await settle(pilot)
        assert contract.contract_problems(app) == []
        assert await contract.resize_problems(pilot) == []
    run(fresh(tmp_path), check)


def test_the_server_dialog_keeps_the_contract(tmp_path):
    async def check(app, pilot):
        app.run_command(CM_ADD)
        await settle(pilot)
        [dialog] = app.screen.query(ServerDialog)
        assert contract.hotkey_problems(dialog) == [] and contract.mouse_problems(dialog) == []
        assert contract.focus_problems(app.screen) == []
    run(fresh(tmp_path), check)


def test_under_no_color_a_first_start_is_phosphor_white_and_a_chosen_theme_still_wins(tmp_path, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    home = fresh(tmp_path)
    seen = []

    async def first(app, pilot):
        seen.append(app.theme)
        assert contract.contract_problems(app) == []  # its greys are checked for legibility under NO_COLOR

    async def chosen(app, pilot):
        seen.append(app.theme)  # the colour theme chosen in Options > Colors, as the user asked
    run(home, first)
    other = next(name for name in themes.THEMES if name not in (themes.DEFAULT, "phosphor-white"))
    Settings(home.settings).save({"palette": other})
    run(home, chosen)
    assert seen == ["phosphor-white", other]
