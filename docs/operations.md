# Operations and saved commands

Status: roadmap steps C2 and C6. Saved commands run apart, without a terminal, or are typed into the server's
open console, from Servers > Saved commands. `audit list` comes with C7. See the [roadmap](roadmap.md).

## An operation

Everything Turbops does on a server that is not a console session is an operation
([architecture.md](architecture.md), "Operation"). Each one declares:

| What | Meaning |
|---|---|
| id, version | Its stable name in the audit record, such as `command.run`, 1 |
| effect | `read`, `change` or `destroy`: what it does to the server |
| confirmation | Follows from the effect, and is never weaker (below) |
| timeout | Seconds it has to end; always there |
| result | `success`, `failure`, `cancelled` or `unknown`, with a reason code from a fixed list ([audit.md](audit.md)) |

### The question each effect asks

| Effect | Before it runs |
|---|---|
| `read` | Nothing: it only reads |
| `change` | Yes or No, naming the command and the server; Enter says No |
| `destroy` | The server's id, typed. Anything else does not run it |

A command answered No, or whose typed id is wrong, does not run, and its record says `cancelled`,
`not_confirmed`.

### Unknown is a real result

A command whose end Turbops did not see is `unknown`: it may have run to the end, or done part of its work.
Turbops never calls it failed or done, and never runs it again by itself. It is unknown when:

- the connection was lost while it ran;
- it did not end within its time limit (it may still be running: Turbops stops waiting, and cannot stop it);
- you closed its window, or exited, while it ran;
- the connection failed, or did not answer in time, before the server said it had started it.

A command the server refused to run (it never started) is a `failure`, `command_refused`. One that ended is
`success` with exit status 0, otherwise `failure`, `command_failed`, with its exit status or the signal that ended
it.

## Saved commands

A saved command is declared in the inventory ([inventory.md](inventory.md), "Saved commands"): a list of words,
never a line for a shell, the effect it has, and the servers it is offered for.

```toml
[commands.restart-nginx]
argv = ["systemctl", "restart", "nginx"]
effect = "change"
groups = ["web"]
timeout = 30
description = "Restart nginx"
```

The words are quoted for the server's shell in one place (`transport.ssh.run`, with Python's `shlex.join`), so a
space, a quote or a `;` in a word stays in that word. What the server runs is shown before it runs, exactly as
its shell gets it: `systemctl restart nginx`.

### Running one apart

Servers > Saved commands lists the commands offered for the server selected in the list, or for the one whose
console is on top. The one under the cursor is shown below the list, with its effect and time limit. **Run**:

1. asks what its effect asks for (above);
2. connects: on the connection of the server's open console, or on one of its own, with its host key checked
   and its credential read as for a console, its jump hosts included. That login is in the audit record as
   `connection.open` for `command`;
3. writes the started record of `command.run`. **If that write fails, a `change` or a `destroy` does not run**;
   a `read` still runs, and a hint says its record could not be written;
4. runs it without a terminal and with no input, in a window of its own, *Run: ID on SERVER*;
5. shows its result and its output, then lets the connection go (its own is closed; a console's stays open).

The output is shown as text: terminal sequences are dropped and any other control character is shown as `?`, so
nothing a server prints can steer the screen. At most 256 KiB of each of the output and the error output are
kept; the rest is read to the end and dropped, so a long output never cuts the command short. The output is
never recorded.

Closing the window while the command runs stops waiting for it: its result is `unknown`, reason
`cancelled_by_user`. Exit and Servers > Close all connections say first how many commands are still running.

### Typing one in the console

**Type in console** types the command in the server's open console (the one on top, if it is that server's) and
**does not press Enter**: you read the line at the prompt, then run it with Enter, change it, or clear it.

1. With no open console for that server, nothing happens and a hint says to open it first.
2. It asks what its effect asks for, as Run does: the line will be run by your Enter, so a change or a destroy is
   confirmed before it is typed.
3. It writes the started record of `command.send`; a `change` or a `destroy` whose record cannot be written is
   not typed.
4. It types the line as a paste (bracketed when the program in the console asked for it), brings the console up
   and gives it the keyboard.

Turbops cannot tell what is in the console at that moment: the shell's prompt, or an editor, a pager or a
command still running. That is why it never presses Enter: whatever the line lands in, nothing runs until you
press it. The record says the line was typed, never whether it ran.

## What is recorded

`command.run` (run apart) and `command.send` (typed in a console), version 1, with the host, its port and its jump
chain, the effect the command declares, and one parameter: `command`, the command's id. **Never its words, its output or its error output.** The details are
typed: `status` (1 to 255), `signal` (its name, such as `TERM`), `seconds`, or `stage`
([audit.md](audit.md), "Saved commands").

## Not yet

- The command line does not run saved commands in 0.1 ([roadmap.md](roadmap.md), "Decided"); `turbops hosts
  show` lists them ([cli.md](cli.md)).
- No arguments are asked when a command runs: a saved command is run as written.
- No command runs on several servers at once.
