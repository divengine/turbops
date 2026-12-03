# Handover: the embedded terminal, for TurboFrame

For whoever builds the final terminal inside TurboFrame (its issue 21).
State: 2026-12-03, Turbops commit `e4c9bae`.

**In short**

- A terminal works in a TurboFrame window, on Linux and Windows. Automatic tests pass.
- It is a prototype. No person has accepted it yet.
- Do not start by copying it all. Two files are good to reuse, one needs changes, and the rest is an example.
- Three open risks: speed on a busy computer, pyavt's upkeep, and missing license texts.

TurboFrame was not changed. Its issue 21 asks for approval before any code.

## 1. Parts

```text
 SSH server <-> channel <-bytes-> view (a window) <-> VT adapter -> emulator (pyavt)
```

All files are in `prototypes/embedded/`.

| File | Lines | Job | Must not import |
|---|---|---|---|
| `emulator.py` | 68 | Turns bytes into a screen. The only file that knows pyavt | Textual, SSH, adapter |
| `vt.py` | 125 | Answers programs; turns keys, mouse and paste into bytes | Textual, SSH, pyavt |
| `view.py` | 227 | Draws, reads keys and mouse | SSH, pyavt |
| `channels.py` | 79 | Carries bytes by SSH; also a fake one for tests | Textual, pyavt |

`test_apart` in `test_parts.py` fails if a file breaks the last column.

**What each part offers**

| Part | Members |
|---|---|
| Channel | `async read() -> bytes` (empty means ended), `write(bytes)`, `resize(cols, rows)`, `async close()` |
| Emulator | `feed(bytes)`, `resize`, `cols`, `rows`, `cursor` (column, row, visible), `app_cursor_keys`, `history()`, `rows_view(back)`, `text(back)` |
| Adapter | `feed(bytes) -> bytes to send back`, `key`, `paste`, `paste_runs`, `mouse`, `wants_mouse`, `modes` |
| View | `Ended` and `Release` messages, `confirm(text)`, `selected_text()` |

## 2. What to reuse

| File | Advice |
|---|---|
| `vt.py`, `emulator.py` | Reuse, with their tests |
| `view.py` | Reuse the idea; change the points in section 6 first |
| `FakeChannel` | Reuse in tests |
| `SshChannel`, `hostkeys.py` | Keep in Turbops. TurboFrame should not depend on SSH |
| `demo.py` | Example only. It uses TurboFrame's private `_menu_bar` and `_focus_when_active` |
| `test_parts.py`, `test_windows.py`, `test_start.py` | Reuse. The tests marked `real` need an SSH server |
| `server.sh` | Reuse: it starts a temporary SSH server |

Both projects are GPL-3.0-or-later, so the code can move between them.

A local terminal (a shell on this computer) **does not exist yet**. It would need a
new channel: PTY on Linux, ConPTY on Windows.

## 3. Rules to keep

1. The program cannot read or set the clipboard (OSC 52 is refused).
2. Titles and other hidden messages never reach the screen.
3. Paste is marked only when the program asks. Otherwise, several lines ask the user first.
4. Output is fed in pieces of 16 KB and drawn at most 20 times a second.
5. Closing a window cancels its task and closes its channel.
6. One key, `Ctrl+]`, belongs to the desktop. The rest go to the program.
7. With Shift, the mouse selects text even if the program uses the mouse.

## 4. Dependencies

| Package | Version | Fixed by | Needed by the component |
|---|---|---|---|
| pyavt (engine avt 0.17.0) | 0.1.2 | SHA-256, `requirements-pyavt.txt` | Yes |
| Textual | 8.2.8 | version | Yes, already in TurboFrame |
| TurboFrame | 0.2.1 | commit `75dbdee3a6cb9efa5f5ff422d3665c4afc50aca2` | It is the host |
| AsyncSSH | 2.24.2 | version | No, only Turbops |

