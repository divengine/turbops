# SPDX-License-Identifier: GPL-3.0-or-later
"""Relative links lead somewhere, and public text has no em dash."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
FILES = [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), *(ROOT / "releases").rglob("*.md")]


def test_relative_links_exist():
    broken = []
    for f in FILES:
        for link in re.findall(r"\]\(([^)#\s]+)", f.read_text(encoding="utf-8")):
            if not re.match(r"[a-z]+:", link) and not (f.parent / link).exists():
                broken.append(f"{f.name}: {link}")
    assert broken == []


def test_no_em_dash():
    assert [f.name for f in FILES if chr(0x2014) in f.read_text(encoding="utf-8")] == []
