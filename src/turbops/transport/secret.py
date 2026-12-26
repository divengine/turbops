# SPDX-License-Identifier: GPL-3.0-or-later
"""Secrets from the system's keyring, through the keyring library (docs/inventory.md, "Credentials").

``keyring:SERVICE/NAME`` names a secret Turbops reads, never writes: you store it with your system's tool or
``keyring set SERVICE NAME``. Without a ``key``, it is the server's password; with ``key = PATH``, it is that key
file's passphrase. The secret is read when connecting, used for that one login and dropped. No error, text or
record ever holds it."""
from __future__ import annotations

import asyncio

from turbops.transport.ssh import NotConnected, Password, load_key

TIMEOUT = 60  # seconds for the keyring to answer: it may ask you to unlock it first


def _unavailable(text: str) -> NotConnected:
    return NotConnected(text, "credential_unavailable", method="keyring")


def _read(service: str, name: str) -> str | None:
    import keyring
    import keyring.errors

    try:
        return keyring.get_password(service, name)
    except keyring.errors.NoKeyringError:
        raise _unavailable("No system keyring is available here (on Linux, a Secret Service such as GNOME Keyring "
                           "or KWallet; on Windows, the Credential Manager).") from None
    except keyring.errors.KeyringLocked:
        raise _unavailable("The system keyring is locked, and was not unlocked.") from None
    except Exception as e:  # a backend's own error may quote anything: only its type is said
        raise _unavailable(f"The system keyring could not be read ({type(e).__name__}).") from None


async def read(service: str, name: str, timeout: float = TIMEOUT) -> str:
    """The secret stored under ``service`` and ``name``, or ``NotConnected`` with a fixed text."""
    try:
        secret = await asyncio.wait_for(asyncio.to_thread(_read, service, name), timeout)
    except (asyncio.TimeoutError, TimeoutError):
        raise _unavailable(f"The system keyring did not answer within {timeout:g} seconds.") from None
    if not secret:
        raise _unavailable(f"The system keyring holds no secret for service {service!r} and name {name!r}.")
    return secret


async def login(target: str, key: str | None, timeout: float = TIMEOUT):
    """What to log in with for ``keyring:target``: a ``Password``, or with ``key`` that key file read with the
    passphrase from the keyring, as a list of one key. Raises ``NotConnected`` with a fixed text."""
    service, _, name = target.partition("/")
    secret = await read(service, name, timeout)
    if key is None:
        return Password(secret)
    try:
        return [load_key(key, secret)]
    except NotConnected as e:
        if e.reason == "credential_unavailable" and "passphrase" in str(e):
            raise _unavailable("The passphrase in the system keyring is not the key file's.") from None
        raise
    finally:
        secret = None
