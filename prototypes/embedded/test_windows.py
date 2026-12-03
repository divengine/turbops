# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows on the desktop: fake channels, and a real OpenSSH server if TURBOPS_SSH is folder|port|user."""
import asyncio
import os
import time

import pytest
from textual import events
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import DeskTop

from channels import FakeChannel, SshChannel
from emulator import Emulator
from view import TerminalView, TerminalWindow
from vt import VtAdapter

SSH = os.environ.get("TURBOPS_SSH")
real = pytest.mark.skipif(not SSH, reason="no test server")


class Desk(DesktopApp):
    copied = ""

    def copy_to_clipboard(self, text):
        self.copied = text
        super().copy_to_clipboard(text)

    async def add(self, channel, title="t", at=(0, 0), size=(90, 28), **kw):
        view = TerminalView(channel, VtAdapter(Emulator(80, 24)), **kw)
        window = TerminalWindow(title, view)
        window.styles.offset, window.styles.width, window.styles.height = at, size[0], size[1]
        await self.query_one(DeskTop).mount(window)
        view.focus()
        return view


async def until(pilot, ok, what, secs=15):
    end = time.perf_counter() + secs
    while not ok():
        assert time.perf_counter() < end, what() if callable(what) else what
        await pilot.pause(0.03)


def seen(v):
    return lambda: f"ended={v.ended} error={v.error!r} modes={v.adapter.modes}\n{v.emulator.text()}"


async def press(pilot, v, keys):
    for k in keys:
        v.post_message(events.Key(k, k if len(k) == 1 else " " if k == "space" else None))
        await pilot.pause(0.02)


def go(coro, secs=100):
    asyncio.run(asyncio.wait_for(coro, secs))


async def ssh(command):
    folder, port, user = SSH.split("|")
    return await SshChannel.open("127.0.0.1", int(port), user, f"{folder}/user", f"{folder}/known_hosts", command)


def test_paste_asks_before_running():
    async def run():
        app, asked = Desk(), []
        async with app.run_test(size=(100, 35)) as pilot:
            ch = FakeChannel()
            v = await app.add(ch, confirm=lambda t: asked.append(t) or False)
            await pilot.pause()
            v.post_message(events.Paste("rm x\n"))
            await pilot.pause()
            assert asked == ["rm x\n"] and b"rm" not in ch.written
            ch.queue.put_nowait(b"\x1b[?2004h")
            await until(pilot, lambda: 2004 in v.adapter.modes, "mode")
            v.post_message(events.Paste("rm x\n"))
            await pilot.pause()
            assert ch.written.endswith(b"\x1b[200~rm x\r\x1b[201~") and len(asked) == 1
    go(run())


def test_mouse_selection_and_clipboard():
    async def run():
        app = Desk()
        async with app.run_test(size=(100, 35)) as pilot:
            ch = FakeChannel()
            v = await app.add(ch)
            ch.queue.put_nowait(b"hello world")
            await until(pilot, lambda: "hello" in v.emulator.text(), "text")
            await pilot.mouse_down(v, offset=(0, 0))
            await pilot.hover(v, offset=(4, 0))
            await pilot.mouse_up(v, offset=(4, 0))
            await pilot.pause()
            assert app.copied == "hello" and ch.written == b""
            ch.queue.put_nowait(b"\x1b[?1002;1006h")
            await until(pilot, lambda: v.adapter.wants_mouse, "mode")
            await pilot.mouse_down(v, offset=(2, 3))
            await pilot.mouse_up(v, offset=(2, 3))
            await pilot.pause()
            assert ch.written == b"\x1b[<0;3;4M\x1b[<0;3;4m"
            ch.queue.put_nowait(b"\x1b[?1002l" + b"".join(b"%d\r\n" % i for i in range(200)))
            await until(pilot, lambda: "199" in v.emulator.text(), "lines")
            v.post_message(events.MouseScrollUp(v, 1, 1, 0, 0, 0, False, False, False))
            await pilot.pause()
            assert v.back == 3
    go(run())


