# SPDX-License-Identifier: GPL-3.0-or-later
import sqlite3

import pytest

from turbops.core.audit import SCHEMA, Audit, AuditError

FP = "SHA256:" + "A" * 43


@pytest.fixture
def audit(tmp_path):
    return Audit(tmp_path / "turbops.db", "0.0.1")


def test_two_steps(audit):
    record = audit.start("host.trust", host="web1", port=22, parameters={"fingerprint": FP, "algorithm": "ssh-ed25519"})
    (started,) = audit.records()
    assert started.result == "unknown" and started.ended is None  # still started reads as unknown
    audit.end(record, "success")
    (ended,) = audit.records()
    assert ended.result == "success" and ended.ended and ended.version == "0.0.1" and ended.who


@pytest.mark.parametrize("kwargs", [
    {"parameters": {"fingerprint": "hunter2"}},
    {"parameters": {"password": "hunter2"}},
    {"host": "Web 1"},
    {"port": 0},
    {"jumps": ("ok", "Bad Id")},
    {"inventory": "nothex"},
])
def test_values_that_do_not_fit_are_refused_and_nothing_is_stored(audit, kwargs, tmp_path):
    with pytest.raises(AuditError):
        audit.start("host.trust", **kwargs)
    assert audit.records() == []
    if audit.path.exists():
        assert b"hunter2" not in audit.path.read_bytes()


def test_undeclared_operation(audit):
    with pytest.raises(AuditError):
        audit.start("host.destroy")


def test_a_bad_reason_or_detail_becomes_internal(audit):
    for reason, details in [("made_up", {}), ("timeout", {"seconds": "soon"}), ("timeout", {"text": "x"}),
                            (None, {"seconds": 1})]:
        record = audit.start("host.trust")
        audit.end(record, "failure", reason, details)
    assert {(r.reason, tuple(r.details)) for r in audit.records()} == {("internal", ())}


def test_a_good_reason_keeps_its_details(audit):
    record = audit.start("host.trust")
    audit.end(record, "failure", "host_key_changed", {"fingerprint": FP})
    assert audit.records()[0].details == {"fingerprint": FP}


def test_end_twice_or_unknown_id(audit):
    record = audit.start("host.trust")
    audit.end(record, "success")
    with pytest.raises(AuditError):
        audit.end(record, "failure")
    with pytest.raises(AuditError):
        audit.end("0" * 32, "success")


def test_schema_version_and_a_newer_database(audit):
    audit.start("host.trust")
    db = sqlite3.connect(audit.path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA
    db.execute(f"PRAGMA user_version = {SCHEMA + 1}")
    db.commit()
    db.close()
    with pytest.raises(AuditError, match="newer"):
        audit.start("host.trust")


def test_a_database_that_cannot_be_opened(tmp_path):
    (tmp_path / "dir.db").mkdir()
    with pytest.raises(AuditError):
        Audit(tmp_path / "dir.db", "0").start("host.trust")
