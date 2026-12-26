# SPDX-License-Identifier: GPL-3.0-or-later
"""The inventory: format, the order in which settings apply, jumps, and no secret in or out."""
import base64
import dataclasses
import hashlib
import re
import sys
import traceback
from pathlib import Path

import pytest

from turbops.core import inventory
from turbops.core.inventory import CredentialRef, Host, Inventory, InventoryError, Profile, parse

DOCS = Path(__file__).parents[1] / "docs" / "inventory.md"
SECRET = "Zq9-not-a-real-secret-7Kp"


def problems(text):
    with pytest.raises(InventoryError) as e:
        parse(text)
    return [str(p) for p in e.value.problems]


def one(text, *expected):
    found = problems(text)
    assert any(all(x in p for x in expected) for p in found), found


def test_the_documented_example_loads():
    example = re.search(r"```toml\n(.*?)```", DOCS.read_text(encoding="utf-8"), re.S).group(1)
    inv = parse(example, "inventory.md")
    web1, files, bastion = inv.host("web1"), inv.host("files"), inv.host("bastion")
    assert (web1.user, web1.port, str(web1.credential), web1.jump) == ("admin", 22, "agent:", None)
    assert web1.sources == {"user": "profile:default", "port": "built-in", "credential": "built-in", "jump": "built-in", "key": "built-in"}
    assert (files.user, files.port, files.credential.kind, files.jump, files.address) == ("ops", 2222, "file", "bastion", "2001:db8::10")
    assert files.profile == "office" and files.sources["port"] == "host" and files.sources["jump"] == "profile:office"
    assert bastion.jump is None and bastion.sources["jump"] == "host" and bastion.user == "admin"
    assert [h.id for h in inv.chain("files")] == ["bastion", "files"]
    assert [h.id for h in inv.in_group("web")] == ["web1"]
    assert len(inv.digest) == 64


def test_precedence():
    text = '''version = 1
[profiles.default]
user = "d"
port = 2201
[profiles.p1]
user = "p1"
[profiles.p2]
port = 2202
[groups.g1]
profile = "p1"
[groups.g2]
profile = "p1"
[groups.g3]
[hosts.own]
address = "a.example"
user = "mine"
profile = "p2"
groups = ["g1"]
[hosts.bygroup]
address = "b.example"
groups = ["g1", "g2", "g3"]
[hosts.bydefault]
address = "c.example"
'''
    inv = parse(text)
    own, by_group, by_default = inv.host("own"), inv.host("bygroup"), inv.host("bydefault")
    # the host's profile beats its groups'; a profile does not fall back to "default" for what it leaves out
    assert (own.user, own.port, own.profile) == ("mine", 2202, "p2")
    assert (by_group.user, by_group.port, by_group.profile) == ("p1", 22, "p1")
    assert (by_default.user, by_default.port, by_default.profile) == ("d", 2201, "default")


def test_groups_that_disagree_need_a_profile_on_the_host():
    base = '''version = 1
[profiles.a]
user = "a"
[profiles.b]
user = "b"
[groups.ga]
profile = "a"
[groups.gb]
profile = "b"
[hosts.h]
address = "h.example"
groups = ["ga", "gb"]
'''
    one(base, "hosts.h", "different profiles (a, b)")
    assert parse(base + 'profile = "b"\n').host("h").user == "b"


def test_jumps_are_checked_after_the_profiles():
    base = '''version = 1
[profiles.default]
user = "u"
jump = "bastion"
[hosts.bastion]
address = "b.example"
[hosts.web]
address = "w.example"
'''
    one(base, "hosts.bastion", "itself", "profile:default", 'jump = ""')
    inv = parse(base.replace('address = "b.example"', 'address = "b.example"\njump = ""'))
    assert [h.id for h in inv.chain("web")] == ["bastion", "web"]


@pytest.mark.parametrize("hops,ok", [(8, True), (9, False)])
def test_jump_limit(hops, ok):
    text = 'version = 1\n[profiles.default]\nuser = "u"\n' + "".join(
        f'[hosts.h{i}]\naddress = "h{i}.example"\n' + (f'jump = "h{i - 1}"\n' if i else "") for i in range(hops + 1))
    if ok:
        assert len(parse(text).chain(f"h{hops}")) == hops + 1
    else:
        one(text, f"hosts.h{hops}", "more than 8 jumps")


