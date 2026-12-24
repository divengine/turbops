# SPDX-License-Identifier: GPL-3.0-or-later
"""A server's health, read with standard commands over SSH and nothing installed (docs/health.md).

Each section runs one fixed command, the same on every server: no text from the inventory or the user goes into
a command but the TLS targets, checked when the inventory was read, and passed as arguments. Nothing runs with
sudo and nothing changes on the server. A command the server lacks makes its section "not available", one it
may not run "not permitted": neither is an error. What the commands print is shown and then dropped: it is
never written anywhere. This module only builds the commands and reads their output; the transport runs them.
"""
from __future__ import annotations

import asyncio
import calendar
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from turbops.core.inventory import Host, TlsTarget, _hostport, _ip

# What a section's command gave.
OK, UNAVAILABLE, DENIED, FAILED, TIMEOUT, NONE = "ok", "unavailable", "denied", "failed", "timeout", "none"
STATE_TEXT = {OK: "", UNAVAILABLE: "not available", DENIED: "not permitted", FAILED: "could not be read",
              TIMEOUT: "no answer in time", NONE: "nothing declared"}
# How it looks: fine, worth a look, needs attention.
GOOD, WARN, BAD = "good", "warn", "bad"
_RANK = {GOOD: 0, WARN: 1, BAD: 2}

TIMEOUT_SECONDS = 15.0  # each command
AT_ONCE = 3  # commands on one connection at the same time; OpenSSH allows 10 sessions by default
MAX_LINES = 50  # shown per section
MAX_WIDTH = 300  # characters of one line from the server
JOURNAL_LINES = 20

DISK_WARN, DISK_BAD = 90, 95  # percent used
MEMORY_WARN, MEMORY_BAD = 10, 5  # percent available
CERT_WARN_DAYS = 21
TLS_TIMEOUT = 10  # seconds, for openssl on the server, under the command's own timeout

ENV = ("env", "LC_ALL=C")  # every command, so what it prints does not depend on the server's language

