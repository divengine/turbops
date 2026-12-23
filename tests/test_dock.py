# SPDX-License-Identifier: GPL-3.0-or-later
"""Window > Dock list and the server list's place kept for the next start, headless; consoles with a FakeChannel."""
import json

from test_console import settle, world  # noqa: F401  (the fixture)
from test_local_console import local, run  # noqa: F401  (the fixture)
from turbops.core.settings import Settings
from turbops.desktop import console
from turbops.desktop.app import CM_DOCK, CM_NEW_CONSOLE, CM_TILE, DOCK_SIZE


def place(window, app):
    return (window.region.x - app.desktop.region.x, window.region.y - app.desktop.region.y, *window.outer_size)


def test_the_window_menu_offers_dock_list(local):
    async def check(app, pilot):
        items = [i for i in app.init_menu_bar().items[1].sub_menu.items if hasattr(i, "command")]
        assert [i.name.replace("~", "") for i in items if i.command == CM_DOCK] == ["Dock list"]
        assert not app.command_problems()
    run(local, check)


def test_docked_the_list_keeps_the_left_edge_and_tile_goes_beside_it(local):
    async def check(app, pilot):
        for _ in range(2):
            app.run_command(CM_NEW_CONSOLE)
            await settle(pilot)
        app.run_command(CM_DOCK)
        await settle(pilot)
        width, height = app.desktop.size
        assert app.desktop.docked_side(app.servers) == "left"
        assert place(app.servers, app) == (0, 0, DOCK_SIZE, height)
        app.run_command(CM_TILE)
        await settle(pilot)
        for window in console.all_consoles(app):
            x, _y, w, _h = place(window, app)
            assert x >= DOCK_SIZE and x + w <= width  # beside the list, never over it
        app.run_command(CM_DOCK)  # free again, where it is
        await settle(pilot)
        assert app.desktop.docked_side(app.servers) is None and app.dock is None
        assert place(app.servers, app)[:2] == (0, 0)
    run(local, check)


def test_a_docked_list_is_docked_again_at_the_next_start(local):
    async def first(app, pilot):
        app.run_command(CM_DOCK)
        await settle(pilot)
        app.servers.styles.width = 52  # the user dragged it wider
        await settle(pilot)
        app.keep_place()

    async def second(app, pilot):
        await settle(pilot)
        assert app.desktop.docked_side(app.servers) == "left"
        assert place(app.servers, app) == (0, 0, 52, app.desktop.size[1])
    run(local, first)
    saved = Settings(local["home"].settings).load()
    assert saved["dock"] == "left" and saved["dock_size"] == 52
    run(local, second)


def test_a_free_list_comes_back_where_it_was(local):
    async def first(app, pilot):
        app.run_command(CM_NEW_CONSOLE)  # a console is not kept: its session ends with Turbops
        await settle(pilot)
        app.servers.styles.offset = (7, 3)
        app.servers.styles.width, app.servers.styles.height = 60, 15
        await settle(pilot)
        app.keep_place()

    async def second(app, pilot):
        await settle(pilot)
        assert app.desktop.docked_side(app.servers) is None
        assert place(app.servers, app) == (7, 3, 60, 15)
    run(local, first)
    saved = Settings(local["home"].settings).load()
    assert "dock" not in saved and [w["key"] for w in saved["layout"]["windows"]] == ["servers"]
    run(local, second)


def test_the_settings_keep_the_place_beside_the_colours_and_drop_what_is_broken(tmp_path):
    store = Settings(tmp_path / "settings.json")
    layout = {"version": 1, "size": [120, 38],
              "windows": [{"key": "servers", "x": 1, "y": 2, "width": 50, "height": 20, "zoomed": False}]}
    store.save({"palette": "borland", "dock": "left", "dock_size": 44, "layout": layout})
    data = store.load()
    assert data["dock"] == "left" and data["dock_size"] == 44 and data["palette"] == "borland"
    assert data["layout"]["windows"] == layout["windows"]
    data["colors"] = "256"  # Options > Colors loads, changes its keys and saves: the place stays
    store.save(data)
    assert store.load()["dock_size"] == 44
    store.path.write_text(json.dumps({"dock": "top", "dock_size": True, "layout": [1], "palette": "x"}),
                          encoding="utf-8")
    assert store.load() == {"palette": "x"}
    store.path.write_text(json.dumps({"dock_size": 5000, "layout": {"windows": [3, {"key": 1}]}}), encoding="utf-8")
    assert store.load() == {"layout": {"version": 0, "windows": []}}
