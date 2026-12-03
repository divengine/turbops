# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo starts in a real terminal (a PTY, or ConPTY on Windows), shows its screen and leaves."""
import os
import subprocess
import sys
import threading
import time

from emulator import Emulator
from vt import VtAdapter


def test_start_and_leave(tmp_path):
    key = tmp_path / "key"
    key.write_text("not a key")
    # Port 1 on this machine: nobody answers, so the demo must say it did not connect.
    argv = [sys.executable, "-W", "ignore", "demo.py", "--key", str(key), "--known-hosts", str(tmp_path / "k"), "me@127.0.0.1:1"]
    vt = VtAdapter(Emulator(100, 30))
    lock = threading.Lock()
    if sys.platform == "win32":
        from winpty import PtyProcess
        p = PtyProcess.spawn(argv, dimensions=(30, 100))
        read, write = lambda: p.read(4096).encode(), lambda b: p.write(b.decode())
        alive, stop = p.isalive, lambda: p.terminate(force=True)
    else:
        import fcntl
        import pty
        import struct
        import termios
        m, s = pty.openpty()
        fcntl.ioctl(m, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
        p = subprocess.Popen(argv, stdin=s, stdout=s, stderr=s, start_new_session=True, env={**os.environ, "TERM": "xterm-256color"})
        os.close(s)
        read, write = lambda: os.read(m, 4096), lambda b: os.write(m, b)
        alive, stop = lambda: p.poll() is None, p.kill

    def pump():
        while True:
            try:
                data = read()
            except (OSError, EOFError):
                return
            with lock:
                answer = vt.feed(data)
            if answer:
                try:
                    write(answer)
                except (OSError, EOFError):
                    return

    def screen():
        with lock:
            return vt.emulator.text()

    def until(ok, what):
        end = time.time() + 30
        while not ok():
            assert time.time() < end, f"{what}\n{screen()}"
            time.sleep(0.1)

    threading.Thread(target=pump, daemon=True).start()
    try:
        until(lambda: "Not connected" in screen() and "Session" in screen(), "no screen")
        write(b"\r")
        until(lambda: "Not connected" not in screen(), "the message stayed")
        time.sleep(0.5)
        write(b"\x11")  # Ctrl+Q, with no terminal open
        until(lambda: not alive(), "did not leave")
    finally:
        if alive():
            stop()
