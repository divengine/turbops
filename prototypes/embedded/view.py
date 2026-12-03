# SPDX-License-Identifier: GPL-3.0-or-later
"""Part 4, the view: draws an emulator in a TurboFrame window. It knows no SSH and no pyavt."""
import asyncio
import time
from functools import lru_cache

from rich.segment import Segment
from rich.style import Style as RichStyle
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from turboframe.ui.windows import TVWindow

SLICE = 16384  # fed at once, so that keys are answered in between
FRAME = 0.05  # seconds between drawings while output arrives


def _name(c):
    if c is None:
        return None
    return f"rgb({c[0]},{c[1]},{c[2]})" if isinstance(c, tuple) else f"color({c})"


@lru_cache(4096)
def _rich(s):
    return RichStyle(color=_name(s.fg), bgcolor=_name(s.bg), bold=s.bold, dim=s.faint, italic=s.italic,
                     underline=s.underline, strike=s.strike, reverse=s.inverse)


class TerminalView(Widget, can_focus=True):
    DEFAULT_CSS = "TerminalView { width: 1fr; height: 1fr; background: black; color: #cccccc; }"

    class Ended(Message):
        """The session is over."""

        def __init__(self, view):
            super().__init__()
            self.view = view

    class Release(Message):
        """The user wants the desktop's menu (RELEASE)."""

    RELEASE = "ctrl+right_square_bracket"  # the one key that is not sent

    def __init__(self, channel, adapter, confirm=lambda text: False):
        super().__init__()
        self.channel, self.adapter, self.emulator, self.confirm = channel, adapter, adapter.emulator, confirm
        self.received, self.pumping, self.ended, self.back, self.error = 0, None, False, 0, None
        self._cells, self._select, self._button, self._cell = [], None, 0, None
        self._drawn, self._waiting = 0.0, False

    def changed(self):
        self._cells = []
        self.refresh()

    def output(self):
        """New output: drawn now, or soon if the last drawing was a moment ago."""
        if self._waiting:
            return
        wait = self._drawn + FRAME - time.monotonic()
        if wait <= 0:
            self._draw()
        else:
            self._waiting = True
            self.set_timer(wait, self._draw)

    def _draw(self):
        self._waiting, self._drawn = False, time.monotonic()
        self.changed()

    def on_mount(self):
        self.pumping = asyncio.create_task(self._pump())

    async def _pump(self):
        try:
            while data := await self.channel.read():
                for i in range(0, len(data), SLICE):
                    if answer := self.adapter.feed(data[i:i + SLICE]):
                        self.channel.write(answer)
                    self.output()
                    await asyncio.sleep(0)
                self.received += len(data)
        except Exception as e:
            self.error = e
        finally:
            self.ended = True
            self.post_message(self.Ended(self))

    async def on_unmount(self):
        if self.pumping:
            self.pumping.cancel()
            await asyncio.gather(self.pumping, return_exceptions=True)
        await self.channel.close()

    def render_line(self, y):
        if not self._cells:
            self._cells = self.emulator.rows_view(self.back)
        base = self.rich_style
        if y >= len(self._cells):
            return Strip.blank(self.size.width, base)
        cx, cy, shown = self.emulator.cursor
        here = shown and self.has_focus and not self.back and y == cy
        segments, run, kind, x = [], [], None, 0

        def flush():
            if run:
                style = base + _rich(kind[0])
                segments.append(Segment("".join(run), style + RichStyle(reverse=not style.reverse) if kind[1] else style))
                run.clear()

        for char, width, look in self._cells[y]:
            this = (look, (here and x == cx) or (self._select is not None and self._selected(x, y)))
            if this != kind:
                flush()
                kind = this
            run.append(char)
            x += width
        flush()
        return Strip(segments, x).adjust_cell_length(self.size.width, base)

    def on_resize(self, event):
        w, h = event.size
        if w > 1 and h > 1:
            if (w, h) != (self.emulator.cols, self.emulator.rows):
                self.emulator.resize(w, h)
                self.changed()
            self.channel.resize(w, h)

    def on_key(self, event):
        if event.key == self.RELEASE:
            event.stop()
            event.prevent_default()
            self.post_message(self.Release())
            return
        if data := self.adapter.key(event.key, event.character):
            self.back = 0
            self.changed()
            self.channel.write(data)
        event.stop()
        event.prevent_default()

    def on_paste(self, event):
        event.stop()
        if not self.adapter.paste_runs(event.text) or self.confirm(event.text):
            self.channel.write(self.adapter.paste(event.text))

    # ------------------------------------------------ the mouse is the program's, or ours with Shift
    def _mouse(self, kind, event):
        cell, before = (int(event.x), int(event.y)), self._cell
        self._cell = cell
        if kind == "move" and cell == before:  # programs hear of a move only when the cell changes
            return
        button = self._button if kind == "move" else event.button or self._button
        self.channel.write(self.adapter.mouse(kind, button, int(event.x), int(event.y), alt=event.meta, ctrl=event.ctrl))
        event.stop()

    def on_mouse_down(self, event):
        self.focus()
        event.stop()
        if self.adapter.wants_mouse and not event.shift:
            self._button = event.button
            self._mouse("down", event)
        else:
            point = (int(event.x), int(event.y))
            self._select = (point, point)
            self.capture_mouse()

    def on_mouse_move(self, event):
        if self._select:
            self._select = (self._select[0], (int(event.x), int(event.y)))
            self.refresh()
        elif self.adapter.wants_mouse:
            self._mouse("move", event)

    def on_mouse_up(self, event):
        if self._select:
            self.release_mouse()
            text, self._select = self.selected_text(), None
            if text:
                self.app.copy_to_clipboard(text)
            self.refresh()
        elif self.adapter.wants_mouse:
            self._mouse("up", event)
            self._button = 0

    def _wheel(self, kind, event):
        if self.adapter.wants_mouse and not event.shift:
            self._mouse(kind, event)
            return
        self.back = max(0, min(self.emulator.history(), self.back + (3 if kind == "wheel_up" else -3)))
        self.changed()
        event.stop()

    def on_mouse_scroll_up(self, event):
        self._wheel("wheel_up", event)

    def on_mouse_scroll_down(self, event):
        self._wheel("wheel_down", event)

    def _selected(self, x, y):
        if not self._select or self._select[0] == self._select[1]:
            return False
        a, b = sorted((py, px) for px, py in self._select)
        return a <= (y, x) <= b

    def selected_text(self):
        if not self._select or self._select[0] == self._select[1]:
            return ""
        first, last = sorted(p[1] for p in self._select)
        out = []
        for y, row in enumerate(self.emulator.rows_view(self.back)):
            if first <= y <= last:
                x, part = 0, ""
                for char, width, _ in row:
                    part += char if self._selected(x, y) else ""
                    x += width
                out.append(part.rstrip())
        return "\n".join(out)


class TerminalWindow(TVWindow):
    def __init__(self, title, view, **kw):
        super().__init__(title, **kw)
        self.terminal = view

    def compose_content(self):
        yield self.terminal
