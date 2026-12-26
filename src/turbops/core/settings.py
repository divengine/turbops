# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's settings, in ``settings.json`` in Turbops's folder: the colours and the server list's place.

The store TurboFrame's Options > Colors asks for (``load() -> dict``, ``save(dict)``): ``palette`` (the theme)
and ``colors`` (the colour depth). Turbops adds the server list's place for the next start: ``dock`` (``left``
when it is docked at the left edge), ``dock_size`` (its width there, in columns) and ``layout`` (where it was
when it was not docked, as TurboFrame's ``layout.capture`` gives it). ``audit_days``, set by hand, is how many
days the audit record keeps a record after it ended (365 when not set); ``web_consoles``, set by hand to false,
turns the SSH and local consoles off in the web mode (docs/web.md). Nothing else is kept, and never a secret.
A missing, unreadable or broken file, or a broken value, reads as no setting: the default. A save writes the
whole file at once, private to the user.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

TEXTS = ("palette", "colors")
DOCK_SIDES = ("left",)
DOCK_SIZES = range(10, 501)
LAYOUT_WINDOWS = 20  # more than any layout Turbops keeps: one window, the server list
AUDIT_DAYS = range(1, 36501)


def _layout(value) -> dict | None:
    """A layout as ``layout.capture`` gives it, reduced to its plain values; ``layout.restore`` checks each
    entry again and skips what it does not understand."""
    if not isinstance(value, dict) or not isinstance(value.get("windows"), list):
        return None
    windows = []
    for entry in value["windows"][:LAYOUT_WINDOWS]:
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str):
            continue
        windows.append({k: entry[k] for k in ("key", "x", "y", "width", "height", "zoomed")
                        if isinstance(entry.get(k), (str, int, bool))})
    version = value.get("version")
    return {"version": version if isinstance(version, int) else 0, "windows": windows}


def _kept(data: dict) -> dict:
    kept = {k: data[k] for k in TEXTS if isinstance(data.get(k), str)}
    if data.get("dock") in DOCK_SIDES:
        kept["dock"] = data["dock"]
    size = data.get("dock_size")
    if isinstance(size, int) and not isinstance(size, bool) and size in DOCK_SIZES:
        kept["dock_size"] = size
    layout = _layout(data.get("layout"))
    if layout is not None:
        kept["layout"] = layout
    days = data.get("audit_days")
    if isinstance(days, int) and not isinstance(days, bool) and days in AUDIT_DAYS:
        kept["audit_days"] = days
    if isinstance(data.get("web_consoles"), bool):
        kept["web_consoles"] = data["web_consoles"]
    return kept


class Settings:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return _kept(data)

    def save(self, data: dict) -> None:
        kept = _kept(data)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write((json.dumps(kept, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        os.replace(tmp, self.path)
