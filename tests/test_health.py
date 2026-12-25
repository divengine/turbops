# SPDX-License-Identifier: GPL-3.0-or-later
"""The health panel's reading (docs/health.md): its commands, what Debian/Ubuntu and RHEL print, commands that are
missing or not permitted, the tls list of the inventory, and commands run through an SSH server started in this
process on 127.0.0.1."""
import asyncio
import calendar
import shlex

import pytest

from test_shell import HOST, USER_KEY, Server
from turbops.core import health as h
from turbops.core.inventory import InventoryError, TlsTarget, parse
from turbops.transport import ssh

asyncssh = ssh.asyncssh
NOW = float(calendar.timegm((2026, 12, 24, 12, 0, 0, 0, 0, 0)))


def ok(text, status=0, stderr=""):
    return h.Output(status, text.encode(), stderr.encode())


def missing(name):
    return h.Output(127, b"", f"env: '{name}': No such file or directory\n".encode())


def host(extra=""):
    return parse(f'version = 1\n[hosts.web]\naddress = "web.example.com"\nuser = "ops"\n{extra}').hosts["web"]


# ---------------------------------------------------------------------------------------------- the inventory
def test_tls_takes_ports_and_host_port():
    web = host('tls = [443, "mail.example.com:993", "[2001:db8::1]:8443"]')
    assert web.tls == (TlsTarget("", 443), TlsTarget("mail.example.com", 993), TlsTarget("2001:db8::1", 8443))
    assert [str(t) for t in web.tls] == ["443", "mail.example.com:993", "[2001:db8::1]:8443"]


@pytest.mark.parametrize("value, problem", [
    ('"443"', "must be a list"), ("[0]", "from 1 to 65535"), ('["no port"]', "HOST:PORT"),
    ("[443, 443]", "twice"), ("[" + ", ".join(str(p) for p in range(1, 18)) + "]", "more than 16"),
    ('["user@host:22"]', "HOST:PORT")])
def test_bad_tls_is_refused(value, problem):
    with pytest.raises(InventoryError) as e:
        host(f"tls = {value}")
    assert any(problem in str(p) for p in e.value.problems)


def test_tls_is_kept_when_the_inventory_is_written_again():
    from turbops.core.editing import dumps
    import tomllib
    text = 'version = 1\n[hosts.web]\naddress = "web.example.com"\nuser = "ops"\ntls = [443, "mail.example.com:993"]\n'
    again = dumps(tomllib.loads(text))
    assert parse(again).hosts["web"].tls == parse(text).hosts["web"].tls


# ---------------------------------------------------------------------------------------------- the commands
def test_every_command_is_fixed_and_runs_in_the_c_language():
    seen = []

    async def run(argv, timeout):
        seen.append(tuple(argv))
        assert timeout == h.TIMEOUT_SECONDS
        return missing(argv[2])

    sections = asyncio.run(h.look(run, host("tls = [443]"), NOW))
    assert [s.id for s in sections] == ["load", "memory", "disks", "units", "journal", "containers", "certificates"]
    assert all(a[:2] == ("env", "LC_ALL=C") for a in seen)
    assert not any("sudo" in part for a in seen for part in a)
    assert {a[2] for a in seen} == {"sh", "cat", "df", "systemctl", "journalctl", "docker", "podman"}


def test_a_missing_command_is_not_available_not_an_error():
    async def run(argv, timeout):
        return missing(argv[2])

    for s in asyncio.run(h.look(run, host("tls = [443]"), NOW)):
        assert s.state == h.UNAVAILABLE, s
        assert s.level == h.GOOD and s.text.startswith("not available")


def test_the_tls_command_passes_the_target_as_arguments():
    web = host('tls = [443, "mail.example.com:993", "10.0.0.5:8443"]')
    assert h.tls_command(web, web.tls[0])[-2:] == ("localhost:443", "web.example.com")
    assert h.tls_command(web, web.tls[1])[-2:] == ("mail.example.com:993", "mail.example.com")
    assert h.tls_command(web, web.tls[2])[-2:] == ("10.0.0.5:8443", "")  # no name to ask for with an address
    line = shlex.join(h.tls_command(web, web.tls[1]))
    assert shlex.split(line)[3:] == ["sh", "mail.example.com:993", "mail.example.com"]


