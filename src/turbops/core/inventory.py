# SPDX-License-Identifier: GPL-3.0-or-later
"""The inventory: hosts, groups and profiles, read from one TOML file and checked.

It holds no secret and refuses one. Nothing here opens a connection or writes a file.
See docs/inventory.md for the format and the order in which settings apply.
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

VERSION = 1
MAX_BYTES = 1024 * 1024
MAX_HOPS = 8
DEFAULT_PORT = 22
DEFAULT_CREDENTIAL = "agent:"
DEFAULT_PROFILE = "default"

SETTINGS = ("user", "port", "credential", "jump")  # what a host can take from a profile
HOST_KEYS = {"address", "groups", "profile", "description", *SETTINGS}
PROFILE_KEYS = {"description", *SETTINGS}
GROUP_KEYS = {"profile", "description"}
TOP_KEYS = {"version", "hosts", "groups", "profiles"}

_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")
_LABEL = re.compile(r"(?!-)[A-Za-z0-9-]{1,63}(?<!-)\Z")
_SECRET_NAMES = ("password", "passwd", "passphrase", "secret", "token", "privatekey")  # compared without "-" and "_"
_SECRET_VALUES = ("PRIVATE KEY", "-----BEGIN")
_QUOTED = re.compile(r"(['\"]).{4,}?\1")


@dataclass(frozen=True)
class Problem:
    """One thing wrong: where (a file and a key path) and what. Never a value from the file."""

    where: str
    what: str

    def __str__(self) -> str:
        return f"{self.where}: {self.what}"


class InventoryError(Exception):
    """The inventory cannot be used. It keeps only its problems: no text of the file."""

    def __init__(self, source: str, problems: list[Problem]):
        self.source, self.problems = source, list(problems)
        super().__init__(f"{source}: {len(self.problems)} problem(s)\n" + "\n".join(f"  {p}" for p in self.problems))


@dataclass(frozen=True)
class CredentialRef:
    """Where a secret is, never the secret: agent: (any key), agent:SHA256:... (one key), file:PATH or
    keyring:SERVICE/NAME. Turned into a secret only while connecting (not here)."""

    kind: str
    target: str = ""

    def __str__(self) -> str:
        return f"{self.kind}:{self.target}"

    @classmethod
    def parse(cls, text: str) -> CredentialRef:
        kind, colon, target = text.partition(":")
        if not colon or kind not in ("agent", "file", "keyring"):
            raise ValueError("must start with agent:, file: or keyring:")
        if not target.isprintable():
            raise ValueError("has control characters")
        if kind == "agent" and target and not target.startswith("SHA256:"):
            raise ValueError("agent: takes nothing, or a key's SHA256: fingerprint")
        if kind == "file" and not target.strip():
            raise ValueError("file: needs a path")
        if kind == "keyring":
            service, slash, name = target.partition("/")
            if not (slash and service.strip() and name.strip()):
                raise ValueError("keyring: needs SERVICE/NAME")
        return cls(kind, target)


@dataclass(frozen=True)
class Profile:
    id: str
    settings: Mapping[str, object]  # only the ones it sets: user, port, credential, jump ("" for none)
    description: str = ""


@dataclass(frozen=True)
class Group:
    id: str
    profile: str | None = None
    description: str = ""


@dataclass(frozen=True)
class Host:
    """A host with its settings resolved. sources tells where each setting came from:
    "host", "profile:ID" or "built-in"."""

    id: str
    address: str
    port: int
    user: str
    credential: CredentialRef
    jump: str | None
    groups: tuple[str, ...] = ()
    profile: str | None = None
    description: str = ""
    sources: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Inventory:
    source: str
    digest: str  # SHA-256 of the file's bytes, so that a record can say which inventory was used
    hosts: Mapping[str, Host]
    groups: Mapping[str, Group]
    profiles: Mapping[str, Profile]

    def host(self, host_id: str) -> Host:
        try:
            return self.hosts[host_id]
        except KeyError:
            raise KeyError(f"no host {host_id!r} in the inventory") from None

    def chain(self, host_id: str) -> tuple[Host, ...]:
        """The hosts to go through, first jump first, ending with the host itself."""
        hops = [self.host(host_id)]
        while hops[0].jump:
            hops.insert(0, self.hosts[hops[0].jump])  # checked when loaded: it exists and has no cycle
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
        raise InventoryError(str(path), [Problem("file", f"cannot be read ({e.strerror or type(e).__name__})")]) from None
    return parse(data, str(path))


def parse(data: bytes | str, source: str = "<inventory>") -> Inventory:
    raw = data.encode("utf-8") if isinstance(data, str) else data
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
        return None, Problem("file", f"is not UTF-8 (byte {e.start})")
    try:
        return tomllib.loads(text), None
    except tomllib.TOMLDecodeError as e:
        message = _QUOTED.sub("'...'", str(e).splitlines()[0] if str(e) else "invalid")
        return None, Problem("file", f"is not valid TOML: {message}")


class _Checker:
    def __init__(self, source: str, digest: str):
        self.source, self.digest, self.problems = source, digest, []

    def bad(self, where: str, what: str) -> None:
        self.problems.append(Problem(where, what))

    def run(self, doc: dict) -> Inventory:
        self.secrets(doc, "")
        self.known(doc, TOP_KEYS, "")
        if doc.get("version") != VERSION or isinstance(doc.get("version"), bool):
            self.bad("version", f"must be {VERSION}")
        profiles = {i: self.profile(i, v) for i, v in self.tables(doc, "profiles").items()}
        groups = {i: self.group(i, v, profiles) for i, v in self.tables(doc, "groups").items()}
        hosts = {i: self.host(i, v, groups, profiles) for i, v in self.tables(doc, "hosts").items()}
        hosts = {i: h for i, h in hosts.items() if h is not None}
        self.jumps(hosts)
        if self.problems:
            raise InventoryError(self.source, self.problems)
        return Inventory(self.source, self.digest, hosts, groups, profiles)

    # ------------------------------------------------------------------ the shape
    def secrets(self, value: object, path: str) -> None:
        """A secret anywhere is refused, before anything else is said about it, and never repeated."""
        if isinstance(value, dict):
            for k, v in value.items():
                where = f"{path}.{k}" if path else str(k)
                if path not in ("hosts", "groups", "profiles") and _secret_name(k):  # not the ids of the parts
                    self.bad(where, "secrets are not allowed in the inventory; use credential (docs/inventory.md)")
                else:
                    self.secrets(v, where)
        elif isinstance(value, list):
            for n, v in enumerate(value):
                self.secrets(v, f"{path}[{n}]")
        elif isinstance(value, str) and any(s in value for s in _SECRET_VALUES):
            self.bad(path, "looks like a private key; keys stay in their files or the agent")

    def known(self, table: dict, allowed: set[str], path: str) -> None:
        for k in table:
            if k not in allowed and not _secret_name(k):
                self.bad(f"{path}.{k}" if path else str(k), "is not a known setting")

    def tables(self, doc: dict, name: str) -> dict[str, dict]:
        section = doc.get(name, {})
        if not isinstance(section, dict):
            self.bad(name, "must be a table")
            return {}
        out = {}
        for i, v in section.items():
            if not _ID.match(i):
                self.bad(f"{name}.{i}", "is not a valid id: a-z, 0-9, '.', '_', '-', starting with a letter or digit, at most 64")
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
        if any(not c.isprintable() for c in v):
            self.bad(f"{where}.{key}", "has control characters")
            return None
        return v

    def settings(self, table: dict, where: str) -> dict[str, object]:
        """user, port, credential and jump, as written; only the ones that are there and right."""
        out: dict[str, object] = {}
        if (user := self.text(table, "user", where)) is not None:
            if not user or len(user) > 255 or "@" in user or any(c.isspace() for c in user):
                self.bad(f"{where}.user", "must be a user name, without spaces or '@'")
            else:
                out["user"] = user
        if "port" in table:
            port = table["port"]
            if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
                self.bad(f"{where}.port", "must be a number from 1 to 65535")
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
        return out

    # ------------------------------------------------------------------ the parts
    def profile(self, i: str, t: dict) -> Profile:
        where = f"profiles.{i}"
        self.known(t, PROFILE_KEYS, where)
        return Profile(i, self.settings(t, where), self.text(t, "description", where) or "")

    def group(self, i: str, t: dict, profiles: dict) -> Group:
        where = f"groups.{i}"
        self.known(t, GROUP_KEYS, where)
        profile = self.text(t, "profile", where)
        if profile is not None and profile not in profiles:
            self.bad(f"{where}.profile", f"names no profile ({profile!r} is not in [profiles])" if _ID.match(profile)
                     else "names no profile")
            profile = None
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
        for g in member:
            if g not in groups:
                self.bad(f"{where}.groups", f"names no group ({g!r} is not in [groups])" if _ID.match(g) else "names no group")
        member = [g for g in dict.fromkeys(member) if g in groups]
        own = self.settings(t, where)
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
        return Host(i, address, values["port"], values["user"], values["credential"], values["jump"] or None,
                    tuple(member), profile, self.text(t, "description", where) or "", sources)

    def choose(self, t: dict, where: str, member: list[str], groups: dict, profiles: dict) -> str | None:
        """The host's own profile; else the one its groups name, if they agree; else "default", if it exists."""
        if "profile" in t:
            p = self.text(t, "profile", where)
            if p is not None and p not in profiles:
                self.bad(f"{where}.profile", f"names no profile ({p!r} is not in [profiles])" if _ID.match(p) else "names no profile")
                return None
            return p
        named = sorted({groups[g].profile for g in member if groups[g].profile})
        if len(named) > 1:
            self.bad(where, f"its groups name different profiles ({', '.join(named)}): set profile on the host")
            return None
        if named:
            return named[0]
        return DEFAULT_PROFILE if DEFAULT_PROFILE in profiles else None

    def jumps(self, hosts: dict[str, Host]) -> None:
        """After the profiles: every jump names a host, and following them ends, within MAX_HOPS."""
        for h in hosts.values():
            where = f"hosts.{h.id}" + (".jump" if h.sources.get("jump") == "host" else "")
            via = "" if h.sources.get("jump") == "host" else f" (from {h.sources.get('jump')})"
            if h.jump is None:
                continue
            if h.jump == h.id:
                self.bad(where, f"jumps through itself{via}; set jump = \"\" on this host")
            elif h.jump not in hosts:
                self.bad(where, f"jumps through {h.jump!r}{via}, which is not a usable host")
            else:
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

_BUILT_IN = {"user": None, "port": DEFAULT_PORT, "credential": CredentialRef.parse(DEFAULT_CREDENTIAL), "jump": ""}


def _secret_name(key: object) -> bool:
    name = str(key).lower().replace("-", "").replace("_", "")
    return any(s in name for s in _SECRET_NAMES)


def _address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        pass
    name = text[:-1] if text.endswith(".") else text
    return 0 < len(name) <= 253 and all(_LABEL.match(label) for label in name.split("."))
