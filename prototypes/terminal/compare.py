# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare the emulators: python compare.py [sequences|apps]. Prints JSON. Not product code."""
import json
import os
import sys
import time

from adapters import ALL


def sequences(make):
    out = {}

    def check(name, data, ok):
        try:
            e = make(20, 5)
            for i in range(0, len(data), 7):  # split, as a network does
                e.feed(data[i:i + 7])
            out[name] = "error: " + e.errors[0] if e.errors else bool(ok(e))
        except Exception as x:
            out[name] = "error: " + repr(x)

    check("alternate screen restores", b"MAIN\x1b[?1049h\x1b[2JALT\x1b[?1049l", lambda e: "MAIN" in e.text() and "ALT" not in e.text())
    check("alternate screen shows", b"MAIN\x1b[?1049h\x1b[2J\x1b[HALT", lambda e: "ALT" in e.text() and "MAIN" not in e.text())
    check("curly underline leaves no text", b"\x1b[4:3mX\x1b[0m", lambda e: e.text().strip() == "X")
    check("private SGR ignored", b"\x1b[>4;2mX", lambda e: e.text().strip() == "X")
    check("OSC title and clipboard leave no text", b"\x1b]0;t\x07\x1b]52;c;aGk=\x07X", lambda e: e.text().strip() == "X")
    check("wide character is 2 cells", "漢x".encode(), lambda e: "漢x" in e.text().replace("漢 x", "漢x"))
    check("emoji", "\U0001f600x".encode(), lambda e: "\U0001f600" in e.text())
    check("combining accent", "éx".encode(), lambda e: "éx" in e.text() or "éx" in e.text())
    check("24-bit colour", b"\x1b[38;2;1;2;3mA", lambda e: any(s in e.rgb(0, 0).lower().replace(" ", "") for s in ("010203", "1,2,3", "r:1,g:2,b:3")))
    check("scroll region", b"\x1b[1;2r\x1b[1;1Ha\r\nb\r\nc\x1b[r\x1b[5;1Hz", lambda e: [l.strip() for l in e.text().split("\n")][:2] == ["b", "c"] and "z" in e.text())
    check("answers cursor position", b"\x1b[3;4H\x1b[6n", lambda e: b"\x1b[3;4R" in b"".join(e.replies))
    check("answers device attributes", b"\x1b[c", lambda e: bool(e.replies))
    check("scrollback kept", b"".join(b"%d\r\n" % i for i in range(50)), lambda e: e.scrollback() is not None and e.scrollback() > 20)
    check("hostile input survives", b"\x1b[99999999;99999999H\x1b[999999999@\x1b[99999999L\x1bP" + b"x" * 50000 + b"\x1b\\\x18\x1b[HOK", lambda e: "OK" in e.text())
    e = make(20, 5)
    try:
        e.feed(b"hello"); e.resize(40, 10); e.feed(b"\x1b[10;40HZ")
        out["resize"] = "error: " + e.errors[0] if e.errors else "Z" in e.text() and "hello" in e.text()
    except Exception as x:
        out["resize"] = "error: " + repr(x)
    data = b"\x1b[32mline of ordinary log output with some colour\x1b[0m and more text to fill it out\r\n" * 10000
    e = make(120, 40)
    t = time.perf_counter(); worst = 0.0
    for i in range(0, len(data), 16384):
        u = time.perf_counter(); e.feed(data[i:i + 16384]); worst = max(worst, time.perf_counter() - u)
    out["MB per second"] = round(len(data) / 1e6 / (time.perf_counter() - t), 2)
    out["slowest 16 KB, ms"] = round(worst * 1000, 1)
    t = time.perf_counter()
    for _ in range(20):
        e.text()
    out["read a 120x40 screen, ms"] = round((time.perf_counter() - t) * 50, 2)
    return out


def apps(make):
    import fcntl, pty, select, shutil, signal, struct, subprocess, termios
    cases = {"vim": (["vim", "-u", "NONE", "-N"], [b"ihello \xc3\xb1 \xe6\xbc\xa2", b"\x1b", b":set nu\r"], "hello", b":q!\r"),
             "tmux": (["tmux", "-L", "proto", "-f", "/dev/null", "new", "sh"], [b"echo in-$((40+2))-tmux\r"], "in-42-tmux", b"exit\r"),
             "byobu": (["byobu-tmux", "-L", "protob", "new", "sh"], [b"echo in-$((40+2))-byobu\r"], "in-42-byobu", b"exit\r"),
             "htop": (["htop"], [], "PID", b"q")}
    out = {}
    for name, (argv, keys, want, leave) in cases.items():
        if not shutil.which(argv[0]):
            out[name] = "not installed"; continue
        e = make(100, 30); m, s = pty.openpty()
        size = lambda c, r: fcntl.ioctl(m, termios.TIOCSWINSZ, struct.pack("HHHH", r, c, 0, 0))
        size(100, 30)
        p = subprocess.Popen(argv, stdin=s, stdout=s, stderr=s, start_new_session=True,
                             preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(s); sent = 0

        def pump(secs, until=None):
            nonlocal sent
            end = time.time() + secs
            while time.time() < end:
                if select.select([m], [], [], .05)[0]:
                    try: e.feed(os.read(m, 65536))
                    except OSError: return
                    new = e.replies[sent:]; sent += len(new)
                    for r in new:
                        try: os.write(m, r)
                        except OSError: return
                elif until and until(): return
        r = {}
        try:
            pump(4, lambda: e.text().strip())
            pump(.4)
            for k in keys:
                os.write(m, k); pump(.5)
            pump(4, lambda: want in e.text()); r["draws"] = want in e.text()
            e.resize(80, 20); size(80, 20)
            pump(1.5); r["after resize"] = want in e.text()
            os.write(m, leave); pump(3, lambda: p.poll() is not None)
        except Exception as x:
            r["exception"] = repr(x)
        try:
            p.wait(3); r["exits by itself"] = True
        except subprocess.TimeoutExpired:
            r["exits by itself"] = False
            os.killpg(p.pid, signal.SIGKILL); p.wait()
        os.close(m)
        r["errors"] = len(e.errors); r["first error"] = e.errors[0][:100] if e.errors else None
        out[name] = r
    for sock in ("proto", "protob"):
        if shutil.which("tmux"):
            subprocess.run(["tmux", "-L", sock, "kill-server"], stderr=subprocess.DEVNULL)
    return out


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "sequences"
    results = {"platform": sys.platform, "python": sys.version.split()[0]}
    for make in ALL:
        try:
            results[make.name] = {"sequences": sequences, "apps": apps}[what](make)
        except Exception as x:
            results[make.name] = "cannot run: " + repr(x)
    print(json.dumps(results, indent=1))
