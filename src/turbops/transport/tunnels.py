# SPDX-License-Identifier: GPL-3.0-or-later
"""Tunnels through a server's SSH connection, as ``ssh -L`` and ``ssh -R`` (docs/tunnels.md).

Turbops moves the bytes itself, so that it can count them: AsyncSSH only opens the other end (``open_connection``
toward the server's side, ``start_server`` for a port the server listens on). Nothing here asks the user or writes
a record; the desktop does (``turbops.desktop.tunnels``)."""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable

import asyncssh

from turbops.core.inventory import Tunnel

CONNECT_TIMEOUT = 15  # seconds to reach the far end of one connection
CLOSE_TIMEOUT = 3
CHUNK = 64 * 1024
MAX_CONNECTIONS = 64  # at once, per tunnel: more are refused


class TunnelError(Exception):
    """The tunnel could not be opened. The text is fixed, never the library's, the system's or the server's."""


class OpenTunnel:
    """One tunnel, open. ``sent`` counts the bytes that went from the listening side to ``to``, ``received`` the
    ones that came back; ``active`` the connections going through it now, ``total`` all of them, ``refused`` the
    ones whose far end could not be reached. ``close()`` stops listening and ends every connection; it never
    raises, and calling it again waits for the same close. ``failure`` says, in fixed words, why it ended by
    itself (the connection to the server was lost)."""

    def __init__(self, host_id: str, tunnel: Tunnel, connection) -> None:
        self.host_id, self.tunnel, self.connection = host_id, tunnel, connection
        self.sent = self.received = 0
        self.active = self.total = self.refused = 0
        self.failure: str | None = None
        self.closed = False
        self.on_close: list[Callable[[OpenTunnel], object]] = []
        self._listener = None  # asyncio.Server (local) or asyncssh.SSHListener (remote)
        self._tasks: set[asyncio.Task] = set()
        self._writers: set = set()
        self._closing: asyncio.Future | None = None

    def __str__(self) -> str:
        return f"{self.host_id}/{self.tunnel.name}"

    # ------------------------------------------------------------------ one connection through it
    async def _carry(self, reader, writer, opening) -> None:
        """Join a connection that arrived (``reader``, ``writer``) with the far end ``opening`` gives."""
        if self.closed or self.active >= MAX_CONNECTIONS:
            self.refused += 1
            _shut(writer)
            return
        self.active += 1
        self.total += 1
        self._writers.add(writer)
        far = None
        try:
            try:
                far_reader, far = await asyncio.wait_for(opening(), CONNECT_TIMEOUT)
            except (asyncio.TimeoutError, TimeoutError, OSError, asyncssh.Error, asyncssh.ChannelOpenError):
                self.refused += 1
                return
            self._writers.add(far)
            await asyncio.gather(self._pump(reader, far, "sent"), self._pump(far_reader, writer, "received"))
        finally:
            self.active -= 1
            for w in (writer, far):
                if w is not None:
                    self._writers.discard(w)
                    _shut(w)

    async def _pump(self, reader, writer, counter: str) -> None:
        try:
            while data := await reader.read(CHUNK):
                writer.write(data)
                setattr(self, counter, getattr(self, counter) + len(data))
                await writer.drain()
            with contextlib.suppress(OSError, asyncssh.Error, AttributeError, RuntimeError):
                writer.write_eof()
        except (OSError, asyncssh.Error, ConnectionError, RuntimeError):
            _shut(writer)

    def _task(self, coroutine) -> None:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ------------------------------------------------------------------ the end
    async def close(self, failure: str | None = None) -> None:
        if self._closing is None:
            self.closed = True
            if failure and self.failure is None:
                self.failure = failure
            self._closing = asyncio.ensure_future(self._close())
        with contextlib.suppress(Exception):
            await asyncio.shield(self._closing)

    async def _close(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.close()
        for writer in list(self._writers):
            _shut(writer)
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=CLOSE_TIMEOUT)
        if isinstance(listener, asyncssh.SSHListener):
            with contextlib.suppress(asyncio.TimeoutError, TimeoutError, OSError, asyncssh.Error):
                await asyncio.wait_for(listener.wait_closed(), CLOSE_TIMEOUT)
        for callback in list(self.on_close):
            with contextlib.suppress(Exception):
                result = callback(self)
                if asyncio.iscoroutine(result):
                    await result


def _shut(writer) -> None:
    with contextlib.suppress(Exception):
        writer.close()


async def open_tunnel(connection, host_id: str, tunnel: Tunnel) -> OpenTunnel:
    """Start ``tunnel`` on ``connection`` (an AsyncSSH client connection, logged in). Raises ``TunnelError`` with a
    fixed text when it cannot listen."""
    opened = OpenTunnel(host_id, tunnel, connection)
    if tunnel.side == "local":
        def arrived(reader, writer):
            opened._task(opened._carry(reader, writer, lambda: connection.open_connection(tunnel.to_host,
                                                                                          tunnel.to_port)))
        try:
            opened._listener = await asyncio.start_server(arrived, tunnel.listen_host, tunnel.listen_port)
        except OSError as e:
            raise TunnelError(f"Turbops cannot listen on {_place(tunnel)} here ({_why(e)}).") from None
    else:
        def factory(_orig_host, _orig_port):
            async def handle(reader, writer):
                task = asyncio.current_task()
                if task is not None:
                    opened._tasks.add(task)
                    task.add_done_callback(opened._tasks.discard)
                await opened._carry(reader, writer, lambda: asyncio.open_connection(tunnel.to_host, tunnel.to_port))
            return handle
        try:
            listener = await asyncio.wait_for(
                connection.start_server(factory, tunnel.listen_host, tunnel.listen_port), CONNECT_TIMEOUT)
        except (asyncio.TimeoutError, TimeoutError):
            raise TunnelError(f"The server did not answer the request to listen on {_place(tunnel)}.") from None
        except (OSError, asyncssh.Error, asyncssh.ChannelListenError):
            listener = None
        if listener is None:
            raise TunnelError(f"The server refused to listen on {_place(tunnel)} (in use, or not allowed by "
                              "its settings).")
        opened._listener = listener
    return opened


def _place(tunnel: Tunnel) -> str:
    host = tunnel.listen_host
    return f"[{host}]:{tunnel.listen_port}" if ":" in host else f"{host}:{tunnel.listen_port}"


def _why(error: OSError) -> str:
    import errno

    return {errno.EADDRINUSE: "the port is in use", errno.EACCES: "not allowed",
            errno.EADDRNOTAVAIL: "no such address on this machine"}.get(error.errno, type(error).__name__)
