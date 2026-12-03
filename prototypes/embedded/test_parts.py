# SPDX-License-Identifier: GPL-3.0-or-later
"""The four parts stay apart, and the VT adapter answers, encodes and survives."""
import ast
import random
from pathlib import Path

import pytest

from emulator import Emulator
from vt import VtAdapter

UI = {"textual", "rich", "turboframe", "view"}
FORBIDDEN = {"emulator": UI | {"asyncssh", "vt", "channels"},
             "vt": UI | {"avt", "asyncssh", "emulator", "channels"},
             "channels": UI | {"avt", "emulator", "vt"},
             "view": {"avt", "asyncssh", "emulator", "channels", "vt"}}


@pytest.mark.parametrize("part", FORBIDDEN)
def test_apart(part):
    found = set()
    source = (Path(__file__).parent / f"{part}.py").read_text(encoding="utf-8")
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Import):
            found |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            found.add((n.module or "").split(".")[0])
    assert not found & FORBIDDEN[part]


def new(cols=20, rows=5):
    return VtAdapter(Emulator(cols, rows))


@pytest.mark.parametrize("ask,answer", [
    (b"\x1b[3;4H\x1b[6n", b"\x1b[3;4R"), (b"\x1b[5n", b"\x1b[0n"), (b"\x1b[c", b"\x1b[?62;22c"),
    (b"\x1b[>c", b"\x1b[>0;1;0c"), (b"\x1b[?2004$p", b"\x1b[?2004;2$y"),
    (b"\x1b]11;?\x07", b"\x1b]11;rgb:0000/0000/0000\x1b\\"), (b"\x1b[38c", b"")])
def test_answers(ask, answer):
    assert new().feed(ask) == answer
    v = new()
    assert b"".join(v.feed(bytes([b])) for b in ask) == answer  # one byte at a time


def test_the_cursor_answer_is_the_one_at_that_moment():
    assert new().feed(b"ab\x1b[6ncd\x1b[6n") == b"\x1b[1;3R\x1b[1;5R"


def test_titles_and_clipboard_never_reach_the_screen():
    v = new()
    assert v.feed(b"\x1bktitle\x1b\\\x1b]0;t\x07\x1b]52;c;aGk=\x07\x1b]52;c;?\x07\x1bP+q\x1b\\X") == b""
    assert v.emulator.text().strip() == "X" and v.refused_clipboard == 2


def test_paste_is_marked_only_when_asked():
    v = new()
    assert v.paste("a\nb") == b"a\rb" and v.paste_runs("a\nb") and not v.paste_runs("a")
    v.feed(b"\x1b[?2004h")
    assert v.paste("a\x1b[201~\nb") == b"\x1b[200~a[201~\rb\x1b[201~" and not v.paste_runs("a\nb")
    v.feed(b"\x1b[?2004l")
    assert v.paste("a") == b"a"


@pytest.mark.parametrize("key,data", [
    ("up", b"\x1b[A"), ("ctrl+right", b"\x1b[1;5C"), ("shift+up", b"\x1b[1;2A"), ("home", b"\x1b[H"), ("f1", b"\x1bOP"),
    ("f12", b"\x1b[24~"), ("delete", b"\x1b[3~"), ("pageup", b"\x1b[5~"), ("shift+tab", b"\x1b[Z"), ("ctrl+c", b"\x03"),
    ("backspace", b"\x7f"), ("escape", b"\x1b"), ("enter", b"\r"), ("alt+x", b"\x1bx")])
def test_keys(key, data):
    assert new().key(key, None) == data


def test_cursor_keys_follow_the_program():
    v = new()
    v.feed(b"\x1b[?1h")
    assert v.key("up", None) == b"\x1bOA"
    assert v.key("ñ", "ñ") == "ñ".encode()


def test_mouse():
    v = new()
    assert v.mouse("down", 1, 2, 3) == b""
    v.feed(b"\x1b[?1000h")
    assert v.mouse("down", 1, 2, 3) == b"\x1b[M" + bytes([32, 35, 36]) and v.mouse("move", 1, 2, 3) == b""
    v.feed(b"\x1b[?1002;1006h")
    assert v.mouse("down", 1, 2, 3) == b"\x1b[<0;3;4M" and v.mouse("up", 1, 2, 3) == b"\x1b[<0;3;4m"
    assert v.mouse("move", 1, 2, 3) == b"\x1b[<32;3;4M" and v.mouse("wheel_down", 0, 0, 0) == b"\x1b[<65;1;1M"
    v.feed(b"\x1b[?1000;1002l")
    assert v.mouse("down", 1, 2, 3) == b""


def test_hostile_bytes_never_break_it():
    r = random.Random(7)
    pieces = [b"\x1b", b"\x1b[", b"\x1b]", b"\x1bP", b"?", b";", b"999999999999", b"h", b"n", b"c", b"\x07", b"\x1b\\",
              "漢".encode(), b"\xff", b"\r\n", b"\x18", b"H", b"r", b"J", b"@"]
    v = new()
    for _ in range(300):
        v.feed(b"".join(r.choice(pieces) for _ in range(40)))
        if r.random() < .1:
            v.emulator.resize(r.randint(2, 90), r.randint(2, 40))
    v.feed(b"\x1b]" + b"x" * 200000)
    v.feed(b"\x07\x18\x1b\\\x1bcOK")
    assert "OK" in v.emulator.text()