def test_no_tls_declared_says_so():
    async def run(argv, timeout):
        return missing(argv[2])

    sections = asyncio.run(h.look(run, host(), NOW))
    assert sections[-1].state == h.NONE and sections[-1].text == "nothing declared: no tls in the inventory"


# ---------------------------------------------------------------------------------------------- the readers
def test_load_with_and_without_cpus():
    s = h.read_load(ok("0.52 0.58 0.59 1/389 12345\n4\n"))
    assert (s.state, s.summary, s.level) == (h.OK, "0.52 0.58 0.59 on 4 CPUs", h.GOOD)
    assert h.read_load(ok("5.10 3.00 2.00 3/100 1\n4\n")).level == h.WARN
    assert h.read_load(ok("0.10 0.20 0.30 1/1 1\n")).summary == "0.10 0.20 0.30"
    assert h.read_load(ok("", 1, "cat: /proc/loadavg: No such file or directory")).state == h.UNAVAILABLE


DEBIAN_MEMINFO = """MemTotal:        4012345 kB
MemFree:          212000 kB
MemAvailable:    2006172 kB
Buffers:           50000 kB
Cached:          1500000 kB
SwapTotal:       1048572 kB
SwapFree:         524286 kB
"""


def test_memory():
    s = h.read_memory(ok(DEBIAN_MEMINFO))
    assert s.summary == "1.9 GiB available of 3.8 GiB (50%)" and s.level == h.GOOD
    assert s.lines == (h.Line("swap: 512 MiB used of 1024 MiB"),)
    low = DEBIAN_MEMINFO.replace("2006172", "180000")
    assert h.read_memory(ok(low)).level == h.BAD
    old = "\n".join(l for l in DEBIAN_MEMINFO.split("\n") if not l.startswith("MemAvailable"))
    assert "available" in h.read_memory(ok(old)).summary  # kernels without MemAvailable
    assert h.read_memory(ok("nothing here")).state == h.FAILED


DF = """Filesystem     1024-blocks     Used Available Capacity Mounted on
/dev/sda1         41152736 37000000   2063120      95% /
/dev/sdb1        103081248 10000000  87822136      11% /srv/data files
/dev/mapper/rhel-home 20961280 18900000 2061280     91% /home
"""


def test_disks_and_their_levels():
    s = h.read_disks(ok(DF))
    assert s.summary == "3 file systems" and s.level == h.BAD
    assert [l.level for l in s.lines] == [h.BAD, h.GOOD, h.WARN]
    assert s.lines[1].text == "/srv/data files: 11% used, 83.8 GiB free of 98.3 GiB"


def test_disks_some_unreadable_still_shows_the_others():
    s = h.read_disks(ok(DF, 1, "df: /run/user/1000/doc: Permission denied\n"))
    assert s.state == h.OK and s.summary.endswith("some could not be read")


def test_failed_units():
    out = ("nginx.service loaded failed failed A high performance web server\n"
           "certbot.timer  loaded failed failed Run certbot twice daily\n")
    s = h.read_units(ok(out))
    assert s.summary == "2 failed" and [l.text for l in s.lines] == ["nginx.service", "certbot.timer"]
    assert s.level == h.BAD
    assert h.read_units(ok("")).summary == "none"
    no_systemd = ok("", 1, "System has not been booted with systemd as init system (PID 1). Can't operate.\n")
    assert h.read_units(no_systemd).state == h.UNAVAILABLE


def test_journal_debian_and_rhel_7_header():
    debian = "2026-12-24T10:00:01+0000 web kernel: EXT4-fs error (device sda1)\n"
    s = h.read_journal(ok(debian))
    assert s.summary == "1 shown" and s.level == h.WARN
    rhel7 = "-- Logs begin at Mon 2026-12-01 00:00:00 UTC, end at Thu 2026-12-24 12:00:00 UTC. --\n" + debian
    assert h.read_journal(ok(rhel7)).summary == "1 shown"
    assert h.read_journal(ok("-- No entries --\n")).summary == "none"


