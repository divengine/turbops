# SPDX-License-Identifier: GPL-3.0-or-later
"""The inventory: hosts, groups, profiles and saved commands, read from one TOML file and checked.

It refuses the secrets it can recognise, and its messages repeat nothing from the file but
known setting names and ids that passed their check. Nothing here opens a connection or writes a file.
The format, the order in which settings apply, and the limits are in docs/inventory.md.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import re
import shlex
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_HOPS = 8
DEFAULT_PORT = 22
DEFAULT_CREDENTIAL = "agent:"
DEFAULT_PROFILE = "default"

MAX_TUNNELS = 16  # per host
TUNNEL_SIDES = ("local", "remote")  # ssh -L: listen here, reach from the server; ssh -R: listen there, reach from here
MAX_TLS = 16  # certificates the health panel looks at, per host
EFFECTS = ("read", "change", "destroy")  # what a saved command does to a server
MAX_ARGS = 64  # words in a saved command
MAX_ARG = 4096  # characters in one word
DEFAULT_TIMEOUT = 60  # seconds a saved command has to end
MAX_TIMEOUT = 3600

SETTINGS = ("user", "port", "credential", "jump", "key")  # what a host can take from a profile
HOST_KEYS = frozenset({"address", "groups", "profile", "description", "tunnels", "tls", *SETTINGS})
TUNNEL_KEYS = frozenset({"name", "side", "listen", "to", "keep", "description"})
PROFILE_KEYS = frozenset({"description", *SETTINGS})
GROUP_KEYS = frozenset({"profile", "description"})
COMMAND_KEYS = frozenset({"argv", "effect", "hosts", "groups", "timeout", "description"})
TOP_KEYS = frozenset({"version", "hosts", "groups", "profiles", "commands"})
SECTIONS = ("hosts", "groups", "profiles", "commands")
_KNOWN = TOP_KEYS | HOST_KEYS | PROFILE_KEYS | GROUP_KEYS | TUNNEL_KEYS | COMMAND_KEYS

_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_LABEL = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)\Z")
_FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}\Z")  # OpenSSH's form: 32 bytes in base64, without "="
_SECRET_NAMES = ("password", "passwd", "passphrase", "secret", "token", "privatekey")  # compared without "-" and "_"
_SECRET_VALUES = ("PRIVATE KEY", "-----BEGIN")
_POSITION = re.compile(r"line (\d+), column (\d+)")


@dataclass(frozen=True)
class Problem:
    """One thing wrong: where (a safe path) and what. Never a value or an unchecked name from the file."""

    where: str
    what: str

    def __str__(self) -> str:
        return f"{self.where}: {self.what}"


class InventoryError(Exception):
    """The inventory cannot be used. It keeps only its problems: no text of the file, no other error."""

    def __init__(self, source: str, problems: list[Problem]):
        self.source, self.problems = _printable(source), tuple(problems)
        super().__init__(f"{self.source}: {len(self.problems)} problem(s)\n" + "\n".join(f"  {p}" for p in self.problems))


@dataclass(frozen=True)
class CredentialRef:
    """Where a secret is, never the secret: agent: (any key), agent:SHA256:... (one key), file:PATH,
    password: (asked when connecting) or keyring:SERVICE/NAME. It is turned into a secret only while connecting,
    not here."""

    kind: str
    target: str = ""

    def __str__(self) -> str:
        return f"{self.kind}:{self.target}"

    @classmethod
    def parse(cls, text: str) -> CredentialRef:
        """Checks only how it is written; the error never repeats it."""
        kind, colon, target = text.partition(":")
        if not colon or kind not in ("agent", "file", "password", "keyring"):
            raise ValueError("must start with agent:, file:, password: or keyring:")
        if not target.isprintable():
            raise ValueError("has control characters")
        if kind == "agent" and target and not _fingerprint(target):
            raise ValueError("agent: takes nothing, or a key's fingerprint as SHA256: and 43 base64 characters")
        if kind == "password" and target:
            raise ValueError("password: takes nothing after it: the password is asked when connecting, never written")
        if kind == "file" and not target.strip():
            raise ValueError("file: needs a path")
        if kind == "keyring":
            service, slash, name = target.partition("/")
            if not (slash and service.strip() and name.strip()):
                raise ValueError("keyring: needs SERVICE/NAME")
        return cls(kind, target)


def _frozen(mapping: Mapping) -> Mapping:
    """A read-only view of a copy: nobody keeps the dictionary behind it."""
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class Profile:
    id: str
    settings: Mapping[str, object] = field(default_factory=dict, hash=False)  # only what it sets; jump "" is none
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "settings", _frozen(self.settings))


@dataclass(frozen=True)
class Group:
    id: str
    profile: str | None = None
    description: str = ""


@dataclass(frozen=True)
class Tunnel:
    """A port forwarded through a host's SSH connection, as declared in the inventory (docs/inventory.md).

    ``local`` (ssh -L): Turbops listens on ``listen_host``:``listen_port`` on this machine, and each connection
    goes to ``to_host``:``to_port`` as the server sees it. ``remote`` (ssh -R): the server listens, and each
    connection comes to ``to_host``:``to_port`` as this machine sees it. ``keep``: it stays open after the console
    that opened it closes."""

    name: str
    side: str
    listen_host: str
    listen_port: int
    to_host: str
    to_port: int
    keep: bool = False
    description: str = ""

    @property
    def loopback(self) -> bool:
        """Only this machine (``local``) or only the server itself (``remote``) can connect to it."""
        return _loopback(self.listen_host)

    def __str__(self) -> str:
        return f"{_hostport(self.listen_host, self.listen_port)} -> {_hostport(self.to_host, self.to_port)}"


@dataclass(frozen=True)
class TlsTarget:
    """A TLS service whose certificate the health panel looks at, from the server (docs/health.md): ``name``:
    ``port``, or the server's own ``port`` when ``name`` is empty."""

    name: str
    port: int

    def __str__(self) -> str:
        return _hostport(self.name, self.port) if self.name else str(self.port)


