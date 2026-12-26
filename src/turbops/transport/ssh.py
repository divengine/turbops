# SPDX-License-Identifier: GPL-3.0-or-later
"""SSH through AsyncSSH: the key a server shows, without logging in (docs/hostkeys.md), and a shell on a server
as a channel for TurboFrame's console (docs/console.md), and commands run without one (docs/health.md)."""
from __future__ import annotations

import asyncio
import shlex
import warnings
import weakref
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

with warnings.catch_warnings():  # cryptography warns about DSA when AsyncSSH loads; Turbops never offers DSA
    warnings.filterwarnings("ignore", message="DSA is deprecated")
    import asyncssh

from asyncssh.public_key import decode_ssh_public_key
from turboframe.console.channel import CLOSE_GRACE, MAX_AHEAD, MAX_PENDING, MAX_READ, ChannelFull

LOGIN_TIMEOUT = 15
AGENT_TIMEOUT = 10
KEEPALIVE = 30  # seconds between keepalives; three unanswered end the connection
TERM = "xterm-256color"

# A key type in known_hosts, and the host key algorithms that use it, strongest first.
_ALGORITHMS = {"ssh-rsa": ("rsa-sha2-512", "rsa-sha2-256", "ssh-rsa")}


class _Typed(Exception):
    """A refusal with a fixed text to show, and a ``reason`` code with typed ``details`` for the audit record
    (docs/audit.md, "Reasons"). Neither ever holds the library's or the server's own words."""

    def __init__(self, text: str, reason: str = "internal", **details) -> None:
        super().__init__(text)
        self.reason, self.details = reason, details


class NotReached(_Typed):
    """The server's key could not be had."""


class NotConnected(_Typed):
    """No connection, or no shell, was opened."""


class NeedsPassphrase(NotConnected):
    """The key file is encrypted: ask for its passphrase."""

    def __init__(self) -> None:
        super().__init__("The key file needs its passphrase.", "credential_unavailable", method="file")


ONWARD = ("The jump host did not open the way on: it may not reach the server, or may not allow forwarding "
          "(AllowTcpForwarding).")


class _Recorder(asyncssh.SSHClient):
    """Keeps the key the server showed and refuses it, so nothing is trusted and nobody logs in."""

    def __init__(self) -> None:
        self.shown: asyncssh.SSHKey | None = None

    def validate_host_public_key(self, host, addr, port, key) -> bool:
        self.shown = key
        return False


def algorithms(types: Sequence[str]) -> list[str]:
    return [a for t in types for a in _ALGORITHMS.get(t, (t,))]


async def server_key(address: str, port: int, types: Sequence[str] = (), timeout: float = LOGIN_TIMEOUT,
                     via=None) -> bytes:
    """The public key blob ``address``:``port`` shows. With ``types``, a key of one of those types is asked for
    first (the ones known_hosts trusts for it); if the server has none, whatever it shows. With ``via``, a
    connection to a jump host, the server is reached through it, as the jump host sees ``address``."""
    try:
        return await _look(address, port, algorithms(types), timeout, via)
    except asyncssh.KeyExchangeFailed:
        if not types:
            raise NotReached("The server and Turbops share no key exchange or host key algorithm.",
                             "no_common_algorithm") from None
    return await _look(address, port, [], timeout, via)


async def _look(address: str, port: int, algs: list[str], timeout: float, via=None) -> bytes:
    seen = _Recorder()
    options = {"server_host_key_algs": algs} if algs else {}
    try:
        await asyncssh.connect(address, port, tunnel=via, username="turbops", client_factory=lambda: seen,
                               known_hosts=([], [], []), config=None, agent_path=None, client_keys=None,
                               login_timeout=timeout, connect_timeout=timeout, **options)
    except asyncssh.HostKeyNotVerifiable:
        pass
    except asyncssh.KeyExchangeFailed:
        raise
    except asyncssh.ChannelOpenError:
        raise NotReached(ONWARD, "forwarding_refused") from None
    except (asyncio.TimeoutError, TimeoutError):
        raise NotReached(f"No answer within {timeout:g} seconds.", "timeout", seconds=timeout) from None
    except (OSError, asyncssh.Error) as e:
        raise NotReached(f"The server could not be reached ({type(e).__name__}).", "unreachable") from None
    if seen.shown is None:
        raise NotReached("The server showed no key.", "unreachable")
    return seen.shown.public_data


