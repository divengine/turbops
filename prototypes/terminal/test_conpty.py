# SPDX-License-Identifier: GPL-3.0-or-later
"""The Windows terminal (ConPTY) through pywinpty, shown by each emulator. Windows only."""
import os
import shutil
import sys
import threading
import time

import pytest

from adapters import ALL

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
MAKES = [m for m in ALL if m.name in os.environ.get("EMULATORS", "pyte pyavt bittty").split()]


class Session:
    def __init__(self, argv, make):
        from winpty import PtyProcess
        self.e = make(100, 30)
        self.lock = threading.Lock()
        self.p = PtyProcess.spawn(argv, dimensions=(30, 100))
        self.sent = 0
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while True:
            try:
                data = self.p.read(4096)
            except (EOFError, OSError):
                return
            if data:
                with self.lock:
                    self.e.feed(data.encode() if isinstance(data, str) else data)
                    new = self.e.replies[self.sent:]
                    self.sent += len(new)
                for r in new:
                    self.p.write(r.decode("latin-1"))

    def text(self):
        with self.lock:
            return self.e.text()

    def until(self, ok, what, secs=20):
        end = time.time() + secs
        while time.time() < end:
            if ok():
                return
            time.sleep(0.05)
        raise AssertionError(f"{what}; screen:\n{self.text()}\nerrors {self.e.errors[:2]}")


@pytest.fixture
def opened():
    all_ = []

    def make(argv, emulator):
        all_.append(Session(argv, emulator))
        return all_[-1]
    yield make
    for s in all_:
        if s.p.isalive():
            s.p.terminate(force=True)


@pytest.mark.parametrize("make", MAKES, ids=lambda m: m.name)
def test_cmd(make, opened):
    s = opened("cmd.exe /q /k prompt $G", make)
    s.until(lambda: ">" in s.text(), "no prompt")
    s.p.write("set /a 40+2\r\n")
    s.until(lambda: "\n42" in s.text() or "42>" in s.text(), "no answer")
    s.p.setwinsize(20, 80)
    with s.lock:
        s.e.resize(80, 20)
    s.p.write("mode con\r\n")
    s.until(lambda: "80" in s.text(), "no resize")
    s.p.write("ping -n 60 127.0.0.1\r\n")
    s.until(lambda: "TTL=" in s.text(), "ping did not answer")
    s.p.write("\x03")
    s.p.write("set /a 1000+234\r\n")
    s.until(lambda: "1234" in s.text(), "Ctrl+C did not stop ping")
    s.p.write("exit\r\n")
    s.until(lambda: not s.p.isalive(), "did not exit")


@pytest.mark.parametrize("make", MAKES, ids=lambda m: m.name)
def test_vim(make, opened):
    vim = shutil.which("vim") or r"C:\Program Files\Git\usr\bin\vim.exe"
    if not os.path.exists(vim):
        pytest.skip("no vim")
    if make.name == "pyavt":
        pytest.xfail("blank screen: seen on Windows; pyavt+answers tests the likely cause")
    s = opened([vim, "-u", "NONE", "-N"], make)
    s.until(lambda: "~" in s.text(), "no vim")
    s.p.write("ihello \u00f1")
    s.until(lambda: "hello \u00f1" in s.text(), "no text")
    s.p.write("\x1b")
    time.sleep(1)  # vim waits to tell Escape from the start of a key code
    s.p.write(":q!\r")
    s.until(lambda: not s.p.isalive(), "did not exit")


def test_closing_leaves_no_child(opened):
    import psutil
    s = opened("cmd.exe /q /c ping -n 120 127.0.0.1", MAKES[0])
    s.until(lambda: psutil.Process(s.p.pid).children(recursive=True), "no child")
    family = [psutil.Process(s.p.pid), *psutil.Process(s.p.pid).children(recursive=True)]
    s.p.terminate(force=True)
    s.p.close(force=True)
    gone, alive = psutil.wait_procs(family, timeout=10)
    print("RESULT left after close:", [p.name() for p in alive])
    for p in alive:
        p.kill()
    assert alive == []
