# SPDX-License-Identifier: GPL-3.0-or-later
"""Host keys: what the known_hosts files say about the key a server shows (docs/hostkeys.md).

Two files are read: the user's ``~/.ssh/known_hosts``, never written, and Turbops's own, where new trust goes.
A line that cannot be read is reported by its number and a fixed reason, never by its text, and never skipped
silently. Nothing here opens a connection: the key comes from the transport, as the bytes of its public blob.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import struct
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from turbops.core.audit import Audit, AuditError
from turbops.core.editing import write_atomically

MAX_BYTES = 4 * 1024 * 1024
_TYPE = re.compile(r"[A-Za-z0-9@._+-]{1,64}\Z")


class State(str, Enum):
    CORRECT = "correct"          # a trusted key for this host is the one shown
    UNKNOWN = "unknown"          # nothing is known about this host: the user may trust it, explicitly
    CHANGED = "changed"          # this host is known with other keys: blocked
    REVOKED = "revoked"          # the key shown is revoked: blocked
    CONFLICT = "conflict"        # the files trust this key and another of the same type for the host: blocked
    UNSUPPORTED = "unsupported"  # a line Turbops does not handle (a certificate authority) names this host: blocked

    @property
    def blocks(self) -> bool:
        return self not in (State.CORRECT, State.UNKNOWN)


@dataclass(frozen=True)
class Unreadable:
    """A line not used: the file, its number and why. Never its text."""

    source: str
    line: int
    why: str

    def __str__(self) -> str:
        return f"{self.source}, line {self.line}: {self.why}"


@dataclass(frozen=True)
class Entry:
    source: str
    line: int
    marker: str            # "", "revoked" or "cert-authority"
    patterns: str          # the host field, as written; matched by matches()
    key_type: str
    blob: bytes

    def matches(self, host: str, port: int) -> bool:
        return _matches(self.patterns, host, port)


@dataclass(frozen=True)
class Verdict:
    state: State
    fingerprint: str
    key_type: str
    other_type: bool = False                    # CHANGED because only keys of other types are known
    unreadable: tuple[Unreadable, ...] = ()     # lines of either file that were not used


# ---------------------------------------------------------------------------------------------- keys
def fingerprint(blob: bytes) -> str:
    """OpenSSH's form: SHA256: and the digest in base64 without padding."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def key_type(blob: bytes) -> str:
    """The type named inside a public key blob; ValueError if it is not one."""
    if len(blob) < 4:
        raise ValueError("too short")
    (size,) = struct.unpack(">I", blob[:4])
    name = blob[4:4 + size]
    if size == 0 or len(name) != size or len(blob) == 4 + size:
        raise ValueError("not a key")
    text = name.decode("ascii", "replace")
    if not _TYPE.match(text):
        raise ValueError("not a key type")
    return text


# ---------------------------------------------------------------------------------------------- reading
def parse(data: bytes, source: str) -> tuple[list[Entry], list[Unreadable]]:
    entries, bad = [], []
    if len(data) > MAX_BYTES:
        return [], [Unreadable(source, 0, f"the file is larger than {MAX_BYTES} bytes")]
    for number, raw in enumerate(data.split(b"\n"), 1):
        line = raw.strip()
        if not line or line.startswith(b"#"):
            continue
        try:
            text = line.decode("utf-8")
        except UnicodeDecodeError:
            bad.append(Unreadable(source, number, "not UTF-8"))
            continue
        fields = text.split()
        marker = ""
        if fields[0].startswith("@"):
            marker = fields.pop(0)[1:]
            if marker not in ("revoked", "cert-authority"):
                bad.append(Unreadable(source, number, "an unknown marker"))
                continue
        if len(fields) < 3:
            bad.append(Unreadable(source, number, "fewer than three fields"))
            continue
        patterns, named, encoded = fields[0], fields[1], fields[2]
        try:
            blob = base64.b64decode(encoded, validate=True)
            inside = key_type(blob)
        except (binascii.Error, ValueError):
            bad.append(Unreadable(source, number, "the key is not valid base64 of a public key"))
            continue
        if inside != named:
            bad.append(Unreadable(source, number, "the key's type does not match the type field"))
            continue
        if patterns.startswith("|") and not _hashed(patterns):
            bad.append(Unreadable(source, number, "a hashed host name Turbops cannot read"))
            continue
        entries.append(Entry(source, number, marker, patterns, named, blob))
    return entries, bad


