# Inventory

One TOML file lists your hosts, their groups and shared settings (profiles).
It must hold **no secret**. Turbops refuses the secrets it can recognise; the limits are below.

## Example

```toml
version = 1

[profiles.default]
user = "admin"

[profiles.office]
user = "ops"
credential = "file:~/.ssh/office_ed25519"
jump = "bastion"

[groups.web]
description = "Public web servers"

[groups.office]
profile = "office"

[hosts.bastion]
address = "198.51.100.5"
jump = ""                      # direct, even though the office profile has a jump

[hosts.web1]
address = "web1.example.org"
groups = ["web"]

[hosts.files]
address = "2001:db8::10"
port = 2222
groups = ["office"]
```

Here `web1` connects as `admin` with the SSH agent. `files` connects as `ops`
with a key file, through `bastion`.

## Settings

| Table | Key | Meaning |
|---|---|---|
| top | `version` | Required. The whole number `1` (not `1.0`, `"1"` or `true`) |
| `[hosts.ID]` | `address` | Required. A host name or an IP address, without user or port |
| | `groups` | List of group ids |
| | `profile` | A profile id |
| | `description` | Free text |
| | `user`, `port`, `credential`, `jump` | As in a profile, for this host only |
| `[profiles.ID]` | `user` | The remote user |
| | `port` | 1 to 65535 |
| | `credential` | Where the key is (below) |
| | `jump` | A host id to connect through, or `""` for none |
| | `description` | Free text |
| `[groups.ID]` | `profile` | A profile id |
| | `description` | Free text |

Ids use `a-z`, `0-9`, `.`, `_` and `-`, start with a letter or digit, and have at most 64 characters.
Any other key is an error, so that a typo is not ignored.

## Which value applies

For `user`, `port`, `credential` and `jump`, the first of these that sets it wins:

1. The host's own value.
2. Its profile, chosen as follows:
   - the host's own `profile`, if it has one;
   - otherwise the profile named by its groups. If they name different profiles, that is an error: set `profile` on the host;
   - otherwise the profile called `default`, if there is one.
3. Built-in values: port 22, credential `agent:`, no jump.

There is no built-in user. A host without one is an error.

Profiles do not inherit from other profiles, and groups only name a profile.
`jump = ""` means "no jump", even if the profile has one.

Jump hosts are checked **after** this, on the values that apply: the host must
exist, must not be the host itself, and following the jumps must not loop or go
through more than 8 hosts.

## Credentials

A credential says where the key is, never what it is:

| Value | Meaning |
|---|---|
| `agent:` | Any key in the SSH agent (the default) |
| `agent:SHA256:...` | One key in the agent, by its fingerprint, as `ssh-add -l` shows it: `SHA256:` and 43 characters |
| `file:PATH` | A private key file. If it has a passphrase, Turbops asks for it |
| `keyring:SERVICE/NAME` | A secret in the system's keyring |

The inventory only checks how a credential is written. Nothing asks the agent,
opens the file or reads the keyring until a connection is made.

## Errors

All problems are reported together, each with where it is:
`hosts.web1.port: must be a whole number from 1 to 65535`.

Messages repeat only **setting names Turbops knows** and **ids that passed their check**.
Anything else is not repeated:

- An unknown or badly written key is shown by its position in its table, counted
  from 1: `hosts.web1.#3` is the third key of `web1`.
- A reference to a group, profile or host that does not exist is not repeated.
- Values are never repeated.
- Broken TOML gives only a line and a column. The parser's own message is not
  used, and its error, which holds the whole text, is never kept or chained.
- Control characters in the file name are shown as `?`.

## What the secret check can and cannot do

It refuses:

- keys whose name contains `password`, `passwd`, `passphrase`, `secret`, `token`
  or `private_key`, ignoring case, `-` and `_`;
- any text that contains `PRIVATE KEY` or `-----BEGIN`.

It **cannot** recognise a secret written as an ordinary value, such as a password
in `description`, a token in `user`, or a secret used as a host id. Those are
loaded like any other text and appear wherever that value is used. Ids appear in
messages. So do not put secrets in this file.

The inventory, once loaded, cannot be changed: its tables are read-only copies.
Its SHA-256 is that of the bytes that were read, so a record can say which file was used.

## Saved by Turbops

The desktop's server dialog adds, edits and removes hosts (roadmap step S2). It changes only the file it read:

- **Checked whole before it is written.** The result must pass every rule above; if not, nothing is written and
  the dialog says what is wrong, by place and setting.
- **Never over a change made meanwhile.** If the file changed since Turbops read it, nothing is written: reload
  and try again.
- **Written at once.** A new file next to it replaces it; the previous one is kept as `hosts.toml.bak`.
- **Comments are not kept.** The file is written in one plain layout: the version, then profiles, groups and
  hosts. Values, groups, profiles, jump hosts and the order of hosts are kept.
- **Inherited values stay inherited.** A user, port or credential a host takes from its profile or the built-in
  value is not written on the host unless you change it in the dialog.
- The dialog edits name, address, port, user, authentication (the SSH agent, or a key file's path) and
  description. Groups, profiles and jump hosts are edited in the file.