@dataclass(frozen=True)
class Host:
    """A host with its settings resolved. sources tells where each came from: "host", "profile:ID" or "built-in"."""

    id: str
    address: str
    port: int
    user: str
    credential: CredentialRef
    jump: str | None
    groups: tuple[str, ...] = ()
    profile: str | None = None
    description: str = ""
    sources: Mapping[str, str] = field(default_factory=dict, hash=False)
    tunnels: tuple[Tunnel, ...] = ()
    tls: tuple[TlsTarget, ...] = ()
    key: str | None = None  # with a keyring: credential, the key file whose passphrase the keyring holds

    def __post_init__(self):
        object.__setattr__(self, "groups", tuple(self.groups))
        object.__setattr__(self, "tunnels", tuple(self.tunnels))
        object.__setattr__(self, "tls", tuple(self.tls))
        object.__setattr__(self, "sources", _frozen(self.sources))


@dataclass(frozen=True)
class Command:
    """A saved command (docs/inventory.md, "Saved commands"): a list of arguments, never a line for a shell, the
    effect it declares on a server, the hosts it is offered for (those named, then the members of the groups
    named, in the inventory's order) and the seconds it has to end."""

    id: str
    argv: tuple[str, ...]
    effect: str
    hosts: tuple[str, ...]
    timeout: int = DEFAULT_TIMEOUT
    description: str = ""

    def __post_init__(self):
        object.__setattr__(self, "argv", tuple(self.argv))
        object.__setattr__(self, "hosts", tuple(self.hosts))

    def __str__(self) -> str:
        """The command line a POSIX shell gets, quoted once (transport.ssh.run quotes it the same way)."""
        return shlex.join(self.argv)


