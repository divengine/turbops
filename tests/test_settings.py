# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's settings (the colours) and Options > Colors, headless."""
import asyncio
import json
import os
import sys

from textual_vision.constants import Command
from turboframe.ui import themes
from turboframe.ui.colors import ColorsDialog

from turbops.core.home import Home
from turbops.core.settings import Settings
from turbops.desktop.app import CM_COLORS, TurbopsApp


def test_settings_keep_only_the_colours(tmp_path):
    store = Settings(tmp_path / "settings.json")
    assert store.load() == {}  # no file: no settings
    store.save({"palette": "borland", "colors": "256", "password": "x", "palette2": 1})
    assert store.load() == {"palette": "borland", "colors": "256"}
    assert "password" not in store.path.read_text(encoding="utf-8")
    if sys.platform != "win32":
        assert os.stat(store.path).st_mode & 0o077 == 0  # private to the user


def test_a_broken_file_reads_as_no_settings(tmp_path):
    store = Settings(tmp_path / "settings.json")
    for text in ("{not json", "[1, 2]", '{"palette": 3}'):
        store.path.write_text(text, encoding="utf-8")
        assert store.load() == {}


def run(home, check):
    async def go():
        app = TurbopsApp(home)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await check(app, pilot)
    asyncio.run(go())


def test_options_colors_keeps_the_theme_for_the_next_start(tmp_path):
    home = Home(tmp_path / "t")
    home.prepare()
    other = next(name for name in themes.THEMES if name != themes.DEFAULT)

    async def check(app, pilot):
        options = app.init_menu_bar().items[2]
        assert options.plain_name == "Options" and options.sub_menu.items[0].command == CM_COLORS
        app.run_command(CM_COLORS)
        for _ in range(10):
            await pilot.pause()
        [dialog] = app.screen.query(ColorsDialog)
        dialog.themes.value = 1 << dialog.names.index(other)  # chosen in the list, then OK
        dialog.end_modal(Command.OK)
        for _ in range(10):
            await pilot.pause()
        assert app.theme == other
    run(home, check)
    assert Settings(home.settings).load()["palette"] == other
    started = TurbopsApp(home)
    assert started.theme == other


def test_the_server_list_is_a_cyan_window_with_the_focus(tmp_path):
    home = Home(tmp_path / "t")
    home.prepare()

    async def check(app, pilot):
        assert app.servers.palette == "cyan" and "-palette-cyan" in app.servers.classes
        assert app.focused is app.servers.list  # the chosen server drawn as focused: cyan on black
    run(home, check)


def test_the_audit_retention_is_kept_only_as_a_whole_number_of_days(tmp_path):
    store = Settings(tmp_path / "settings.json")
    for value, kept in ((30, 30), (0, None), (36501, None), ("30", None), (True, None), (1.5, None)):
        store.path.write_text(json.dumps({"audit_days": value}), encoding="utf-8")
        assert store.load().get("audit_days") == kept
    store.save({"palette": "borland", "audit_days": 90})  # Options > Colors keeps it
    assert store.load() == {"palette": "borland", "audit_days": 90}


def test_the_desktop_prunes_the_audit_record_at_start(tmp_path):
    from datetime import datetime, timedelta, timezone

    from turbops.core.audit import Audit
    home = Home(tmp_path)
    home.prepare()
    audit = Audit(home.database, "0.0.1")
    for host in ("old", "open"):
        record = audit.start("connection.open", host=host, parameters={"purpose": "console", "method": "agent"})
        if host == "old":
            audit.end(record, "success")
    import sqlite3
    with sqlite3.connect(home.database) as db:  # the old one ended 400 days ago
        db.execute("UPDATE audit SET ended = ? WHERE host = 'old'",
                   ((datetime.now(timezone.utc) - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),))
    db.close()
    Settings(home.settings).save({"audit_days": 500})

    async def go(expected):
        app = TurbopsApp(home)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            assert [r.host for r in Audit(home.database, "x").records()] == expected
    asyncio.run(go(["old", "open"]))  # 400 days is within 500
    Settings(home.settings).save({})
    asyncio.run(go(["open"]))  # and older than 365, the default


def test_web_consoles_is_kept_only_as_true_or_false(tmp_path):
    store = Settings(tmp_path / "settings.json")
    for value, kept in ((False, {"web_consoles": False}), (True, {"web_consoles": True}), ("no", {}), (0, {})):
        store.path.write_text(json.dumps({"web_consoles": value}), encoding="utf-8")
        assert store.load() == kept
