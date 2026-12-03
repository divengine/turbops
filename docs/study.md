# Technical study

Facts checked on 2026-12-03, from PyPI and GitHub, or measured as described
below. "Not measured" means nobody has run it for this study.

Later results for the terminal and Windows are in [terminal.md](terminal.md).

## Answer in short

| Need | Recommendation | Sure? |
|---|---|---|
| SSH and SFTP | AsyncSSH | Yes, tested locally |
| Terminal emulator | None chosen. Compare candidates in the prototype | No: the main risk |
| Local terminal | `pty` on Linux, pywinpty on Windows | Windows not measured |
| Secrets | SSH agent first, then the system's store through keyring | Keyring not measured |
| Windows and dialogs | TurboFrame 0.2.1 | Yes, used by two applications |
| Inventory | TOML files | Proposed |
| Job history and audit | SQLite, from the standard library | Proposed |

## Existing tools

From general knowledge of these products, not from a hands-on comparison.

| Tool | Good idea to learn from | Why it is not enough |
|---|---|---|
| MobaXterm | Terminal and files side by side | Windows only, closed source |
| WinSCP | Clear transfer queue and conflict questions | Files only, Windows only |
| Termius | Host groups | Closed source, account-based service |
| Tabby | Terminal profiles | Graphical desktop application |
| WindTerm | Many sessions at once | Graphical; last repository push 2025-03-11 |
| XPipe | Uses the tools you already have | Graphical desktop application |
| Cockpit | Clear server pages | A web service installed on each server |
| Ansible | Operations that can be repeated | Automation, not an interactive desktop |

The gap: none of them is a keyboard-first desktop inside a terminal that needs
nothing installed on the server.

## SSH

| Option | Version, date | License | For | Against |
|---|---|---|---|---|
| **AsyncSSH** | 2.24.2, 2026-11-27 | EPL-2.0 or GPL-2.0-or-later | Async like Textual, SFTP, active | Reads only part of OpenSSH's settings |
| Paramiko | 5.1.0, 2026-10-18 | LGPL-2.1 | Very widely used | Needs threads; 1217 open items |
| ssh2-python | 1.2.0.post1, 2025-10-12 | LGPL-2.1-only | Native speed | Native wheels; less active |
| OpenSSH program | system | BSD style | Reads all your SSH settings | Output must be parsed; needs ConPTY on Windows |

AsyncSSH can be used under GPL-2.0-or-later, which fits GPL-3.0-or-later.

**Measured on Linux with a local test server:** an unknown host key was refused,
a changed one was refused, the right one was accepted, the window resize
arrived, and no task was left after closing.

**Found:** "unknown" and "changed" raise the same error, `HostKeyNotVerifiable`.
Turbops must check the stored keys itself to tell them apart, because one asks
the user and the other must stop.

## Terminal emulator

| Option | Version, date | License | State |
|---|---|---|---|
| pyte | 0.8.2, 2023-11-12 | LGPL-3.0 | Measured: not acceptable as it is |
| textual-terminal | 0.3.0, 2023-01-29 | LGPL-3.0-or-later | Not measured; old |
| bittty | 0.3.1, 2026-10-27 | Not stated on PyPI | Not measured; pins pywinpty 2.0.15 |
| pyavt | 0.1.2, 2026-05-05 | Apache-2.0 | Not measured; Linux and Windows wheels |
| pyghostty | 0.1.4, 2026-10-28 | Apache-2.0 | Not measured; no Windows wheel |
| Attach to the real terminal | no library | none | Not measured; full screen, no window |

**pyte, measured on Linux:**

- Starting real vim and tmux each raised a `TypeError` inside pyte. The text
  still appeared because the test caught the error and went on.
- It has no alternate screen: text meant only for that screen stayed on the main one.
- A curly underline code left the text `3m` on the screen.
- It read 0.72 MB/s of coloured log text at 120 by 40. No target was set
  beforehand, so this is a warning, not a pass or a fail.

So the prototype must compare at least pyavt, bittty (if its license is
clear) and a patched pyte. If none passes, the fallback is to give the whole
screen to the SSH session and come back when it ends.

## Other parts

| Part | Version | License | Use |
|---|---|---|---|
| pywinpty | 3.1.2, 2026-10-28 | MIT | Windows local terminal |
| ptyprocess | 0.7.0, 2020-12-28 | ISC | Not needed: `pty` is in Python |
| keyring | 25.7.0, 2025-11-16 | MIT | Optional secret store |
| psycopg, nats-py, docker | current | LGPL-3.0, Apache-2.0, Apache-2.0 | Later, as optional plugins |

## The name

- GitHub `divengine/turbops` is ours. No other exact match was in the search results.
- **PyPI `turbops` is taken**: version 0.0.0, no files, about another product.
- **PyPI `turboframe` is another project**, also at version 0.2.1. A plain
  `pip install turboframe` installs the wrong one. We pin ours by Git commit.
- npm and crates.io have no `turbops`. `turbops.com` resolves to an address.
- No trademark search was made.

## Limits of this study

No Windows test was run by hand, no real server was used, and only AsyncSSH and
pyte were executed. The terminal prototype has to close those gaps.
