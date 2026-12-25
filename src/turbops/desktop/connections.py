# SPDX-License-Identifier: GPL-3.0-or-later
"""A connection's audit record, ``connection.open``: started before the first login, ended when the connection
closes, with a typed reason when it was not opened or was lost (docs/audit.md, "Connections")."""
from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field

from turbops import __version__
from turbops.core.audit import Audit, AuditError
from turbops.core.inventory import Host

SETTLE = 3  # seconds given on exit to the records of connections just closed


class Why:
    """Why a connection was not opened, for its record: a result, one reason code and its typed details. Never
    a message from a server or a library."""

    def __init__(self) -> None:
        self.result, self.reason, self.details = "failure", "internal", {}

    def set(self, result: str, reason: str, **details) -> None:
        self.result, self.reason, self.details = result, reason, details

    def error(self, error: Exception, **more) -> None:
        """From a typed refusal of the transport (``NotReached``, ``NotConnected``)."""
        self.set("failure", getattr(error, "reason", "internal"), **{**getattr(error, "details", {}), **more})


@dataclass
class Record:
    audit: Audit
    id: str
    ended: bool = field(default=False)

    def end(self, result: str, reason: str | None = None, details: dict | None = None) -> None:
        """Close the record once; one that cannot be written stays started and reads as unknown."""
        if self.ended:
            return
        self.ended = True
        with contextlib.suppress(AuditError):
            self.audit.end(self.id, result, reason, details)


def start(app, host: Host, jumps: tuple[str, ...], purpose: str) -> Record | None:
    """The started record of a connection to ``host`` for ``purpose`` (console, health or check). A connection
    only reads, so one whose record cannot be written still opens: the hint says so."""
    digest = app.inventory.digest if getattr(app, "inventory", None) is not None else None
    try:
        audit = Audit(app.home.database, __version__)
        return Record(audit, audit.start("connection.open", host=host.id, port=host.port, jumps=jumps,
                                         parameters={"purpose": purpose, "method": host.credential.kind},
                                         inventory=digest))
    except AuditError:
        app.hint(f"{host.id}: the connection's audit record could not be written.")
        return None


def not_opened(record: Record | None, why: Why) -> None:
    if record is not None:
        record.end(why.result, why.reason, why.details)


def watch(app, record: Record | None, opened) -> None:
    """Once ``opened`` (a shell channel or a connection) is open: its record ends when its connection does,
    ``success`` when Turbops closed it, ``failure`` with ``connection_lost`` when it was lost."""
    connection = getattr(opened, "connection", opened)
    if record is None or not callable(getattr(connection, "wait_closed", None)):
        return

    async def follow() -> None:
        from turbops.transport.ssh import closed_here

        with contextlib.suppress(Exception):
            await connection.wait_closed()
        if closed_here(connection):
            record.end("success")
        else:
            record.end("failure", "connection_lost", {"stage": "during"})

    tasks = _tasks(app)
    task = asyncio.ensure_future(follow())
    tasks.add(task)
    task.add_done_callback(tasks.discard)


def _tasks(app) -> set:
    if not hasattr(app, "_connection_records"):
        app._connection_records = set()
    return app._connection_records


async def settle(app, grace: float = SETTLE) -> None:
    """On exit, after the connections were closed: their records are given ``grace`` seconds to end. One still
    started when Turbops stops reads as unknown."""
    pending = [t for t in _tasks(app) if not t.done()]
    if pending:
        await asyncio.wait(pending, timeout=grace)
