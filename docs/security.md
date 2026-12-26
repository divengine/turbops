# Security design

Status: accepted on 2026-12-03, with the conditions in [decisions.md](decisions.md).

**We protect:** keys and passwords, the servers, the user's computer, and the record of what was done.

**We do not protect against:** an attacker who already controls the user's
account, or a plugin the user chose to enable.

## Threats

| Threat | Defence | Test before shipping |
|---|---|---|
| Someone pretends to be the server | Strict host keys; a changed key stops | Unknown, changed, revoked and right key |
| A server sends tricky terminal codes | Clipboard writes off; title cleaned; limits on size | Hostile output samples |
| Pasted text runs at once | Bracketed paste; ask for several lines | Paste with line breaks |
| Text becomes a command | Argument lists; one quoting function | Spaces, quotes, `;`, line breaks |
| A saved command does more than you meant | The exact line shown before it runs; its effect declared in the inventory; a question that follows the effect, the server's id typed to destroy; a change runs only once its record is written; typed in a console, never with Enter | A No, or a wrong id, runs nothing; a change whose record cannot be written does not run; a typed line holds no Enter |
| A secret reaches a log | References only; hidden text form; typed audit fields, no free text | `tests/test_leaks.py`: a known fake secret through every step that records, searched for in the folder, `audit list` and the logs |
| A password is kept, or sent to the wrong server | Asked each time, hidden, held only for that login, never written; sent only after the server showed the checked host key | A server with another key never gets the password; a wrong one is not echoed |
| A secret from the keyring leaks | Read only, never written; read when connecting, used for that login and dropped; a backend's error is named by its type only | A failing backend's message never reaches the screen |
| A tunnel lets other machines through a server | Loopback unless an address is written; a question naming each other one; closed with its console unless `keep`; all closed on exit; recorded | A refused question opens nothing; a closed console leaves no listener |
| A jump host is hostile | Check the final host's key too; no agent forwarding by default | Wrong key behind a right jump host |
| Server to server copy spreads keys | Never copy private keys; copy through the user's computer if needed | No key file is sent |
| The wrong host is changed | Host name in the confirmation; type it to destroy | Confirm on another host is refused |
| A retry repeats a change | The "unknown" result; no automatic retry | Cut the connection halfway |
| Someone else reaches the web mode | `--web`: loopback addresses only; a secret token printed once, exchanged for a cookie; `Host` and `Origin` checked (TurboFrame's web server). `--web-config`: TurboFrame's accounts with Argon2id hashes, a throttle, TLS for a network address. Consoles can be turned off with `web_consoles` ([web.md](web.md)) | A network address is refused; a request without the token is refused; `--web-config` with `--home` is refused |
| One account reaches another's servers or secrets | Each account's own Turbops folder, inventory, known hosts and audit record; the server's SSH agent never reaches a session; an isolation backend, or a server user with nothing else, against reading files by path ([web.md](web.md), "The hosted mode") | The session's folder is the account's; `SSH_AUTH_SOCK` is not passed |
| A bad dependency | Few, pinned; TurboFrame by commit | The package check in CI |

## Permissions

- Reading is allowed once connected. Changing asks. Destroying asks for the host's name.
- Scripts by other people never run by themselves.
- Not root by default. Raising rights is a visible step in each operation.

## Remote agent (0.5, design limits only)

Not root, both sides identify themselves, a list of allowed operations per
identity and resource, revocation, protection against replayed messages, size
and time limits, and an audit. It never offers a free shell. Its protocol needs
its own security review before any code.
