# SPDX-License-Identifier: GPL-3.0-or-later
"""The audit record: typed fields, no free text, written in two steps (docs/audit.md).

The database, its ``audit`` table, and the operations declared below. Every value is checked against its type on
the way in; one that does not fit is refused, never stored. A record still marked started is read as ``unknown``.
Records ended longer ago than the retention (365 days unless set) are deleted by ``prune``; one never ended is
never deleted.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import secrets
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = 1
RETENTION_DAYS = 365  # records kept after they ended, unless settings.json says otherwise
MAX_RETENTION_DAYS = 36500
EFFECTS = ("read", "change", "destroy")
RESULTS = ("success", "failure", "cancelled", "unknown")

_FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}\Z")
_ALGORITHM = re.compile(r"[a-z0-9@._+-]{1,64}\Z")
_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_WHO = re.compile(r"[A-Za-z0-9._@$\\ -]{1,64}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_SIGNAL = re.compile(r"[A-Z0-9]{1,16}\Z")

TYPES = {  # a type is a check: a value that fails it is refused
    "fingerprint": lambda v: isinstance(v, str) and bool(_FINGERPRINT.match(v)),
    "algorithm": lambda v: isinstance(v, str) and bool(_ALGORITHM.match(v)),
    "line": lambda v: type(v) is int and 0 <= v < 10**9,
    "seconds": lambda v: type(v) in (int, float) and 0 <= v < 10**7,
    "method": lambda v: v in ("agent", "file", "password", "keyring"),
    "stage": lambda v: v in ("before", "during", "after"),
    "id": lambda v: isinstance(v, str) and bool(_ID.match(v)),
    "side": lambda v: v in ("local", "remote"),
    "port": lambda v: type(v) is int and 0 < v < 65536,
    "flag": lambda v: type(v) is bool,
    "purpose": lambda v: v in ("console", "health", "check", "command"),
    "action": lambda v: v in ("add", "edit", "remove"),
    "status": lambda v: type(v) is int and 0 < v < 256,
    "signal": lambda v: isinstance(v, str) and bool(_SIGNAL.match(v)),
}

OPERATIONS = {  # id: (version, effect, the parameters it declares safe, each with its type); effect None: each
    # start gives it, from what the operation declares (a saved command's effect, in the inventory)
    "host.trust": (1, "change", {"fingerprint": "fingerprint", "algorithm": "algorithm"}),
    "connection.open": (1, "read", {"purpose": "purpose", "method": "method"}),
    "tunnel.open": (1, "change", {"name": "id", "side": "side", "listen_port": "port", "to_port": "port",
                                  "loopback": "flag", "keep": "flag"}),
    "command.run": (1, None, {"command": "id"}),
    "command.send": (1, None, {"command": "id"}),
    "inventory.edit": (1, "change", {"action": "action", "previous": "id"}),
}

REASONS = {  # code: the details it may carry
    "host_key_unknown": ("fingerprint",), "host_key_changed": ("fingerprint",),
    "host_key_revoked": ("fingerprint",), "host_key_conflict": ("fingerprint",),
    "host_key_unsupported": ("fingerprint",), "known_hosts_unreadable": ("line",),
    "auth_failed": ("method",), "unreachable": ("seconds",), "timeout": ("seconds",),
    "cancelled_by_user": (), "connection_lost": ("stage",), "not_confirmed": (), "listen_failed": (), "internal": (),
    "credential_unavailable": ("method",), "forwarding_refused": (), "session_refused": (),
    "no_common_algorithm": (), "command_failed": ("status", "signal"), "command_refused": (),
    "input_refused": (), "inventory_refused": (), "write_failed": (),
}
_DETAIL_TYPE = {"fingerprint": "fingerprint", "line": "line", "method": "method", "seconds": "seconds",
                "stage": "stage", "status": "status", "signal": "signal"}

_TABLE = """
CREATE TABLE IF NOT EXISTS audit (
    id TEXT PRIMARY KEY,
    started TEXT NOT NULL,
    ended TEXT,
    who TEXT NOT NULL,
    operation TEXT NOT NULL,
    operation_version INTEGER NOT NULL,
    effect TEXT NOT NULL CHECK (effect IN ('read', 'change', 'destroy')),
    host TEXT,
    port INTEGER,
    jumps TEXT NOT NULL,
    parameters TEXT NOT NULL,
    result TEXT CHECK (result IN ('success', 'failure', 'cancelled', 'unknown')),
    reason TEXT,
    details TEXT NOT NULL DEFAULT '{}',
    inventory TEXT,
    version TEXT NOT NULL
)"""


class AuditError(Exception):
    """The record could not be written. A change waiting for it does not happen."""


@dataclass(frozen=True)
class Record:
    id: str
    started: str
    ended: str | None
    who: str
    operation: str
    operation_version: int
    effect: str
    host: str | None
    port: int | None
    jumps: tuple[str, ...]
    parameters: Mapping[str, object]
    result: str          # "unknown" while it is still marked started
    reason: str | None
    details: Mapping[str, object]
    inventory: str | None
    version: str


class Audit:
    """The database ``turbops.db`` in Turbops's folder. Each call opens it, writes and closes it."""

    def __init__(self, path: Path, version: str) -> None:
        self.path, self.version = Path(path), version

    def _connect(self) -> sqlite3.Connection:
        try:
            if not self.path.exists():  # created private to the user before SQLite opens it
                os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600))
            db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
            db.execute("PRAGMA synchronous = FULL")
            found = db.execute("PRAGMA user_version").fetchone()[0]
            if found > SCHEMA:
                db.close()
                raise AuditError(f"the audit database is from a newer Turbops (schema {found})")
            if found < SCHEMA:
                db.execute(_TABLE)
                db.execute(f"PRAGMA user_version = {SCHEMA}")
            return db
        except (sqlite3.Error, OSError) as e:
            raise AuditError(f"the audit database cannot be opened ({type(e).__name__})") from None

    def start(self, operation: str, *, host: str | None = None, port: int | None = None,
              jumps: tuple[str, ...] = (), parameters: Mapping[str, object] | None = None,
              inventory: str | None = None, effect: str | None = None) -> str:
        """Write the started record and return its id. AuditError if it cannot be written or a value does
        not fit its type: the operation must not start then. ``effect`` is given only for an operation whose
        effect each start declares."""
        if operation not in OPERATIONS:
            raise AuditError("the operation is not declared")
        op_version, fixed, declared = OPERATIONS[operation]
        if (fixed is None) == (effect is None) or (effect is not None and effect not in EFFECTS):
            raise AuditError("the effect is not given, or not one of read, change and destroy")
        effect = fixed or effect
        parameters = dict(parameters or {})
        if set(parameters) - set(declared) or not all(TYPES[declared[k]](v) for k, v in parameters.items()):
            raise AuditError("a parameter is not declared or does not fit its type")
        if host is not None and not (isinstance(host, str) and _ID.match(host)):
            raise AuditError("the host is not an inventory id")
        if port is not None and not (type(port) is int and 0 < port < 65536):
            raise AuditError("the port does not fit its type")
        if not all(isinstance(j, str) and _ID.match(j) for j in jumps):
            raise AuditError("a jump host is not an inventory id")
        if inventory is not None and not (isinstance(inventory, str) and _DIGEST.match(inventory)):
            raise AuditError("the inventory digest does not fit its type")
        record = secrets.token_hex(16)
        db = self._connect()
        try:
            db.execute("INSERT INTO audit (id, started, who, operation, operation_version, effect, host, port, "
                       "jumps, parameters, inventory, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (record, _now(), _who(), operation, op_version, effect, host, port, json.dumps(list(jumps)),
                        json.dumps(parameters, sort_keys=True), inventory, self.version))
        except sqlite3.Error as e:
            raise AuditError(f"the audit record cannot be written ({type(e).__name__})") from None
        finally:
            db.close()
        return record

    def end(self, record: str, result: str, reason: str | None = None,
            details: Mapping[str, object] | None = None) -> None:
        """Close a started record. A reason or detail that does not fit is replaced by ``internal``."""
        details = dict(details or {})
        if result not in RESULTS:
            result, reason, details = "unknown", "internal", {}
        if reason is not None and (reason not in REASONS or set(details) - set(REASONS[reason])
                                   or not all(TYPES[_DETAIL_TYPE[k]](v) for k, v in details.items())):
            reason, details = "internal", {}
        if reason is None and details:
            reason, details = "internal", {}
        db = self._connect()
        try:
            changed = db.execute("UPDATE audit SET ended = ?, result = ?, reason = ?, details = ? "
                                 "WHERE id = ? AND ended IS NULL",
                                 (_now(), result, reason, json.dumps(details, sort_keys=True), record)).rowcount
        except sqlite3.Error as e:
            raise AuditError(f"the audit record cannot be written ({type(e).__name__})") from None
        finally:
            db.close()
        if changed != 1:
            raise AuditError("no started record with that id")

    def records(self) -> list[Record]:
        """Oldest first. One never ended reads as ``unknown``."""
        if not self.path.exists():
            return []
        db = self._connect()
        try:
            rows = db.execute("SELECT id, started, ended, who, operation, operation_version, effect, host, port, "
                              "jumps, parameters, result, reason, details, inventory, version FROM audit "
                              "ORDER BY started, rowid").fetchall()
        except sqlite3.Error as e:
            raise AuditError(f"the audit records cannot be read ({type(e).__name__})") from None
        finally:
            db.close()
        return [Record(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[8], tuple(json.loads(r[9])),
                       json.loads(r[10]), r[11] if r[2] else "unknown", r[12], json.loads(r[13]), r[14], r[15])
                for r in rows]


    def prune(self, days: int = RETENTION_DAYS, now: datetime | None = None) -> int:
        """Delete the records that ended more than ``days`` days ago; return how many. Records never ended are kept:
        they read as unknown, and are what an interrupted change leaves behind."""
        if type(days) is not int or not 0 < days <= MAX_RETENTION_DAYS:
            raise AuditError("the retention is not a whole number of days from 1 to 36500")
        if not self.path.exists():
            return 0
        limit = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        db = self._connect()
        try:
            return db.execute("DELETE FROM audit WHERE ended IS NOT NULL AND ended < ?", (limit,)).rowcount
        except sqlite3.Error as e:
            raise AuditError(f"the audit records cannot be pruned ({type(e).__name__})") from None
        finally:
            db.close()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _who() -> str:
    try:
        name = getpass.getuser()
    except Exception:  # no user name in the environment: still recorded, as unknown
        return "?"
    return name if _WHO.match(name) else "?"
