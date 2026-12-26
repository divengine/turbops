# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from turbops import cli
from turbops.core.home import INVENTORY


def test_version(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.startswith("turbops ")


def test_an_unknown_option_is_refused():
    with pytest.raises(SystemExit) as stop:
        cli.main(["--nope"])
    assert stop.value.code == 2


def test_no_arguments_prepares_the_folder_and_opens_the_desktop(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(cli, "start", lambda where: opened.append(where) or 0)
    monkeypatch.setenv("TURBOPS_HOME", str(tmp_path / "t"))
    assert cli.main([]) == 0
    assert opened[0].path == tmp_path / "t"
    assert (tmp_path / "t" / INVENTORY).is_file()


def test_home_option(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(cli, "start", lambda where: opened.append(where) or 0)
    assert cli.main(["--home", str(tmp_path)]) == 0
    assert opened[0].path == tmp_path


def test_a_folder_that_cannot_be_made_is_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "start", lambda where: pytest.fail("must not open"))
    (tmp_path / "file").write_text("x")
    with pytest.raises(SystemExit) as stop:
        cli.main(["--home", str(tmp_path / "file" / "t")])
    assert stop.value.code == 1
    assert "cannot prepare" in capsys.readouterr().err


def test_check_loads_everything_and_touches_no_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TURBOPS_HOME", str(tmp_path / "t"))
    monkeypatch.setattr(cli, "start", lambda where: pytest.fail("must not open"))
    assert cli.main(["--check"]) == 0
    assert ": ok (" in capsys.readouterr().out
    assert not (tmp_path / "t").exists()


def test_web_serves_the_desktop_through_turboframe_with_the_same_arguments(tmp_path, monkeypatch):
    from turboframe import web

    served = []
    monkeypatch.setattr(web, "launch", lambda argv, title=None, hosted=False: served.append((argv, title)) or True)
    monkeypatch.setattr(cli, "start", lambda where: pytest.fail("the desktop opens in each tab, not here"))
    assert cli.main(["--web", ":9090", "--res", "120x40", "--home", str(tmp_path)]) == 0
    assert served == [(["turbops", "--web", ":9090", "--res", "120x40", "--home", str(tmp_path)], "Turbops")]


@pytest.mark.parametrize("given", [["--web", "--check"], ["--web", ":9090", "hosts", "list"],
                                   ["--res", "80x24", "audit", "list"]])
def test_web_does_not_go_with_check_or_a_command(given, capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(given)
    assert stop.value.code == 2
    assert "--web opens the desktop" in capsys.readouterr().err


@pytest.mark.parametrize("given, said", [(["--web", "192.0.2.1:8000"], "only this machine's addresses"),
                                         (["--web", "--res", "5x5"], "--res 5x5"),
                                         (["--res", "120x40"], "--res")])
def test_web_refuses_a_network_address_a_wrong_size_or_res_alone(given, said, monkeypatch, capsys):
    monkeypatch.setattr(cli, "start", lambda where: pytest.fail("must not open"))
    with pytest.raises(SystemExit) as stop:
        cli.main(given)
    assert stop.value.code == 2
    assert said in capsys.readouterr().err


def test_web_config_serves_the_hosted_mode_declared_and_refuses_home(tmp_path, monkeypatch, capsys):
    from turboframe import web

    served = []
    monkeypatch.setattr(web, "launch", lambda argv, title=None, hosted=False: served.append((argv, hosted)) or True)
    assert cli.main(["--web-config", str(tmp_path / "w.yaml")]) == 0
    assert served == [(["turbops", "--web-config", str(tmp_path / "w.yaml")], True)]
    with pytest.raises(SystemExit) as stop:
        cli.main(["--web-config", "w.yaml", "--home", str(tmp_path)])
    assert stop.value.code == 2 and "folder of its own" in capsys.readouterr().err
    assert len(served) == 1


def test_web_config_with_a_broken_file_stops_with_its_problems(tmp_path, capsys):
    bad = tmp_path / "w.yaml"
    bad.write_text("version: 1\nnope: 2\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        cli.main(["--web-config", str(bad)])
    assert stop.value.code == 2
    assert str(bad) in capsys.readouterr().err


def test_turbops_web_is_turboframes_tool_for_the_file(tmp_path, monkeypatch):
    from turboframe.web import admin

    ran = []
    monkeypatch.setattr(admin, "run", lambda rest, prog="": ran.append((rest, prog)) or 0)
    assert cli.main(["web", "user", "list", "--config", "x.yaml"]) == 0
    assert cli.main(["--home", str(tmp_path), "web", "config", "check"]) == 0
    assert ran == [(["user", "list", "--config", "x.yaml"], "turbops web"), (["config", "check"], "turbops web")]
    monkeypatch.setattr(cli, "start", lambda where: 0)
    monkeypatch.setattr(cli, "web", lambda given: pytest.fail("not the web mode"))
    from turbops import hosts
    monkeypatch.setattr(hosts, "run", lambda *a: 0)
    assert cli.main(["--home", str(tmp_path), "hosts", "show", "web"]) == 0  # a host called web is a host
    assert len(ran) == 2
