# SPDX-License-Identifier: GPL-3.0-or-later
"""Window > List (Alt+0) and Window > Cascade, from TurboFrame 0.6, headless; consoles with a FakeChannel."""
from turboframe.ui.windowlist import WindowListDialog

from test_console import settle, world  # noqa: F401  (the fixture)
from test_local_console import local, run  # noqa: F401  (the fixture)
from turbops.desktop import console
from turbops.desktop.app import CM_CASCADE, CM_NEW_CONSOLE, CM_TILE


def window_menu(app):
    return [i for i in app.init_menu_bar().items[1].sub_menu.items if hasattr(i, "command")]


def dialog(app):
    return app.screen.query_one(WindowListDialog) if app.screen.query(WindowListDialog) else None


def test_the_window_menu_offers_the_list_with_alt_0_and_cascade(local):
    async def check(app, pilot):
        items = {i.command: i for i in window_menu(app)}
        assert items[app.command_defs()[CM_CASCADE].command].name.replace("~", "") == "Cascade"
        [listed] = [i for i in items.values() if i.name.replace("~", "") == "List..."]
        assert listed.key_code == "Alt+0"
        assert not app.command_problems()
    run(local, check)


def test_alt_0_lists_the_windows_and_enter_brings_one_up(local):
    async def check(app, pilot):
        app.run_command(CM_NEW_CONSOLE)
        await settle(pilot)
        [local_window] = [w for w in console.all_consoles(app)]
        app.open_servers()  # the server list on top, with the keyboard
        await settle(pilot)
        await pilot.press("alt+0")
        await settle(pilot)
        shown = dialog(app)
        assert shown is not None and shown.windows[0] is app.servers  # the one on top first
        assert local_window in shown.windows
        for _ in range(shown.windows.index(local_window)):
            await pilot.press("down")
        await pilot.press("enter")
        await settle(pilot)
        assert shown.chosen is local_window and dialog(app) is None and app.active_window() is local_window
    run(local, check)


def test_in_a_console_with_the_keyboard_alt_0_goes_to_the_program(local):
    async def check(app, pilot):
        app.run_command(CM_NEW_CONSOLE)
        await settle(pilot)
        [window] = console.all_consoles(app)
        [channel] = local["local_channels"]
        assert app.focused is window.view
        await pilot.press("alt+0")
        await settle(pilot)
        assert dialog(app) is None and channel.sent  # the program got it, not the desktop
        sent = len(channel.sent)
        await pilot.press("ctrl+right_square_bracket")  # Ctrl+]: the keyboard back to the desktop
        await settle(pilot)
        assert window.view.released
        await pilot.press("alt+0")
        await settle(pilot)
        assert dialog(app) is not None and len(channel.sent) == sent
    run(local, check)


def test_cascade_staggers_the_windows_and_tile_lays_them_side_by_side(local):
    async def check(app, pilot):
        for _ in range(2):
            app.run_command(CM_NEW_CONSOLE)
            await settle(pilot)
        app.run_command(CM_TILE)
        await settle(pilot)
        app.run_command(CM_CASCADE)
        await settle(pilot)
        corners = [(w.region.x, w.region.y) for w in app.windows()]
        assert len(corners) == 3 and len(set(corners)) == 3
        assert len({x for x, _ in corners}) == 3 and len({y for _, y in corners}) == 3  # each one a step further
    run(local, check)
