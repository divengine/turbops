# Host keys

Roadmap step S3. Turbops connects to a server only when the key it shows is one you trust.

## The files

| File | Turbops |
|---|---|
| `~/.ssh/known_hosts` (Windows: `%USERPROFILE%\.ssh\known_hosts`) | reads it, never writes it |
| `known_hosts` in Turbops's folder ([desktop.md](desktop.md)) | reads it, and adds the keys you trust |

Both are read every time. Turbops's own file is written whole and at once, private to you.

## What Turbops decides

| State | When | Then |
|---|---|---|
| correct | a key trusted for this host and port is the one shown | connect |
| unknown | nothing is known about this host and port | ask; trusted only when you type `yes` |
| changed | the host is known with other keys of that type, or only with keys of other types | blocked |
| revoked | the key shown is in a `@revoked` line, for any host | blocked |
| conflict | the files trust the key shown and another key of the same type for this host | blocked |
| unsupported | a `@cert-authority` line names this host: certificates are not checked yet | blocked |

A revoked key always wins. Turbops asks the server first for a key of a type already trusted for it; a server
that has no longer that type shows another, which is "changed".

Lines are matched as OpenSSH does: names separated by commas, `*` and `?`, `!` to exclude, `[host]:port` for a
port other than 22, and hashed names (`|1|...`). Names are compared without regard to case.

## Lines Turbops cannot read

Such a line is not used, and is reported with its file, its number and a fixed reason, never its text: fewer
than three fields, a key that is not base64 of a public key, a key whose type does not match its type field, an
unknown marker, a hashed name in another form, bytes that are not UTF-8. The report is shown with the host key
question and with a blocked connection.

## Trusting a key

The dialog shows the host, the key's type and its SHA-256 fingerprint. Compare it with one you got another way,
for example `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the server. Only `yes` trusts it; anything
else, or Cancel, saves nothing. Then, in this order ([audit.md](audit.md)):

1. The files are read again; if the key is no longer unknown, nothing is saved.
2. The `host.trust` record is written as started, with the fingerprint and the key type. If it cannot be
   written, the key is not trusted.
3. The line is added to Turbops's own file.
4. The record is closed with its result. If that last write fails the key stays trusted, and the record reads
   as unknown, never as success.

## Not yet

`~/.ssh/config` is not read. Behind a jump host the key is checked the same way, through the jump host's
connection ([console.md](console.md), "Jump hosts").
