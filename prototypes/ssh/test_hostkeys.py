# SPDX-License-Identifier: GPL-3.0-or-later
import asyncio

import asyncssh
import pytest

from hostkeys import Recorder, classify


class Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return False


async def talk(process):
    process.stdout.write("size %dx%d\n" % process.term_size[:2])
    try:
        async for _ in process.stdin:
            pass
    except asyncssh.TerminalSizeChanged as e:
        process.stdout.write("now %dx%d\n" % (e.width, e.height))
    process.exit(0)


@pytest.mark.parametrize("case", ["unknown", "changed", "revoked", "correct"])
def test_the_four_cases(case, tmp_path):
    async def run():
        real, other = (asyncssh.generate_private_key("ssh-ed25519") for _ in "ab")
        server = await asyncssh.create_server(Server, "127.0.0.1", 0, server_host_keys=[real], process_factory=talk)
        port = server.get_port()
        line = lambda k, mark="": (f"{mark}[127.0.0.1]:{port} " + k.export_public_key().decode().strip() + "\n").encode()
        known = {"unknown": b"", "changed": line(other), "revoked": line(real) + line(real, "@revoked "), "correct": line(real)}[case]
        options = dict(username="u", config=None, agent_path=None, client_keys=None)
        seen = []

        def client():
            seen.append(Recorder())
            return seen[-1]

        with pytest.raises(asyncssh.HostKeyNotVerifiable):  # look only: nothing is trusted
            await asyncssh.connect("127.0.0.1", port, client_factory=client, known_hosts=([], [], []), **options)
        assert classify(known, "127.0.0.1", "127.0.0.1", port, seen[-1].shown) == case
        file = tmp_path / "known_hosts"
        file.write_bytes(known)
        if case == "correct":
            async with asyncssh.connect("127.0.0.1", port, known_hosts=str(file), **options) as c:
                p = await c.create_process(term_type="xterm-256color", term_size=(80, 24))
                assert (await p.stdout.readline()).strip() == "size 80x24"
                p.change_terminal_size(120, 40)
                assert (await asyncio.wait_for(p.stdout.readline(), 5)).strip() == "now 120x40"
        else:
            with pytest.raises(asyncssh.HostKeyNotVerifiable):
                await asyncssh.connect("127.0.0.1", port, known_hosts=str(file), **options)
        assert file.read_bytes() == known  # never written
        server.close()
        await server.wait_closed()
        await asyncio.sleep(0.1)
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(asyncio.wait_for(run(), 30))
