# SPDX-License-Identifier: GPL-3.0-or-later
"""``turbops hosts list``, ``show`` and ``check``: the inventory and a server's host key from the command line,
as text or as JSON for scripts (docs/cli.md). ``list`` and ``show`` only read the inventory. ``check`` asks the
server for its key and compares it with known_hosts: it never trusts a key and never logs in to the server it
checks; behind jump hosts it logs in to them, as the desktop does."""
from __future__ import annotations

import asyncio
import getpass
import json
import shlex
import sys
from collections.abc import Callable

from turbops import __version__
from turbops.core import hostkeys
from turbops.core.home import Home
from turbops.core.hostkeys import State
from turbops.core.inventory import Host, Inventory, InventoryError, load

VERSION = 1  # of every JSON document below; a field is only added, never changed or removed, within a version

# Exit codes (docs/cli.md). 2 is argparse's, for a command written wrong.
OK, FAILED, UNKNOWN, BLOCKED = 0, 1, 3, 4
TRIES = 3  # passphrases asked on the terminal before giving up


class Refused(Exception):
    """A command that cannot be done, with a fixed reason code and text."""

    def __init__(self, reason: str, message: str, problems=()) -> None:
        super().__init__(message)
        self.reason, self.problems = reason, tuple(problems)


# ---------------------------------------------------------------------------------------------- documents
def _inventory(inventory: Inventory) -> dict:
    return {"path": inventory.source, "digest": inventory.digest}


def describe(host: Host, inventory: Inventory | None = None) -> dict:
    """A host as JSON: what the inventory says, resolved, with where each setting came from. A credential is a
    reference, never a secret."""
    out = {
        "id": host.id,
        "address": host.address,
        "port": host.port,
        "user": host.user,
        "credential": str(host.credential),
        "jump": host.jump,
        "groups": list(host.groups),
        "profile": host.profile,
        "description": host.description,
        "sources": dict(host.sources),
        "tunnels": [{"name": t.name, "side": t.side, "listen_host": t.listen_host, "listen_port": t.listen_port,
                     "to_host": t.to_host, "to_port": t.to_port, "keep": t.keep, "description": t.description}
                    for t in host.tunnels],
        "tls": [{"name": t.name, "port": t.port} for t in host.tls],
        "key": host.key,
    }
    if inventory is not None:
        out["jumps"] = [h.id for h in inventory.chain(host.id)[:-1]]
        out["commands"] = [{"id": c.id, "argv": list(c.argv), "effect": c.effect, "timeout": c.timeout,
                            "description": c.description} for c in inventory.commands_for(host.id)]
    return out


def error_document(error: Refused) -> dict:
    return {"kind": "turbops.error", "version": VERSION, "reason": error.reason, "message": str(error),
            "problems": [{"where": p.where, "what": p.what} for p in error.problems]}


# ---------------------------------------------------------------------------------------------- reading
def read(home: Home) -> Inventory:
    """The inventory in ``home``, read only: nothing is created."""
    if not home.inventory.is_file():
        raise Refused("inventory_missing", f"{home.inventory}: there is no inventory. Open Turbops once, or "
                                           "write one (docs/inventory.md).")
    try:
        return load(home.inventory)
    except InventoryError as e:
        raise Refused("inventory_invalid", f"{e.source}: the inventory has {len(e.problems)} problem(s).",
                      e.problems) from None


def find(inventory: Inventory, host_id: str) -> Host:
    try:
        return inventory.host(host_id)
    except KeyError:
        raise Refused("no_such_host", f"{host_id!r} is not in the inventory.") from None


def list_hosts(home: Home) -> dict:
    inventory = read(home)
    return {"kind": "turbops.hosts", "version": VERSION, "inventory": _inventory(inventory),
            "hosts": [describe(h, inventory) for h in sorted(inventory.hosts.values(), key=lambda h: h.id)]}


def show_host(home: Home, host_id: str) -> dict:
    inventory = read(home)
    return {"kind": "turbops.host", "version": VERSION, "inventory": _inventory(inventory),
            "host": describe(find(inventory, host_id), inventory)}


# ---------------------------------------------------------------------------------------------- the check
def _files(home: Home):
    entries, unreadable = [], []
    for path in (home.user_known_hosts(), home.known_hosts):
        found, bad = hostkeys.read(path)
        entries += found
        unreadable += bad
    return entries, unreadable


def ask_on_terminal(host: Host, problem: str, password: bool = False) -> str | None:
    """A locked key file's passphrase, or with ``password`` the server's password, typed hidden on the terminal;
    None when there is no terminal to ask on."""
    if not sys.stdin.isatty():
        return None
    if problem:
        print(f"{host.id}: {problem}", file=sys.stderr)
    try:
        return getpass.getpass(f"{host.id}: password of {host.user}@{host.address}: " if password else
                               f"{host.id}: passphrase for the key file {host.credential.target}: ")
    except (EOFError, KeyboardInterrupt):
        return None


