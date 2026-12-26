# Web mode

Roadmap step C9. `turbops --web` opens the same desktop in a browser: the same windows, menus and keys, drawn by
a terminal in the page. It is TurboFrame's web mode (`turboframe.web`); Turbops adds no web code of its own.

```text
turbops [--home FOLDER] --web [ADDRESS] [--res SIZE]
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

The security is in getting in, as the owner decided (2026-12-26):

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

## Not yet

- **Accounts.** TurboFrame's hosted mode (`--web-config`: accounts with a sign-in, TLS for a network address) is
  the next part of C9; `--web-config` is not offered yet.
- **A server reached from other machines.** Only this machine's addresses; for another machine, an SSH tunnel to
  it (`ssh -L 8000:127.0.0.1:8000`) keeps the server on loopback.