# ---------------------------------------------------------------------------------------------- credentials
def _needs_passphrase(error: Exception) -> bool:
    return isinstance(error, asyncssh.KeyImportError) and "passphrase" in str(error).lower()


def load_key(path: str | Path, passphrase: str | None = None) -> asyncssh.SSHKey:
    """The private key in ``path``. Raises ``NeedsPassphrase`` when it is encrypted and no passphrase was
    given, ``NotConnected`` with a fixed text when it cannot be read or the passphrase is wrong. The passphrase is
    only passed on: nothing keeps it."""
    try:
        return asyncssh.read_private_key(Path(path).expanduser(), passphrase)
    except FileNotFoundError:
        raise NotConnected("The key file does not exist.", "credential_unavailable", method="file") from None
    except OSError as e:
        raise NotConnected(f"The key file cannot be read ({type(e).__name__}).", "credential_unavailable",
                           method="file") from None
    except (asyncssh.KeyImportError, asyncssh.KeyEncryptionError) as e:
        if passphrase is None and _needs_passphrase(e):
            raise NeedsPassphrase() from None
        if passphrase is not None and isinstance(e, asyncssh.KeyEncryptionError):
            raise NotConnected("The passphrase is not the key's.", "credential_unavailable", method="file") from None
        raise NotConnected("The key file is not a private key Turbops can read.", "credential_unavailable",
                           method="file") from None


async def agent_keys(fingerprint: str = "", timeout: float = AGENT_TIMEOUT) -> tuple[object, list]:
    """The SSH agent and its keys (only the one with ``fingerprint``, when given), each step within
    ``timeout`` seconds. The agent must stay open while they are used, and be closed after: ``agent.close()``.
    When this fails, times out or is cancelled, the agent is already closed."""
    try:
        agent = await asyncio.wait_for(asyncssh.connect_agent(), timeout)
    except (asyncio.TimeoutError, TimeoutError):
        raise NotConnected("The SSH agent did not answer.", "credential_unavailable", method="agent") from None
    except (OSError, asyncssh.Error):
        agent = None
    if agent is None:
        raise NotConnected("No SSH agent is running, or Turbops cannot reach it.", "credential_unavailable",
                           method="agent")
    try:
        keys = list(await asyncio.wait_for(agent.get_keys(), timeout))
    except (asyncio.TimeoutError, TimeoutError, OSError, asyncssh.Error):
        agent.close()
        raise NotConnected("The SSH agent did not answer.", "credential_unavailable", method="agent") from None
    except BaseException:  # cancelled: the agent is let go all the same
        agent.close()
        raise
    if fingerprint:
        keys = [k for k in keys if k.get_fingerprint("sha256") == fingerprint]
    if not keys:
        agent.close()
        raise NotConnected("The SSH agent does not hold the key chosen for this server." if fingerprint else
                           "The SSH agent holds no keys. Add one with ssh-add.", "credential_unavailable", method="agent")
    return agent, keys


class Password:
    """A password to log in with, passed where keys go. It is held only while logging in, and its text form
    never shows it."""

    __slots__ = ("value",)

    def __init__(self, value: str) -> None:
        self.value = value

    def __repr__(self) -> str:
        return "Password(...)"

    __str__ = __repr__


