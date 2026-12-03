# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from turbops.cli import main


def test_version(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("turbops ")


def test_no_arguments_prints_the_help(capsys):
    assert main([]) == 0
    assert "usage: turbops" in capsys.readouterr().out


def test_an_unknown_option_is_refused():
    with pytest.raises(SystemExit) as stop:
        main(["--nope"])
    assert stop.value.code == 2