@dataclass(frozen=True)
class Inventory:
    source: str
    digest: str  # SHA-256 of exactly the bytes that were parsed
    hosts: Mapping[str, Host] = field(hash=False)
    groups: Mapping[str, Group] = field(hash=False)
    profiles: Mapping[str, Profile] = field(hash=False)
    commands: Mapping[str, Command] = field(default_factory=dict, hash=False)

    def __post_init__(self):
        for name in ("hosts", "groups", "profiles", "commands"):
            object.__setattr__(self, name, _frozen(getattr(self, name)))

    def commands_for(self, host_id: str) -> tuple[Command, ...]:
        """The saved commands offered for ``host_id``, in the inventory's order."""
        return tuple(c for c in self.commands.values() if host_id in c.hosts)

    def host(self, host_id: str) -> Host:
        try:
            return self.hosts[host_id]
        except KeyError:
            raise KeyError("no such host in the inventory") from None

    def chain(self, host_id: str) -> tuple[Host, ...]:
        """The hosts to go through, first jump first, ending with the host itself. It never loops, even on an
        inventory that was not made by parse()."""
        hops, seen = [self.host(host_id)], {host_id}
        while hops[0].jump:
            if hops[0].jump in seen:
                raise ValueError("the jumps make a loop")
            if len(hops) > MAX_HOPS:
                raise ValueError(f"more than {MAX_HOPS} jumps")
            seen.add(hops[0].jump)
            hops.insert(0, self.host(hops[0].jump))
        return tuple(hops)

    def in_group(self, group_id: str) -> tuple[Host, ...]:
        return tuple(h for h in self.hosts.values() if group_id in h.groups)


# ---------------------------------------------------------------------------------------------- reading
def load(path: str | Path) -> Inventory:
    path = Path(path)
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError as e:
        raise InventoryError(str(path), [Problem("file", f"cannot be read ({type(e).__name__})")]) from None
    return parse(data, str(path))


def parse(data: bytes | str, source: str = "<inventory>") -> Inventory:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    if len(raw) > MAX_BYTES:
        raise InventoryError(source, [Problem("file", f"is larger than {MAX_BYTES} bytes")])
    doc, problem = _decode(raw)
    if problem:  # raised here, outside the except: the parser's error, which holds the text, is not chained
        raise InventoryError(source, [problem])
    return _Checker(source, hashlib.sha256(raw).hexdigest()).run(doc)


def _decode(raw: bytes) -> tuple[dict | None, Problem | None]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return None, Problem("file", f"is not UTF-8 (byte {int(e.start) + 1})")
    try:
        return tomllib.loads(text), None
    except tomllib.TOMLDecodeError as e:  # its message is not reused: only the numbers of its position
        found = _POSITION.search(str(e))
        where = f"near line {int(found[1])}, column {int(found[2])}" if found else "at the end"
        return None, Problem("file", f"is not valid TOML {where}")


