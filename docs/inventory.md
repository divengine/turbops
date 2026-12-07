# Inventory

One TOML file lists your hosts, their groups and shared settings (profiles).
It holds **no secret**: a password, a passphrase or a private key in it is an error.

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
| top | `version` | Required. Always `1` for now |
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
| `agent:SHA256:...` | One key in the agent, by its fingerprint |
| `file:PATH` | A private key file. If it has a passphrase, Turbops asks for it |
| `keyring:SERVICE/NAME` | A secret in the system's keyring |

The inventory only checks how a credential is written. It is used when connecting.

## Errors

All problems are reported together. Each one names the file and the key, such as
`hosts.web1.port: must be a number from 1 to 65535`.

Messages repeat ids and key names, never other values from the file. That rule
also covers broken TOML: the parser's own error, which holds the whole text, is
never kept or chained.

Refused as secrets: keys whose name contains `password`, `passwd`, `passphrase`,
`secret`, `token` or `private_key`, ignoring case, `-` and `_`. Also any text that contains `PRIVATE KEY` or `-----BEGIN`.
