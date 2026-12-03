# Embedded terminal: results and contract

Prototype of 2026-12-03. The code is in `prototypes/` and is thrown away later.
Linux: run on one computer in a sandbox with no network, and on GitHub's
machines. Windows: only on GitHub's machines.

## Recommendation

Use **pyavt with our own answers** as the first choice, and keep **bittty** as
the second. Both hide behind the same small contract, so changing costs little.
The owner decides; nothing is added to the package yet.

| | pyte 0.8.2 | pyavt 0.1.2 | pyavt + answers | pyghostty 0.1.4 | bittty 0.3.1 |
|---|---|---|---|---|---|
| Alternate screen | No | Yes | Yes | Yes | Yes |
| Curly underline leaves no text | No | Yes | Yes | Yes | Yes |
| Wide text, emoji, 24-bit colour | Yes | Yes | Yes | Yes | Yes |
| Answers the program's questions | Yes | **No** | Yes | Yes | Yes |
| Scrollback in the core | Yes | Yes | Yes | Yes | No, another layer has it |
| vim, tmux, byobu, htop on Linux | Draw; errors in three | Yes | Not run | Yes | Yes |
| vim on Windows | Not run | **Blank** | Yes | No package | Yes |
| cmd, resize, Ctrl+C on Windows | Not run | Yes | Yes | No package | Yes |
| 20 MB, slowest key, Linux | 353 ms with only 1 MB | 6 ms | 6 ms | 22 ms | 70 ms |
| 20 MB, slowest key, Windows | Not run | 6 ms | 1 ms | No package | 28 ms |
| License | LGPL-3.0 | Apache-2.0 | Apache-2.0 | Apache-2.0 and MIT | WTFPL plus a sentence |
| Upkeep | Last release 2023 | One person, 3 releases, last in May 2026 | same | Active; Windows requested in its issue 11 | Active |

Times are the worst seen in the runs; the limit was 200 ms. Speeds change from
machine to machine.

**Why vim was blank with pyavt:** programs ask the terminal where the cursor is
and what it is. pyavt never answers. With our answers added, the same test
passed, so that is the likely cause.

**pyavt's weak points:** a very small project. The part that does the work is
asciinema's `avt`, which is active. **bittty's weak points:** its license is
not a standard one and it pins an old pywinpty (2.0.15); we tested it with
3.1.2. Ask its author to state a standard license before depending on it.

## Origin check, before running anything

Each file's SHA-256 matched PyPI. None had files that run at start-up or paths
that leave the package. pyghostty publishes proof of where it was built; pyavt
and bittty do not.

## The other results

- **SSH on Linux and Windows:** AsyncSSH passed unknown, changed, revoked and
  correct host keys, and the resize. The server was a local test one.
- **How the keys are told apart:** look at the key without trusting it, compare
  it with the stored ones, and only then decide. Nothing is stored by itself.
- **No SSH in the window:** the test window ran with a fake channel.
- **Closing on Windows:** no child process was left.
- **Paste:** marked as a paste; text cannot fake the end mark.

## The contract

```text
 channel (SSH, local, fake)  <--bytes-->  view  <--bytes / screen-->  emulator
 read, write, resize, close               keys, paste, drawing         feed, text, cursor, replies, resize
```

- The view knows neither SSH nor Turbops. The emulator knows neither.
- Output is fed in small slices so that keys are answered in between.
- Closing the view cancels its task and closes the channel, always.
- The program's clipboard writes are ignored unless the user allows them.
- Paste is marked only if the program asked for it. **The prototype always marks it: to fix.**

This is what a TurboFrame component would need (its issue 21). Turbops does not
change TurboFrame.

## Not done yet

- A window connected to a real SSH server, on both systems.
- Mouse, the system clipboard, selecting text, and function or arrow keys.
- Colours and styles drawn on the screen (they are read, but not drawn).
- A long session and many windows at once.
- tmux, byobu and htop in a window on Windows, over SSH.