# ---------------------------------------------------------------------------------------------- the login
class _Through(asyncssh.SSHClient):
    """A connection made through a jump host owns the connection to it: when this one ends, for any reason, that
    one is closed too, and so on down the chain (docs/console.md, "Jump hosts"). It owns it only once logged in:
    a login that fails leaves the jump host's connection to the caller."""

    def __init__(self) -> None:
        self.via = None

    def connection_lost(self, exc) -> None:
        if self.via is not None:
            self.via.close()


async def _login(address: str, port: int, user: str, host_key: bytes, keys: Sequence, timeout: float, via=None):
    """A connection to ``address``:``port`` as ``user``, logged in with ``keys`` only (or a ``Password``, by
    password or keyboard-interactive login), the server showing ``host_key``. With ``via``, through that
    connection to a jump host, which the new connection then owns.
    Raises ``NotConnected`` with a fixed text; nothing of its own is left open then, and the caller closes ``via``
    (closing it twice does no harm)."""
    try:
        trusted = decode_ssh_public_key(host_key)
    except (asyncssh.KeyImportError, ValueError):
        raise NotConnected("The checked host key cannot be used.") from None
    password = keys.value if isinstance(keys, Password) else None
    if password is None and not keys:
        raise NotConnected("There is no key to log in with.")
    if password is not None and not password:
        raise NotConnected("There is no password to log in with.", "credential_unavailable", method="password")
    owner = _Through()
    try:
        connection = await asyncssh.connect(
            address, port, tunnel=via, client_factory=lambda: owner, username=user,
            known_hosts=([trusted], [], []), config=None, agent_path=None,
            agent_forwarding=False, client_keys=None if password is not None else list(keys), passphrase=None,
            ignore_encrypted=True, preferred_auth="publickey" if password is None else "keyboard-interactive,password",
            password=password, login_timeout=timeout, connect_timeout=timeout,
            keepalive_interval=KEEPALIVE, keepalive_count_max=3)
    except asyncssh.HostKeyNotVerifiable:
        raise NotConnected("The server showed another host key than the one just checked. Not connected.",
                           "host_key_changed") from None
    except asyncssh.PermissionDenied:
        raise NotConnected(f"The server refused the {'password' if password is not None else 'key'} for {user}.",
                           "auth_failed") from None
    except asyncssh.ChannelOpenError:
        raise NotConnected(ONWARD, "forwarding_refused") from None
    except (asyncio.TimeoutError, TimeoutError):
        raise NotConnected(f"No answer within {timeout:g} seconds.", "timeout", seconds=timeout) from None
    except (OSError, asyncssh.Error) as e:
        raise NotConnected(f"The connection failed ({type(e).__name__}).", "unreachable") from None
    owner.via = via
    if via is not None and connection.is_closed():  # it ended before it was owned
        via.close()
    return connection


async def open_connection(address: str, port: int, user: str, host_key: bytes, keys: Sequence,
                          timeout: float = LOGIN_TIMEOUT, via=None):
    """A connection with no shell: to a jump host, or for commands run with ``run`` (the health panel,
    docs/health.md). The same rules as ``open_shell``: only ``host_key``, only ``keys``, nothing of the user's SSH
    setup. Close it with ``close_connection``, which closes the jump hosts it went through too."""
    return await _login(address, port, user, host_key, keys, timeout, via)


_CLOSED_HERE: weakref.WeakSet = weakref.WeakSet()


def closing(connection) -> None:
    """Note that Turbops itself is closing ``connection``: when it ends, it was closed, not lost."""
    if connection is not None:
        _CLOSED_HERE.add(connection)


def closed_here(connection) -> bool:
    """Whether Turbops closed ``connection`` (with ``close_connection``, or by closing its shell), rather than
    the connection being lost: the network, the server, or a jump host in between."""
    return connection in _CLOSED_HERE


async def close_connection(connection, grace: float = CLOSE_GRACE) -> None:
    """Close ``connection`` within ``grace`` seconds, then drop it. Never raises."""
    closing(connection)
    try:
        connection.close()
        await asyncio.wait_for(connection.wait_closed(), grace)
    except (asyncio.TimeoutError, TimeoutError, OSError, asyncssh.Error):
        connection.abort()


