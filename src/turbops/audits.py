# SPDX-License-Identifier: GPL-3.0-or-later
"""``turbops audit list``: the audit record, as text or as a JSON document (docs/cli.md, "audit list").

It only reads: it creates no folder and no database, prunes nothing and changes no record. Every value it prints
is one the record kept with its type checked (docs/audit.md); there is no free text in it to print.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date

from turbops import __version__
from turbops.core.audit import OPERATIONS, RESULTS, Audit, AuditError, Record
from turbops.core.home import Home

VERSION = 1
OK, FAILED, USAGE = 0, 1, 2
DEFAULT_LIMIT = 50
_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")


class Refused(Exception):
    def __init__(self, reason: str, message: str, code: int = USAGE) -> None:
        super().__init__(message)
        self.reason, self.code = reason, code


def document(record: Record) -> dict:
    return {"id": record.id, "started": record.started, "ended": record.ended, "who": record.who,
            "operation": record.operation, "operation_version": record.operation_version, "effect": record.effect,
            "host": record.host, "port": record.port, "jumps": list(record.jumps),
            "parameters": dict(record.parameters), "result": record.result, "reason": record.reason,
            "details": dict(record.details), "inventory": record.inventory, "version": record.version}


def select(records: list[Record], host: str | None = None, operation: str | None = None,
           result: str | None = None, since: str | None = None, limit: int | None = DEFAULT_LIMIT) -> list[Record]:
    """The records that match, oldest first; with ``limit``, only the newest that many of them."""
    if host is not None and not _ID.match(host):
        raise Refused("bad_filter", "--host takes a host id: a-z, 0-9, '.', '_', '-'.")
    if operation is not None and operation not in OPERATIONS:
        raise Refused("bad_filter", f"--operation takes one of: {', '.join(sorted(OPERATIONS))}.")
    if result is not None and result not in RESULTS:
        raise Refused("bad_filter", f"--result takes one of: {', '.join(RESULTS)}.")
    if since is not None:
        try:
            since = date.fromisoformat(since).isoformat()
        except ValueError:
            raise Refused("bad_filter", "--since takes a date as YYYY-MM-DD (UTC).") from None
    if limit is not None and limit < 1:
        raise Refused("bad_filter", "--limit takes a whole number from 1.")
    chosen = [r for r in records if (host is None or r.host == host or host in r.jumps)
              and (operation is None or r.operation == operation) and (result is None or r.result == result)
              and (since is None or r.started[:10] >= since)]
    return chosen[-limit:] if limit else chosen


def text(records: list[Record]) -> str:
    if not records:
        return "No audit records."
    rows = [("STARTED (UTC)", "OPERATION", "EFFECT", "HOST", "RESULT", "REASON", "PARAMETERS")]
    for r in records:
        where = (r.host or "-") + (f" (via {','.join(r.jumps)})" if r.jumps else "")
        params = " ".join(f"{k}={v}" for k, v in sorted(r.parameters.items()))
        reason = (r.reason or "-") + "".join(f" {k}={v}" for k, v in sorted(r.details.items()))
        rows.append((r.started[:19].replace("T", " "), r.operation, r.effect, where, r.result, reason, params))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in rows)


def run(home: Home, as_json: bool, host: str | None = None, operation: str | None = None,
        result: str | None = None, since: str | None = None, limit: int | None = DEFAULT_LIMIT) -> int:
    try:
        records = Audit(home.database, __version__).records()
        chosen = select(records, host, operation, result, since, limit)
    except Refused as e:
        return _refused(e, as_json)
    except AuditError as e:
        return _refused(Refused("audit_unreadable", f"The audit record cannot be read: {e}.", FAILED), as_json)
    if as_json:
        out = {"kind": "turbops.audit", "version": VERSION, "database": str(home.database),
               "total": len(records), "records": [document(r) for r in chosen]}
        print(json.dumps(out, indent=2))
    else:
        print(text(chosen))
    return OK


def _refused(error: Refused, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"kind": "turbops.error", "version": VERSION, "reason": error.reason,
                          "message": str(error), "problems": []}, indent=2))
    else:
        print(f"turbops: {error}", file=sys.stderr)
    return error.code
