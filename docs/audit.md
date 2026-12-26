# Audit: design

Status: in place (roadmap step C7). The database `turbops.db` in Turbops's folder and its `audit` table hold
every operation: `host.trust`, `tunnel.open` (T2), `connection.open` (C3), `command.run` (C2), `command.send`
(C6) and `inventory.edit` (C7). `turbops audit list` reads them ([cli.md](cli.md)); records older than the
retention are deleted; the leak test runs in CI. See the [roadmap](roadmap.md).

## A record

One per operation that touches a host, its trust, or the inventory. **Every field has a type, and
there is no free text:**

| Field | Type | Example |
|---|---|---|
| id | random 128-bit, hex | `9f2c...` |
| started, ended | UTC time | `2026-12-07T15:04:05Z` |
| who | local user name | `rafa` |
| operation | id and version | `host.trust`, 1 |
| effect | `read`, `change` or `destroy` | `change` |
| host | inventory id, port, and the jump chain as ids | `files`, 2222, `[bastion]` |
| parameters | only the ones the operation declares safe, each with its type | `fingerprint: SHA256:...` |
| result | `success`, `failure`, `cancelled` or `unknown` | `failure` |
| reason | one code from a fixed list, or none | `host_key_changed` |
| details | typed values named by the reason's code: numbers, ids, fingerprints, durations | `{"seconds": 30}` |
| inventory | SHA-256 of the file used | `5d41...` |
| version | Turbops version | `0.1.0` |

### Reasons

A fixed list. Each code names the details it may carry, and every detail has a
type. A new code is a change to this document and its tests.

| Code | Details |
|---|---|
| `host_key_unknown`, `host_key_changed`, `host_key_revoked`, `host_key_conflict`, `host_key_unsupported` | `fingerprint` |
| `known_hosts_unreadable` | `line` (a number) |
| `auth_failed` | `method` (`agent`, `file`, `password` or `keyring`) |
| `unreachable`, `timeout` | `seconds` |
| `cancelled_by_user` | none |
| `connection_lost` | `stage` (`before`, `during` or `after`) |
| `not_confirmed` | none |
| `listen_failed` | none |
| `credential_unavailable` | `method`: no agent, the agent holds no fitting key, the key file cannot be read or unlocked, an empty password, or no keyring, a locked one, or nothing stored in it |
| `forwarding_refused` | none: a jump host did not open the way on to the next hop |
| `session_refused` | none: the server refused to open a shell |
| `no_common_algorithm` | none |
| `command_failed` | `status` (an exit status from 1 to 255) or `signal` (its name, such as `TERM`), or none when the server sent one out of range |
| `command_refused` | none: the server would not run a command at all |
| `input_refused` | none: the console did not take the typed line (its input was full) |
| `inventory_refused` | none: the change would make the inventory invalid, or the file changed since it was read |
| `write_failed` | none: the inventory could not be written |
| `internal` | none |

**Why not free text:** an error message from a server or a library can contain
anything, a secret included. Cutting it short does not make it safe, so such
messages are never recorded. They may be shown to the user once, on the screen, and are then dropped.

## Never recorded

Secrets, passphrases, key contents, session text, command output, environment
variables, error messages from servers or libraries, and parameters not declared safe.

## Rules

- **Allow-list:** an operation declares which parameters may be recorded, and their
  types. Anything else is not recorded, not even as a placeholder.
- **Checked on the way in:** a value that does not fit its type is refused and the
  record says `internal`. The bad value is not stored.
- **Fail closed for changes:** a `change` or `destroy` operation starts only after
  its record is written as started. If that write fails, it does not start.
- **Two steps:** started, then ended with a result. A record still marked started
  when Turbops opens again is shown as `unknown`, never as success.
- **Local and private:** only its user can read the file.
- **Not tamper-proof:** the user can edit or delete it. It is a record, not evidence.

## Retention

