# SPDX-License-Identifier: GPL-3.0-or-later
"""Tell apart what AsyncSSH reports as one error. Not product code.

Nothing is saved here: an unknown key is never stored without the user's yes.
"""
import asyncssh


class Recorder(asyncssh.SSHClient):
    """Keeps the key the server showed. Trust is never granted here."""

    def __init__(self):
        self.shown = None

    def validate_host_public_key(self, host, addr, port, key):
        self.shown = key
        return False


def classify(known_hosts: bytes, host: str, addr: str, port: int, key) -> str:
    """correct, revoked, changed or unknown. A revoked key always wins."""
    found = asyncssh.import_known_hosts(known_hosts.decode()).match(host, addr, port)
    trusted, revoked = found[0], found[2]
    shown = key.public_data
    if any(k.public_data == shown for k in revoked):
        return "revoked"
    if any(k.public_data == shown for k in trusted):
        return "correct"
    return "changed" if trusted else "unknown"
