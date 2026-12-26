# Architecture

Status: accepted on 2026-12-03, with the conditions in [decisions.md](decisions.md).

## Layers

```text
 TUI (TurboFrame)      CLI
        \              /
         application        runs operations, asks, audits
              |
            core            types and rules, standard library only
              ^
   transports, secrets, storage, plugins   (fill in the core's contracts)
```

Arrows point to the core. The core never imports the others; a test checks it.
Interfaces never talk to SSH directly: they ask the application layer.

## Roles

One package, several ways to run it. Only the first two are in the MVP.

| Role | Does | When |
|---|---|---|
| desktop | The windows | 0.1 |
| CLI | The same operations, for scripts | 0.1 |
| agent | Optional helper on a server | 0.5 |
| controller, gateway | Several nodes | 0.7 |

Direct SSH access never needs the agent.

## Inventory

TOML files. Each host has an id, name, address, port, user, groups, jump host
and the **name** of a credential. A password or private key in the file is an
error, not a warning.

## Operation

Everything Turbops does to a host is an operation:

| Field | Meaning |
|---|---|
| id, version | Stable name, such as `host.check` |
| parameters | Typed, checked before anything runs |
| effect | `read`, `change` or `destroy` |
| capabilities | What it needs, such as `exec` or `sftp` |
| confirm | When to ask, derived from effect and never weaker |
| timeout | Required |
| result | Typed data, with success, failure, cancelled or unknown |

"Unknown" is real: if the connection drops during a change, Turbops does not
say it failed and does not repeat it by itself.

## Transport

`open`, `run`, `shell`, `files`, `close`, and the list of capabilities it has.
Commands are lists of arguments; when a remote shell is needed, one place does
the quoting. Every call can be cancelled and cleans up. First: local and SSH.

## Credentials

A credential is a reference (`agent:`, `file:`, `password:` or `keyring:`), turned into a
secret only while connecting. Its text form never shows the secret. Without a
safe store, Turbops asks each time. It never falls back to a plain file.

## Audit

A local SQLite record: when, who, host, operation, parameters marked safe,
result. No session text, and no secrets.

## Plugins

Python packages that add operations through entry points. They are off until
the user enables them. **A plugin is trusted code:** Python cannot safely
isolate it, so Turbops does not claim to. Plugins describe forms as data and
do not import the TUI.

## Agreed with TurboFrame

Windows, dialogs, settings and processes come from TurboFrame. A generic
terminal widget may belong there too (its issue 21); the
[prototype](terminal.md) shows what it needs. Turbops changes nothing in TurboFrame by itself.

## Done when

- [x] The owner has accepted or changed each decision in [decisions.md](decisions.md).
- [ ] The core's layer test passes on Linux and Windows.
- [ ] Each rule in [security.md](security.md) has a test before its feature ships.
