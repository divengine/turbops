# SPDX-License-Identifier: GPL-3.0-or-later
"""Changing the inventory: add, edit and remove a host (docs/inventory.md, "Saved by Turbops").

A change is made on the file as it was read, checked whole by the same rules as reading, and written at once:
a new file next to it, then put in its place. The previous file is kept as ``hosts.toml.bak``. Nothing is
written when the file changed since it was read, or when the result would not be a valid inventory.
Comments are not kept: the file is written in one plain layout.
"""
from __future__ import annotations

import hashlib
import os
import re
import tomllib
from collections.abc import Callable, Mapping
from pathlib import Path

from turbops.core.inventory import (MAX_BYTES, Inventory, InventoryError, Problem, SECTIONS, VERSION, parse)

HEADER = """\
# Turbops inventory, saved by Turbops: comments are not kept, the previous file is hosts.toml.bak.
# Never put a password or a private key here: only references, such as credential = "file:~/.ssh/id_ed25519".
# The format: https://github.com/divengine/turbops/blob/main/docs/inventory.md
"""

HOST_FIELDS = ("address", "port", "user", "credential", "key", "description")  # what the server dialog edits
_BARE = re.compile(r"[A-Za-z0-9_-]+\Z")


# ---------------------------------------------------------------------------------------------- the changes
def put_host(doc: dict, old_id: str | None, new_id: str, fields: Mapping[str, object]) -> None:
    """Add ``new_id``, or change ``old_id`` (and rename it to ``new_id``). An empty or None field is removed,
    so the host takes it from its profile or the built-in value. Settings the dialog does not edit (groups,
    profile, jump, tunnels) are kept, and the host keeps its place in the file."""
    hosts = doc.setdefault("hosts", {})
    if new_id != old_id and new_id in hosts:
        raise InventoryError("inventory", [Problem(f"hosts.{_safe(new_id)}", "already exists")])
    if old_id is not None and old_id not in hosts:
        raise InventoryError("inventory", [Problem("hosts", "the server to change is no longer there; reload")])
    table = dict(hosts.get(old_id, {})) if old_id is not None else {}
    for key in HOST_FIELDS:
        value = fields.get(key)
        if value is None or value == "":
            table.pop(key, None)
        else:
            table[key] = value
    if old_id is None:
        hosts[new_id] = table
    else:  # rebuilt in order, so a renamed host stays where it was
        doc["hosts"] = {(new_id if k == old_id else k): (table if k == old_id else v) for k, v in hosts.items()}
        if new_id != old_id:
            _rename_in_commands(doc, old_id, new_id)


def remove_host(doc: dict, host_id: str) -> None:
    hosts = doc.get("hosts", {})
    if host_id not in hosts:
        raise InventoryError("inventory", [Problem("hosts", "the server to remove is no longer there; reload")])
    del hosts[host_id]
    _rename_in_commands(doc, host_id, None)


def _rename_in_commands(doc: dict, old_id: str, new_id: str | None) -> None:
    """The saved commands that name a host by id follow it when it is renamed, and drop it when it is removed. A
    command left for no server makes the inventory invalid, and the change is not saved."""
    for table in (doc.get("commands") or {}).values():
        named = table.get("hosts") if isinstance(table, dict) else None
        if isinstance(named, list) and old_id in named:
            table["hosts"] = [x for x in (new_id if x == old_id else x for x in named) if x is not None]


# ---------------------------------------------------------------------------------------------- saving
def change(path: str | Path, digest: str, edit: Callable[[dict], None]) -> Inventory:
    """Apply ``edit`` to the file read with ``digest``; return the inventory as saved."""
    path = Path(path)
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise InventoryError(str(path), [Problem("file", f"cannot be read ({type(e).__name__})")]) from None
    if hashlib.sha256(raw).hexdigest() != digest:
        raise InventoryError(str(path), [Problem("file", "changed since it was read; reload it and try again")])
    parse(raw, str(path))  # the file as it is must be valid: its errors, safe, are raised here
    doc = tomllib.loads(raw.decode("utf-8"))
    edit(doc)
    text = dumps(doc)
    saved = parse(text, str(path))  # never write what could not be read back
    _write(path, raw, text.encode("utf-8"))
    return saved


def _write(path: Path, old: bytes, new: bytes) -> None:
    write_atomically(path.with_name(path.name + ".bak"), old)
    write_atomically(path, new)


def write_atomically(path: Path, data: bytes) -> None:
    """``data`` in a new file next to ``path``, flushed to disk, then put in its place. Private to the user."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------------------------- TOML
def dumps(doc: Mapping[str, object]) -> str:
    """The inventory in one plain layout: the version, then profiles, groups, hosts and saved commands, one table
    each, a host's tunnels after it as ``[[hosts.ID.tunnels]]``. Only what an inventory holds is written: text, whole
    numbers, true and false, lists of text, and lists of tables of those."""
    lines = [HEADER.rstrip("\n"), f"version = {VERSION}"]
    for section in ("profiles", "groups", "hosts", "commands"):
        for name, table in (doc.get(section) or {}).items():
            lines += ["", f"[{section}.{_key(name)}]"]
            tables = {k: v for k, v in table.items() if _tables(v)}
            lines += [f"{_key(k)} = {_value(v)}" for k, v in table.items() if k not in tables]
            for key, items in tables.items():
                for item in items:
                    lines += ["", f"[[{section}.{_key(name)}.{_key(key)}]]"]
                    lines += [f"{_key(k)} = {_value(v)}" for k, v in item.items()]
    unknown = set(doc) - {"version", *SECTIONS}
    if unknown:
        raise ValueError("only version, profiles, groups, hosts and commands are written")
    return "\n".join(lines) + "\n"


def _key(name: str) -> str:
    return name if _BARE.match(name) else _string(name)


def _tables(value: object) -> bool:
    """A list of tables (a host's tunnels), written as ``[[...]]`` after the table it belongs to."""
    return isinstance(value, list) and bool(value) and all(isinstance(v, dict) for v in value)


def _value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if not isinstance(value, (str, int, list)):
        raise ValueError(f"cannot write a {type(value).__name__} in the inventory")
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, int):
        return str(value)
    return "[" + ", ".join(_value(v) for v in value) + "]"


def _string(text: str) -> str:
    out = []
    for c in text:
        if c in '"\\':
            out.append("\\" + c)
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append({"\n": "\\n", "\t": "\\t", "\r": "\\r"}.get(c, f"\\u{ord(c):04x}"))
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def _safe(host_id: str) -> str:
    return host_id if re.match(r"[a-z0-9][a-z0-9._-]{0,63}\Z", host_id) else "#new"
