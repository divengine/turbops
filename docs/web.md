# Web mode

Roadmap step C9. Turbops opens the same desktop in a browser: the same windows, menus and keys, drawn by a
terminal in the page. It is TurboFrame's web mode (`turboframe.web`); Turbops adds no web code of its own. Two
ways:

- **`turbops --web`**: for you, on this machine, at an address with a secret token.
- **`turbops --web-config FILE`**: the hosted mode, for the accounts of a file, each signing in and each with a
  Turbops folder of its own ("The hosted mode" below).

```text
turbops [--home FOLDER] --web [ADDRESS] [--res SIZE]
turbops --web-config FILE [--web ADDRESS] [--res SIZE]
turbops web COMMAND ...
```

| Option | Does |
|---|---|
| `--web` | Serves on `127.0.0.1:8000` |
| `--web ADDRESS` | Another address on this machine: `:9090`, `127.0.0.1:9090`, `localhost`, `[::1]:9090` |
| `--res SIZE` | The terminal's size in cells, such as `120x40`, whatever the browser's size; `auto` (the default) follows the browser window |

It prints the address to open, once, and serves until Ctrl+C:

```text
$ turbops --web
Serving Turbops at http://127.0.0.1:8000/?token=...
The address opens once, within 10 minutes; then that browser stays in for 12 hours. Restarting the server gives a new address and shuts every browser out.
Terminal size: the browser's window. Press Ctrl+C to stop.
```

`--web` does not go with `--check` or a command (`hosts`, `audit`): it opens the desktop. A wrong address or size,
or a port in use, ends with a message and exit status 2.

## Who gets in

The security is in getting in, as the owner decided (2026-12-26). With `--web`:

- **This machine only.** Only loopback addresses are served (127.0.0.0/8, `::1`, `localhost`); a network address
  is refused before anything is served.
- **A secret token.** The address holds a token, printed once. It opens once, within 10 minutes; that browser then
  stays in for 12 hours. Without it the server answers 403. A restart gives a new token and shuts every browser
  out. TurboFrame's `turboframe.web.server` describes the rest of what protects the server: the `Host` and
  `Origin` checks, a page that loads nothing from outside, limits on sessions and messages, and no access log,
  so the token is written nowhere but the terminal that started the server.
- **Four tabs at most.** Each tab is a session of its own: Turbops started again, as a process of its own, as the
  user who started the server, with the same folder (`--home`) and the same inventory, audit record and settings.
  Closing the tab ends that Turbops, with its consoles and tunnels, without the question Exit asks; Ctrl+C on the
  server ends them all.

Whoever opens the address has what you have at the desktop: your servers, your SSH agent and key files, and the
consoles below. Do not give the address to anyone you would not give your seat to.

## What works in it

Everything the desktop does, consoles included:

- **Server consoles** and the tunnels that open with them, **local consoles** (a shell on the machine that serves
  Turbops, as the user who started it), the health panel, saved commands run apart or typed in a console, the
  server dialog, host keys and the audit record.
- **Turning the consoles off.** `"web_consoles": false` in `settings.json` ([desktop.md](desktop.md), "Settings")
  turns the SSH and local consoles off in the web mode only: no Local console entry or key, and connecting to a
  server says the consoles are off. The tunnels that open with a console do not open either; the health panel and
  saved commands run apart still work. Each tab reads it when it starts. The native desktop ignores it.

Each tab's operations go in the audit record as at the desktop ([audit.md](audit.md)); nothing in it says
whether they came from a browser.

With `--web`, only this machine's addresses are served; for another machine, an SSH tunnel to it
(`ssh -L 8000:127.0.0.1:8000`) keeps the server on loopback, or use the hosted mode.

## The hosted mode

`turbops --web-config FILE` serves Turbops to the accounts of `FILE`, a YAML file of TurboFrame's hosted mode.
Each tab first shows TurboFrame's sign-in (account and password); Turbops starts only after it. The file's
format and every rule are TurboFrame's (its `docs/multiuser-web.md`); `turbops web` is TurboFrame's own tool for
it, the same as `turboframe web`, carried by Turbops's executables:

```text
turbops web configure FILE                guided creation or change of the file
turbops web config check FILE             checks it as the server would
turbops web user add ID --workspace WS    an account; its password is asked twice, only its hash is written
turbops web user passwd|disable|enable ID
turbops web workspace add ID ROOT
```

A small file, for this machine only:

```yaml
version: 1
server:
  listen: "127.0.0.1:8080"
  public_url: "http://127.0.0.1:8080"
  state: "/srv/turbops-web/state"     # the accounts' folders go here
workspaces:
  - id: ops
    root: "/srv/turbops-web/ops"      # TurboFrame needs one per account; Turbops does not use it
accounts:
  - id: alice
    name: Alice
    password: "$argon2id$..."         # written by turbops web user add, never by hand
    workspaces: [ops]
```

What Turbops adds to TurboFrame's rules:

- **A Turbops folder per account.** Each session's home is the account's own (`STATE/ACCOUNT/home`), so its
  inventory, known hosts, audit record and settings are in `STATE/ACCOUNT/home/.config/turbops`, apart from the
  other accounts' and from yours. `--home` does not go with `--web-config`, and `TURBOPS_HOME` does not reach the
  sessions.
- **No SSH agent of the server's.** A session gets only TurboFrame's allowed environment, so `SSH_AUTH_SOCK` does
  not reach it: an account logs in with key files in its own folder, a password, or the keyring if the session
  can reach one.
- **Server consoles** open (SSH starts no program), unless the account's `settings.json` says
  `"web_consoles": false`. **The local console** is a program: TurboFrame offers it only when the file says
  `programs: allow`, which needs an isolation backend. The server's line "Programs and consoles: disabled" is about
  those, not about server consoles.
- **Isolation.** Without a backend (`execution.isolation: none`, the default), each session runs as the user who
  started the server, so an account could read that user's files, a key file named by its full path among them.
  Run the server as a user of its own, with nothing else in its home, or give the file an isolation backend
  (`bubblewrap` on Linux) with `execution.network: host`, without which SSH cannot reach any server.
- **A network address needs TLS**, the file's own (`server.tls`) or a proxy's on this machine
  (`server.behind_proxy`), as TurboFrame requires.

Each account's operations go in its own audit record. The executables carry TurboFrame's login hook, so the
sign-in runs none of Turbops's code; `turbops --check` says so when the hook is missing.
