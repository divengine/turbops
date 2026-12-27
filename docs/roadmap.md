# Roadmap to 0.1.0

Accepted on 2026-12-07; reordered on 2026-12-08, when TurboFrame 0.4.0 came out with its console. The first
goal is now a usable SSH client: download Turbops, add your servers, work on them. The rest of the
[MVP](mvp.md) keeps its place, after that delivery.

Small pull requests, one after another; each is reviewed before it is merged.

**Every step:** unit tests and quick automatic checks of what changed, on Linux and Windows in GitHub Actions.
No heavy end-to-end, browser or benchmark runs, here or in CI: the owner tests the application by hand. The
core imports only the standard library, never TurboFrame or AsyncSSH. No secret in files, logs or errors.
Security rules get their tests in the step that adds them ([security.md](security.md), [audit.md](audit.md)).

## First delivery: a usable SSH client

| Step | What | Needs | Was |
|---|---|---|---|
| A1 | Inventory: hosts, groups, profiles ([inventory.md](inventory.md)). Done | | A1 |
| S1 | TurboFrame 0.4.0, pinned by commit, a dependency of the package. `turbops` opens the desktop. Turbops's folder on each system, a starter inventory, the server list ([desktop.md](desktop.md)) | A1 | B1, part of A2 |
| S2 | Server dialog: add, edit, remove; address, port, user, authentication (agent or key file). Saved to the inventory whole and at once, with no secret | S1 | new |
| S3 | Host keys: unknown, changed, revoked, conflicting; explicit trust, recorded in the `audit` table before the key is saved | S1 | A6, the audit part of A2 |
| S4 | SSH console: the channel follows TurboFrame's contract; agent or key file, a passphrase asked and never kept; a server opens in a console window; several at once; tile, resize, close ([console.md](console.md)) | S2, S3 | A5, A7, B2, B3, B4 |
| S5 | Executables for Linux and Windows with the license texts, a short install guide; published only when the owner authorizes it ([install.md](install.md)) | S4 | part of B9 |
| S6 | The owner's manual acceptance on Linux and Windows ([first-delivery-test.md](first-delivery-test.md)); the prototype goes after it | S5 | part of B10 |

Host keys (S3): a changed, revoked or conflicting key blocks the connection. A `known_hosts` line Turbops cannot
read is reported, never skipped silently. `~/.ssh/known_hosts` is read but never written; new trust goes in
Turbops's own file.

What the first delivery refused: web mode, jump hosts and `keyring:` credentials. Jump hosts came with C1, `keyring:` credentials with C5, the web mode with C9.

## After the first delivery

The rest of 0.1.0, in this order unless the owner changes it.

| Step | What | Was |
|---|---|---|
| C1 | Jump hosts: the final host's key is checked too; no agent forwarding ([console.md](console.md), "Jump hosts"). Done | A8 |
| C2 | Operations and results: effect, confirmation, timeout, the "unknown" result. Saved commands in the inventory, run apart from Servers > Saved commands after the question their effect asks, each as `command.run` in the audit record ([operations.md](operations.md)). Done | A3 |
| C3 | Connections: keep, close all, typed errors, a cut halfway is "unknown". Typed errors, each connection in the audit record, "unknown", Servers > Close all connections and Reconnect (Alt+R) ([audit.md](audit.md), "Connections"; [console.md](console.md)). Done | A9 |
| C4 | Command line: list and show hosts, check a host, with JSON. `turbops hosts list`, `show` and `check`, with `--json` ([cli.md](cli.md)). Done | A4, A10 |
| C5 | Credentials from the keyring (optional). `password:`, asked each time and never saved; `keyring:` for a password or a key file's passphrase ([inventory.md](inventory.md)). Done | part of A5 |
| C6 | Saved commands: argument lists with an effect; previewed, confirmed and recorded in a session. Type in console: typed in the server's open console without Enter, after the question its effect asks, as `command.send` in the audit record ([operations.md](operations.md)). Done | A11, B6 |
| C7 | Audit: all operations, `audit list --json`, retention, leak test. Inventory changes as `inventory.edit`, a change not saved without its record; `turbops audit list` with filters and JSON; 365 days kept unless `audit_days` says otherwise; the leak test in CI ([audit.md](audit.md)). Done | A12 |
| C8 | Local console, from TurboFrame: Servers > Local console, Alt+L ([console.md](console.md)). Done | B5 |
| C9 | Web mode. The owner decided (2026-12-26): everything allowed, the security in getting in; consoles on, `web_consoles` false turns them off. `turbops --web` on loopback with a token; `turbops --web-config` for TurboFrame's accounts, each with a Turbops folder of its own, and `turbops web` for the file ([web.md](web.md)). Done | B7 |
| C10 | Speed under load, measured by hand. Measured with `bench/keys.py` ([speed.md](speed.md)): 2 s for a key typed in one of 8 busy consoles, the echo behind every console's read-ahead; with TurboFrame #149 (the focused console first, 256 KiB read-ahead) 31 ms middle and 203 ms worst on Linux, 78 and 538 ms on Windows | B8 |
| C11 | Packaging and wiki for 0.1.0; acceptance by a person on Linux and Windows, native and web ([acceptance-0.1.0.md](acceptance-0.1.0.md)); release only when authorized | B9, B10 |

The prototype in `prototypes/` stays until what replaces it passes its acceptance.

## Taken ahead by the owner

| Step | What |
|---|---|
| T1 | Tunnels declared per host in the inventory (`ssh -L`, `ssh -R`), checked, kept when a host is saved ([inventory.md](inventory.md)). Done |
| T2 | Tunnels opened through the host's connection; a window with the open ones, their traffic and a way to close each; loopback by default, another address only after a question; a tunnel outlives its console only with `keep`; all closed on exit; each one in the audit record ([tunnels.md](tunnels.md)). Done |
| T3 | The health panel's reading: fixed standard commands run over SSH without a terminal, what they print read for Debian/Ubuntu and RHEL, a missing command "not available" and one not permitted "not permitted", certificates of the TLS services the inventory lists ([health.md](health.md)). Done |
| T4 | The health panel: a window per server, on its console's connection or one of its own, refreshed on demand or at an interval ([health.md](health.md)). Done |

## Decided

- `~/.ssh/config` is not read in 0.1. Hosts come from the inventory.
- AsyncSSH is a dependency of the package, but not of the core.
- The command line does not run saved commands in 0.1, and does not edit the inventory except to trust a host
  key. The desktop's server dialog does edit it (S2).
- No plugin architecture. Reuse goes through separate libraries with explicit dependencies.