def test_journal_without_the_group_is_not_permitted():
    hint = ("Hint: You are currently not seeing messages from other users and the system.\n"
            "      Users in groups 'adm', 'systemd-journal' can see all messages.\n")
    s = h.read_journal(ok("2026-12-24T10:00:01+0000 web app[1]: mine\n", 0, hint))
    assert s.state == h.DENIED and s.level == h.GOOD


def test_containers_and_their_levels():
    out = ("web\tUp 3 days (healthy)\tnginx:1.27\n"
           "db\tUp 2 hours (unhealthy)\tpostgres:16\n"
           "job\tExited (1) 5 minutes ago\talpine\n"
           "once\tExited (0) 2 days ago\talpine\n")
    s = h.read_containers(ok(out), "docker")
    assert s.summary == "docker: 2 of 4 running" and s.level == h.BAD
    assert [l.level for l in s.lines] == [h.GOOD, h.BAD, h.WARN, h.GOOD]
    assert h.read_containers(ok(""), "podman").summary == "podman: none"


def test_docker_not_permitted_or_not_running():
    denied = ok("", 1, "permission denied while trying to connect to the Docker daemon socket at "
                       "unix:///var/run/docker.sock\n")
    assert h.read_containers(denied, "docker").state == h.DENIED
    down = ok("", 1, "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon "
                     "running?\n")
    assert h.read_containers(down, "docker").state == h.UNAVAILABLE


def test_podman_is_tried_when_docker_is_missing():
    asked = []

    async def run(argv, timeout):
        asked.append(argv[2])
        if argv[2] == "podman":
            return ok("app\tUp 1 hour\tquay.io/app:1\n")
        return missing(argv[2])

    sections = asyncio.run(h.look(run, host(), NOW))
    assert sections[5].summary == "podman: 1 of 1 running"
    assert asked.index("docker") < asked.index("podman")


def test_certificates_good_soon_expired_and_unread():
    web = host('tls = [443, "mail.example.com:993", "old.example.com:443", "gone.example.com:443"]')
    found = [ok("notAfter=Mar  1 12:00:00 2027 GMT\nsubject=CN = web.example.com\n"),
             ok("notAfter=Jan  4 12:00:00 2027 GMT\n"),
             ok("notAfter=Dec 20 00:00:00 2026 GMT\n"),
             ok("", 1, "unable to load certificate\n")]
    s = h.read_certificates(list(zip(web.tls, found)), NOW)
    assert [l.text for l in s.lines] == ["443: ends on 2027-03-01, in 67 days",
                                         "mail.example.com:993: ends on 2027-01-04, in 11 days",
                                         "old.example.com:443: expired on 2026-12-20",
                                         "gone.example.com:443: no certificate read"]
    assert [l.level for l in s.lines] == [h.GOOD, h.WARN, h.BAD, h.WARN]
    assert s.summary == "4 looked at, 3 to see" and s.level == h.BAD


def test_server_text_is_cleaned_and_cut():
    nasty = "web\tUp 1 hour\t" + "\x1b]52;c;aGk=\x07" + "x" * 400 + "\n"
    line = h.read_containers(ok(nasty), "docker").lines[0].text
    assert "\x1b" not in line and "\x07" not in line and len(line) == h.MAX_WIDTH
    many = "".join(f"u{n}.service loaded failed failed x\n" for n in range(60))
    s = h.read_units(ok(many))
    assert len(s.lines) == h.MAX_LINES + 1 and s.lines[-1].text == "and 10 more"


def test_states_from_the_transport():
    assert h._state(h.Output(None, timed_out=True)) == h.TIMEOUT
    assert h._state(h.Output(None, failure="The connection was lost.")) == h.FAILED
    assert h._state(h.Output(126)) == h.DENIED
    assert h._state(h.Output(127)) == h.UNAVAILABLE
    assert h._state(h.Output(2)) == h.FAILED
    s = h.read_memory(h.Output(None, failure="The connection was lost."))
    assert s.text == "could not be read: The connection was lost." and s.level == h.WARN


