# Embedded terminal: results and contract

Prototype of 2026-12-03. The code is in `prototypes/` and is not part of the package.

## Result

**It works on Linux and Windows.** A terminal in a TurboFrame window ran vim,
tmux, byobu and htop on a real SSH server. One check is still to be done by a person (below).

## How it was tested

- **Linux:** a GitHub machine, with OpenSSH on the same machine.
- **Windows:** a GitHub machine, with OpenSSH on Linux inside it (WSL).
- The servers are temporary, with new keys. No real server or password was used.
- The screen is driven by Textual's test tool. These are automatic tests, not a person at a keyboard.

| What | Linux | Windows |
|---|---|---|
| vim, tmux, byobu, htop: draw, resize, exit | Pass | Pass |
| Arrow and function keys, Ctrl+C | Pass | Pass |
| Mouse in vim; select text and copy | Pass | Pass |
| Paste marked only when the program asks | Pass | Pass |
| Paste that would run by itself asks first | Pass | Pass |
| Colours, styles, wide characters | Pass | Pass |
| 8 windows, 18 MB, slowest key (limit 200 ms) | 66 ms | 47 ms |
| 20 MB over SSH, longest pause (limit 200 ms) | 24 ms | 32 ms |
| 5 windows closed: programs left on the server | 0 | 0 |
| Host keys: unknown, changed, revoked, correct | Pass | Pass |

Times are from one run on GitHub's machines. On a very busy computer with 2
processors, 8 windows took up to 544 ms for a key with an older drawing code.
The present code took 326 ms there: **over the limit of 200 ms**.

## The four parts

```text
 SSH channel  <-bytes->  view (TurboFrame window)  <->  VT adapter  ->  emulator (pyavt)
```

| Part | Knows | Does not know |
|---|---|---|
| Emulator | pyavt | SSH, windows |
| VT adapter | What programs ask; keys, mouse, paste | pyavt, SSH, windows |
| Channel | SSH | pyavt, windows |
| View | TurboFrame | pyavt, SSH |

A test fails if a part imports what it must not know. This is what a reusable
TurboFrame component would need (its issue 21). Turbops does not change TurboFrame.

Rules for the real code:

- The program cannot read or set the user's clipboard.
- Titles and other hidden messages never appear on the screen.
- Output is fed in small pieces, and drawn at most 20 times a second.
- Closing a window always cancels its work and closes its connection.

## pyavt: license and upkeep

- **License:** Apache-2.0, for pyavt and for its engine, asciinema's avt. Compatible with GPL-3.0-or-later.
- **Risk:** one author, no change since 2026-05-05. It uses avt 0.17; avt is at 0.21.
- **Known limits:** it does not answer programs (our adapter does). It does not track the mouse or paste
  mode (our adapter does). Joined emoji can split into several cells.

Plan:

1. Pin pyavt 0.1.2 exactly. Its files must match the SHA-256 in `prototypes/embedded/requirements-pyavt.txt`.
2. Keep it behind the emulator part, so replacing it changes one file.
3. Check it again before each release: security reports, Python versions, avt version.
4. If it stays still, in this order: help update it to a newer avt, keep our own build of it, or use another emulator.
5. bittty is the other candidate only if its author states a standard license.

**Upstream:** our answers belong in our adapter, since neither pyavt nor avt sends
replies. What would help pyavt is moving to avt 0.21, which also tracks paste mode.
We asked its author: [pyavt issue 2](https://github.com/abel1502/pyavt/issues/2). No answer yet.

## To be checked by a person

The demo and the checklist are in [manual-test.md](manual-test.md). No person has done it yet.
The full check waits for the final component inside TurboFrame (issue 8).
The handover is in [terminal-handover.md](terminal-handover.md).

## Earlier comparison

Why the others were not chosen: pyte raises errors with vim, tmux and byobu and
takes 353 ms per key. pyghostty passed on Linux but has no Windows package.
bittty passed most checks, but its license is not standard. pyavt alone left vim
blank on Windows; with our answers it works.
