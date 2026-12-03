# SPDX-License-Identifier: GPL-3.0-or-later
"""Part 2, the VT adapter: what the program asks, and how keys, mouse and paste are sent.

It knows no pyavt, no SSH and no Textual.
"""
import re

_WATCH = re.compile(
    rb"\x1b\[(?P<pre>[?>=]?)(?P<num>[0-9;]*)(?P<mid>\$?)(?P<end>[hlncp])"
    rb"|\x1b\](?P<osc>[^\x07\x1b]*)(?:\x07|\x1b\\)"
    rb"|\x1bk[^\x07\x1b]*(?:\x1b\\|\x07)"
    rb"|\x1bP[^\x1b]*\x1b\\")
_TAIL = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*|[\]Pk][^\x07\x1b]*\x1b?)?\Z")
MAX_TAIL = 65536

_ARROWS = {"up": b"A", "down": b"B", "right": b"C", "left": b"D", "home": b"H", "end": b"F"}
_TILDE = {"insert": 2, "delete": 3, "pageup": 5, "pagedown": 6, "f5": 15, "f6": 17, "f7": 18, "f8": 19,
          "f9": 20, "f10": 21, "f11": 23, "f12": 24}
_SS3 = {"f1": b"P", "f2": b"Q", "f3": b"R", "f4": b"S"}
_PLAIN = {"enter": b"\r", "tab": b"\t", "escape": b"\x1b", "backspace": b"\x7f", "space": b" ",
          "shift+tab": b"\x1b[Z", "ctrl+space": b"\0", "ctrl+@": b"\0"}
_CTRL = {"left_square_bracket": 27, "backslash": 28, "right_square_bracket": 29, "circumflex_accent": 30, "underscore": 31}
_MOUSE_MODES = {1000, 1002, 1003}


class VtAdapter:
    def __init__(self, emulator):
        self.emulator, self.modes, self._tail = emulator, set(), b""
        self.refused_clipboard = 0  # times the program tried to set or read the clipboard

    def feed(self, data: bytes) -> bytes:
        """Give output to the emulator; return the answers to send back."""
        data, self._tail = self._tail + data, b""
        tail = _TAIL.search(data)
        if tail and len(data) - tail.start() <= MAX_TAIL:
            data, self._tail = data[:tail.start()], data[tail.start():]
        out, at = bytearray(), 0
        for m in _WATCH.finditer(data):
            if m["end"] is None:  # titles, clipboard and device strings never reach the screen
                self.emulator.feed(data[at:m.start()])
                at = m.end()
                if m["osc"] is not None:
                    out += self._osc(m["osc"])
            elif m["end"] in b"hl":
                if m["pre"] == b"?" and not m["mid"]:
                    for n in filter(None, m["num"].split(b";")):
                        (self.modes.add if m["end"] == b"h" else self.modes.discard)(int(n[:9]))
                # the emulator gets it too, with the bytes around it
            else:
                self.emulator.feed(data[at:m.start()])
                at = m.end()
                out += self._answer(m["pre"], m["num"], m["mid"], m["end"])
        self.emulator.feed(data[at:])
        return bytes(out)

    def _answer(self, pre, num, mid, end):
        x, y, _ = self.emulator.cursor
        if end == b"n" and num == b"6":
            return b"\x1b[%s%d;%dR" % (b"?" if pre == b"?" else b"", y + 1, x + 1)
        if end == b"n" and num == b"5" and not pre:
            return b"\x1b[0n"
        if end == b"c" and num in (b"", b"0"):
            return {b"": b"\x1b[?62;22c", b">": b"\x1b[>0;1;0c"}.get(pre, b"")
        if end == b"p" and mid and pre == b"?" and num.split(b";")[0]:
            n = int(num.split(b";")[0][:9])
            known = n in _MOUSE_MODES or n in (1006, 2004)
            return b"\x1b[?%d;%d$y" % (n, 1 if n in self.modes else 2 if known else 0)
        return b""

    def _osc(self, text):
        if text.startswith(b"52;"):
            self.refused_clipboard += 1
        if text == b"10;?":
            return b"\x1b]10;rgb:cccc/cccc/cccc\x1b\\"
        if text == b"11;?":
            return b"\x1b]11;rgb:0000/0000/0000\x1b\\"
        return b""

    # ---------------------------------------------------------------- what the user does
    def key(self, name: str, character) -> bytes:
        if name in _PLAIN:
            return _PLAIN[name]
        *mods, base = name.split("+")
        mod = 1 + ("shift" in mods) + 2 * ("alt" in mods) + 4 * ("ctrl" in mods)
        if base in _ARROWS:
            if mod > 1:
                return b"\x1b[1;%d%s" % (mod, _ARROWS[base])
            return (b"\x1bO" if self.emulator.app_cursor_keys else b"\x1b[") + _ARROWS[base]
        if base in _SS3:
            return b"\x1b[1;%d%s" % (mod, _SS3[base]) if mod > 1 else b"\x1bO" + _SS3[base]
        if base in _TILDE:
            return b"\x1b[%d%s~" % (_TILDE[base], b";%d" % mod if mod > 1 else b"")
        if "ctrl" in mods:
            code = ord(base) & 31 if len(base) == 1 and base.isascii() and base.isalpha() else _CTRL.get(base)
            return b"" if code is None else (b"\x1b" if "alt" in mods else b"") + bytes([code])
        if "alt" in mods and len(base) == 1:
            return b"\x1b" + base.encode()
        return character.encode() if character and character.isprintable() else b""

    def paste(self, text: str) -> bytes:
        text = text.replace("\r\n", "\n").replace("\n", "\r")
        text = "".join(c for c in text if c in "\r\t" or (ord(c) >= 32 and not 127 <= ord(c) < 160))
        return b"\x1b[200~" + text.encode() + b"\x1b[201~" if 2004 in self.modes else text.encode()

    def paste_runs(self, text: str) -> bool:
        """Would this paste press Enter by itself? Then the user is asked first."""
        return 2004 not in self.modes and ("\n" in text or "\r" in text)

    @property
    def wants_mouse(self):
        return bool(self.modes & _MOUSE_MODES)

    def mouse(self, kind: str, button: int, x: int, y: int, shift=False, alt=False, ctrl=False) -> bytes:
        """kind: down, up, move, wheel_up or wheel_down; button 1 to 3, 0 for none; x and y from 0."""
        if not self.wants_mouse:
            return b""
        if kind == "move" and not (1003 in self.modes or (1002 in self.modes and button)):
            return b""
        code = {"wheel_up": 64, "wheel_down": 65}.get(kind, button - 1 if button else 3)
        code += 32 * (kind == "move") + 4 * shift + 8 * alt + 16 * ctrl
        if 1006 in self.modes:
            return b"\x1b[<%d;%d;%d%s" % (code, x + 1, y + 1, b"m" if kind == "up" else b"M")
        if x > 222 or y > 222:
            return b""
        return b"\x1b[M" + bytes([32 + ((code & ~3) | 3 if kind == "up" else code), 33 + x, 33 + y])
