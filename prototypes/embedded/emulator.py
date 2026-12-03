# SPDX-License-Identifier: GPL-3.0-or-later
"""Part 1, the emulator: bytes in, screen out. The only file that knows pyavt."""
import codecs
from typing import NamedTuple

import avt


class Style(NamedTuple):
    fg: object = None  # None, an index, or (r, g, b)
    bg: object = None
    bold: bool = False
    faint: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    inverse: bool = False


def _color(c):
    if c is None:
        return None
    return (c[0], c[1], c[2]) if isinstance(c, avt.Color.RGB) else c[0]


class Emulator:
    def __init__(self, cols, rows, scrollback=1000):
        self._vt, self.cols, self.rows = avt.Vt(cols, rows, scrollback), cols, rows
        self._decode = codecs.getincrementaldecoder("utf-8")("replace").decode

    def feed(self, data: bytes):
        self._vt.feed_str(self._decode(data))

    def resize(self, cols, rows):
        self._vt.resize(cols, rows)
        self.cols, self.rows = cols, rows

    @property
    def cursor(self):
        c = self._vt.cursor
        return c.col, c.row, c.visible

    @property
    def app_cursor_keys(self):
        return self._vt.cursor_key_app_mode

    def history(self):
        return max(0, len(self._vt.lines()) - self.rows)

    def rows_view(self, back=0):
        """Rows of (character, width, Style); back looks that many rows into the history."""
        if back:
            lines = self._vt.lines()
            end = len(lines) - min(back, len(lines) - self.rows)
            lines = lines[end - self.rows:end]
        else:
            lines = self._vt.view()
        return [[(c.char, c.width, self._style(c.pen)) for c in line.cells if c.width] for line in lines]

    def text(self, back=0):
        return "\n".join("".join(c for c, _, _ in row).rstrip() for row in self.rows_view(back))

    @staticmethod
    def _style(pen):
        if pen.is_default():
            return Style()
        return Style(_color(pen.foreground), _color(pen.background), pen.bold, pen.faint, pen.italic,
                     pen.underline, pen.strikethrough, pen.inverse)
