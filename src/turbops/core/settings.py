# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's settings, in ``settings.json`` in Turbops's folder: only the colours, for now.

The store TurboFrame's Options > Colors asks for (``load() -> dict``, ``save(dict)``): ``palette`` (the theme)
and ``colors`` (the colour depth). Nothing else is kept, and never a secret. A missing, unreadable or broken
file reads as no settings: the default theme. A save writes the whole file at once, private to the user.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

KEYS = ("palette", "colors")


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
        return {k: data[k] for k in KEYS if isinstance(data.get(k), str)}

    def save(self, data: dict) -> None:
        kept = {k: data[k] for k in KEYS if isinstance(data.get(k), str)}
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write((json.dumps(kept, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        os.replace(tmp, self.path)