class _Checker:
    def __init__(self, source: str, digest: str):
        self.source, self.digest, self.problems = source, digest, []

    def bad(self, where: str, what: str) -> None:
        self.problems.append(Problem(where, what))

    def run(self, doc: dict) -> Inventory:
        self.walk(doc, "", None)
        self.known(doc, TOP_KEYS, "")
        version = doc.get("version")
        if type(version) is not int or version != VERSION:
            self.bad("version", f"must be the whole number {VERSION}")
        profiles = {i: self.profile(i, v) for i, v in self.tables(doc, "profiles").items()}
        groups = {i: self.group(i, v, profiles) for i, v in self.tables(doc, "groups").items()}
        hosts = {i: self.host(i, v, groups, profiles) for i, v in self.tables(doc, "hosts").items()}
        hosts = {i: h for i, h in hosts.items() if h is not None}
        self.jumps(hosts)
        commands = {i: self.command(i, v, hosts, groups) for i, v in self.tables(doc, "commands").items()}
        if self.problems:
            raise InventoryError(self.source, self.problems)
        return Inventory(self.source, self.digest, hosts, groups, profiles, commands)

    # ------------------------------------------------------------------ the shape
    def walk(self, value: object, path: str, parent: str | None) -> None:
        """Secrets that can be recognised are refused, wherever they are, and never repeated."""
        if isinstance(value, dict):
            for n, (k, v) in enumerate(value.items(), 1):
                where = _join(path, _segment(k, n, parent))
                if parent not in SECTIONS and _secret_name(k):  # the ids of hosts, groups and profiles are names
                    self.bad(where, "looks like a secret; secrets do not go in the inventory (docs/inventory.md)")
                else:
                    self.walk(v, where, k if path == "" else "part" if parent in SECTIONS else "other")
        elif isinstance(value, list):
            for n, v in enumerate(value, 1):
                self.walk(v, f"{path}[{n}]", "other")
        elif isinstance(value, str) and any(s in value for s in _SECRET_VALUES):
            self.bad(path, "looks like a private key; keys stay in their files or the agent")

    def known(self, table: dict, allowed: frozenset, path: str) -> None:
        for n, k in enumerate(table, 1):
            if k not in allowed and not _secret_name(k):
                self.bad(_join(path, _segment(k, n, None)), "is not a known setting here")

    def tables(self, doc: dict, name: str) -> dict[str, dict]:
        section = doc.get(name, {})
        if not isinstance(section, dict):
            self.bad(name, "must be a table")
            return {}
        out = {}
        for n, (i, v) in enumerate(section.items(), 1):
            if not _ID.match(i):
                self.bad(f"{name}.#{n}", "the id is not valid: a-z, 0-9, '.', '_', '-', starting with a letter or digit, at most 64")
            elif not isinstance(v, dict):
                self.bad(f"{name}.{i}", "must be a table")
            else:
                out[i] = v
        return out

    def text(self, table: dict, key: str, where: str, *, required=False) -> str | None:
        if key not in table:
            if required:
                self.bad(where, f"needs {key}")
            return None
        v = table[key]
        if not isinstance(v, str):
            self.bad(f"{where}.{key}", "must be text")
            return None
        if not v.isprintable():
            self.bad(f"{where}.{key}", "has control characters")
            return None
        return v

    def settings(self, table: dict, where: str) -> dict[str, object]:
        """user, port, credential, jump and key, as written; only the ones that are there and right."""
        out: dict[str, object] = {}
        if (user := self.text(table, "user", where)) is not None:
            if not user or len(user) > 255 or "@" in user or any(c.isspace() for c in user):
                self.bad(f"{where}.user", "must be a user name, without spaces or '@'")
            else:
                out["user"] = user
        if "port" in table:
            port = table["port"]
            if type(port) is not int or not 0 < port < 65536:
                self.bad(f"{where}.port", "must be a whole number from 1 to 65535")
            else:
                out["port"] = port
        if (cred := self.text(table, "credential", where)) is not None:
            try:
                out["credential"] = CredentialRef.parse(cred)
            except ValueError as e:
                self.bad(f"{where}.credential", str(e))
        if (jump := self.text(table, "jump", where)) is not None:
            if jump and not _ID.match(jump):
                self.bad(f"{where}.jump", "must be a host id, or \"\" for none")
            else:
                out["jump"] = jump
        if (key := self.text(table, "key", where)) is not None:
            if not key.strip():
                self.bad(f"{where}.key", "must be a key file's path")
            else:
                out["key"] = key
        return out

    def reference(self, value: str | None, known: dict, where: str, kind: str) -> str | None:
        """An id that must exist. When it does not, it is not repeated."""
        if value is None:
            return None
        if value not in known:
            self.bad(where, f"names no {kind} of this inventory")
            return None
        return value

    # ------------------------------------------------------------------ the parts
    def profile(self, i: str, t: dict) -> Profile:
        where = f"profiles.{i}"
        self.known(t, PROFILE_KEYS, where)
        return Profile(i, self.settings(t, where), self.text(t, "description", where) or "")

    def group(self, i: str, t: dict, profiles: dict) -> Group:
        where = f"groups.{i}"
        self.known(t, GROUP_KEYS, where)
        profile = self.reference(self.text(t, "profile", where), profiles, f"{where}.profile", "profile")
        return Group(i, profile, self.text(t, "description", where) or "")

    def host(self, i: str, t: dict, groups: dict, profiles: dict) -> Host | None:
        where = f"hosts.{i}"
        self.known(t, HOST_KEYS, where)
        address = self.text(t, "address", where, required=True)
        if address is not None and not _address(address):
            self.bad(f"{where}.address", "must be a host name or an IP address, without user or port")
            address = None
        member = t.get("groups", [])
        if not isinstance(member, list) or not all(isinstance(g, str) for g in member):
            self.bad(f"{where}.groups", "must be a list of group ids")
            member = []
        member = [g for n, g in enumerate(member, 1) if self.reference(g, groups, f"{where}.groups[{n}]", "group")]
        member = list(dict.fromkeys(member))
        own = self.settings(t, where)
        tunnels = self.tunnels(t, where)
        tls = self.tls(t, where)
        profile = self.choose(t, where, member, groups, profiles)
        if address is None:
            return None
        values, sources = {}, {}
        layers = [("host", own), *((f"profile:{p}", profiles[p].settings) for p in [profile] if p)]
        for key in SETTINGS:  # the first layer that sets it wins; then the built-in value
            for name, layer in layers:
                if key in layer:
                    values[key], sources[key] = layer[key], name
                    break
            else:
                values[key], sources[key] = _BUILT_IN[key], "built-in"
        if values["user"] is None:
            self.bad(where, "has no user: set user on the host or in its profile")
            return None
        if values["key"] and values["credential"].kind != "keyring":
            via = "" if sources["key"] == "host" else f" (from {sources['key']})"
            self.bad(f"{where}.key" if sources["key"] == "host" else where,
                     f"key is used only with a keyring: credential, which then holds its passphrase{via}")
            return None
        return Host(i, address, values["port"], values["user"], values["credential"], values["jump"] or None,
                    tuple(member), profile, self.text(t, "description", where) or "", sources, tunnels, tls,
                    values["key"] or None)

    def command(self, i: str, t: dict, hosts: dict, groups: dict) -> Command | None:
        """``[commands.ID]``: argv, a list of words; effect; the hosts and groups it is for; timeout; description.
        The words are never repeated in a message."""
        where = f"commands.{i}"
        self.known(t, COMMAND_KEYS, where)
        ok = True
        argv = t.get("argv")
        if argv is None:
            self.bad(where, "needs argv, the command as a list of words: argv = [\"systemctl\", \"status\", \"nginx\"]")
            ok = False
        elif not isinstance(argv, list) or not all(isinstance(a, str) for a in argv):
            self.bad(f"{where}.argv", "must be a list of words, each in quotes; it is not a line for a shell")
            ok = False
        elif not argv or not argv[0].strip():
            self.bad(f"{where}.argv", "must start with the program to run")
            ok = False
        elif len(argv) > MAX_ARGS:
            self.bad(f"{where}.argv", f"has more than {MAX_ARGS} words")
            ok = False
        else:
            for n, a in enumerate(argv, 1):
                if len(a) > MAX_ARG:
                    self.bad(f"{where}.argv[{n}]", f"is longer than {MAX_ARG} characters")
                    ok = False
                elif not a.isprintable():
                    self.bad(f"{where}.argv[{n}]", "has control characters or a line break")
                    ok = False
        effect = t.get("effect")
        if effect not in EFFECTS:
            self.bad(f"{where}.effect" if "effect" in t else where,
                     "must say what it does to a server: effect = \"read\", \"change\" or \"destroy\"")
            ok = False
        timeout = t.get("timeout", DEFAULT_TIMEOUT)
        if type(timeout) is not int or not 0 < timeout <= MAX_TIMEOUT:
            self.bad(f"{where}.timeout", f"must be a whole number of seconds from 1 to {MAX_TIMEOUT}")
            ok = False
        named: list[str] = []
        for key, known, kind in (("hosts", hosts, "host"), ("groups", groups, "group")):
            ids = t.get(key, [])
            if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
                self.bad(f"{where}.{key}", f"must be a list of {kind} ids")
                ok = False
                continue
            for n, x in enumerate(ids, 1):
                if self.reference(x, known, f"{where}.{key}[{n}]", kind) is None:
                    ok = False
                elif kind == "host":
                    named.append(x)
                else:
                    named += [h for h, host in hosts.items() if x in host.groups]
        if ok and not named:
            self.bad(where, "is for no server: set hosts, or groups with servers in them")
            ok = False
        description = self.text(t, "description", where) or ""
        if not ok:
            return None
        return Command(i, tuple(argv), effect, tuple(dict.fromkeys(named)), timeout, description)

    def tunnels(self, t: dict, where: str) -> tuple[Tunnel, ...]:
        """``[[hosts.ID.tunnels]]``: each with a name unique on the host, where it listens and where it goes."""
        if "tunnels" not in t:
            return ()
        declared = t["tunnels"]
        if not isinstance(declared, list) or not all(isinstance(d, dict) for d in declared):
            self.bad(f"{where}.tunnels", "must be a list of tables: [[hosts.ID.tunnels]]")
            return ()
        if len(declared) > MAX_TUNNELS:
            self.bad(f"{where}.tunnels", f"more than {MAX_TUNNELS} tunnels on one host")
            return ()
        out: list[Tunnel] = []
        names: set[str] = set()
        listening: set[tuple[str, str, int]] = set()
        for n, d in enumerate(declared, 1):
            at = f"{where}.tunnels[{n}]"
            self.known(d, TUNNEL_KEYS, at)
            name = self.text(d, "name", at, required=True)
            if name is not None and not _ID.match(name):
                self.bad(f"{at}.name", "must be an id: a-z, 0-9, '.', '_', '-', starting with a letter or digit, at most 64")
                name = None
            elif name is not None and name in names:
                self.bad(f"{at}.name", "is the name of another tunnel of this host")
                name = None
            side = d.get("side", "local")
            if side not in TUNNEL_SIDES:
                self.bad(f"{at}.side", "must be \"local\" (ssh -L) or \"remote\" (ssh -R)")
                side = None
            keep = d.get("keep", False)
            if not isinstance(keep, bool):
                self.bad(f"{at}.keep", "must be true or false")
                keep = None
            listen = self.listen(d, at, side or "local")
            to = self.destination(d, at)
            description = self.text(d, "description", at) or ""
            if None in (name, side, keep, listen, to):
                continue
            if (side, *listen) in listening:
                self.bad(f"{at}.listen", "another tunnel of this host listens there")
                continue
            names.add(name)
            listening.add((side, *listen))
            out.append(Tunnel(name, side, *listen, *to, keep, description))
        return tuple(out)

    def tls(self, t: dict, where: str) -> tuple[TlsTarget, ...]:
        """``tls``: a list of ports on the server itself, or HOST:PORT, each once."""
        if "tls" not in t:
            return ()
        declared = t["tls"]
        if not isinstance(declared, list):
            self.bad(f"{where}.tls", "must be a list of ports or HOST:PORT")
            return ()
        if len(declared) > MAX_TLS:
            self.bad(f"{where}.tls", f"more than {MAX_TLS} on one host")
            return ()
        out: list[TlsTarget] = []
        for n, value in enumerate(declared, 1):
            at = f"{where}.tls[{n}]"
            if type(value) is int:
                if not 0 < value < 65536:
                    self.bad(at, "the port must be a whole number from 1 to 65535")
                    continue
                target = TlsTarget("", value)
            else:
                found = _split(value) if isinstance(value, str) else None
                if found is None or not _address(found[0]):
                    self.bad(at, "must be a port, or HOST:PORT with a host name or an IP address "
                                 "([ADDRESS]:PORT for IPv6)")
                    continue
                target = TlsTarget(*found)
            if target in out:
                self.bad(at, "is in the list twice")
                continue
            out.append(target)
        return tuple(out)

    def listen(self, d: dict, at: str, side: str) -> tuple[str, int] | None:
        """A port, or ADDRESS:PORT with an IP address or localhost; a port alone listens on loopback only."""
        if "listen" not in d:
            self.bad(at, "needs listen")
            return None
        value = d["listen"]
        if type(value) is int:
            if 0 < value < 65536:
                return ("127.0.0.1" if side == "local" else "localhost", value)
            self.bad(f"{at}.listen", "the port must be a whole number from 1 to 65535")
            return None
        found = _split(value) if isinstance(value, str) else None
        if found is None or not (found[0] == "localhost" or _ip(found[0])):
            self.bad(f"{at}.listen", "must be a port, or ADDRESS:PORT with an IP address or localhost "
                                     "([ADDRESS]:PORT for IPv6)")
            return None
        return found

    def destination(self, d: dict, at: str) -> tuple[str, int] | None:
        """HOST:PORT, with a host name or an IP address ([ADDRESS]:PORT for IPv6)."""
        value = self.text(d, "to", at, required=True)
        if value is None:
            return None
        found = _split(value)
        if found is None or not _address(found[0]):
            self.bad(f"{at}.to", "must be HOST:PORT, with a host name or an IP address ([ADDRESS]:PORT for IPv6)")
            return None
        return found

    def choose(self, t: dict, where: str, member: list[str], groups: dict, profiles: dict) -> str | None:
        """The host's own profile; else the one its groups name, if they agree; else "default", if it exists."""
        if "profile" in t:
            return self.reference(self.text(t, "profile", where), profiles, f"{where}.profile", "profile")
        named = sorted({groups[g].profile for g in member if groups[g].profile})
        if len(named) > 1:
            self.bad(where, f"its groups name different profiles ({', '.join(named)}): set profile on the host")
            return None
        if named:
            return named[0]
        return DEFAULT_PROFILE if DEFAULT_PROFILE in profiles else None

    def jumps(self, hosts: dict[str, Host]) -> None:
        """After the profiles: every jump names a usable host, and following them ends, within MAX_HOPS."""
        for h in hosts.values():
            if h.jump is None:
                continue
            own = h.sources.get("jump") == "host"
            where, via = f"hosts.{h.id}" + (".jump" if own else ""), "" if own else f" (from {h.sources['jump']})"
            if h.jump == h.id:
                self.bad(where, f"jumps through itself{via}; set jump = \"\" on this host")
                continue
            if h.jump not in hosts:
                self.bad(where, f"jumps through a host that is not in this inventory, or has problems{via}")
                continue
            seen, at = [h.id], h.jump
            while at is not None:
                if at == h.id:
                    self.bad(where, f"its jumps make a loop{via}: {' -> '.join([*seen, at])}")
                    break
                if at in seen or at not in hosts:
                    break  # a loop further on, or a missing host: reported for those hosts
                seen.append(at)
                if len(seen) - 1 > MAX_HOPS:
                    self.bad(where, f"goes through more than {MAX_HOPS} jumps{via}")
                    break
                at = hosts[at].jump


