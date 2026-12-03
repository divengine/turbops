# SPDX-License-Identifier: GPL-3.0-or-later
"""Throwaway adapters: the same small face for every emulator. Not product code.

An emulator takes bytes in (feed) and gives text, a cursor and replies. It knows nothing about SSH.
"""
import codecs


class Pyte:
    name = "pyte"

    def __init__(self, cols, rows):
        import pyte
        self.errors, self.replies = [], []
        self.screen = pyte.HistoryScreen(cols, rows, history=1000)
        self.screen.write_process_input = lambda s: self.replies.append(s.encode())
        self.stream = pyte.ByteStream(self.screen)

    def feed(self, data):
        try:
            self.stream.feed(data)
        except Exception as e:  # recorded: it is a result
            self.errors.append(repr(e))

    def text(self): return "\n".join(self.screen.display)
    def cursor(self): return self.screen.cursor.x, self.screen.cursor.y
    def resize(self, cols, rows): self.screen.resize(rows, cols)
    def scrollback(self): return len(self.screen.history.top)
    def rgb(self, x, y): return self.screen.buffer[y][x].fg


class Avt:
    name = "pyavt"

    def __init__(self, cols, rows):
        import avt
        self.errors, self.replies = [], []  # pyavt gives no replies to the program
        self.vt, self.rows = avt.Vt(cols, rows, 1000), rows
        self.decode = codecs.getincrementaldecoder("utf-8")("replace").decode

    def feed(self, data):
        try:
            self.vt.feed_str(self.decode(data))
        except BaseException as e:  # a Rust panic is a BaseException
            if isinstance(e, (KeyboardInterrupt, SystemExit)):
                raise
            self.errors.append(repr(e))

    def text(self): return "\n".join("".join(c.char for c in line.cells if c.width) for line in self.vt.view())
    def cursor(self): return self.vt.cursor.col, self.vt.cursor.row
    def resize(self, cols, rows): self.vt.resize(cols, rows); self.rows = rows
    def scrollback(self): return len(self.vt.lines()) - self.rows
    def rgb(self, x, y): return str(self.vt.view()[y].cells[x].pen.foreground)


class AvtAnswers(Avt):
    """pyavt, plus our own answers to the two questions programs ask most. It tests a guess about vim."""

    name = "pyavt+answers"

    def __init__(self, cols, rows):
        super().__init__(cols, rows)
        self.tail = b""

    def feed(self, data):
        data = self.tail + data
        cut = data.rfind(b"\x1b")  # keep an unfinished question for the next call
        self.tail = data[cut:] if cut >= 0 and len(data) - cut < 4 and not data[cut:].endswith((b"n", b"c")) else b""
        data = data[:len(data) - len(self.tail)]
        while found := [(data.find(q), q) for q in (b"\x1b[6n", b"\x1b[c", b"\x1b[0c") if q in data]:
            at, q = min(found)
            super().feed(data[:at])
            x, y = self.cursor()
            self.replies.append(b"\x1b[%d;%dR" % (y + 1, x + 1) if q.endswith(b"n") else b"\x1b[?62;22c")
            data = data[at + len(q):]
        super().feed(data)


class Ghostty:
    name = "pyghostty"

    def __init__(self, cols, rows):
        from pyghostty import Terminal
        self.errors, self.replies = [], []
        self.t = Terminal(cols=cols, rows=rows, scrollback=1000)
        self.t.on_reply(lambda b: self.replies.append(bytes(b)))

    def feed(self, data):
        try:
            self.t.feed(data)
        except Exception as e:
            self.errors.append(repr(e))

    def text(self): return self.t.text()
    def cursor(self): return tuple(self.t.cursor)
    def resize(self, cols, rows): self.t.resize(cols, rows)
    def scrollback(self): return max(0, len(self.t.contents().splitlines()) - self.t.size[1])
    def rgb(self, x, y): return str(self.t.style(x, y)["fg"])


class Bittty:
    name = "bittty"

    def __init__(self, cols, rows):
        import bittty
        self.errors, self.mem = [], bittty.MemoryConnection()
        self.b = bittty.Board(width=cols, height=rows)
        # The board's cable: replies land in memory. No process is started.
        for port in ("host_port", "host"):
            p = getattr(self.b, port, None)
            if hasattr(p, "attach"):
                p.attach(self.mem)
                break

    def feed(self, data):
        try:
            self.b.feed_host_data(data)
        except Exception as e:
            self.errors.append(repr(e))

    @property
    def replies(self): return [d.encode("latin-1") if isinstance(d, str) else d for d in self.mem.data]
    def text(self): return self.b.capture_text(trim=False)
    def cursor(self):
        c = getattr(self.b, "cursor", None)
        return c if isinstance(c, tuple) else None
    def resize(self, cols, rows): self.b.resize(cols, rows)
    def scrollback(self): return None  # its terminal layer keeps it, not this core
    def rgb(self, x, y): return str(self.b.blitter.current_page.get_cell(x, y)[0].fg.value)


ALL = [Pyte, Avt, AvtAnswers, Ghostty, Bittty]
