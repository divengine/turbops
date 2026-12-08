# SPDX-License-Identifier: GPL-3.0-or-later
"""The license gathering of the executables (packaging/licenses.py): its rules, without building anything."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "packaging"))
licenses = pytest.importorskip("licenses")  # needs "packaging", which comes with pytest

KNOWN = {"MIT", "Apache-2.0", "Zlib", "LLVM-exception"}


@pytest.mark.parametrize("expression, ok", [
    ("MIT", True),
    ("GPL-2.0-only", False),
    ("Apache-2.0 OR GPL-2.0-only", True),  # one side of an OR is enough
    ("MIT AND Unicode-3.0", False),  # both sides of an AND are needed
    ("(MIT OR Apache-2.0) AND Zlib", True),
    ("(MIT OR Apache-2.0) AND Unicode-3.0", False),
    ("Apache-2.0 WITH LLVM-exception", True),
    ("GPL-2.0-only WITH LLVM-exception", False),
    ("", False),
])
def test_covered(expression, ok):
    assert licenses.covered(expression, KNOWN) is ok


def test_the_texts_kept_cover_the_parts_known_today():
    known = {p.stem for p in licenses.TEXTS.glob("*.txt")}
    assert {"MIT", "Apache-2.0", "Zlib", "Unicode-3.0", "BSD-3-Clause", "LLVM-exception"} <= known
    assert licenses.covered("(MIT OR Apache-2.0) AND Unicode-3.0", known)


def test_needed_follows_the_requirements_with_their_extras():
    names = {licenses.canonical(d.metadata["Name"]) for d in licenses.needed()}
    assert {"turbops", "turboframe", "asyncssh", "bcrypt", "pyavt", "textual", "cryptography"} <= names
    assert "pytest" not in names  # a dev extra is not inside the executable
