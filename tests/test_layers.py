# SPDX-License-Identifier: GPL-3.0-or-later
"""The core imports only the standard library and itself (docs/architecture.md)."""
import ast
import sys
from pathlib import Path

CORE = Path(__file__).parents[1] / "src" / "turbops" / "core"


def outside(source: str) -> set[str]:
    bad = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = ["relative"] if node.level else [node.module or ""]
        else:
            continue
        for name in names:
            allowed = name.split(".")[0] in sys.stdlib_module_names or (name + ".").startswith("turbops.core.")
            if not allowed:
                bad.add(name)
    return bad


def test_the_core_imports_only_the_standard_library_and_itself():
    files = list(CORE.rglob("*.py"))
    assert files
    assert {f.name: outside(f.read_text(encoding="utf-8")) for f in files if outside(f.read_text(encoding="utf-8"))} == {}


def test_the_check_notices_a_forbidden_import():
    assert outside("import textual") == {"textual"}
    assert outside("from turbops.cli import main") == {"turbops.cli"}
    assert outside("import json\nfrom turbops.core import x") == set()
