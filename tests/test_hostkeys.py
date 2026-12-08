# SPDX-License-Identifier: GPL-3.0-or-later
import base64
import hashlib
import hmac
import os
import struct
import sys

import pytest

from turbops.core import hostkeys
from turbops.core.audit import Audit, AuditError
from turbops.core.hostkeys import State, classify, fingerprint, key_type, parse, trust, trust_line


def blob(kind="ssh-ed25519", body=b"A"):
    name = kind.encode()
    return struct.pack(">I", len(name)) + name + struct.pack(">I", 32) + body * 32


K1, K2, K3 = blob(body=b"1"), blob(body=b"2"), blob(body=b"3")
RSA = blob("ssh-rsa", b"R")


def line(hosts, key, marker=""):
    return f"{marker + ' ' if marker else ''}{hosts} {key_type(key)} {base64.b64encode(key).decode()}"


def verdict(lines, host="web.test", port=22, shown=K1):
    entries, bad = parse("\n".join(lines).encode(), "kh")
    return classify(entries, bad, host, port, shown)


def test_fingerprint_is_openssh_form():
    assert fingerprint(K1) == "SHA256:" + base64.b64encode(hashlib.sha256(K1).digest()).decode().rstrip("=")
    assert len(fingerprint(K1)) == 50


@pytest.mark.parametrize("lines, state", [
    ([], State.UNKNOWN),
    ([line("web.test", K1)], State.CORRECT),
    ([line("other.test", K2)], State.UNKNOWN),
    ([line("web.test", K2)], State.CHANGED),
    ([line("web.test", K1), line("*", K1, "@revoked")], State.REVOKED),
    ([line("nothing.test", K1, "@revoked")], State.REVOKED),  # a revoked key is never trusted, for any host
    ([line("web.test", K1), line("web.test", K2)], State.CONFLICT),
    ([line("*.test", K3, "@cert-authority")], State.UNSUPPORTED),
    ([line("web.test,other.test", K1)], State.CORRECT),
    ([line("*.test", K1)], State.CORRECT),
    ([line("w?b.test", K1)], State.CORRECT),
    ([line("*.test,!web.test", K1)], State.UNKNOWN),
    ([line("WEB.TEST", K1)], State.CORRECT),
])
def test_states(lines, state):
    assert verdict(lines).state == state


def test_only_another_type_known_is_changed_and_says_so():
    v = verdict([line("web.test", RSA)])
    assert v.state == State.CHANGED and v.other_type and v.state.blocks


def test_ports():
    assert verdict([line("[web.test]:2222", K1)], port=2222).state == State.CORRECT
    assert verdict([line("web.test", K1)], port=2222).state == State.UNKNOWN
    assert verdict([line("[web.test]:2222", K1)]).state == State.UNKNOWN
    assert verdict([line("[*.test]:2222", K1)], port=2222).state == State.CORRECT


def test_hashed_names():
    salt = os.urandom(20)
    digest = hmac.new(salt, b"web.test", hashlib.sha1).digest()
    hashed = f"|1|{base64.b64encode(salt).decode()}|{base64.b64encode(digest).decode()}"
    assert verdict([line(hashed, K1)]).state == State.CORRECT
    assert verdict([line(hashed, K1)], host="other.test").state == State.UNKNOWN


@pytest.mark.parametrize("text, why", [
    ("web.test ssh-ed25519", "fewer than three"),
    ("web.test ssh-ed25519 !!!notbase64", "base64"),
    (f"web.test ssh-rsa {base64.b64encode(K1).decode()}", "does not match"),
    (f"@markme web.test ssh-ed25519 {base64.b64encode(K1).decode()}", "unknown marker"),
    (f"|1|abc|def ssh-ed25519 {base64.b64encode(K1).decode()}", "hashed"),
])
def test_unreadable_lines_are_reported_never_skipped_and_never_quoted(text, why):
    entries, bad = parse(f"# comment\n\n{text}\n".encode(), "kh")
    assert entries == [] and len(bad) == 1
    assert bad[0].line == 3 and why in bad[0].why
    assert "web.test" not in str(bad[0])
    v = classify(entries, bad, "web.test", 22, K1)
    assert v.state == State.UNKNOWN and v.unreadable == tuple(bad)


def test_bytes_that_are_not_utf8():
    _, bad = parse(b"\xff\xfe x y\n", "kh")
    assert bad[0].why == "not UTF-8"


def test_read_missing_file_and_known_types(tmp_path):
    assert hostkeys.read(tmp_path / "none") == ([], [])
    (tmp_path / "kh").write_text("\n".join([line("web.test", RSA), line("web.test", K1), line("x", K2)]) + "\n")
    entries, _ = hostkeys.read(tmp_path / "kh")
    assert hostkeys.known_types(entries, "web.test", 22) == ["ssh-rsa", "ssh-ed25519"]


def test_trust_line_round_trips():
    entries, bad = parse(trust_line("web.test", 2222, K1), "kh")
    assert not bad and classify(entries, bad, "web.test", 2222, K1).state == State.CORRECT
    with pytest.raises(ValueError):
        trust_line("a b", 22, K1)


@pytest.mark.parametrize("bad", [b"", b"\x00\x00\x00\x05ab", b"\x00\x00\x00\x02ab", b"\x00\x00\x00\x03a b..."])
def test_key_type_refuses_what_is_not_a_key(bad):
    with pytest.raises(ValueError):
        key_type(bad)


# ---------------------------------------------------------------- trusting, with its record
def test_trust_records_then_saves(tmp_path):
    audit, path = Audit(tmp_path / "t.db", "0.0.1"), tmp_path / "known_hosts"
    path.write_bytes(b"old.test ssh-ed25519 AAAA")  # no final newline: one is added
    assert trust(audit, path, "web1", "web.test", 22, K1, "a" * 64) is True
    lines = path.read_bytes().splitlines()
    assert lines[0] == b"old.test ssh-ed25519 AAAA" and lines[1] == trust_line("web.test", 22, K1).rstrip()
    (record,) = audit.records()
    assert (record.operation, record.effect, record.result, record.host, record.port) == (
        "host.trust", "change", "success", "web1", 22)
    assert record.parameters == {"fingerprint": fingerprint(K1), "algorithm": "ssh-ed25519"}


def test_no_record_no_trust(tmp_path, monkeypatch):
    path = tmp_path / "known_hosts"
    audit = Audit(tmp_path / "t.db", "0.0.1")
    monkeypatch.setattr(audit, "_connect", lambda: (_ for _ in ()).throw(AuditError("cannot")))
    with pytest.raises(AuditError):
        trust(audit, path, "web1", "web.test", 22, K1, None)
    assert not path.exists()


def test_a_failed_save_is_recorded_as_failure(tmp_path, monkeypatch):
    audit = Audit(tmp_path / "t.db", "0.0.1")
    monkeypatch.setattr(hostkeys, "add", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        trust(audit, tmp_path / "known_hosts", "web1", "web.test", 22, K1, None)
    (record,) = audit.records()
    assert (record.result, record.reason) == ("failure", "internal")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_turbops_known_hosts_is_private(tmp_path):
    trust(Audit(tmp_path / "t.db", "0"), tmp_path / "known_hosts", "web1", "web.test", 22, K1, None)
    assert os.stat(tmp_path / "known_hosts").st_mode & 0o077 == 0
    assert os.stat(tmp_path / "t.db").st_mode & 0o077 == 0
