# Speed under load

Roadmap step C10, issue [#11](https://github.com/divengine/turbops/issues/11). The limit: a key shows within
200 ms with 8 busy windows.

## How it is measured

`bench/keys.py` (its docstring has the details), run by the `bench` workflow on GitHub's machines (4 processors),
started by hand or by a pull request that changes it. Turbops's own desktop, headless, with 8 server consoles. Each
console's server never stops writing coloured log lines: it keeps the channel's read-ahead full (1 MiB, TurboFrame's
`MAX_AHEAD`), as `yes` behind SSH would. A key is typed in the last console every 50 ms. Its server echoes it at
once, after what it had already written. A key's time runs from the key event until its console is drawn after
the echo went through the emulator. It is split in four parts:

- input: until its bytes are written;
- backlog: until the echo is read, behind what was read ahead;
- emulator;
- drawing.

Each case runs 10 times, 10 seconds each. The load is busy processes, 4 per processor.

## Results, 2026-12-26

| Case | Middle | Worst | Worst split: input, backlog, emulator, drawing |
|---|---|---|---|
| Linux, no load | 1058 ms | 1483 ms | 4, 1449, 1, 31 ms |
| Windows, no load | 1313 ms | 1625 ms | 15, 1582, 2, 140 ms |
| Windows, 16 busy processes | never (over 5 s) | never | |
| Linux, 16 busy processes | not finished: the job ran out of time, the keys taking over 5 s | | |

The limit is not met. Almost all the time is the backlog: the echo waits behind the 1 MiB each console has read
ahead, and the 8 consoles share the emulator's time, so the focused one goes no faster than the others. The key
itself (input), the emulator's work on the echo, and the drawing are small. The numbers in issue 11 from the demo
(18 to 78 ms on GitHub) timed only the key until it was written, which here is 0 to 15 ms.

What would change it is in TurboFrame's console, where it is fixed: giving the focused console's output priority over
the others, or reading less ahead, or both.