# ---------------------------------------------------------------------------------------------- the transport
async def commands(process):
    """Answers a few commands, as the server's shell would get them."""
    argv = shlex.split(process.command or "")
    if argv[:2] == ["env", "LC_ALL=C"] and argv[2:] in (["cat", "/proc/loadavg"], list(h.LOAD)):
        process.stdout.write(b"0.10 0.20 0.30 1/2 3\n")
        process.exit(0)
    elif argv == ["flood"]:
        process.stdout.write(b"x" * 100_000)
        process.exit(0)
    elif argv == ["sleep"]:
        await asyncio.sleep(30)
    elif argv == ["cut"]:  # halfway: some output, then the connection is gone
        process.stdout.write(b"half")
        await asyncio.sleep(0.2)
        process.channel.get_connection().abort()
    elif argv == ["it's; quoted"]:
        process.stdout.write(b"quoted\n")
        process.exit(0)
    else:
        process.stderr.write(f"sh: {argv[0]}: not found\n".encode())
        process.exit(127)


def serve(check):
    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=Server,
                                       process_factory=commands, encoding=None)
        port = server.sockets[0].getsockname()[1]
        try:
            connection = await ssh.open_connection("127.0.0.1", port, "ops", HOST.public_data, [USER_KEY], 10)
            try:
                await asyncio.wait_for(check(connection), 30)
            finally:
                await ssh.close_connection(connection)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(go())


def test_run_gives_status_and_output_and_quotes_once():
    async def check(connection):
        ran = await ssh.run(connection, ["env", "LC_ALL=C", "cat", "/proc/loadavg"], 10)
        assert (ran.status, ran.stdout, ran.timed_out, ran.cut) == (0, b"0.10 0.20 0.30 1/2 3\n", False, False)
        assert ran.started and not ran.unknown
        assert (await ssh.run(connection, ["it's; quoted"], 10)).stdout == b"quoted\n"
        gone = await ssh.run(connection, ["nothing"], 10)
        assert gone.status == 127 and h._state(gone) == h.UNAVAILABLE
    serve(check)


def test_run_cuts_long_output_and_stops_in_time():
    async def check(connection):
        ran = await ssh.run(connection, ["flood"], 10, limit=1000)
        assert ran.cut and len(ran.stdout) == 1000 and ran.failure is None
        slow = await ssh.run(connection, ["sleep"], 0.5)
        assert slow.timed_out and h._state(slow) == h.TIMEOUT and slow.unknown  # it may still run there
        again = await ssh.run(connection, ["env", "LC_ALL=C", "cat", "/proc/loadavg"], 10)
        assert again.status == 0  # the connection is still good
    serve(check)


def test_open_connection_refuses_another_host_key():
    other = asyncssh.generate_private_key("ssh-ed25519")

    async def go():
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[HOST], server_factory=Server,
                                       process_factory=commands, encoding=None)
        port = server.sockets[0].getsockname()[1]
        try:
            with pytest.raises(ssh.NotConnected, match="another host key"):
                await ssh.open_connection("127.0.0.1", port, "ops", other.public_data, [USER_KEY], 10)
        finally:
            server.close()
            await server.wait_closed()
    asyncio.run(go())


def test_the_whole_look_through_ssh():
    async def check(connection):
        async def run(argv, timeout):
            return await ssh.run(connection, argv, timeout)
        sections = await h.look(run, host(), NOW)
        assert sections[0].summary == "0.10 0.20 0.30"
        assert all(s.state == h.UNAVAILABLE for s in sections[1:6])
    serve(check)


def test_a_command_cut_halfway_is_unknown_never_a_failure_or_a_success():
    async def check(connection):
        ran = await ssh.run(connection, ["cut"], 10)
        assert ran.started and ran.status is None and ran.unknown and ran.failure == "The connection was lost."
        assert not ssh.Ran(None, failure="The server refused to run a command.").unknown  # never started
        assert not ssh.Ran(1, started=True).unknown
    serve(check)
