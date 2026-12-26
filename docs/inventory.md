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
| | `user`, `port`, `credential`, `jump`, `key` | As in a profile, for this host only |
| | `tunnels` | Ports forwarded through its connection, `[[hosts.ID.tunnels]]` (below) |
| | `tls` | TLS services whose certificates the health panel looks at (below) |
| `[profiles.ID]` | `user` | The remote user |
| | `port` | 1 to 65535 |
| | `credential` | Where the key is (below) |
| | `jump` | A host id to connect through, or `""` for none |
| | `key` | With a `keyring:` credential only: the key file whose passphrase the keyring holds |
| | `description` | Free text |
| `[groups.ID]` | `profile` | A profile id |
| | `description` | Free text |
| `[commands.ID]` | `argv` | Required. The command as a list of words (below) |
| | `effect` | Required. `"read"`, `"change"` or `"destroy"` |
| | `hosts`, `groups` | The servers it is offered for, by host id and by group id; at least one server |
| | `timeout` | Seconds it has to end, 1 to 3600; 60 when not set |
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

A credential says where the key or password is, never what it is:

| Value | Meaning |
|---|---|
| `agent:` | Any key in the SSH agent (the default) |
| `agent:SHA256:...` | One key in the agent, by its fingerprint, as `ssh-add -l` shows it: `SHA256:` and 43 characters |
| `file:PATH` | A private key file. If it has a passphrase, Turbops asks for it |
| `password:` | The server's password, asked when connecting, never saved. Nothing may follow the colon |
| `keyring:SERVICE/NAME` | A secret in the system's keyring: the server's password, or with `key = PATH` that key file's passphrase |

The inventory only checks how a credential is written. Nothing asks the agent,
opens the file or reads the keyring until a connection is made.

### The system keyring

Turbops reads the keyring, never writes it: you store the secret yourself, under a service and a name of your
choice, and write them in the inventory. On Linux the keyring is the Secret Service (GNOME Keyring, KWallet);
on Windows, the Credential Manager. With the `keyring` command (from the Python package of that name), or your
system's own tool:

```text
keyring set turbops lab-root        # asks the secret, hidden
```

```toml
[hosts.lab]
address = "192.168.1.20"
user = "root"
credential = "keyring:turbops/lab-root"     # the password

[hosts.app]
address = "app.example.test"
user = "deploy"
credential = "keyring:turbops/deploy-key"
key = "~/.ssh/deploy_ed25519"               # the keyring holds this key file's passphrase
```

The name is everything after the first `/`. The secret is read when connecting (the keyring may ask you to
unlock it first, within 60 seconds), used for that one login and dropped. When there is no keyring, it is
locked, or it holds nothing under that name, the connection is refused, saying which. No message or record ever
holds the secret.

## Tunnels

A host can declare ports forwarded through its SSH connection, as `ssh -L` and `ssh -R` do. They are declared
here, one `[[hosts.ID.tunnels]]` table each, and only on hosts:

```toml
version = 1

[hosts.db1]
address = "db1.example.test"
user = "ops"

[[hosts.db1.tunnels]]
name = "postgres"
listen = 15432                 # on this machine, loopback only: 127.0.0.1:15432
to = "localhost:5432"          # as db1 sees it

[[hosts.db1.tunnels]]
name = "odoo"
listen = "127.0.0.1:18069"
to = "10.0.0.7:8069"           # a machine db1 reaches
keep = true

[[hosts.db1.tunnels]]
name = "preview"
side = "remote"                # db1 listens, this machine answers
listen = 8080                  # on db1, loopback only
to = "localhost:3000"          # as this machine sees it
description = "the server reaches this machine's port 3000"
```

| Key | Meaning |
|---|---|
| `name` | Required. An id, unique among the host's tunnels |
| `side` | `local` (the default, `ssh -L`): this machine listens, and each connection goes on from the server. `remote` (`ssh -R`): the server listens, and each connection comes back to this machine |
| `listen` | Required. A port, or `ADDRESS:PORT` with an IP address or `localhost` (`[ADDRESS]:PORT` for IPv6). A port alone listens on loopback only: `127.0.0.1` here, `localhost` on the server |
| `to` | Required. `HOST:PORT`, with a host name or an IP address, as the other side sees it |
| `keep` | `true`: the tunnel stays open after the console that opened it closes, until it is closed or Turbops exits. The default is `false` |
| `description` | Free text |

A host has at most 16 tunnels, and two of them cannot listen at the same place on the same side. Listening on an
address other than loopback (`0.0.0.0`, `[::]`, a network address) lets other machines connect: Turbops asks
before opening such a tunnel. The inventory only checks how a tunnel is written; nothing listens or connects
until a tunnel is opened.

When they open and close, the Tunnels window and their record: [tunnels.md](tunnels.md).

## Certificates to look at

`tls` lists the TLS services whose certificates the [health panel](health.md) looks at, from the server
itself:

```toml
[hosts.web1]
address = "web1.example.test"
user = "ops"
tls = [443, "mail.example.test:993"]
```

A port alone is the server's own: it is asked on `localhost`, with the host's address as the name, so a server
with several sites answers for that one. `HOST:PORT` (`[ADDRESS]:PORT` for IPv6) is asked as the server reaches
it, with that name. A host lists at most 16, each once.

## Saved commands

`[commands.ID]` declares a command that Servers > Saved commands offers for some servers, and runs apart after the
question its effect asks for ([operations.md](operations.md)):

```toml
[commands.restart-nginx]
argv = ["systemctl", "restart", "nginx"]
effect = "change"
groups = ["web"]
timeout = 30
description = "Restart nginx"

[commands.disk-usage]
argv = ["df", "-h", "/srv/my data"]
effect = "read"
hosts = ["web1", "db1"]
```

- **A list of words, not a line.** `argv = ["df", "-h", "/srv/my data"]` runs `df -h '/srv/my data'`: each
  word is quoted for the server's shell once, by Turbops, so spaces, quotes, `$` and `;` stay in their word. A
  word cannot hold a line break or another control character. At most 64 words, each at most 4096 characters.
  For a pipe or a redirection, run a shell on purpose: `argv = ["sh", "-c", "journalctl -p err | tail -n 50"]`.
- **The effect is yours to declare.** `read` runs without a question, `change` asks Yes or No, `destroy` asks
  you to type the server's id. Turbops cannot tell what a command does: declare the strongest effect it has.
- **Servers.** Those named in `hosts`, then the members of the groups named in `groups`. A command that ends up
  for no server is an error. When the server dialog renames a host, the commands that name it follow it; when
  it removes one, they drop it.
- **No secrets.** A saved command's words are in the file in plain text: never a password or a token in them.
  The usual secret check applies to the table's keys and to private keys in its values, and cannot see a
  password written as a word ([below](#what-the-secret-check-can-and-cannot-do)). The words are never
  recorded in the audit record, which keeps only the command's id.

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
- **Comments are not kept.** The file is written in one plain layout: the version, then profiles, groups,
  hosts and saved commands. Values, groups, profiles, jump hosts and the order of hosts are kept.
- **Inherited values stay inherited.** A user, port or credential a host takes from its profile or the built-in
  value is not written on the host unless you change it in the dialog.
- The dialog edits name, address, port, user, authentication (the SSH agent, or a key file's path) and
  description. Groups, profiles, jump hosts and tunnels are edited in the file, and kept when the dialog saves
  the host: a host's tunnels are written after it, as `[[hosts.ID.tunnels]]`.
