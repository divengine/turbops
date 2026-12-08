# SPDX-License-Identifier: GPL-3.0-or-later
"""The server's key, from an SSH server started in this process on 127.0.0.1. Nobody logs in."""
import asyncio

import pytest

from turbops.transport import ssh

asyncssh = ssh.asyncssh


def test_algorithms_for_known_types():
    assert ssh.algorithms(["ssh-rsa", "ssh-ed25519"]) == ["rsa-sha2-512", "rsa-sha2-256", "ssh-rsa", "ssh-ed25519"]


def serve(keys, check):
    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=keys, server_factory=asyncssh.SSHServer)
        port = server.sockets[0].getsockname()[1]
        try:
            await check(port)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(go())


def test_the_key_shown_is_returned():
    key = asyncssh.generate_private_key("ssh-ed25519")

    async def check(port):
        assert await ssh.server_key("127.0.0.1", port, timeout=10) == key.public_data
    serve([key], check)


def test_a_known_type_is_asked_first_and_others_still_seen():
    ed, ecdsa = asyncssh.generate_private_key("ssh-ed25519"), asyncssh.generate_private_key("ecdsa-sha2-nistp256")

    async def check(port):
        assert await ssh.server_key("127.0.0.1", port, ["ecdsa-sha2-nistp256"], timeout=10) == ecdsa.public_data
        assert await ssh.server_key("127.0.0.1", port, ["ssh-ed25519"], timeout=10) == ed.public_data
    serve([ed, ecdsa], check)

    async def missing(port):  # the server lacks the known type: whatever it shows, for the check to call changed
        assert await ssh.server_key("127.0.0.1", port, ["ecdsa-sha2-nistp256"], timeout=10) == ed.public_data
    serve([ed], missing)


def test_nobody_listening_is_not_reached():
    async def go():
        server = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        server.close()
        await server.wait_closed()
        with pytest.raises(ssh.NotReached):
            await ssh.server_key("127.0.0.1", port, timeout=5)
    asyncio.run(go())
