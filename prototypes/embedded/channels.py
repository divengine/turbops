# SPDX-License-Identifier: GPL-3.0-or-later
"""Part 3, transports. A channel has: async read() -> bytes (empty at the end), write, resize, async close."""
import asyncio

import asyncssh


class FakeChannel:
    def __init__(self):
        self.queue, self.written, self.sizes, self.closed = asyncio.Queue(), b"", [], False

    async def read(self):
        return await self.queue.get()

    def write(self, data):
        self.written += data

    def resize(self, cols, rows):
        self.sizes.append((cols, rows))

    async def close(self):
        self.closed = True


class SshChannel:
    """One SSH session. known_hosts is required: None would trust any server."""

    def __init__(self, connection, process):
        self.connection, self.process = connection, process

    @classmethod
    async def open(cls, host, port, user, key, known_hosts, command=None, cols=80, rows=24):
        if not known_hosts:
            raise ValueError("known_hosts is required")
        c = await asyncssh.connect(host, port, username=user, client_keys=[key], known_hosts=known_hosts,
                                   config=None, agent_path=None, login_timeout=15)
        try:
            p = await c.create_process(command, term_type="xterm-256color", term_size=(cols, rows),
                                       encoding=None, stderr=asyncssh.STDOUT)
        except BaseException:
            c.abort()
            raise
        return cls(c, p)

    async def read(self):
        try:
            return await self.process.stdout.read(65536)
        except (asyncssh.Error, OSError):
            return b""

    def write(self, data):
        if data and not self.process.stdin.is_closing():
            self.process.stdin.write(data)

    def resize(self, cols, rows):
        if not self.process.is_closing():
            self.process.change_terminal_size(cols, rows)

    async def close(self):
        self.process.close()
        self.connection.close()
        try:
            await asyncio.wait_for(self.connection.wait_closed(), 5)
        except asyncio.TimeoutError:
            self.connection.abort()
