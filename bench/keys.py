# SPDX-License-Identifier: GPL-3.0-or-later
"""How long a key takes to show, with several busy consoles on a loaded computer (roadmap step C10, issue 11).

    python bench/keys.py [--windows 8] [--into busy|quiet] [--runs 10] [--seconds 10] [--load N] [--json FILE]

Turbops's own desktop, headless (Textual's test pilot, as the tests run it), with ``--windows`` server consoles
(``ServerConsole``, TurboFrame's console and the pyavt emulator). Each console's channel is a server that never
stops writing coloured log lines: it keeps the channel's read-ahead full (``MAX_AHEAD``, 1 MiB) and each read
returns at most ``MAX_READ`` (64 KiB), as a real channel does. A key is typed every 50 ms in a console that has
the focus: with ``--into busy`` (the default) the last of those consoles, whose server echoes it after what it had
already written, as a shell behind ``yes`` would; with ``--into quiet`` one more console whose server writes
nothing but the echo, as a shell at its prompt next to the busy ones.

A key's time runs from the key event to the first time its console is drawn after the echo went through the
emulator, split in four:

- ``input``: the key event until its bytes are written to the channel;
- ``backlog``: until the channel returns the echo, which waits behind what was read ahead;
- ``emulator``: until the emulator has taken the echo;
- ``drawing``: until the console is next drawn.

``--load N`` starts N busy processes (an endless loop each) for the whole measurement and stops them after; the
load average is printed where the system has one. Each run is a new desktop in a new process (in one process the
runs slowed each other down: what a run left grew the next one's pauses); a run reports its middle and worst key,
and the end the middle of the middles and the worst of all. Nothing connects, no file is written but
``--json``. Heavy by design: run it where that is fine (the ``bench`` workflow), not on a small machine.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from textual import events
from turboframe.console.channel import MAX_AHEAD, MAX_READ
from turboframe.ui.console import ConsoleView

from turbops.core.home import Home
from turbops.core.inventory import load
from turbops.desktop.app import TurbopsApp
from turbops.desktop.console import ServerConsole

LINE = b"\x1b[32msome coloured log output\x1b[0m and more text to fill the line up to the end\r\n"
KEYS = "0123456789"  # not in LINE: the echo is found by its byte
PHASES = ("input", "backlog", "emulator", "drawing")


class Flood:
    """A server that never stops writing, and echoes what it is sent after what it already wrote."""

    def __init__(self, busy: bool = True) -> None:
        self.busy = busy
        self.ahead = bytearray(LINE * (MAX_AHEAD // len(LINE)) if busy else b"")
        self.waiting = asyncio.Event()
        self.closed = False
        self.marks: dict[int, dict[str, float]] = {}  # an echoed byte: when it was written, read, fed
        self.echo_at: list[tuple[int, int]] = []  # (position in the stream, byte) of each echo not yet read
        self.read_total = 0

    async def read(self) -> bytes:
        await asyncio.sleep(0)  # a real channel's read gives the loop a turn
        while not self.busy and not self.ahead and not self.closed:  # a quiet server: only the echo
            self.waiting.clear()
            await self.waiting.wait()
        if self.closed:
            return b""
        data = bytes(self.ahead[:MAX_READ])
        del self.ahead[:MAX_READ]
        start, self.read_total = self.read_total, self.read_total + len(data)
        for position, byte in list(self.echo_at):
            if position < self.read_total:
                self.echo_at.remove((position, byte))
                mark = self.marks.get(byte)
                if mark is not None and "read" not in mark:
                    mark["read"] = time.perf_counter()
        while self.busy and len(self.ahead) < MAX_AHEAD:  # the server keeps writing
            self.ahead += LINE
        return data

    def write(self, data: bytes) -> None:
        if len(data) == 1 and chr(data[0]) in KEYS:  # a key typed (answers to the terminal's queries are longer)
            self.marks[data[0]] = {"written": time.perf_counter()}
            self.echo_at.append((self.read_total + len(self.ahead), data[0]))
        self.ahead += data
        self.waiting.set()

    def resize(self, cols: int, rows: int) -> None:
        pass

    async def close(self) -> None:
        self.closed = True
        self.waiting.set()

    def exit_status(self) -> int | None:
        return None


def busy() -> list[subprocess.Popen]:
    return [subprocess.Popen([sys.executable, "-c", "while True: pass"])]


def load_average() -> str:
    try:
        return "load average %.1f %.1f %.1f" % os.getloadavg()
    except (AttributeError, OSError):
        return "no load average on this system"


async def one_run(windows: int, seconds: float, into: str) -> list[dict[str, float]]:
    folder = Path(tempfile.mkdtemp(prefix="turbops-bench-"))
    home = Home(folder)
    home.prepare()
    home.inventory.write_text('version = 1\n[hosts.web1]\naddress = "192.0.2.10"\nuser = "deploy"\n', encoding="utf-8")
    host = load(home.inventory).hosts["web1"]
    app = TurbopsApp(home)
    keys: list[dict[str, float]] = []
    async with app.run_test(size=(200, 60)) as pilot:
        floods = [Flood() for _ in range(windows)] + ([Flood(busy=False)] if into == "quiet" else [])
        consoles = []
        for i, flood in enumerate(floods):
            window = ServerConsole(host, flood, number=app.free_number())
            app.insert_window(window)
            window.styles.offset, window.styles.width, window.styles.height = (i * 6, i * 2), 90, 28
            consoles.append(window)
        while any(c.view.session is None for c in consoles):
            await pilot.pause()
        view, flood = consoles[-1].view, floods[-1]
        app.raise_window(consoles[-1])
        view.focus()
        await pilot.pause()
        drawn: list[float] = []
        original = ConsoleView.render_line

        def render_line(self, y):
            if self is view:
                drawn.append(time.perf_counter())
            return original(self, y)
        ConsoleView.render_line = render_line
        assert view.has_focus, "the console typed in has the focus"
        feed = view.session.adapter.feed

        def fed(data):
            result = feed(data)
            now = time.perf_counter()
            for byte in KEYS.encode():
                mark = flood.marks.get(byte)
                if byte in data and mark is not None and "read" in mark and "fed" not in mark:
                    mark["fed"] = now
            return result
        view.session.adapter.feed = fed
        try:
            end, n = time.perf_counter() + seconds, 0
            while time.perf_counter() < end:
                key = KEYS[n % len(KEYS)]
                byte, n = ord(key), n + 1
                flood.marks.pop(byte, None)
                pressed = time.perf_counter()
                view.post_message(events.Key(key, key))
                deadline = pressed + 5
                while time.perf_counter() < deadline:
                    mark = flood.marks.get(byte, {})
                    if "fed" in mark and any(t > mark["fed"] for t in drawn):
                        draw = next(t for t in drawn if t > mark["fed"])
                        keys.append({"input": mark["written"] - pressed, "backlog": mark["read"] - mark["written"],
                                     "emulator": mark["fed"] - mark["read"], "drawing": draw - mark["fed"],
                                     "total": draw - pressed})
                        break
                    await asyncio.sleep(0.001)
                else:
                    keys.append({"total": float("inf")})
                drawn.clear()
                await asyncio.sleep(0.05)
        finally:
            ConsoleView.render_line = original
            for flood in floods:
                flood.closed = True
                flood.waiting.set()
    return keys


def ms(seconds: float) -> str:
    return "never" if seconds == float("inf") else f"{seconds * 1000:.0f} ms"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="How long a key takes to show with busy consoles (docs/speed.md).")
    p.add_argument("--windows", type=int, default=8, help="busy consoles")
    p.add_argument("--into", choices=("busy", "quiet"), default="busy",
                   help="type in the last busy console, or in one more console that writes nothing but the echo")
    p.add_argument("--runs", type=int, default=10)
    p.add_argument("--seconds", type=float, default=10.0, help="how long each run types keys")
    p.add_argument("--load", type=int, default=0, help="busy processes started for the measurement")
    p.add_argument("--json", type=Path, help="also write the results here")
    p.add_argument("--one", action="store_true", help=argparse.SUPPRESS)  # one run, its keys as JSON on stdout
    args = p.parse_args(argv)
    if args.one:
        print(json.dumps(asyncio.run(one_run(args.windows, args.seconds, args.into))))
        return 0
    workers = [w for _ in range(args.load) for w in busy()]
    try:
        time.sleep(3 if workers else 0)  # the load average starts to follow
        before = load_average()
        runs = []
        for i in range(args.runs):
            done = subprocess.run([sys.executable, __file__, "--one", "--windows", str(args.windows), "--into",
                                   args.into, "--seconds", str(args.seconds)], capture_output=True, text=True)
            if done.returncode != 0:
                print(done.stderr, file=sys.stderr)
                return 1
            keys = json.loads(done.stdout.strip().splitlines()[-1])  # Python reads its own Infinity
            totals = sorted(k["total"] for k in keys)
            worst = max(keys, key=lambda k: k["total"])
            runs.append({"keys": len(keys), "middle": statistics.median(totals), "worst": totals[-1],
                         "worst_split": {ph: worst.get(ph) for ph in PHASES}})
            split = ", ".join(f"{ph} {ms(worst[ph])}" for ph in PHASES if ph in worst)
            print(f"run {i + 1}: {len(keys)} keys, middle {ms(runs[-1]['middle'])}, worst {ms(totals[-1])} "
                  f"({split})", flush=True)
        after = load_average()
    finally:
        for w in workers:
            w.kill()
        for w in workers:
            w.wait()
    middle = statistics.median(r["middle"] for r in runs)
    worst = max(r["worst"] for r in runs)
    print(f"{platform.system()}, {os.cpu_count()} processors, {args.load} busy processes ({before}; at the end "
          f"{after}); {args.windows} busy windows, typing into a {args.into} one: middle of the middles "
          f"{ms(middle)}, worst {ms(worst)}")
    if args.json:
        args.json.write_text(json.dumps({"system": platform.system(), "processors": os.cpu_count(),
                                         "busy": args.load, "load_before": before, "load_after": after,
                                         "windows": args.windows, "into": args.into, "runs": runs, "middle": middle, "worst": worst},
                                        indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