A record that ended more than **365 days** ago is deleted when the desktop starts. A record never ended is never
deleted: it reads as `unknown`, and is what an interrupted change leaves behind. The number of days is
`audit_days` in `settings.json` ([desktop.md](desktop.md), "Its folder"), a whole number from 1 to 36500, set by
hand. If the old records cannot be deleted, all are kept and a hint says so. `turbops audit list` never deletes
anything.

## Trust (S3) before the full store

Trusting a host key is the first change Turbops makes, so its record cannot wait for C7:

1. S3 creates the database and its `audit` table, with the fields above.
2. S3 writes the started record, then the `known_hosts` line (atomically), then the result.
   If the first write fails, the key is not trusted.
3. C7 adds the rest: other operations, `audit list --json`, retention, and the leak test below.

## Tunnels (T2)

Opening a tunnel lets other programs reach through a host, so it is a `change` and is recorded before it opens:
`tunnel.open`, version 1, with the host, its port and these parameters, each typed: `name` (the tunnel's id),
`side` (`local` or `remote`), `listen_port` and `to_port` (ports), `loopback` and `keep` (true or false). The
addresses are not recorded. The record stays started while the tunnel is open and ends when it closes:

| How it ends | Result | Reason |
|---|---|---|
| Closed in the Tunnels window, with its console, or on exit | `success` | none |
| Turbops could not listen, or the server refused to | `failure` | `listen_failed` |
| The connection to the host was lost | `failure` | `connection_lost`, stage `during` |
| Another address than loopback, and the question was answered No | `cancelled` | `not_confirmed` |

A tunnel whose started record cannot be written is not opened. A tunnel open when Turbops stopped without
closing it reads as `unknown`.

## Connections (C3)

Every attempt to log in to a server is recorded as `connection.open`, version 1, effect `read`: opening a
connection changes nothing on the server (what is then typed in a console is never recorded). The host, its port
and its jump chain, and two parameters: `purpose` (`console`, `health`, `check` or `command`: `check` for Servers > Check
host key and `turbops hosts check` behind a jump host, [cli.md](cli.md); `command` for a saved command run on a
connection of its own, [operations.md](operations.md)) and `method` (`agent`, `file`, `password` or `keyring`). The record is started before the first server is
asked; because the operation only reads, a connection whose record cannot be written still opens, and a hint
says so. It stays started while the connection is open:

| How it ends | Result | Reason |
|---|---|---|
| Closed by Turbops: the console closed, the health window closed, on exit | `success` | none |
| Lost: the network, the server, or a jump host in between | `failure` | `connection_lost`, stage `during` |
| A host key that blocks, on any hop | `failure` | `host_key_changed`, `host_key_revoked`, `host_key_conflict` or `host_key_unsupported`, with the fingerprint |
| An unknown key not trusted | `cancelled` | `host_key_unknown`, with the fingerprint |
| The passphrase or password dialog cancelled | `cancelled` | `cancelled_by_user` |
| No usable credential | `failure` | `credential_unavailable`, with the method |
| The server refused the key or the password | `failure` | `auth_failed`, with the method |
| No answer in time, or not reached | `failure` | `timeout` with the seconds, or `unreachable` |
| A jump host that does not forward | `failure` | `forwarding_refused` |
| The shell refused, or the connection lost before it opened | `failure` | `session_refused`, or `connection_lost` stage `before` |

A refusal that needs no server (jump hosts not in the inventory) asks no server and records nothing. A connection open when Turbops stopped without closing it reads as `unknown`. Turbops gives the
records of the connections it closes on exit a few seconds to end.

These reasons come from the transport's typed errors (`NotReached`, `NotConnected`): each carries the text shown
once on the screen and, apart, the reason code and its typed details. Only the code and the details are recorded.

**A command cut halfway is unknown.** A command run without a terminal (`transport.ssh.run`, used by the health
panel and, from C2, by operations) whose server accepted it, but whose end was never seen because the connection
was cut or time ran out, is `unknown`: it may have run to the end, or done part of its work. It is never read as
a failure, and never as a success.

## Saved commands (C2)

A saved command run apart ([operations.md](operations.md)) is `command.run`, version 1, with the host, its port and
its jump chain, and one parameter, `command`: the command's id from the inventory. **Its effect is the one the
command declares** (`read`, `change` or `destroy`), so this operation and `command.send` are the only ones whose
effect is given at each start; a start without it, or with another word, is refused. The command's words, its output and its error
output are never recorded.

The record is started after the question its effect asks and after the login, just before the command is sent.
A `change` or a `destroy` whose started record cannot be written does not run; a `read` still runs, with a hint.

| How it ends | Result | Reason |
|---|---|---|
| Exit status 0 | `success` | none |
| Another exit status, or a signal | `failure` | `command_failed`, with `status` or `signal` |
| The server refused to run it | `failure` | `command_refused` |
| No end within its time limit | `unknown` | `timeout`, with the seconds |
| The connection lost while it ran | `unknown` | `connection_lost`, stage `during` |
| The connection failed before the server said it started | `unknown` | `connection_lost`, stage `before` |
| Its window closed, or Turbops exited, while it ran | `unknown` | `cancelled_by_user` |
| Answered No, or the server's id typed wrong | `cancelled` | `not_confirmed` (started and ended at once; nothing ran) |

## A saved command typed in a console (C6)

Typed in the server's open console without Enter ([operations.md](operations.md), "Typing one in the console"):
`command.send`, version 1, with the same host, jumps, effect and `command` parameter as `command.run`. Its
result says whether the line was typed, **never whether it ran**: that is up to your Enter, and what then happens
in the console is never recorded. The record is written after the question and before the line is typed; a
`change` or a `destroy` whose record cannot be written is not typed.

| How it ends | Result | Reason |
|---|---|---|
| Typed in the console | `success` | none |
| The console did not take it | `failure` | `input_refused` |
| Answered No, or the server's id typed wrong | `cancelled` | `not_confirmed` |

## Inventory changes (C7)

The server dialog's add, edit and remove change the inventory: each is `inventory.edit`, version 1, effect
`change`, with the host's id (its new id, when renamed), the SHA-256 of the file before the change, and the
parameters `action` (`add`, `edit` or `remove`) and, when the host was renamed, `previous` (its old id). Never a
value from the file. **A change whose started record cannot be written is not saved.**

| How it ends | Result | Reason |
|---|---|---|
| Saved | `success` | none |
| Refused by the inventory's rules, or the file changed meanwhile | `failure` | `inventory_refused` |
| The file could not be written | `failure` | `write_failed` |

Editing `hosts.toml` by hand is not recorded: Turbops does not see it happen.

## Which step gives what

| Step | Gives |
|---|---|
| A1 inventory | The file's SHA-256 and checked host ids. Nothing is recorded |
| S3 host keys | The database, the `audit` table and `host.trust`, recorded as above |
| C2 operations | `command.run`: result, reason codes, the effect the command declares, its id |
| C3 connections | Opened, closed, lost, with the jump chain |
| C4 check | Nothing new: asking a server for its key logs in nowhere, and the login to a jump host is `connection.open` for `check` |
| C6 saved commands | `command.send`: the saved command's id and effect, typed or not; never the session |
| C7 audit | `inventory.edit`, `audit list --json`, retention, the leak test |

## Tests

From S3: a trust whose record cannot be written does not change `known_hosts`.
From C7 (`tests/test_leaks.py`): a known fake secret goes through every step that records (a password typed and
a keyring's secret, each refused by a server whose words repeat it; a saved command whose words, output and error
output hold it, run apart and typed in a console), and is then searched for in every file of Turbops's folder
but the inventory, in `turbops audit list --json`, in the logs and in what was printed. It must not be found;
the test also checks that it reached the screen, and that its search finds it where it is.