LOAD = ("sh", "-c", "cat /proc/loadavg && { nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || true; }")
MEMORY = ("cat", "/proc/meminfo")
DISKS = ("df", "-P", "-k", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs", "-x", "overlay", "-x", "efivarfs")
UNITS = ("systemctl", "list-units", "--state=failed", "--no-legend", "--plain", "--no-pager")
JOURNAL = ("journalctl", "-b", "-p", "err", "-n", str(JOURNAL_LINES), "--no-pager", "-o", "short-iso")
CONTAINER_FORMAT = "{{.Names}}\t{{.Status}}\t{{.Image}}"
CONTAINER_TOOLS = ("docker", "podman")  # the first one the server has
# The certificate a TLS service shows, read by openssl on the server: $1 is HOST:PORT, $2 the name to ask for.
TLS_SCRIPT = (f'timeout {TLS_TIMEOUT} openssl s_client -connect "$1" ${{2:+-servername "$2"}} </dev/null 2>/dev/null'
              ' | openssl x509 -noout -enddate -subject')

_NOT_FOUND = ("command not found", "not found", "No such file or directory")
_NO_SYSTEMD = ("not been booted with systemd", "Failed to connect to bus", "Failed to get D-Bus connection")
_JOURNAL_DENIED = ("not seeing messages from other users", "insufficient permissions")
_DOCKER_DENIED = "permission denied"
_DOCKER_DOWN = ("Cannot connect to the Docker daemon", "Is the docker daemon running")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")


@dataclass(frozen=True)
class Line:
    text: str
    level: str = GOOD


@dataclass(frozen=True)
class Section:
    """One part of the panel: what was read (``state``), how it looks (``level``), a summary and its lines."""

    id: str
    title: str
    state: str
    summary: str = ""
    lines: tuple[Line, ...] = ()
    level: str = GOOD

    @property
    def text(self) -> str:
        """The summary, or what kept the section from being read."""
        return self.summary if self.state == OK else STATE_TEXT[self.state] + (f": {self.summary}" if self.summary
                                                                               else "")


@dataclass(frozen=True)
class Output:
    """What a command gave, as the transport reports it (``turbops.transport.ssh.Ran`` fits)."""

    status: int | None
    stdout: bytes = b""
    stderr: bytes = b""
    cut: bool = False
    timed_out: bool = False
    failure: str | None = None


Run = Callable[[Sequence[str], float], Awaitable[Output]]


# ---------------------------------------------------------------------------------------------- reading it
async def look(run: Run, host: Host, now: float | None = None) -> list[Section]:
    """Every section of ``host``'s health, in a fixed order, its commands run with ``run``, a few at a time."""
    now = time.time() if now is None else now
    gate = asyncio.Semaphore(AT_ONCE)

    async def command(argv: Sequence[str]) -> Output:
        async with gate:
            return await run((*ENV, *argv), TIMEOUT_SECONDS)

    async def containers() -> Section:
        for tool in CONTAINER_TOOLS:
            got = await command((tool, "ps", "-a", "--format", CONTAINER_FORMAT))
            if _state(got) != UNAVAILABLE:
                return read_containers(got, tool)
        return Section("containers", "Containers", UNAVAILABLE, "neither docker nor podman")

    async def certificates() -> Section:
        if not host.tls:
            return Section("certificates", "Certificates", NONE, "no tls in the inventory")
        found = await asyncio.gather(*(command(tls_command(host, t)) for t in host.tls))
        return read_certificates(list(zip(host.tls, found)), now)

    async def section(argv: Sequence[str], reader) -> Section:
        return reader(await command(argv))

    return list(await asyncio.gather(
        section(LOAD, read_load), section(MEMORY, read_memory), section(DISKS, read_disks),
        section(UNITS, read_units), section(JOURNAL, read_journal), containers(), certificates()))


def tls_command(host: Host, target: TlsTarget) -> tuple[str, ...]:
    """openssl on the server, for ``target``: a name of its own, or the server's port asked with its address."""
    if target.name:
        where, name = _hostport(target.name, target.port), "" if _ip(target.name) else target.name
    else:
        where, name = f"localhost:{target.port}", "" if _ip(host.address) else host.address
    return ("sh", "-c", TLS_SCRIPT, "sh", where, name)


# ---------------------------------------------------------------------------------------------- the readers
def read_load(got: Output) -> Section:
    state = _state(got)
    if state != OK:
        return _not_read("load", "Load", state, got)
    lines = _text(got.stdout).split("\n")
    try:
        one, five, fifteen = (float(v) for v in lines[0].split()[:3])
    except (ValueError, IndexError):
        return Section("load", "Load", FAILED, "unexpected output")
    cpus = int(lines[1]) if len(lines) > 1 and lines[1].strip().isdigit() and int(lines[1]) > 0 else None
    level = WARN if cpus and one > cpus else GOOD
    summary = f"{one:.2f} {five:.2f} {fifteen:.2f}" + (f" on {cpus} CPU{'s' if cpus > 1 else ''}" if cpus else "")
    return Section("load", "Load", OK, summary, level=level)


def read_memory(got: Output) -> Section:
    state = _state(got)
    if state != OK:
        return _not_read("memory", "Memory", state, got)
    values = {}
    for line in _text(got.stdout).split("\n"):
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[name.strip()] = int(parts[0])  # kB
    total, available = values.get("MemTotal"), values.get("MemAvailable")
    if available is None and total is not None:  # kernels before 3.14
        available = sum(values.get(k, 0) for k in ("MemFree", "Buffers", "Cached"))
    if not total:
        return Section("memory", "Memory", FAILED, "unexpected output")
    free = 100 * available / total
    level = BAD if free < MEMORY_BAD else WARN if free < MEMORY_WARN else GOOD
    lines = []
    swap, swap_free = values.get("SwapTotal", 0), values.get("SwapFree", 0)
    if swap:
        lines.append(Line(f"swap: {size(swap - swap_free)} used of {size(swap)}"))
    return Section("memory", "Memory", OK, f"{size(available)} available of {size(total)} ({free:.0f}%)",
                   tuple(lines), level)


def read_disks(got: Output) -> Section:
    """df -P: a file system that cannot be read makes df fail, but the others are still printed."""
    rows = _text(got.stdout).split("\n")
    if got.timed_out or got.failure is not None or not rows[0].startswith("Filesystem"):
        state = _state(got)
        return _not_read("disks", "Disks", FAILED if state == OK else state, got)
    lines = []
    for row in rows[1:]:
        parts = row.split()
        if len(parts) < 6 or not parts[1].isdigit() or not parts[4].rstrip("%").isdigit():
            continue
        used, mount = int(parts[4].rstrip("%")), " ".join(parts[5:])
        level = BAD if used >= DISK_BAD else WARN if used >= DISK_WARN else GOOD
        lines.append(Line(f"{mount}: {used}% used, {size(int(parts[3]))} free of {size(int(parts[1]))}", level))
    if not lines:
        return Section("disks", "Disks", FAILED, "unexpected output")
    note = "" if got.status == 0 else ", some could not be read"
    return _section("disks", "Disks", f"{len(lines)} file system{'s' if len(lines) > 1 else ''}{note}", lines)


def read_units(got: Output) -> Section:
    if _has(got.stderr, _NO_SYSTEMD):
        return Section("units", "Failed units", UNAVAILABLE, "no systemd")
    state = _state(got)
    if state != OK:
        return _not_read("units", "Failed units", state, got)
    units = [row.split()[0] for row in _text(got.stdout).split("\n") if row.split()]
    if not units:
        return Section("units", "Failed units", OK, "none")
    return _section("units", "Failed units", f"{len(units)} failed", [Line(u, BAD) for u in units])


def read_journal(got: Output) -> Section:
    title = f"Errors in the journal (last {JOURNAL_LINES}, this boot)"
    if _has(got.stderr, _JOURNAL_DENIED):
        return Section("journal", title, DENIED, "the user is not in the adm or systemd-journal group")
    state = _state(got)
    if state != OK:
        return _not_read("journal", title, state, got)
    rows = [r for r in _text(got.stdout).split("\n") if r.strip() and not r.startswith("-- ")]
    if not rows:
        return Section("journal", title, OK, "none")
    return _section("journal", title, f"{len(rows)} shown", [Line(r, WARN) for r in rows])


def read_containers(got: Output, tool: str) -> Section:
    if got.status not in (0, None) and _has(got.stderr, _DOCKER_DOWN):
        return Section("containers", "Containers", UNAVAILABLE, f"{tool}: its service is not running")
    if got.status not in (0, None) and _has(got.stderr, (_DOCKER_DENIED,)):
        return Section("containers", "Containers", DENIED, f"{tool}: the user may not use it")
    state = _state(got)
    if state != OK:
        return _not_read("containers", "Containers", state, got)
    lines = []
    for row in _text(got.stdout).split("\n"):
        parts = row.split("\t")
        if len(parts) < 3 or not parts[0]:
            continue
        name, status, image = parts[0], parts[1], parts[2]
        lines.append(Line(f"{name}: {status} ({image})", _container_level(status)))
    if not lines:
        return Section("containers", "Containers", OK, f"{tool}: none")
    running = sum(1 for line in lines if ": Up " in line.text)
    return _section("containers", "Containers", f"{tool}: {running} of {len(lines)} running", lines)


def read_certificates(found: Sequence[tuple[TlsTarget, Output]], now: float) -> Section:
    lines = []
    for target, got in found:
        state = _state(got)
        if state == UNAVAILABLE:
            return Section("certificates", "Certificates", UNAVAILABLE, "no openssl on the server")
        ends = _not_after(_text(got.stdout)) if state == OK else None
        if ends is None:
            reason = STATE_TEXT[state] if state not in (OK, FAILED) else "no certificate read"
            lines.append(Line(f"{target}: {reason}", WARN))
            continue
        days = int((ends - now) // 86400)
        day = time.strftime("%Y-%m-%d", time.gmtime(ends))
        if ends <= now:
            lines.append(Line(f"{target}: expired on {day}", BAD))
        else:
            level = WARN if days < CERT_WARN_DAYS else GOOD
            lines.append(Line(f"{target}: ends on {day}, in {days} day{'s' if days != 1 else ''}", level))
    soon = sum(1 for line in lines if line.level != GOOD)
    return _section("certificates", "Certificates", f"{len(lines)} looked at" + (f", {soon} to see" if soon else ""),
                    lines)


# ---------------------------------------------------------------------------------------------- helpers
def size(kib: int) -> str:
    """A size given in KiB, short: 512 KiB, 3.2 GiB."""
    value, unit = float(kib), "KiB"
    for unit in ("KiB", "MiB", "GiB", "TiB", "PiB"):
        if value < 1024 or unit == "PiB":
            break
        value /= 1024
    text = f"{value:.0f}" if unit == "KiB" or value >= 100 else f"{value:.1f}".removesuffix(".0")
    return f"{text} {unit}"


def clean(text: str) -> str:
    """A line from the server as it may be shown: no control or direction characters, at most MAX_WIDTH."""
    text = _CONTROL.sub("?", text.replace("\t", " ").rstrip())
    return text if len(text) <= MAX_WIDTH else text[:MAX_WIDTH - 1] + "…"


def worst(levels: Sequence[str]) -> str:
    return max(levels, key=_RANK.__getitem__, default=GOOD)


def _state(got: Output) -> str:
    if got.timed_out:
        return TIMEOUT
    if got.failure is not None or got.status is None:
        return FAILED
    if got.status == 127 or (got.status != 0 and _has(got.stderr, _NOT_FOUND)):
        return UNAVAILABLE
    if got.status == 126 or (got.status != 0 and _has(got.stderr, ("Permission denied",))):
        return DENIED
    return OK if got.status == 0 else FAILED


def _not_read(key: str, title: str, state: str, got: Output) -> Section:
    summary = got.failure or (f"exit status {got.status}" if state == FAILED and got.status is not None else "")
    return Section(key, title, state, summary, level=WARN if state in (FAILED, TIMEOUT) else GOOD)


def _section(key: str, title: str, summary: str, lines: list[Line]) -> Section:
    shown = [Line(clean(line.text), line.level) for line in lines[:MAX_LINES]]
    if len(lines) > MAX_LINES:
        shown.append(Line(f"and {len(lines) - MAX_LINES} more"))
    return Section(key, title, OK, summary, tuple(shown), worst([line.level for line in lines]))


def _text(data: bytes) -> str:
    return data.decode("utf-8", "replace").replace("\r\n", "\n").strip("\n")


def _has(data: bytes, needles: Sequence[str]) -> bool:
    text = data.decode("utf-8", "replace")
    return any(n in text for n in needles)


def _container_level(status: str) -> str:
    if "unhealthy" in status or status.startswith("Restarting"):
        return BAD
    exited = re.match(r"Exited \((\d+)\)", status)
    if exited and exited.group(1) != "0":
        return WARN
    return GOOD


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_END = re.compile(r"notAfter=(\w{3}) +(\d{1,2}) (\d{2}):(\d{2}):(\d{2}) (\d{4}) GMT\s*$")


def _not_after(text: str) -> float | None:
    """openssl x509 -enddate: ``notAfter=Mar  1 12:00:00 2027 GMT``, as seconds since the epoch. Read by hand, so
    the language of this computer does not matter."""
    for line in text.split("\n"):
        found = _END.match(line.strip())
        if found and found.group(1) in _MONTHS:
            month, day, hour, minute, second, year = (_MONTHS.index(found.group(1)) + 1,
                                                      *(int(found.group(n)) for n in range(2, 7)))
            if 1 <= day <= 31 and hour < 24 and minute < 60 and second < 61:
                return float(calendar.timegm((year, month, day, hour, minute, second, 0, 0, 0)))
    return None