# ---------------------------------------------------------------------------------------------- commands
RUN_LIMIT = 256 * 1024  # bytes kept of a command's output, on each of stdout and stderr


@dataclass(frozen=True)
class Ran:
    """What a command gave: its exit status (None when the server sent none), its output cut at ``RUN_LIMIT``
    bytes each, and whether it was cut or ran out of time. ``failure`` is a fixed text when it could not run;
    ``refused`` says the server would not run it at all. ``started`` says the server accepted the command, and
    ``signal`` names the signal that ended it, as the server sent it (``TERM``)."""

    status: int | None
    stdout: bytes = b""
    stderr: bytes = b""
    cut: bool = False
    timed_out: bool = False
    failure: str | None = None
    started: bool = False
    signal: str | None = None
    refused: bool = False

    @property
    def unknown(self) -> bool:
        """The command started and its end was never seen (the connection was cut, or time ran out): whether it
        ran to the end, and what it did, is unknown. Never read as a failure, and never as a success."""
        return self.started and self.status is None and self.signal is None and not self.cut


class _Collector(asyncssh.SSHClientSession):
    def __init__(self, limit: int, keep_reading: bool = False) -> None:
        self.limit, self.keep_reading = limit, keep_reading
        self.out = {None: bytearray(), asyncssh.EXTENDED_DATA_STDERR: bytearray()}
        self.cut = False
        self.status: int | None = None
        self.signal: str | None = None
        self.done = asyncio.get_running_loop().create_future()
        self.chan = None

    def connection_made(self, chan) -> None:
        self.chan = chan

    def data_received(self, data, datatype) -> None:
        kept = self.out.setdefault(datatype, bytearray())
        room = self.limit - len(kept)
        if room > 0:
            kept += data[:room]
        if len(data) > room:
            self.cut = True
            if not self.keep_reading:
                self.chan.close()  # enough: the rest is not read

    def exit_status_received(self, status: int) -> None:
        self.status = status

    def exit_signal_received(self, signal, core_dumped, msg, lang) -> None:
        self.signal = signal if isinstance(signal, str) else None

    def connection_lost(self, exc) -> None:
        if not self.done.done():
            self.done.set_result(exc)


async def run(connection, argv: Sequence[str], timeout: float, limit: int = RUN_LIMIT,
              keep_reading: bool = False) -> Ran:
    """Run ``argv`` on the server through ``connection``, without a terminal and with no input, within
    ``timeout`` seconds. The command line is ``argv`` quoted for a POSIX shell, here and nowhere else. Never
    raises for the command or the connection: what went wrong is in the result.

    Past ``limit`` bytes of output the command is let go (its channel closed), unless ``keep_reading``: then the
    rest is read and dropped, so a command that changes something is never cut short by its own output."""
    command = shlex.join(argv)
    collector = _Collector(limit, keep_reading)
    try:
        chan, _ = await asyncio.wait_for(
            connection.create_session(lambda: collector, command, encoding=None, request_pty=False), timeout)
    except asyncssh.ChannelOpenError:
        return Ran(None, failure="The server refused to run a command.", refused=True)
    except (asyncio.TimeoutError, TimeoutError):
        return Ran(None, timed_out=True)
    except (OSError, asyncssh.Error) as e:
        return Ran(None, failure=f"The connection failed ({type(e).__name__}).")
    try:
        chan.write_eof()  # no input
    except (OSError, asyncssh.Error):
        pass  # it already ended
    try:
        lost = await asyncio.wait_for(asyncio.shield(collector.done), timeout)
    except (asyncio.TimeoutError, TimeoutError):
        chan.close()
        return Ran(collector.status, bytes(collector.out[None]),
                   bytes(collector.out[asyncssh.EXTENDED_DATA_STDERR]), collector.cut, timed_out=True, started=True,
                   signal=collector.signal)
    except BaseException:
        chan.close()
        raise
    failure = "The connection was lost." if lost is not None and not (collector.cut and not keep_reading) else None
    return Ran(collector.status, bytes(collector.out[None]), bytes(collector.out[asyncssh.EXTENDED_DATA_STDERR]),
               collector.cut, failure=failure, started=True, signal=collector.signal)