- pyavt is compiled. Its fixed files are for 64-bit Intel or AMD, Python 3.11 to 3.14.
- pyavt has one author and no change since 2026-05-05. A question about avt 0.21 was
  sent: [pyavt issue 2](https://github.com/abel1502/pyavt/issues/2). No answer yet, and no promise was made.
- TurboFrame's issue 21 wants no runtime dependency by default. Make the terminal an optional extra.
- Licenses: [third-party.md](third-party.md). The work left is in issue 13.

## 5. Tests and results

Run them after the install steps in [manual-test.md](manual-test.md):

```bash
cd prototypes/embedded
pip install pytest==9.0.2          # in the same environment; on Windows also pywinpty==3.1.2
python -W ignore -m pytest -v -s
```

For the `real` tests, start `server.sh` and set `TURBOPS_SSH=folder|port|user`.
CI does all of it: `.github/workflows/prototypes.yml`.

Last run, [47163393238](https://github.com/divengine/turbops/actions/runs/47163393238):

| | Linux | Windows |
|---|---|---|
| Tests without a server | Pass, in one run of 52 | 43 pass, 9 skipped |
| Tests with a real SSH server | Pass, in the same run | 8 pass |
| 8 windows, slowest key (limit 200 ms) | 78 ms | 23 ms |
| 20 MB by SSH, longest pause (limit 200 ms) | 104 ms | 54 ms |
| Programs left after closing 5 windows | 0 | 0 |

On Windows, the skipped tests are the 8 with a server, run in a later step, and the
SSH agent test. The server there is Linux inside Windows (WSL 1).

**Times change a lot between runs.** On Linux the slowest key was 66, 18 and 78 ms in
three runs. They are not a benchmark.

**What the tests do not show**

- Most drive the screen with Textual's test tool. One starts the demo in a real PTY or ConPTY, but with no session open.
- Copy is checked up to Textual. The computer's clipboard is not checked.
- No person has tested accents, AltGr, a real mouse, or one hour of use.

## 6. Limits and changes needed

Measured:

| Limit | Where |
|---|---|
| 326 ms for a key with 8 busy windows on a loaded computer, over the limit | issue 11 |
| Joined emoji can take several cells | pyavt |
| A key pressed the instant a TurboFrame dialog opens is lost | seen in the demo's tests; tests must wait for `ready` and focus |

Seen by reading the code, not tested:

| Point | Change |
|---|---|
| `confirm` answers at once, so the demo returns False and pastes later by itself | Make it async |
| Any new output redraws the whole window | Redraw only changed rows |
| Looking at the history copies all its lines (1000 kept by default) | Ask only for the rows shown |
| If a program uses the mouse and the button is released outside the window, it may not be told | Capture the mouse |
| Dragging to select does not scroll | Add it |
| Colours 0 to 15 come from the user's terminal, not the theme | Decide with themes |

Left to decide with TurboFrame:

- Which key opens the menu, and can the user change it?
- Does it work in web mode (TurboFrame issue 67)? It was not tried.
- Which tests become part of TurboFrame's own?

## 7. Pending work

| Issue | What |
|---|---|
| [8](https://github.com/divengine/turbops/issues/8) | Full acceptance by a person, with the final component |
| [10](https://github.com/divengine/turbops/issues/10) | SSH agent on Windows (Turbops) |
| [11](https://github.com/divengine/turbops/issues/11) | Speed on a busy computer |
| [12](https://github.com/divengine/turbops/issues/12) | Clean installation |
| [13](https://github.com/divengine/turbops/issues/13) | License texts |

## 8. Suggested order

1. Wait for TurboFrame's web mode (issue 67) and the approval of issue 21.
2. Agree on the parts of section 1 and the questions of section 6.
3. Bring `vt.py`, `emulator.py` and their tests.
4. Build the view with the changes of section 6. Measure as issue 11 says.
5. Add an independent example, as issue 21 asks.
6. Turbops changes to the component, and a person does the acceptance of issue 8.
