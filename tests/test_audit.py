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


def test_prune_deletes_only_what_ended_before_the_retention(audit):
    from datetime import datetime, timedelta, timezone
    old = audit.start("host.trust", host="old", parameters={"fingerprint": FP})
    audit.end(old, "success")
    open_ = audit.start("host.trust", host="open", parameters={"fingerprint": FP})  # never ended
    recent = audit.start("host.trust", host="recent", parameters={"fingerprint": FP})
    audit.end(recent, "success")
    later = datetime.now(timezone.utc) + timedelta(days=30)
    assert audit.prune(365, now=later) == 0
    assert audit.prune(29, now=later) == 2  # both ended records are now older than 29 days
    assert [r.host for r in audit.records()] == ["open"]  # one never ended stays: it reads as unknown
    assert open_
    for days in (0, -1, 36501, 1.5, True):
        with pytest.raises(AuditError):
            audit.prune(days)


def test_prune_without_a_database_creates_none(tmp_path):
    audit = Audit(tmp_path / "turbops.db", "0.0.1")
    assert audit.prune() == 0 and not audit.path.exists()


def test_an_inventory_edit_is_typed(audit):
    record = audit.start("inventory.edit", host="app1", parameters={"action": "edit", "previous": "app0"})
    audit.end(record, "failure", "inventory_refused")
    (found,) = audit.records()
    assert (found.effect, dict(found.parameters), found.reason) == \
        ("change", {"action": "edit", "previous": "app0"}, "inventory_refused")
    with pytest.raises(AuditError):
        audit.start("inventory.edit", host="app1", parameters={"action": "rename"})
