# MVP: version 0.1

**Goal:** open your own servers from one terminal desktop, safely.

## In

1. A list of hosts in groups, kept in a file without secrets.
2. Connect with an SSH agent or a key file; jump hosts.
3. Host keys: ask for a new one, stop on a changed one.
4. Several sessions in windows, with full screen as an extra mode.
5. Copy and paste, and saved commands that are shown before they are sent.
6. A command line to list hosts and check a connection, with JSON output.

## Out

File transfer (0.2), scripts and wizards (0.3), server administration (0.4),
the remote agent (0.5), and databases and messaging (0.6).

## Ready to start when

**Changed on 2026-12-07:** the core and the command line (stage A of the
[roadmap](roadmap.md)) start now. The desktop and the sessions in windows wait
for TurboFrame 0.4.0 and still need the checks below.


The terminal prototype passes these on Linux and Windows:

- vim and tmux start, redraw after a resize and exit cleanly.
- Wide characters, emoji and 24-bit colours are right.
- Ctrl+C reaches the remote program; paste does not run by itself.
- Closing a window leaves no process, task or connection behind.
- Twenty megabytes of output keep the interface answering keys within 200 ms.

If Windows cannot pass, full-screen sessions are an extra mode there while work on
embedded terminals goes on. The owner decides whether 0.1 can ship that way.

## Risks

| Risk | Effect | Answer |
|---|---|---|
| No good terminal emulator | No windowed sessions | Prototype first; full-screen fallback |
| Windows terminal differences | Late surprises | Test Windows in the prototype |
| Scope grows | Nothing useful ships | The "out" list above |
| OpenSSH settings not all supported | Some hosts fail | Say which setting is unsupported, never ignore it |
| A secret leaks in a log | Serious harm | Secrets are references; tests search the logs |
| One maintainer | Slow fixes | Few dependencies |