# ---------------------------------------------------------------------------------------------- the shell
async def open_shell(address: str, port: int, user: str, host_key: bytes, keys: Sequence, cols: int, rows: int,
                     timeout: float = LOGIN_TIMEOUT, via=None) -> SshChannel:
    """A shell on ``address``:``port`` as ``user``, logging in with ``keys`` only.

    The server must show ``host_key``, the key checked against known_hosts just before (docs/hostkeys.md): any
    other key ends the connection before logging in. Nothing of the user's SSH setup is read: no
    ``~/.ssh/config``, no default key files, no known_hosts of its own, no agent forwarding. ``keys`` may be a
    ``Password`` instead. With
    ``via``, through that connection to a jump host, closed with the shell's connection."""
    connection = await _login(address, port, user, host_key, keys, timeout, via)
    channel = SshChannel()
    try:
        await asyncio.wait_for(  # after the login: the shell and its terminal, in bounded time too
            connection.create_session(lambda: channel.session, request_pty="force", term_type=TERM,
                                      term_size=(cols, rows), encoding=None, window=MAX_AHEAD), timeout)
    except asyncssh.ChannelOpenError:
        _drop(connection)
        raise NotConnected("The server refused to open a shell.", "session_refused") from None
    except (asyncio.TimeoutError, TimeoutError):
        _drop(connection)
        raise NotConnected(f"No answer within {timeout:g} seconds.", "timeout", seconds=timeout) from None
    except (OSError, asyncssh.Error) as e:
        _drop(connection)
        raise NotConnected(f"The connection failed ({type(e).__name__}).", "connection_lost",
                           stage="before") from None
    except BaseException:
        _drop(connection)
        raise
    channel.connection = connection
    return channel


def _drop(connection) -> None:
    closing(connection)
    if connection is not None:
        connection.abort()


class _Session(asyncssh.SSHClientSession):
    """AsyncSSH's side of an ``SshChannel``: what the server sends, kept until the console reads it."""

    def __init__(self, owner: SshChannel) -> None:
        self.owner = owner

    def connection_made(self, chan) -> None:
        self.owner.chan = chan

    def data_received(self, data, datatype) -> None:
        self.owner._arrived(data)

    def eof_received(self) -> bool:
        self.owner._end(None)
        return False

    def exit_status_received(self, status: int) -> None:
        self.owner.status = status

    def connection_lost(self, exc) -> None:
        self.owner._end("The connection was lost." if exc is not None else None)


