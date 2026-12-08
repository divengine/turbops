# SPDX-License-Identifier: GPL-3.0-or-later
"""The executable's entry point (packaging/build.py): the same as the ``turbops`` command."""
import sys

from turbops.cli import main

if __name__ == "__main__":
    sys.exit(main())
