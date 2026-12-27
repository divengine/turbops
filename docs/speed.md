# Speed under load

Roadmap step C10, issue [#11](https://github.com/divengine/turbops/issues/11). The limit: a key shows within
200 ms with 8 busy windows.

## How it is measured

`bench/keys.py` measures it; its docstring has the details. The `bench` workflow runs it on GitHub's machines (4
processors), started by hand (Actions > bench > Run workflow). It can also measure a TurboFrame branch instead
of the pinned one.

- **The desktop.** Turbops's own desktop runs headless, with 8 server consoles. Each console's server never stops
  writing coloured log lines, and keeps the channel's read-ahead full (TurboFrame's `MAX_AHEAD`), as `yes` behind
  SSH would.
- **The keys.** A key is typed every 50 ms in a console that has the focus. With `--into busy`, it is typed in one
  of the 8, whose server echoes it after what it had already written. With `--into quiet`, it is typed in one more
  console, whose server writes nothing but the echo.
- **The time.** A key's time runs from the key event until its console is drawn after the echo went through the
  emulator. It is split in four parts: input (until its bytes are written), backlog (until the echo is read),
  emulator, and drawing.
- **The runs.** Each case runs 10 times, 10 seconds each, each run in a process of its own: in one process, each
  run slowed the next. The load is busy processes, 4 per processor.

## Results, 2026-12-27

Middle and worst key, with 8 busy consoles. "0.7.0" is the TurboFrame Turbops pinned before. "#149" is TurboFrame's
pull request 149, released in TurboFrame 0.8.2, which Turbops pins since 2026-12-27. In it, the focused console's output goes first and it feeds a 10 ms slice before it yields. The
others wait 50 ms between two pieces while it feeds, and a channel reads ahead 256 KiB instead of 1 MiB.

| Case | TurboFrame 0.7.0 | TurboFrame #149 |
|---|---|---|
| Linux, typing into a busy console | 2030 ms, 2257 ms | 31 ms, 203 ms |
| Windows, typing into a busy console | 1965 ms, 3028 ms | 78 ms, 538 ms |
| Linux, typing into a quiet console | 23 ms, 46 ms | 16 ms, 208 ms (one key; the other runs' worst was under 30 ms) |
| Windows, typing into a quiet console | 40 ms, 307 ms | 17 ms, 225 ms |
| Windows, 16 busy processes, busy console | over 5 s (an earlier run, all runs in one process) | 1246 ms, 2319 ms |
| Windows, 16 busy processes, quiet console | not measured | 666 ms, 1705 ms |

Linux with 16 busy processes was not measured to the end: a key that never shows waits 5 s, and the job ran out of
time.

**What it was.** With 0.7.0 almost all the time was the backlog. The echo waited behind the 1 MiB each console had
read ahead, and the 8 consoles shared the emulator's time, so the focused one was no faster than the others. The
key itself, the emulator's work on the echo, and the drawing were small. The numbers in issue 11 from the demo (18
to 78 ms on GitHub) timed only the key until it was written.

**Where it stands.** With TurboFrame #149, Linux is at the limit: 200 ms with 8 busy consoles. Windows is not:
538 ms, with the drawing and the backlog in its worst key. Under heavy load neither is near it, since every part
slows down. Turbops has it since it pins TurboFrame 0.8.2 (2026-12-27).
