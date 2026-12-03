# SPDX-License-Identifier: GPL-3.0-or-later
import asyncio
import os
import time

import pytest
from textual import events
from textual.app import App

from adapters import ALL
from widget import TerminalView


class Fake:
    """A channel with no SSH: proof that the widget does not need it."""

    def __init__(self):
        self.queue, self.written, self.sizes, self.closed = asyncio.Queue(), [], [], False

    async def read(self): return await self.queue.get()
    def write(self, data): self.written.append((time.perf_counter(), data))
    def resize(self, c, r): self.sizes.append((c, r))
    async def close(self): self.closed = True


CHOSEN = [m for m in ALL if m.name in os.environ.get("EMULATORS", "pyte pyavt pyghostty bittty").split()]


@pytest.mark.parametrize("make", CHOSEN, ids=lambda m: m.name)
def test_window(make):
    async def run():
        ch = Fake()

        class Demo(App):
            def compose(self):
                yield TerminalView(ch, make(80, 24))

        app = Demo()
        async with app.run_test(size=(100, 30)) as pilot:
            view = app.query_one(TerminalView)
            view.focus()
            await pilot.pause()
            assert ch.sizes[-1] == (100, 30)
            await pilot.press("ctrl+c")
            assert ch.written[-1][1] == b"\x03"
            view.post_message(events.Paste("rm x\x1b[201~\n"))
            await pilot.pause()
            assert ch.written[-1][1] == b"\x1b[200~rm x[201~\n\x1b[201~"
            line = b"\x1b[32msome coloured log output\x1b[0m and more text to fill the line\r\n"
            total = 20_000_000 if make.name != "pyte" else 1_000_000  # pyte is far too slow for 20 MB here
            block = (line * (1_000_000 // len(line) + 1))[:1_000_000]
            for _ in range(total // len(block)):
                ch.queue.put_nowait(block)
            start, slow, n = time.perf_counter(), 0.0, 0
            while view.received < total and time.perf_counter() - start < 60:
                before, sent = time.perf_counter(), len(ch.written)
                app.post_message(events.Key("a", "a"))
                while not any(d == b"a" for _, d in ch.written[sent:]):
                    if time.perf_counter() - before > 10:
                        break
                    await asyncio.sleep(0.001)
                slow = max(slow, time.perf_counter() - before)
                n += 1
                await asyncio.sleep(0.02)
            took = time.perf_counter() - start
            print(f"RESULT {make.name}: {view.received/1e6:.0f} of {total/1e6:.0f} MB in {took:.1f} s, {n} keys, slowest key {slow*1000:.0f} ms, errors {len(view.emulator.errors)}")
            task = view.pumping
            done = view.received >= total
        assert ch.closed and task.done()
        assert done, "did not finish in 60 s"
        assert slow < 0.2, f"slowest key {slow*1000:.0f} ms"

    asyncio.run(asyncio.wait_for(run(), 110))
