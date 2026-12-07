# SPDX-License-Identifier: GPL-3.0-or-later
"""The inventory: format, the order in which settings apply, jumps, and no secret in or out."""
import re
import sys
import traceback
from pathlib import Path

import pytest

from turbops.core import inventory
from turbops.core.inventory import CredentialRef, InventoryError, parse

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
    assert web1.sources == {"user": "profile:default", "port": "built-in", "credential": "built-in", "jump": "built-in"}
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
    assert any("hosts.d.jump" in p and "'nowhere'" in p for p in found)


@pytest.mark.parametrize("snippet,where,what", [
    ('version = 2', "version", "must be 1"),
    ('version = true', "version", "must be 1"),
    ('version = 1\nextra = 1', "extra", "not a known setting"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = 0', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = true', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nport = "22"', "hosts.h.port", "1 to 65535"),
    ('version = 1\n[hosts.h]\naddress = "u@h"\nuser = "u"', "hosts.h.address", "without user or port"),
    ('version = 1\n[hosts.h]\naddress = "h:22"\nuser = "u"', "hosts.h.address", "without user or port"),
    ('version = 1\n[hosts.h]\naddress = "-h"\nuser = "u"', "hosts.h.address", ""),
    ('version = 1\n[hosts.h]\nuser = "u"', "hosts.h", "needs address"),
    ('version = 1\n[hosts.h]\naddress = "h"', "hosts.h", "has no user"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "a b"', "hosts.h.user", "without spaces"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nadress = "x"', "hosts.h.adress", "not a known setting"),
    ('version = 1\n[hosts.H]\naddress = "h"\nuser = "u"', "hosts.H", "not a valid id"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ngroups = ["nope"]', "hosts.h.groups", "'nope'"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ngroups = "web"', "hosts.h.groups", "list of group ids"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\nprofile = "nope"', "hosts.h.profile", "'nope'"),
    ('version = 1\n[groups.g]\nprofile = "nope"', "groups.g.profile", "'nope'"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "~/.ssh/id"', "hosts.h.credential", "agent:, file: or keyring:"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "keyring:x"', "hosts.h.credential", "SERVICE/NAME"),
    ('version = 1\n[hosts.h]\naddress = "h"\nuser = "u"\ncredential = "agent:abc"', "hosts.h.credential", "SHA256"),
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
credential = "agent:SHA256:abc"
''')
    assert inv.host("a").credential == CredentialRef("file", "C:\\Users\\me\\.ssh\\id ed25519")
    assert inv.host("b").credential.kind == "keyring" and inv.host("c").credential.target == "SHA256:abc"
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
    one(SECRET_CASES[0], "hosts.h.password", "secrets are not allowed")
    one(SECRET_CASES[1], "profiles.p.Pass-Phrase", "secrets are not allowed")
    one(SECRET_CASES[2], "hosts.h.credential", "private key")
    assert not any("not a known setting" in p for p in problems(SECRET_CASES[0]))


def test_ids_may_contain_secret_words():
    inv = parse('version = 1\n[groups.secrets]\n[hosts.token-server]\naddress = "t"\nuser = "u"\ngroups = ["secrets"]\n')
    assert inv.host("token-server").groups == ("secrets",)


def test_broken_toml_says_where():
    one('version = 1\nx = = 2', "file", "is not valid TOML", "line 2")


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