class SshChannel:
    """A shell on a server, as a channel of TurboFrame's console (``turboframe.console.channel``).

    - ``read()`` returns at most ``MAX_READ`` bytes, ``b""`` once the output ended.
    - Backpressure: past ``MAX_AHEAD`` bytes the console has not read, the channel stops reading, and the SSH
      window (also ``MAX_AHEAD``) makes the server wait.
    - ``write()`` never waits and raises ``ChannelFull`` past ``MAX_PENDING`` bytes not sent yet.
    - A lost connection ends the output with ``failure`` set to a fixed text; ``read()`` does not raise.
    - ``close()`` closes the session and the connection within ``CLOSE_GRACE`` seconds, then drops them;
      it never raises and calling it again waits for the same close.
    - ``hold(holder)`` keeps the connection open after ``close()`` (a tunnel with ``keep``, docs/tunnels.md) until
      every holder is let go with ``release(holder)``."""

    def __init__(self) -> None:
        self.session = _Session(self)
        self.chan = None
        self.connection = None
        self.status: int | None = None
        self.failure: str | None = None
        self._output: deque[bytes] = deque()
        self._ahead = 0
        self._paused = False
        self._ended = False
        self._closed = False
        self._closing: asyncio.Future | None = None
        self._readable = asyncio.Event()
        self._holders: set = set()
        self.connection_closed_by_turbops = False  # a tunnel that ends with the connection is lost only when False

    # ------------------------------------------------------------------ the connection's other users
    def hold(self, holder) -> None:
        self._holders.add(holder)

    async def release(self, holder) -> None:
        """``holder`` no longer needs the connection: once the shell is closed too, the connection closes."""
        self._holders.discard(holder)
        if self._closed and not self._holders and self._closing is not None and self._closing.done():
            await self._close_connection(asyncio.get_running_loop().time() + CLOSE_GRACE)

    # ------------------------------------------------------------------ AsyncSSH's side
    def _arrived(self, data: bytes) -> None:
        if self._ended or self._closed or not data:
            return
        self._output.append(bytes(data))
        self._ahead += len(data)
        if self._ahead >= MAX_AHEAD and not self._paused and self.chan is not None:
            self._paused = True
            self.chan.pause_reading()
        self._readable.set()

    def _end(self, failure: str | None) -> None:
        if not self._ended:
            self._ended = True
            if failure and not self._closed:
                self.failure = failure
        self._readable.set()

    # ------------------------------------------------------------------ the console's side
    async def read(self) -> bytes:
        while True:
            if self._closed:
                return b""
            if self._output:
                chunk = self._output.popleft()
                if len(chunk) > MAX_READ:
                    self._output.appendleft(chunk[MAX_READ:])
                    chunk = chunk[:MAX_READ]
                self._ahead -= len(chunk)
                if self._paused and self._ahead < MAX_AHEAD and self.chan is not None:
                    self._paused = False
                    self.chan.resume_reading()
                return chunk
            if self._ended:
                return b""
            self._readable.clear()
            await self._readable.wait()  # a cancelled wait takes nothing

    def write(self, data: bytes) -> None:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        if not data or self._ended or self._closed or self.chan is None or self.chan.is_closing():
            return
        pending = self.chan.get_write_buffer_size() + len(data)
        if pending > MAX_PENDING:
            raise ChannelFull(f"{pending} bytes would be pending, more than {MAX_PENDING}")
        self.chan.write(bytes(data))

    def resize(self, cols: int, rows: int) -> None:
        if cols < 1 or rows < 1:
            raise ValueError(f"not a size: {cols}x{rows}")
        if self._ended or self._closed or self.chan is None or self.chan.is_closing():
            return
        try:
            self.chan.change_terminal_size(cols, rows)
        except (OSError, asyncssh.Error):
            pass

    async def close(self) -> None:
        self._closed = True
        self._readable.set()
        if self._closing is None:
            self._closing = asyncio.ensure_future(self._close())
        try:
            await asyncio.shield(self._closing)
        except asyncio.CancelledError:
            raise
        except Exception:  # close never raises
            pass

    async def _close(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CLOSE_GRACE
        try:
            if self.chan is not None:
                self.chan.close()
                await asyncio.wait_for(self.chan.wait_closed(), max(0.0, deadline - loop.time()))
        except (asyncio.TimeoutError, TimeoutError, OSError, asyncssh.Error):
            pass
        self._output.clear()
        self._ahead = 0
        if not self._holders:
            await self._close_connection(deadline)

    async def _close_connection(self, deadline: float) -> None:
        loop = asyncio.get_running_loop()
        self.connection_closed_by_turbops = True
        closing(self.connection)
        try:
            if self.connection is not None:
                self.connection.close()
                await asyncio.wait_for(self.connection.wait_closed(), max(0.0, deadline - loop.time()))
        except (asyncio.TimeoutError, TimeoutError, OSError, asyncssh.Error):
            if self.connection is not None:
                self.connection.abort()

    @property
    def exit_status(self) -> int | None:
        """The shell's exit status, when the server sent one."""
        return self.status
