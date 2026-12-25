# SPDX-License-Identifier: GPL-3.0-or-later
"""keyring: credentials (docs/inventory.md): a password or a key file's passphrase from the system keyring, read
only, never in an error. The keyring itself is replaced: no real keyring is touched."""
import asyncio
import time

import keyring
import keyring.errors
import pytest

from turbops.transport import secret, ssh

KEY = ssh.asyncssh.generate_private_key("ssh-ed25519")


@pytest.fixture
def stored(monkeypatch):
    items = {}
    monkeypatch.setattr(keyring, "get_password", lambda service, name: items.get((service, name)))
    monkeypatch.setattr(keyring, "set_password", lambda *a: pytest.fail("Turbops never writes to the keyring"))
    return items


def login(target, key=None, timeout=5):
    return asyncio.run(secret.login(target, key, timeout))


def test_a_password_from_the_keyring(stored):
    stored[("turbops", "lab")] = "s3cret"
    password = login("turbops/lab")
    assert isinstance(password, ssh.Password) and password.value == "s3cret" and "s3cret" not in repr(password)


def test_a_key_files_passphrase_from_the_keyring(stored, tmp_path):
    path = tmp_path / "id"
    path.write_bytes(KEY.export_private_key(passphrase="right"))
    stored[("turbops", "ops")] = "right"
    keys = login("turbops/ops", str(path))
    assert [k.public_data for k in keys] == [KEY.public_data]
    stored[("turbops", "ops")] = "wrong"
    with pytest.raises(ssh.NotConnected, match="not the key file's") as e:
        login("turbops/ops", str(path))
    assert (e.value.reason, e.value.details) == ("credential_unavailable", {"method": "keyring"})
    assert "wrong" not in str(e.value)


def test_a_name_with_a_slash_in_it_is_split_at_the_first(stored):
    stored[("svc", "team/lab")] = "x"
    assert login("svc/team/lab").value == "x"


def test_nothing_stored_says_which_entry(stored):
    with pytest.raises(ssh.NotConnected, match="no secret for service 'turbops' and name 'nope'") as e:
        login("turbops/nope")
    assert (e.value.reason, e.value.details) == ("credential_unavailable", {"method": "keyring"})


def test_no_keyring_locked_or_failing_are_said_in_fixed_words(monkeypatch):
    def raising(error):
        def get(service, name):
            raise error
        return get

    for error, words in ((keyring.errors.NoKeyringError("backend detail"), "No system keyring is available"),
                         (keyring.errors.KeyringLocked("backend detail"), "locked"),
                         (RuntimeError("the secret s3cret leaked"), r"could not be read \(RuntimeError\)")):
        monkeypatch.setattr(keyring, "get_password", raising(error))
        with pytest.raises(ssh.NotConnected, match=words) as e:
            login("turbops/lab")
        assert "s3cret" not in str(e.value) and "backend detail" not in str(e.value)
        assert e.value.__cause__ is None and e.value.__suppress_context__


def test_a_keyring_that_does_not_answer_times_out(monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda service, name: time.sleep(1))
    with pytest.raises(ssh.NotConnected, match="did not answer within 0.2 seconds"):
        login("turbops/lab", timeout=0.2)