def test_colours_are_drawn():
    async def run():
        app = Desk()
        async with app.run_test(size=(100, 35)) as pilot:
            ch = FakeChannel()
            v = await app.add(ch)
            ch.queue.put_nowait("\x1b[1;4;38;2;10;200;30;48;5;21mA\x1b[0m漢B".encode())
            await until(pilot, lambda: "B" in v.emulator.text(), "text")
            strip = v.render_line(0)
            a = next(s for s in strip if "A" in s.text).style
            assert tuple(a.color.triplet) == (10, 200, 30) and a.bgcolor.number == 21 and a.bold and a.underline
            assert strip.cell_length == v.size.width and "漢B" in strip.text
    go(run())


def test_eight_windows_load_and_cleanup():
    async def run():
        app, chans = Desk(), [FakeChannel() for _ in range(8)]
        async with app.run_test(size=(160, 50)) as pilot:
            views = [await app.add(c, f"w{i}", (i * 8, i * 2), (80, 24)) for i, c in enumerate(chans)]
            await pilot.pause()
            block = b"\x1b[32msome coloured log output\x1b[0m and more text to fill the line\r\n" * 7000
            for c in chans * 5:
                c.queue.put_nowait(block)
            total, slow, n, start = len(block) * 5, 0.0, 0, time.perf_counter()
            while any(v.received < total for v in views) and time.perf_counter() - start < 60:
                had, t = len(chans[-1].written), time.perf_counter()
                views[-1].post_message(events.Key("a", "a"))
                while len(chans[-1].written) == had and time.perf_counter() - t < 5:
                    await asyncio.sleep(0.001)
                slow, n = max(slow, time.perf_counter() - t), n + 1
                await asyncio.sleep(0.02)
            print(f"RESULT 8 windows, {total * 8 / 1e6:.0f} MB in {time.perf_counter() - start:.1f} s, "
                  f"{n} keys, slowest {slow * 1000:.0f} ms")
            assert all(v.received >= total and v.error is None for v in views)
            tasks = [v.pumping for v in views]
        assert all(c.closed for c in chans) and all(t.done() for t in tasks)
        assert slow < 0.2
    go(run(), 120)


HELLO = list("echo") + ["space"] + list("in-$((40+2))-ok") + ["enter"]
APPS = {"vim": ("env HOME=/tmp LC_ALL=C.UTF-8 vim -u NONE -N", list("ihiñ") + ["escape"], "hiñ", list(":q!") + ["enter"]),
        "tmux": ("env HOME=/tmp LC_ALL=C.UTF-8 tmux -L proto -f /dev/null new sh", HELLO, "in-42-ok", list("exit") + ["enter"]),
        "byobu": ("HOME=$(mktemp -d) LC_ALL=C.UTF-8 byobu-tmux -L protob new sh", HELLO, "in-42-ok", list("exit") + ["enter"]),
        "htop": ("env HOME=/tmp LC_ALL=C.UTF-8 htop", [], "PID", ["f10"])}


@real
@pytest.mark.parametrize("name", APPS)
def test_real_applications(name):
    command, keys, want, leave = APPS[name]

    async def run():
        app = Desk()
        async with app.run_test(size=(120, 40)) as pilot:
            v = await app.add(await ssh(command), name, size=(100, 30))
            see = seen(v)
            await until(pilot, lambda: v.emulator.text().strip(), see)
            await pilot.pause(1)
            await press(pilot, v, keys)
            await until(pilot, lambda: want in v.emulator.text(), see)
            window = v.screen.query_one(TerminalWindow)
            window.styles.width, window.styles.height = 72, 20
            await until(pilot, lambda: v.emulator.cols <= 72, "no resize")
            await pilot.pause(1)
            await until(pilot, lambda: want in v.emulator.text(), see)
            await press(pilot, v, leave)
            await until(pilot, lambda: v.ended, see)
            assert v.error is None
    go(run())