class _Stop(Exception):
    """A hop that cannot be passed: its reason, details and text."""

    def __init__(self, hop: Host, reason: str, message: str, **details) -> None:
        super().__init__(message)
        self.hop, self.reason, self.details = hop, reason, details


async def _keys(hop: Host, ask: Callable[..., str | None]):
    from turbops.transport.ssh import NeedsPassphrase, NotConnected, Password, agent_keys, load_key

    credential = hop.credential
    try:
        if credential.kind == "keyring":
            from turbops.transport import secret

            return None, await secret.login(credential.target, hop.key)
        if credential.kind == "password":
            password = ask(hop, "", password=True)
            if password is None:
                raise _Stop(hop, "credential_unavailable", "The password is asked on the terminal, and there is "
                                                           "none to ask it on.", method="password")
            return None, Password(password)
        if credential.kind == "agent":
            return await agent_keys(credential.target)
        try:
            return None, [load_key(credential.target)]
        except NeedsPassphrase:
            pass
        problem = ""
        for _ in range(TRIES):
            passphrase = ask(hop, problem)
            if passphrase is None:
                raise _Stop(hop, "credential_unavailable", "The key file is locked, and there is no terminal to "
                                                           "ask its passphrase on.", method="file")
            try:
                return None, [load_key(credential.target, passphrase)]
            except NotConnected as e:
                problem = str(e)
            finally:
                passphrase = None
        raise _Stop(hop, "credential_unavailable", f"The passphrase was wrong {TRIES} times.", method="file")
    except NotConnected as e:
        raise _Stop(hop, e.reason, str(e), **e.details) from None


def _verdict_text(host: Host, verdict) -> str:
    if verdict.state == State.CORRECT:
        return "the host key matches known_hosts."
    if verdict.state == State.UNKNOWN:
        return ("the host key is not in known_hosts. Compare its fingerprint with one you got another way, then "
                "trust it in Turbops (Servers > Check host key).")
    return {
        State.CHANGED: "the host key is not the one known_hosts trusts for it. Do not connect until you know why.",
        State.REVOKED: "the host key is revoked in known_hosts.",
        State.CONFLICT: "known_hosts trusts this key and another key of the same type for it.",
        State.UNSUPPORTED: "known_hosts names it in a @cert-authority line; certificates are not checked yet.",
    }[verdict.state]


async def check_host(home: Home, host_id: str, ask: Callable[..., str | None] = ask_on_terminal) -> dict:
    """Check ``host_id``'s key against known_hosts, through its jump hosts when it has any. Each jump host's key
    must already be trusted. As in the desktop, the login to the last jump host (through the ones before it) is
    recorded as ``connection.open`` for ``check``; the server checked is not logged in to."""
    from turbops.transport.ssh import NotConnected, NotReached, close_connection, open_connection, server_key

    inventory = read(home)
    host = find(inventory, host_id)
    chain = inventory.chain(host.id)
    jumps = [h.id for h in chain[:-1]]
    out = {"kind": "turbops.host.check", "version": VERSION, "inventory": _inventory(inventory), "host": host.id,
           "address": host.address, "port": host.port, "jumps": jumps, "result": "not_checked", "state": None,
           "fingerprint": None, "key_type": None, "other_type": False, "at": None, "reason": None, "details": {},
           "message": "", "unreadable": []}
    record = _start(home, inventory, chain[-2], tuple(jumps[:-1])) if jumps else None
    via = None
    try:
        for hop in chain:
            entries, unreadable = _files(home)
            through = f" (through {chain[chain.index(hop) - 1].id})" if hop is not chain[0] else ""
            try:
                blob = await server_key(hop.address, hop.port, hostkeys.known_types(entries, hop.address, hop.port),
                                        via=via)
            except NotReached as e:
                raise _Stop(hop, e.reason, str(e) + through, **e.details) from None
            verdict = hostkeys.classify(entries, unreadable, hop.address, hop.port, blob)
            if hop is chain[-1]:
                out.update(result="checked", state=verdict.state.value, fingerprint=verdict.fingerprint,
                           key_type=verdict.key_type, other_type=verdict.other_type,
                           message=_verdict_text(hop, verdict),
                           unreadable=[{"file": u.source, "line": u.line, "reason": u.why}
                                       for u in verdict.unreadable])
                break
            if verdict.state != State.CORRECT:
                raise _Stop(hop, f"host_key_{verdict.state.value}", "a jump host's key must be trusted first: "
                            + _verdict_text(hop, verdict), fingerprint=verdict.fingerprint)
            agent, login = await _keys(hop, ask)
            try:
                via = await open_connection(hop.address, hop.port, hop.user, blob, login, via=via)
            except NotConnected as e:
                details = {**e.details, **({"method": hop.credential.kind} if e.reason == "auth_failed" else {})}
                raise _Stop(hop, e.reason, str(e) + through, **details) from None
            finally:
                login = None
                if agent is not None:
                    agent.close()
    except _Stop as stop:
        out.update(at=stop.hop.id, reason=stop.reason, details=stop.details, message=str(stop))
        if stop.hop is not chain[-1]:  # the jump connection was not opened; past it, it was, and closes below
            _end(record, "failure", stop.reason, stop.details)
            record = None
    except BaseException:
        _end(record, "cancelled", "cancelled_by_user", {})
        record = None
        raise
    finally:
        if via is not None:
            await close_connection(via)
    _end(record, "success", None, {})
    return out


