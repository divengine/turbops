# SPDX-License-Identifier: GPL-3.0-or-later
"""SSH through AsyncSSH: the key a server shows, without logging in (docs/hostkeys.md)."""
from __future__ import annotations

import asyncio
import warnings
from collections.abc import Sequence

with warnings.catch_warnings():  # cryptography warns about DSA when AsyncSSH loads; Turbops never offers DSA
    warnings.filterwarnings("ignore", message="DSA is deprecated")
    import asyncssh

LOGIN_TIMEOUT = 15

# A key type in known_hosts, and the host key algorithms that use it, strongest first.
_ALGORITHMS = {"ssh-rsa": ("rsa-sha2-512", "rsa-sha2-256", "ssh-rsa")}


class NotReached(Exception):
    """The server's key could not be had. The text is fixed, never the library's or the server's."""


class _Recorder(asyncssh.SSHClient):
    """Keeps the key the server showed and refuses it, so nothing is trusted and nobody logs in."""

    def __init__(self) -> None:
        self.shown: asyncssh.SSHKey | None = None

    def validate_host_public_key(self, host, addr, port, key) -> bool:
        self.shown = key
        return False


def algorithms(types: Sequence[str]) -> list[str]:
    return [a for t in types for a in _ALGORITHMS.get(t, (t,))]


async def server_key(address: str, port: int, types: Sequence[str] = (), timeout: float = LOGIN_TIMEOUT) -> bytes:
    """The public key blob ``address``:``port`` shows. With ``types``, a key of one of those types is asked for
    first (the ones known_hosts trusts for it); if the server has none, whatever it shows."""
    try:
        return await _look(address, port, algorithms(types), timeout)
    except asyncssh.KeyExchangeFailed:
        if not types:
            raise NotReached("The server and Turbops share no key exchange or host key algorithm.") from None
    return await _look(address, port, [], timeout)


async def _look(address: str, port: int, algs: list[str], timeout: float) -> bytes:
    seen = _Recorder()
    options = {"server_host_key_algs": algs} if algs else {}
    try:
        await asyncssh.connect(address, port, username="turbops", client_factory=lambda: seen,
                               known_hosts=([], [], []), config=None, agent_path=None, client_keys=None,
                               login_timeout=timeout, connect_timeout=timeout, **options)
    except asyncssh.HostKeyNotVerifiable:
        pass
    except asyncssh.KeyExchangeFailed:
        raise
    except (asyncio.TimeoutError, TimeoutError):
        raise NotReached(f"No answer within {timeout:g} seconds.") from None
    except (OSError, asyncssh.Error) as e:
        raise NotReached(f"The server could not be reached ({type(e).__name__}).") from None
    if seen.shown is None:
        raise NotReached("The server showed no key.")
    return seen.shown.public_data
