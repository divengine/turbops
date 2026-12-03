# SPDX-License-Identifier: GPL-3.0-or-later
"""AT-001: the installed command runs, in its own process."""
import shutil
import subprocess


def test_the_installed_command_says_its_version():
    command = shutil.which("turbops")
    assert command, "turbops is not installed"
    done = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0
    assert done.stdout.startswith("turbops 0.")