@real
def test_real_paste_and_ctrl_c():
    async def run():
        app = Desk()
        async with app.run_test(size=(120, 40)) as pilot:
            v = await app.add(await ssh("env HOME=/tmp TERM=xterm-256color bash --norc --noprofile -i"), size=(100, 30))
            see = seen(v)
            await until(pilot, lambda: 2004 in v.adapter.modes, see)
            v.post_message(events.Paste("echo one-$((1+1))\necho two-$((2+2))\n"))
            await until(pilot, lambda: "echo two-" in v.emulator.text(), see)
            await pilot.pause(0.5)
            assert "one-2" not in v.emulator.text(), see()
            await press(pilot, v, ["enter"])
            await until(pilot, lambda: "two-4" in v.emulator.text(), see)
            v.post_message(events.Paste("echo go-$((5+5)); sleep 300"))
            await press(pilot, v, ["enter"])
            await until(pilot, lambda: "go-10" in v.emulator.text(), see)
            await press(pilot, v, ["ctrl+c"])
            await pilot.pause(0.5)
            v.post_message(events.Paste("echo after-$((3+3))"))
            await press(pilot, v, ["enter"])
            await until(pilot, lambda: "after-6" in v.emulator.text(), see)
    go(run())


@real
def test_real_mouse_and_arrows_in_vim():
    async def run():
        app = Desk()
        async with app.run_test(size=(120, 40)) as pilot:
            command = "env HOME=/tmp vim -u NONE -N -c 'set mouse=a ttymouse=sgr' -c 'call setline(1, range(1,50))'"
            v = await app.add(await ssh(command), size=(100, 30))
            see = seen(v)
            await until(pilot, lambda: v.adapter.wants_mouse and "12" in v.emulator.text(), see)
            await pilot.pause(1)
            await pilot.click(v, offset=(0, 9))
            await until(pilot, lambda: v.emulator.cursor[1] == 9, see)
            await press(pilot, v, ["down"])
            await until(pilot, lambda: v.emulator.cursor[1] == 10, see)
    go(run())


@real
def test_real_sessions_end_on_the_server():
    async def run():
        async def left():
            c = await ssh("sleep 5")
            done = await c.connection.run("pgrep -fc '^sleep 98765' || true")
            await c.close()
            return int(done.stdout)
        app = Desk()
        async with app.run_test(size=(160, 50)) as pilot:
            views = [await app.add(await ssh(f"exec sleep 98765{i}"), f"w{i}", (i * 5, i), (60, 20)) for i in range(5)]
            await pilot.pause(1)
            assert await left() == 5
            tasks = [v.pumping for v in views]
        assert all(t.done() for t in tasks)
        end = time.perf_counter() + 10
        while (n := await left()) and time.perf_counter() < end:
            await asyncio.sleep(0.3)
        print("RESULT left on the server after closing 5 windows:", n)
        assert n == 0
    go(run())


@real
def test_real_load():
    async def run():
        app = Desk()
        async with app.run_test(size=(120, 40)) as pilot:
            command = "yes 'some ordinary log text to fill the line up' | head -c 20000000; echo; echo DO''NE; cat"
            v = await app.add(await ssh(command), size=(100, 30))
            slow, start = 0.0, time.perf_counter()
            while "DONE" not in v.emulator.text() and time.perf_counter() - start < 60:
                t = time.perf_counter()
                await asyncio.sleep(0.01)
                slow = max(slow, time.perf_counter() - t - 0.01)
            print(f"RESULT real SSH, {v.received / 1e6:.0f} MB in {time.perf_counter() - start:.1f} s, "
                  f"longest the interface was busy {slow * 1000:.0f} ms")
            assert "DONE" in v.emulator.text() and slow < 0.2
    go(run())