def read(path: Path) -> tuple[list[Entry], list[Unreadable]]:
    """A missing file is empty. A file that cannot be read is one unreadable 'line 0'."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return [], []
    except OSError as e:
        return [], [Unreadable(str(path), 0, f"the file cannot be read ({type(e).__name__})")]
    return parse(data, str(path))


# ---------------------------------------------------------------------------------------------- deciding
def classify(entries: list[Entry], unreadable: list[Unreadable], host: str, port: int, blob: bytes) -> Verdict:
    """What the files say about ``blob`` shown by ``host``:``port``. A revoked key always wins."""
    kind = key_type(blob)
    shown = fingerprint(blob)
    mine = [e for e in entries if e.matches(host, port)]

    def verdict(state: State, other: bool = False) -> Verdict:
        return Verdict(state, shown, kind, other, tuple(unreadable))

    if any(e.marker == "revoked" and e.blob == blob for e in entries):  # revoked for any host: never trusted
        return verdict(State.REVOKED)
    if any(e.marker == "cert-authority" for e in mine):
        return verdict(State.UNSUPPORTED)
    trusted = [e for e in mine if not e.marker]
    same_type = [e for e in trusted if e.key_type == kind]
    if any(e.blob == blob for e in same_type):
        if any(e.blob != blob for e in same_type):
            return verdict(State.CONFLICT)
        return verdict(State.CORRECT)
    if same_type:
        return verdict(State.CHANGED)
    if trusted:
        return verdict(State.CHANGED, other=True)
    return verdict(State.UNKNOWN)


def known_types(entries: list[Entry], host: str, port: int) -> list[str]:
    """The key types trusted for this host, so the transport asks the server for one of them first."""
    return list(dict.fromkeys(e.key_type for e in entries if not e.marker and e.matches(host, port)))


# ---------------------------------------------------------------------------------------------- trusting
def host_name(host: str, port: int) -> str:
    return host if port == 22 else f"[{host}]:{port}"


def trust_line(host: str, port: int, blob: bytes) -> bytes:
    """The line for Turbops's own file. The host name is written in clear, as ssh-keyscan does."""
    name = host_name(host, port)
    if any(c.isspace() or c in ",#|@!*?" for c in name) or not name.isprintable():
        raise ValueError("the host name cannot be written in known_hosts")
    return f"{name} {key_type(blob)} {base64.b64encode(blob).decode()}\n".encode()


def add(path: Path, line: bytes) -> None:
    """Add ``line`` to Turbops's own file: the whole file written again at once, private to the user."""
    try:
        with open(path, "rb") as f:
            old = f.read(MAX_BYTES + 1)
    except FileNotFoundError:
        old = b""
    if len(old) > MAX_BYTES:
        raise OSError("the known_hosts file is too large")
    write_atomically(path, old + (b"" if not old or old.endswith(b"\n") else b"\n") + line)


def trust(audit: Audit, path: Path, host_id: str, address: str, port: int, blob: bytes,
          inventory: str | None, jumps: tuple[str, ...] = ()) -> bool:
    """Trust ``blob`` for the host, after the user's explicit yes: the record is written as started first (if
    it cannot be, AuditError and nothing changes), then the line, then the result (docs/audit.md).

    True when the record was completed; False when the key was saved but its result could not be recorded,
    so the record stays started and reads as unknown."""
    line = trust_line(address, port, blob)
    record = audit.start("host.trust", host=host_id, port=port, inventory=inventory, jumps=jumps,
                         parameters={"fingerprint": fingerprint(blob), "algorithm": key_type(blob)})
    try:
        add(path, line)
    except BaseException:
        try:
            audit.end(record, "failure", "internal")
        except AuditError:
            pass  # the record stays started: unknown, never success
        raise
    try:
        audit.end(record, "success")
    except AuditError:
        return False
    return True


# ---------------------------------------------------------------------------------------------- matching
def _matches(patterns: str, host: str, port: int) -> bool:
    name = host_name(host.lower(), port)
    if patterns.startswith("|"):
        salt, digest = _hashed(patterns)
        return hmac.compare_digest(hmac.new(salt, name.encode(), hashlib.sha1).digest(), digest)
    found = False
    for pattern in patterns.lower().split(","):
        negated = pattern.startswith("!")
        if _glob(pattern[1:] if negated else pattern).match(name):
            if negated:
                return False
            found = True
    return found


def _glob(pattern: str) -> re.Pattern:
    """OpenSSH's patterns: * and ? only. Brackets are literal, as in [host]:port."""
    return re.compile("".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern) + r"\Z")


def _hashed(field: str) -> tuple[bytes, bytes] | None:
    parts = field.split("|")
    if len(parts) != 4 or parts[0] or parts[1] != "1":
        return None
    try:
        salt, digest = base64.b64decode(parts[2], validate=True), base64.b64decode(parts[3], validate=True)
    except binascii.Error:
        return None
    return (salt, digest) if len(salt) == 20 and len(digest) == 20 else None