def _start(home: Home, inventory: Inventory, host: Host, jumps: tuple[str, ...]):
    from turbops.core.audit import Audit, AuditError

    try:
        audit = Audit(home.database, __version__)
        return audit, audit.start("connection.open", host=host.id, port=host.port, jumps=jumps,
                                  parameters={"purpose": "check", "method": host.credential.kind},
                                  inventory=inventory.digest)
    except AuditError:
        print(f"turbops: {host.id}: the connection's audit record could not be written.", file=sys.stderr)
        return None


def _end(record, result: str, reason: str | None, details: dict) -> None:
    if record is None:
        return
    from turbops.core.audit import AuditError

    audit, rid = record
    try:
        audit.end(rid, result, reason, details or None)
    except AuditError:
        pass


def exit_code(check: dict) -> int:
    if check["result"] != "checked":
        return FAILED
    return {"correct": OK, "unknown": UNKNOWN}.get(check["state"], BLOCKED)


# ---------------------------------------------------------------------------------------------- output
def text(document: dict) -> str:
    kind = document["kind"]
    if kind == "turbops.error":
        lines = [f"turbops: {document['message']}"]
        lines += [f"  {p['where']}: {p['what']}" for p in document["problems"]]
        return "\n".join(lines)
    if kind == "turbops.hosts":
        rows = [("ID", "ADDRESS", "USER", "CREDENTIAL", "JUMP", "GROUPS")]
        rows += [(h["id"], f"{h['address']}:{h['port']}", h["user"], h["credential"], h["jump"] or "-",
                  ",".join(h["groups"]) or "-") for h in document["hosts"]]
        if len(rows) == 1:
            return f"No hosts in {document['inventory']['path']}."
        widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
        return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows)
    if kind == "turbops.host":
        h = document["host"]
        lines = [f"{h['id']}", f"  address     {h['address']}:{h['port']}", f"  user        {h['user']}",
                 f"  credential  {h['credential']}" + (f" (passphrase of {h['key']})" if h["key"] else "")]
        if h["jumps"]:
            lines.append(f"  through     {' -> '.join(h['jumps'])}")
        if h["groups"]:
            lines.append(f"  groups      {', '.join(h['groups'])}")
        if h["profile"]:
            lines.append(f"  profile     {h['profile']}")
        if h["description"]:
            lines.append(f"  description {h['description']}")
        for t in h["tunnels"]:
            lines.append(f"  tunnel      {t['name']}: {t['side']} {t['listen_host']}:{t['listen_port']} -> "
                         f"{t['to_host']}:{t['to_port']}" + (" (keep)" if t["keep"] else ""))
        for t in h["tls"]:
            lines.append(f"  tls         {t['name'] + ':' if t['name'] else ''}{t['port']}")
        for c in h.get("commands", []):
            lines.append(f"  command     {c['id']} ({c['effect']}): {shlex.join(c['argv'])}")
        return "\n".join(lines)
    if kind == "turbops.host.check":
        where = f"{document['host']}: {document['address']}:{document['port']}"
        if document["jumps"]:
            where += f" (through {' -> '.join(document['jumps'])})"
        if document["result"] != "checked":
            return f"{where}\nNot checked, at {document['at']}: {document['message']}"
        lines = [where, f"{document['state']}: {document['message']}",
                 f"{document['key_type']} {document['fingerprint']}"]
        lines += [f"Not used: {u['file']}, line {u['line']}: {u['reason']}" for u in document["unreadable"]]
        return "\n".join(lines)
    raise ValueError(kind)


def run(home: Home, action: str, host_id: str | None, as_json: bool) -> int:
    """Do ``action`` and print its document; the exit code says how it went."""
    try:
        if action == "list":
            document, code = list_hosts(home), OK
        elif action == "show":
            document, code = show_host(home, host_id), OK
        else:
            document = asyncio.run(check_host(home, host_id))
            code = exit_code(document)
    except Refused as e:
        document, code = error_document(e), FAILED
    except KeyboardInterrupt:
        print("turbops: interrupted", file=sys.stderr)
        return 130
    if as_json:
        print(json.dumps(document, indent=2, ensure_ascii=False))
    else:
        print(text(document), file=sys.stderr if document["kind"] == "turbops.error" else sys.stdout)
    return code