_BUILT_IN = {"user": None, "port": DEFAULT_PORT, "credential": CredentialRef.parse(DEFAULT_CREDENTIAL), "jump": "",
             "key": ""}


def _segment(key: object, n: int, parent: str | None) -> str:
    """A key as it may be shown: a known setting name, or the id of a host, group or profile that passes its
    check. Anything else becomes its position, #n, counted from 1 in its table."""
    key = str(key)
    if parent in SECTIONS:
        return key if _ID.match(key) else f"#{n}"
    return key if key in _KNOWN else f"#{n}"


def _join(path: str, segment: str) -> str:
    return f"{path}.{segment}" if path else segment


def _secret_name(key: object) -> bool:
    name = str(key).lower().replace("-", "").replace("_", "")
    return any(s in name for s in _SECRET_NAMES)


def _fingerprint(text: str) -> bool:
    if not _FINGERPRINT.match(text):
        return False
    try:
        digest = base64.b64decode(text[7:] + "=", validate=True)
    except (binascii.Error, ValueError):
        return False
    return len(digest) == 32 and base64.b64encode(digest).decode().rstrip("=") == text[7:]


def _printable(text: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in str(text))


def _ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _split(text: str) -> tuple[str, int] | None:
    """HOST:PORT or [IPV6]:PORT, the port from 1 to 65535; None when it is not written so."""
    if text.startswith("["):
        host, close, rest = text[1:].partition("]")
        if not close or not rest.startswith(":") or ":" not in host:
            return None
        port = rest[1:]
    else:
        host, colon, port = text.rpartition(":")
        if not colon or ":" in host:
            return None
    if not host or not port.isascii() or not port.isdigit() or len(port) > 5 or not 0 < int(port) < 65536:
        return None
    return host, int(port)


def _hostport(host: str, port: int) -> str:
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        pass
    name = text[:-1] if text.endswith(".") else text
    return 0 < len(name) <= 253 and all(_LABEL.match(label) for label in name.split("."))