def test_jump_loops_and_missing_hosts():
    text = '''version = 1
[profiles.default]
user = "u"
[hosts.a]
address = "a.example"
jump = "b"
[hosts.b]
address = "b.example"
jump = "a"
[hosts.c]
address = "c.example"
jump = "a"
[hosts.d]
address = "d.example"
jump = "nowhere"
'''
    found = problems(text)
    assert any("hosts.a.jump" in p and "a -> b -> a" in p for p in found)
    assert any("hosts.b.jump" in p and "loop" in p for p in found)
    assert not any(p.startswith("hosts.c") for p in found)  # c leads into the loop; the loop is reported once per host in it
    assert any(p.startswith("hosts.d.jump:") and "not in this inventory" in p and "nowhere" not in p for p in found)


@pytest.mark.parametrize("snippet,where,what", [
    ('version = 2', "version", "whole number 1"),
    ('version = true', "version", "whole number 1"),
    ('version = 1.0', "version", "whole number 1"),
    ('version = "1"', "version", "whole number 1"),
    ('version = 1\nextra = 1', "#2", "not a known setting"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = 0', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = true', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = 22.0', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = "22"', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "u@h"\nuser = "u"', "hosts.h.address", "without user or port"),
    ('version = 1\n[hosts.h]\naddress = "h:22"\nuser = "u"', "hosts.h.address", "without user or port"),
    ('version = 1\n[hosts.h]\naddress = "-h"\nuser = "u"', "hosts.h.address", ""),
    ('version = 1\n[hosts.h]\nuser = "u"', "hosts.h", "needs address"),
    ('version = 1\n[hosts.h]\naddress = "h"', "hosts.h", "has no user"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "a b"', "hosts.h.user", "without spaces"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nadress = "x"', "hosts.h.#3", "not a known setting"),
    ('version = 1\n[hosts.H]\naddress = "h"\nuser = "u"', "hosts.#1", "id is not valid"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ngroups = ["web", "nope"]\n[groups.web]', "hosts.h.groups[2]", "names no group"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ngroups = "web"', "hosts.h.groups", "list of group ids"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nprofile = "nope"', "hosts.h.profile", "names no profile"),
    ('version = 1\n[groups.g]\nprofile = "nope"', "groups.g.profile", "names no profile"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\njump = "Not An Id"', "hosts.h.jump", "host id"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "~/.ssh/id"', "hosts.h.credential", "agent:, file:, password: or keyring:"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "password:hunter2"', "hosts.h.credential", "takes nothing after it"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "keyring:x"', "hosts.h.credential", "SERVICE/NAME"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "agent:abc"', "hosts.h.credential", "43 base64"),
    ('version = 1\nhosts = 3', "hosts", "must be a table"),
])
def test_mistakes_are_named(snippet, where, what):
    one(snippet, where + ":", what)


def test_all_problems_come_together():
    found = problems('version = 3\n[hosts.a]\naddress = "a"\n[hosts.b]\naddress = "b"\nport = 0\nuser = "u"\n')
    assert len(found) == 3


def test_good_values():
    inv = parse('''version = 1
[hosts.a]
address = "192.0.2.1"
user = "root"
credential = "file:C:\\\\Users\\\\me\\\\.ssh\\\\id ed25519"
[hosts.b]
address = "fe80::1"
user = "u"
credential = "keyring:turbops/b"
[hosts.c]
address = "Host-1.Example.ORG."
user = "u"
credential = "agent:SHA256:47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU"
''')
    assert inv.host("a").credential == CredentialRef("file", "C:\\Users\\me\\.ssh\\id ed25519")
    assert inv.host("b").credential.kind == "keyring" and inv.host("c").credential.target.startswith("SHA256:47DEQ")
    with pytest.raises(KeyError):
        inv.host("nope")


# ------------------------------------------------------------------------------------------ secrets
SECRET_CASES = [
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\npassword = "{SECRET}"',
    f'version = 1\n[profiles.p]\nPass-Phrase = "{SECRET}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "-----BEGIN OPENSSH PRIVATE KEY----- {SECRET}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ndescription = "PRIVATE KEY {SECRET}"',
    f'version = 1\n[secrets]\napi_token = "{SECRET}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "{SECRET}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "{SECRET} x"',
    f'version = 1\n[hosts.h]\naddress = "{SECRET}@h"\nuser = "u"',
]
BROKEN = [f'version = 1\npassword = "{SECRET}', f'version = 1\npassword = {SECRET}', f'password = "{SECRET}"\npassword = 1',
          f'version = 1\n[hosts.h]\npassword = """{SECRET}', f'x = [1, "{SECRET}"', f"key = '{SECRET}", f'a = "\\q{SECRET}"',
          f'a = {{ p = "{SECRET}" ', f'a = "{SECRET}" junk', b'version = 1\npassword = "\xff' + SECRET.encode() + b'"']


def full_text(error):
    """Everything someone could print or log from the error, its causes included."""
    out, seen, e = [], set(), error
    while e is not None and id(e) not in seen:
        seen.add(id(e))
        out += ["".join(traceback.format_exception(e)), repr(e), repr(vars(e)), repr(e.args)]
        e = e.__cause__ or e.__context__
    return "\n".join(out)


@pytest.mark.parametrize("text", SECRET_CASES + BROKEN)
def test_a_secret_is_never_repeated(text, tmp_path):
    with pytest.raises(InventoryError) as e:
        parse(text)
    assert SECRET not in full_text(e.value)
    assert e.value.__cause__ is None and e.value.__context__ is None
    f = tmp_path / "inv.toml"
    f.write_bytes(text if isinstance(text, bytes) else text.encode())
    with pytest.raises(InventoryError) as e:
        inventory.load(f)
    assert SECRET not in full_text(e.value) and str(f) in str(e.value)


def test_secrets_are_refused_by_name_and_by_look():
    one(SECRET_CASES[0], "hosts.h.#3", "looks like a secret")
    one(SECRET_CASES[1], "profiles.p.#1", "looks like a secret")
    one(SECRET_CASES[2], "hosts.h.credential", "private key")
    assert not any("not a known setting" in p for p in problems(SECRET_CASES[0]))


def test_ids_may_contain_secret_words():
    inv = parse('version = 1\n[groups.secrets]\n[hosts.token-server]\naddress = "t"\nuser = "u"\ngroups = ["secrets"]\n')
    assert inv.host("token-server").groups == ("secrets",)


def test_broken_toml_says_where():
    one('version = 1\nx = = 2', "file", "is not valid TOML near line 2, column 5")
    one('version = 1\nx = "open', "file", "is not valid TOML at the end")


def test_files(tmp_path):
    with pytest.raises(InventoryError, match="cannot be read"):
        inventory.load(tmp_path / "missing.toml")
    big = tmp_path / "big.toml"
    big.write_bytes(b"#" * (inventory.MAX_BYTES + 1))
    with pytest.raises(InventoryError, match="larger than"):
        inventory.load(big)
    crlf = tmp_path / "crlf.toml"
    crlf.write_bytes(b'version = 1\r\n[hosts.h]\r\naddress = "h"\r\nuser = "u"\r\n')
    assert inventory.load(crlf).host("h").user == "u"


@pytest.mark.skipif(sys.version_info < (3, 14), reason="the parser keeps the text from Python 3.14")
def test_the_parsers_error_holds_the_text_which_is_why_it_is_dropped():
    import tomllib
    with pytest.raises(tomllib.TOMLDecodeError) as e:
        tomllib.loads(f'a = "{SECRET}')
    assert SECRET in repr(vars(e.value))


# ------------------------------------------------------------------------ nothing unchecked is repeated
UNSAFE = [
    f'version = 1\n"{SECRET}" = 1',
    f'version = 1\n"\u001b]52;c;{SECRET}\u0007" = 1',
    f'version = 1\n[hosts."{SECRET}\n"]\naddress = "h"\nuser = "u"',
    f'version = 1\n[hosts."Bad{SECRET}"]\naddress = "h"\nuser = "u"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\n"{SECRET}\u001b[2J" = 1',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nprofile = "zq9{SECRET.lower()}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\njump = "zq9{SECRET.lower()}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ngroups = ["zq9{SECRET.lower()}"]',
    f'version = 1\n[groups.g]\nprofile = "zq9{SECRET.lower()}"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "agent:SHA256:{SECRET}"',
    f'version = 1\n[hosts.h]\naddress = "h\u001b{SECRET}"\nuser = "u"',
    f'version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ndescription = "\u001b[31m{SECRET}"',
    f'version = 1\n"\u001b{SECRET}" = = 1',
    f'version = 1\n[hosts.h]\naddress = "\u001b{SECRET}',
    f'\u001b[2J{SECRET} =',
]


@pytest.mark.parametrize("text", UNSAFE)
def test_unchecked_names_and_values_are_never_repeated(text):
    with pytest.raises(InventoryError) as e:
        parse(text, "inv\u001b[2J.toml")
    assert SECRET not in full_text(e.value) and SECRET.lower() not in full_text(e.value)
    assert all(str(p).isprintable() for p in e.value.problems) and e.value.source.isprintable()


# ------------------------------------------------------------------------------------- read-only
def test_the_inventory_cannot_be_changed(tmp_path):
    f = tmp_path / "inv.toml"
    data = b'version = 1\n[profiles.default]\nuser = "u"\n[groups.g]\n[hosts.a]\naddress = "a"\njump = ""\n[hosts.b]\naddress = "b"\njump = "a"\n'
    f.write_bytes(data)
    inv = inventory.load(f)
    f.write_bytes(data.replace(b'"u"', b'"other"'))
    assert inv.digest == hashlib.sha256(data).hexdigest() == parse(data.decode()).digest
    assert inv.host("b").user == "u"
    for mapping in (inv.hosts, inv.groups, inv.profiles, inv.host("a").sources, inv.profiles["default"].settings):
        with pytest.raises(TypeError):
            mapping["x"] = 1
    with pytest.raises(dataclasses.FrozenInstanceError):
        inv.host("a").port = 1
    assert hash(inv.host("a")) == hash(parse(data).host("a"))


def test_values_given_to_the_classes_are_copied():
    settings, sources = {"user": "u"}, {"user": "host"}
    profile = Profile("p", settings)
    host = Host("h", "h", 22, "u", CredentialRef("agent"), None, ["g"], sources=sources)
    settings["user"], sources["user"] = "x", "x"
    assert profile.settings["user"] == "u" and host.sources["user"] == "host" and host.groups == ("g",)


def make(hosts):
    return Inventory("x", "0" * 64, {h.id: h for h in hosts}, {}, {})


def node(i, jump):
    return Host(i, f"{i}.example", 22, "u", CredentialRef("agent"), jump)


def test_chain_never_loops_on_an_inventory_made_by_hand():
    with pytest.raises(ValueError, match="loop"):
        make([node("a", "b"), node("b", "a")]).chain("a")
    with pytest.raises(ValueError, match="loop"):
        make([node("a", "a")]).chain("a")
    with pytest.raises(ValueError, match="more than 8"):
        make([node(f"h{i}", f"h{i - 1}" if i else None) for i in range(10)]).chain("h9")
    with pytest.raises(KeyError):
        make([node("a", "missing")]).chain("a")
    assert len(make([node(f"h{i}", f"h{i - 1}" if i else None) for i in range(9)]).chain("h8")) == 9


# ------------------------------------------------------------------------------------ fingerprints
def fingerprint(seed=b"key"):
    return "SHA256:" + base64.b64encode(hashlib.sha256(seed).digest()).decode().rstrip("=")


@pytest.mark.parametrize("target,ok", [
    (fingerprint(), True), (fingerprint(b"other"), True),
    (fingerprint() + "=", False), (fingerprint()[:-1], False), (fingerprint() + "A", False),
    ("SHA256:" + "!" * 43, False), ("sha256:" + fingerprint()[7:], False), ("MD5:" + fingerprint()[7:], False),
])
def test_agent_fingerprints(target, ok):
    if ok:
        assert CredentialRef.parse("agent:" + target).target == target
    else:
        with pytest.raises(ValueError):
            CredentialRef.parse("agent:" + target)


def test_a_fingerprint_with_bits_a_real_one_never_has():
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    good = fingerprint()
    odd = good[:-1] + alphabet[alphabet.index(good[-1]) + 1]  # 32 bytes leave the last 2 bits zero
    CredentialRef.parse("agent:" + good)
    with pytest.raises(ValueError):
        CredentialRef.parse("agent:" + odd)


def test_a_password_credential_is_asked_and_never_written():
    assert CredentialRef.parse("password:") == CredentialRef("password", "")
    assert str(CredentialRef.parse("password:")) == "password:"
    with pytest.raises(ValueError) as e:
        CredentialRef.parse("password:hunter2")
    assert "hunter2" not in str(e.value)


def test_a_key_goes_with_a_keyring_credential_only():
    inv = parse('version = 1\n[profiles.vault]\ncredential = "keyring:turbops/ops"\nkey = "~/.ssh/ops"\n'
                '[hosts.a]\naddress = "a"\nuser = "u"\nprofile = "vault"\n'
                '[hosts.b]\naddress = "b"\nuser = "u"\ncredential = "keyring:turbops/b"\n')
    a, b = inv.host("a"), inv.host("b")
    assert (a.key, a.sources["key"], str(a.credential)) == ("~/.ssh/ops", "profile:vault", "keyring:turbops/ops")
    assert (b.key, b.sources["key"]) == (None, "built-in")  # the keyring holds the password itself
    one('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nkey = "~/.ssh/k"', "hosts.h.key:", "only with a keyring:")
    one('version = 1\n[profiles.p]\nkey = "~/.ssh/k"\n[hosts.h]\naddress = "h"\nuser = "u"\nprofile = "p"',
        "hosts.h:", "(from profile:p)")
    one('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "keyring:s/n"\nkey = " "', "hosts.h.key:",
        "path")
