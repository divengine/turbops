# SPDX-License-Identifier: GPL-3.0-or-later
"""Operations: what Turbops does on a server, with a declared effect, the confirmation that follows from it, a
timeout and a typed result (docs/operations.md).

Nothing here connects. ``judge`` reads what the transport says a command gave (``transport.ssh.Ran``, or anything
with the same fields) and tells its result: ``success``, ``failure`` or ``unknown``, with a reason code and typed
details for the audit record and one fixed text for the screen. The command's own output is never part of them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

NONE, YES_NO, TYPE_HOST = "none", "yes_no", "type_host"
CONFIRM = {"read": NONE, "change": YES_NO, "destroy": TYPE_HOST}  # never weaker than the effect
_SIGNAL = re.compile(r"[A-Z0-9]{1,16}\Z")


def confirmation(effect: str) -> str:
    """How to ask before an operation with ``effect``: not at all for ``read``, Yes or No (No first) for
    ``change``, and the host's id typed for ``destroy``. An effect that is not known asks the most."""
    return CONFIRM.get(effect, TYPE_HOST)


@dataclass(frozen=True)
class Outcome:
    """A command's result: for the audit record, ``result``, ``reason`` and ``details``; for the screen, ``text``."""

    result: str
    reason: str | None
    details: dict = field(default_factory=dict)
    text: str = ""


def judge(ran, timeout: float) -> Outcome:
    """The result of a command that ``ran`` describes. A command whose end was not seen is ``unknown``: it may
    have run to the end, or done part of its work, so it is never called failed or done, and never run again by
    itself."""
    started = bool(getattr(ran, "started", False))
    status = getattr(ran, "status", None)
    signal = getattr(ran, "signal", None)
    if not started:
        if getattr(ran, "refused", False):
            return Outcome("failure", "command_refused", {},
                           "Not run: the server refused to run a command.")
        if getattr(ran, "timed_out", False):
            return Outcome("unknown", "timeout", {"seconds": timeout},
                           f"Unknown: the server did not say within {timeout:g} seconds whether it started the "
                           "command. It may have run. Turbops does not run it again.")
        return Outcome("unknown", "connection_lost", {"stage": "before"},
                       "Unknown: the connection failed before the server said it started the command. It may have "
                       "run. Turbops does not run it again.")
    if type(status) is int:
        if status == 0:
            return Outcome("success", None, {}, "Done: exit status 0.")
        if 0 < status < 256:
            return Outcome("failure", "command_failed", {"status": status}, f"Failed: exit status {status}.")
        return Outcome("failure", "command_failed", {}, "Failed: an exit status out of range.")
    if isinstance(signal, str) and signal:
        if _SIGNAL.match(signal):
            return Outcome("failure", "command_failed", {"signal": signal}, f"Failed: ended by the signal {signal}.")
        return Outcome("failure", "command_failed", {}, "Failed: ended by a signal.")
    if getattr(ran, "timed_out", False):
        return Outcome("unknown", "timeout", {"seconds": timeout},
                       f"Unknown: it did not end within {timeout:g} seconds. It may still be running, or have done "
                       "part of its work. Turbops does not run it again.")
    return Outcome("unknown", "connection_lost", {"stage": "during"},
                   "Unknown: the connection was lost while it ran. It may have run to the end, or done part of "
                   "its work. Turbops does not run it again.")


def stopped() -> Outcome:
    """Stopped by you once Turbops had asked the server to run it (its window closed): whether it ran, and how far,
    is unknown."""
    return Outcome("unknown", "cancelled_by_user", {},
                   "Unknown: stopped while it ran. It may have run to the end, or done part of its work.")
