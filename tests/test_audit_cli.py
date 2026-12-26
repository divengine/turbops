# SPDX-License-Identifier: GPL-3.0-or-later
"""``turbops audit list`` (docs/cli.md): text and JSON, its filters, and that it only reads."""
import json

import pytest

from turbops import cli
from turbops.core.audit import Audit
from turbops.core.home import Home

FP = "SHA256:" + "A" * 43


@pytest.fixture
def home(tmp_path):
    h = Home(tmp_path / "t")
    h.prepare()
    audit = Audit(h.database, "0.0.8")
    trust = audit.start("host.trust", host="web1", port=22, parameters={"fingerprint": FP, "algorithm": "ssh-ed25519"})
    audit.end(trust, "success")
    run = audit.start("command.run", host="db1", port=2222, jumps=("bastion",), parameters={"command": "restart"},
                      effect="change")
    audit.end(run, "failure", "command_failed", {"status": 3})
    audit.start("connection.open", host="web1", parameters={"purpose": "console", "method": "agent"})  # never ended
    return h


def listed(home, capsys, *extra):
    code = cli.main(["audit", "list", "--home", str(home.path), *extra])
    out = capsys.readouterr().out
    return code, out


def test_the_json_document_has_every_typed_field(home, capsys):
    code, out = listed(home, capsys, "--json")
    document = json.loads(out)
    assert code == 0 and (document["kind"], document["version"], document["total"]) == ("turbops.audit", 1, 3)
    trust, run, open_ = document["records"]
    assert (run["operation"], run["effect"], run["host"], run["port"], run["jumps"]) == \
        ("command.run", "change", "db1", 2222, ["bastion"])
    assert (run["parameters"], run["result"], run["reason"], run["details"]) == \
        ({"command": "restart"}, "failure", "command_failed", {"status": 3})
    assert open_["result"] == "unknown" and open_["ended"] is None  # never ended: unknown
    assert set(trust) == {"id", "started", "ended", "who", "operation", "operation_version", "effect", "host", "port",
                          "jumps", "parameters", "result", "reason", "details", "inventory", "version"}


def test_text_and_filters(home, capsys):
    code, out = listed(home, capsys)
    lines = out.splitlines()
    assert code == 0 and lines[0].split()[:3] == ["STARTED", "(UTC)", "OPERATION"] and len(lines) == 4
    assert "db1 (via bastion)" in lines[2] and "command_failed status=3" in lines[2] and "command=restart" in lines[2]
    assert len(json.loads(listed(home, capsys, "--json", "--host", "bastion")[1])["records"]) == 1  # through it
    assert len(json.loads(listed(home, capsys, "--json", "--host", "web1")[1])["records"]) == 2
    assert len(json.loads(listed(home, capsys, "--json", "--operation", "host.trust")[1])["records"]) == 1
    assert len(json.loads(listed(home, capsys, "--json", "--result", "unknown")[1])["records"]) == 1
    assert len(json.loads(listed(home, capsys, "--json", "--since", "2000-01-01")[1])["records"]) == 3
    assert json.loads(listed(home, capsys, "--json", "--since", "2999-01-01")[1])["records"] == []
    newest = json.loads(listed(home, capsys, "--json", "--limit", "1")[1])["records"]
    assert [r["operation"] for r in newest] == ["connection.open"]
    assert len(json.loads(listed(home, capsys, "--json", "--limit", "1", "--all")[1])["records"]) == 3


@pytest.mark.parametrize("extra", [["--host", "Bad Id"], ["--operation", "rm"], ["--result", "ok"],
                                   ["--since", "yesterday"], ["--limit", "0"]])
def test_a_bad_filter_is_a_usage_error(home, capsys, extra):
    code, out = listed(home, capsys, "--json", *extra)
    assert code == 2 and json.loads(out)["reason"] == "bad_filter"


def test_without_a_database_it_lists_nothing_and_creates_nothing(tmp_path, capsys):
    where = tmp_path / "none"
    assert cli.main(["audit", "list", "--home", str(where)]) == 0
    assert capsys.readouterr().out.strip() == "No audit records." and not where.exists()
