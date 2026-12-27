# Accepting 0.1.0 by hand

Roadmap step C11: a person tests the executables on Linux and on Windows, natively and in the browser, before
0.1.0 is released. This test covers what came after the first delivery; the first delivery's own test
([first-delivery-test.md](first-delivery-test.md)) still holds and is run first. Each system takes about an
hour. Write down what fails, with the step's number. A step that cannot be done counts as failed.

**Test servers only.** Have ready:

- a server reached directly with a key in your SSH agent (here `web`);
- a server reachable only through it (here `inner`), with your key accepted on both;
- a server or account that logs in with a password (here `pw`);
- a password stored in the system keyring: `keyring set turbops lab` on Linux, or the Credential Manager's
  generic credential `turbops/lab` on Windows (here for `pw`).

Use a fresh folder: `turbops --home /tmp/t010` (Windows: `.\turbops.exe --home $env:TEMP\t010`). Close Turbops,
then put this in its `hosts.toml`, with your addresses and users:

```toml
version = 1

[hosts.web]
address = "web.example.test"
user = "deploy"
tls = [443]                                   # leave out if it has no HTTPS

[hosts.inner]
address = "10.0.0.5"
user = "deploy"
jump = "web"

[[hosts.inner.tunnels]]
name = "ssh-back"
listen = 2222
to = "localhost:22"

[hosts.pw]
address = "pw.example.test"
user = "test"
credential = "password:"

[commands.uptime]
argv = ["uptime"]
effect = "read"
hosts = ["web", "inner"]

[commands.touch-mark]
argv = ["touch", "/tmp/turbops-mark"]
effect = "change"
hosts = ["web"]

[commands.remove-mark]
argv = ["rm", "-f", "/tmp/turbops-mark"]
effect = "destroy"
hosts = ["web"]
```

## The executable

1. `turbops --check` says `ok`, with the version, Python, TurboFrame 0.8.2, AsyncSSH and aiohttp.
2. `turbops --version` says `turbops 0.1.0` (a test build says `turbops 0.1.0.dev0`).

## Jump hosts and connections

3. Enter on `inner`: the key of `web` is checked first, then the key of `inner`, each asked once if new. The
   console opens on `inner` (`hostname` says so).
4. Change the line of `inner` in Turbops's `known_hosts` to another key: Enter on `inner` stops, saying the key
   changed. Put it back.
5. `exit` in a console, then Alt+R in the ended window: the same server opens again in the same place.
6. Open two server consoles and a local console (Alt+L). Servers > Close all connections asks first, then ends
   the server sessions; the local console stays.

## Passwords and the keyring

7. Enter on `pw`: the password is asked, hidden. A wrong one fails and says so, without the password. The right
   one connects. Nothing of it is in Turbops's folder (search for it).
8. Change `pw` to `credential = "keyring:turbops/lab"`, Servers > Reload, Enter: it connects without asking.
9. With a name the keyring does not hold (`keyring:turbops/none`): it is refused, saying nothing is stored.

## Tunnels

10. Connecting to `inner` opens its tunnel. Servers > Tunnels lists it with its traffic. `ssh -p 2222
    localhost` from another terminal reaches `inner` through it.
11. Close the console of `inner`: the tunnel closes, and port 2222 no longer answers.

## The health panel

12. Servers > Health on `web`: load, memory, disks, failed units, journal errors, containers and certificates.
    Something missing on the server shows as "not available", not as an error.
13. Refresh, and set an interval: it refreshes by itself. Opened with no console on `web`, it has a connection
    of its own, which ends when its window closes.

## Saved commands

14. Servers > Saved commands on `web` lists `uptime`, `touch-mark` and `remove-mark` with their effects.
15. `uptime` (read) runs at once in a window of its own, and says it succeeded.
16. `touch-mark` (change) asks Yes or No first. No runs nothing. Yes runs it.
17. `remove-mark` (destroy) asks for the server's id. A wrong id runs nothing. `web` runs it.
18. Type in console: with a console on `web` open, the command is typed there after the same question, with no
    Enter. Press Enter yourself.
19. Exit while a command runs: it asks first, and says the command's result will be unknown.

## The audit record and the command line

20. `turbops --home ... audit list`: every step above is there (connections, trust, tunnels, commands, the
    server dialog's changes), with its result. No password appears. `--json`, `--host web` and `--result
    failure` filter as they say.
21. `turbops --home ... hosts list`, `hosts show inner` (with its jump host) and `hosts check web` (exit 0 for a
    known key), each with `--json` too.

## Speed

22. In a console on `web`, run `yes` (Ctrl+C stops it). Open three more consoles running `yes`. Type in the
    first: each key shows at once, or within a fraction of a second. Ctrl+C stops `yes` at once.

## In the browser, on this machine

23. `turbops --home ... --web`: it prints an address with a token. Open it in a browser. The desktop is there,
    with the same servers.
24. Open the address without the token (or in another browser): refused.
25. Steps 3, 7, 10, 12, 15 and 22 in the browser. Copy and paste work. Closing the tab ends its consoles.
26. Add `"web_consoles": false` to `settings.json` and open a new tab: no Local console entry, and Enter on a
    server says the consoles are off. The health panel still opens. Remove the setting.

## In the browser, with accounts

27. Make the file: `turbops web configure w.yaml`, or the small file in [web.md](web.md), "The hosted mode",
    with `turbops web --config w.yaml workspace add ops FOLDER` and `turbops web --config w.yaml user add alice
    --workspace ops` (the password is asked twice). `turbops web config check w.yaml` says it is valid.
28. `turbops --web-config w.yaml`: the browser shows a sign-in. A wrong password is refused. alice's signs in.
29. alice's server list is empty: her own folder is under the file's `state`, not yours. Add `web` there and
    connect with a key file under her folder, or a password. Your SSH agent is not offered to her.
30. `--web-config w.yaml --home /tmp/x` is refused, saying each account has its own folder.

## Afterwards

Report each failed step with its number, the system (Linux or Windows, which terminal, which browser) and what
you saw. When every step passes on both systems, 0.1.0 is accepted, and it is released only when the owner says
so.
