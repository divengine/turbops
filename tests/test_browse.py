# SPDX-License-Identifier: GPL-3.0-or-later
"""The server dialog's Browse, with TurboFrame's file dialog (0.7.0): a wide file name stays in its column, a
folder that cannot be read is refused with a message, and the chosen key file goes into the dialog."""
import asyncio
import os
import sys
from pathlib import Path

import pytest
from turboframe.ui.dialogs import FileDialog

from turbops.core.home import Home
from turbops.desktop.app import CM_ADD, TurbopsApp
from turbops.desktop.servers import KEY_FILE, ServerDialog

WIDE = "鍵" * 40 + ".key"  # 80 cells: wider than the file list


async def settle(pilot, n=15):
    for _ in range(n):
        await pilot.pause()


@pytest.mark.skipif(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="needs a folder its user cannot read (POSIX, not root)")
def test_browse_shows_a_wide_name_in_its_column_and_refuses_a_folder_it_cannot_read(tmp_path, monkeypatch):
    user = tmp_path / "user"
    ssh = user / ".ssh"
    ssh.mkdir(parents=True)
    (ssh / WIDE).write_text("not a key", encoding="utf-8")
    locked = ssh / "locked"
    locked.mkdir()
    locked.chmod(0)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: user))
    home = Home(tmp_path / "t")
    home.prepare()

    async def go():
        app = TurbopsApp(home)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            app.run_command(CM_ADD)
            await settle(pilot)
            [dialog] = app.screen.query(ServerDialog)
            dialog.run_worker(dialog._browse(), exclusive=True)
            await settle(pilot)
            [files] = app.screen.query(FileDialog)
            assert files.directory == ssh.resolve()
            assert set(files._entries) >= {WIDE, "locked/"}
            width = files.list.size.width
            row = files._entries.index(WIDE) - files.list.top_item
            assert files.list.render_line(row).cell_length == width  # cut by cells: it does not overflow
            assert files.go_to(locked) is False and files.directory == ssh.resolve()
            assert "Cannot read" in files.info_lines[1]
            files.accept(WIDE)
            await settle(pilot)
            assert not app.screen.query(FileDialog)
            assert dialog.key_line.data == str(ssh.resolve() / WIDE) and dialog.auth.value == KEY_FILE
    try:
        asyncio.run(go())
    finally:
        locked.chmod(0o700)  # so pytest can remove it
