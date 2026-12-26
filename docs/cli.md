# Command line

Roadmap steps C4 and C7. Besides opening the desktop, `turbops` answers a few questions about your servers and
its audit record from the command line, as text for people or as JSON for scripts. Nothing here changes a file,
trusts a key, or opens a shell.

```text
turbops [--home FOLDER] --web [ADDRESS] [--res SIZE]
turbops --web-config FILE [--web ADDRESS] [--res SIZE]
turbops web COMMAND ...
turbops [--home FOLDER] hosts list [--json]
turbops [--home FOLDER] hosts show ID [--json]
turbops [--home FOLDER] hosts check ID [--json]
turbops [--home FOLDER] audit list [--host ID] [--operation OP] [--result RESULT] [--since DATE] [--limit N | --all] [--json]
```

`--home` may also come after the command. Without it, Turbops's usual folder is used ([desktop.md](desktop.md)).
These commands never create the folder or the inventory.

| Command | Does | Network |
|---|---|---|
| `hosts list` | Every host in the inventory, resolved (profiles applied), sorted by id | none |
| `hosts show ID` | One host, resolved, with the jump hosts it is reached through | none |
| `hosts check ID` | Asks the server for its host key and compares it with known_hosts ([hostkeys.md](hostkeys.md)) | yes |
| `audit list` | The newest audit records, oldest first ([audit.md](audit.md)) | none |
| `--web` | The desktop in a browser on this machine, until Ctrl+C ([web.md](web.md)) | loopback only |
| `--web-config FILE` | The desktop in a browser to the accounts of `FILE`, each signing in (the hosted mode) | as `FILE` says |
| `web COMMAND` | TurboFrame's tool for that file: accounts, workspaces, the server | none |

## audit list

The audit record, newest 50 by default, oldest of them first. Filters, all together:

| Option | Keeps |
|---|---|
| `--host ID` | Records of that host, or reached through it as a jump host |
| `--operation OP` | One operation: `host.trust`, `connection.open`, `tunnel.open`, `command.run`, `command.send`, `inventory.edit` |
| `--result RESULT` | `success`, `failure`, `cancelled` or `unknown` (a record never ended) |
| `--since DATE` | Records started on that day (`YYYY-MM-DD`, UTC) or later |
| `--limit N`, `--all` | The newest N that match; every one |

It only reads: it creates no folder and no database, and deletes nothing (the retention is the desktop's,
[audit.md](audit.md), "Retention"). There is no free text in a record to print, only typed values.

## hosts check

The key is asked for as the desktop asks for it, and judged by the same rules: correct, unknown, changed,
revoked, conflict or unsupported. The command never trusts a key: an unknown one is trusted in the desktop, with
Servers > Check host key, after you compare its fingerprint with one you got another way. It never logs in to
the server it checks.

A server behind jump hosts is reached through them ([console.md](console.md), "Jump hosts"). Each jump host's
key must already be trusted, and Turbops logs in to each with its own credential. A locked key file's passphrase,
or a jump host's password, is asked on the terminal, hidden; with no terminal (a script, a pipe), the check stops and says so. As in the
desktop, that login is recorded in the audit record as `connection.open` for `check` ([audit.md](audit.md)).
A jump host's `keyring:` credential is read from the system keyring, as in the desktop.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Done; for `check`, the key is correct |
| 1 | Not done: no inventory, an inventory with problems, no such host, or a check that could not be made |
| 2 | The command is written wrong |
| 3 | `check`: the key is unknown |
| 4 | `check`: the key is blocked (changed, revoked, conflict or unsupported) |

## JSON

With `--json`, the command prints one JSON document on standard output, errors included. Each document has
`kind` and `version`. Within a version, fields are only added, never renamed, retyped or removed; scripts should
ignore fields they do not know.

### A host

As `hosts list` (each element of `hosts`) and `hosts show` (`host`) print it:

| Field | Type | Meaning |
|---|---|---|
| `id` | string | The host's id |
| `address`, `port`, `user` | string, number, string | Where and as whom Turbops logs in |
| `credential` | string | The credential's reference, as written: `agent:`, `agent:SHA256:...`, `file:PATH`, `password:` or `keyring:SERVICE/NAME`. Never a secret |
| `jump` | string or null | The jump host's id |
| `jumps` | list of strings | Every jump host it is reached through, first first; empty when reached directly |
| `groups` | list of strings | Its groups |
| `profile` | string or null | Its profile |
| `description` | string | Its description, or "" |
| `key` | string or null | With a `keyring:` credential, the key file whose passphrase the keyring holds |
| `sources` | object | For `user`, `port`, `credential`, `jump` and `key`: `host`, `profile:ID` or `built-in` |
| `tunnels` | list of objects | `name`, `side` (`local` or `remote`), `listen_host`, `listen_port`, `to_host`, `to_port`, `keep`, `description` ([tunnels.md](tunnels.md)) |
| `tls` | list of objects | `name` ("" for the server itself) and `port` ([health.md](health.md)) |
| `commands` | list of objects | The saved commands offered for it: `id`, `argv` (a list of strings), `effect`, `timeout`, `description` ([operations.md](operations.md)). The command line lists them and does not run them |

### The documents

| `kind` | From | Fields |
|---|---|---|
| `turbops.hosts` | `hosts list` | `inventory` (`path`, `digest`: the SHA-256 of the file as read), `hosts` |
| `turbops.host` | `hosts show` | `inventory`, `host` |
| `turbops.host.check` | `hosts check` | below |
| `turbops.audit` | `audit list` | `database` (its path), `total` (records in it), `records` (below) |
| `turbops.error` | any, when it is not done | `reason`, `message`, `problems` |

`turbops.host.check`:

| Field | Meaning |
|---|---|
| `inventory`, `host`, `address`, `port`, `jumps` | What was checked, and through which jump hosts |
| `result` | `checked`, or `not_checked` when the key could not be had or judged |
| `state` | When checked: `correct`, `unknown`, `changed`, `revoked`, `conflict` or `unsupported`; else null |
| `fingerprint`, `key_type` | The key the server showed (SHA-256), when checked |
| `other_type` | `changed` because known_hosts holds only keys of other types for it |
| `at` | When not checked: the id of the host where it stopped (a jump host, or the server itself) |
| `reason`, `details` | When not checked: a fixed reason code and its typed details, as in the audit record ([audit.md](audit.md), "Reasons"), such as `unreachable`, `timeout` (`seconds`), `host_key_unknown` (`fingerprint`) for a jump host, `auth_failed` (`method`), `credential_unavailable` (`method`) |
| `message` | A sentence for people. Scripts should use `state` and `reason` |
| `unreadable` | Lines of the known_hosts files that were not used: `file`, `line`, `reason`, never the line's text |

`turbops.audit` `records`: each with the fields of [audit.md](audit.md), "A record": `id`, `started`, `ended`
(null while started), `who`, `operation`, `operation_version`, `effect`, `host`, `port`, `jumps`, `parameters`,
`result` (`unknown` while started), `reason`, `details`, `inventory`, `version`.

`turbops.error` `reason`: `inventory_missing`, `inventory_invalid` (with `problems`, each `where` and `what`,
never the file's text) or `no_such_host`; for `audit list`, `bad_filter` (exit 2) or `audit_unreadable`.

Example:

```text
$ turbops hosts check web --json
{
  "kind": "turbops.host.check",
  "version": 1,
  "host": "web",
  "result": "checked",
  "state": "correct",
  "fingerprint": "SHA256:...",
  ...
}
```
