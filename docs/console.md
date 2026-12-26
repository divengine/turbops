# SSH consoles

Roadmap step S4. A server of the inventory opens in a console window on the desktop: TurboFrame's
console (its view, window, emulator and session, since 0.4.0), with the SSH channel and the server management in Turbops.

## Opening a server

Select it in the server list and press Enter (or Servers > Connect). In this order:

1. **Host key.** Turbops asks the server for its key and checks it against `~/.ssh/known_hosts` and its own
   file, as Servers > Check host key does ([hostkeys.md](hostkeys.md)). An unknown key is trusted only if you
   type `yes`; a changed, revoked or conflicting key stops here.
2. **Credential.** `agent:` uses the keys of the running SSH agent (with a fingerprint, only that key). `file:`
   reads the key file; if it is locked, its passphrase is asked, hidden, used to read the key and not kept
   (the line is emptied whether you accept or cancel). The agent has 10 seconds to answer, and is let go if it
   does not or you cancel.
   A wrong passphrase is asked again, three times at most. `password:` asks the server's password, hidden,
   when you connect; it is used for that one login and not kept.
3. **Login.** The connection accepts only the key checked in step 1: if the server shows another one meanwhile,
   it ends before logging in. Logging in and opening the shell with its terminal each have a 15-second limit.
   Only the keys of step 2 are tried, or only the password, by password or keyboard-interactive login. Nothing
   else of your SSH setup is read: no `~/.ssh/config`, no default key files, no agent forwarding. The agent is let go once logged in.
4. **Window.** The window opens only once the shell is open, so a refusal is said in a dialog and leaves no
   empty window; if the window itself cannot be opened, the session is closed and a dialog says so. The
   terminal is `xterm-256color` at the window's size, with 5000 lines of history.

`keyring:` reads the password, or the key file's passphrase, from the system keyring ([inventory.md](inventory.md), "The system keyring").

## Jump hosts

A server with `jump = "ID"` in the inventory ([inventory.md](inventory.md)) is reached through that host, and
through its own jump host if it has one, up to 8 hops. Each hop is a server like any other, done in order from
the first jump host to the server you opened:

1. **Its key**, checked against known_hosts as in step 1 above, under its own address and port: the address
   the jump host before it reaches, not the address of the jump host. An unknown key is shown, and trusted only
   when you type yes; the dialog says which jump host it came through. A changed, revoked or conflicting key
   stops the whole chain. So a hostile jump host cannot pass off another server: the final server's key is
   checked just as if you connected to it directly.
2. **Its own credential**, from its own inventory entry: the agent, a key file and its passphrase, or a
   password.
3. **The login**, through the connection to the hop before (an SSH `direct-tcpip` channel, what `ssh -J` uses).
   The jump host must allow forwarding (`AllowTcpForwarding`); if it does not, or cannot reach the next hop,
   Turbops says so in fixed words.

No agent is forwarded to any hop: the agent or the key file stays on this machine, and every login is signed
from here. Each attempt, through jump hosts or not, is recorded as `connection.open`, with the jump chain
([audit.md](audit.md), "Connections"). Each connection owns the one it goes
through: closing the console, or losing the connection, closes the whole chain, and a refusal at any hop
closes the hops already open. Tunnels and the health panel use the final connection, so they work behind
jump hosts too. Servers > Check host key on a server behind a jump host logs in to the jump hosts first,
checks the server's key through them, and closes them.

Each hop is a separate login, so a server behind two jump hosts asks for up to three passphrases or passwords. A jump
connection is not shared between consoles yet: two consoles behind the same jump host log in to it twice.

## A local console

Servers > Local console (Alt+L) opens a shell on the machine Turbops runs on, with no SSH: TurboFrame's
local console (`ConsoleMixin`, `turboframe.console.local`), mixed into the desktop. Turbops adds only the menu
entry, the key, the title and where the shell starts:

- **The shell**: the user's own, as TurboFrame picks it: `$SHELL` (or `/bin/sh`) on Linux, `%COMSPEC%` (usually
  `cmd.exe`) on Windows; on a pseudo-terminal on Linux, ConPTY on Windows. It runs as the user who runs
  Turbops, with Turbops's environment; `TERM` is `xterm-256color`.
- **Where**: the user's home folder.
- **The title**: `Local: USER@MACHINE`, so a local console is never mistaken for a server's.
- **The executable**: PyInstaller points `LD_LIBRARY_PATH` at its unpacked folder on Linux; the shell gets the
  value it had before (`LD_LIBRARY_PATH_ORIG`), or none, so its programs do not load Turbops's libraries.
- **History**: TurboFrame's 1000 lines (5000 in a server's console).
- **Web mode** ([web.md](web.md)): offered, as the owner decided: a shell on the machine that serves Turbops, as
  the user who started it, for whoever has the browser's session. `"web_consoles": false` in `settings.json`
  turns it off there (no menu entry, no key), and server consoles with it.

It needs no SSH server, no credential and no inventory entry. Local and server consoles can be open together;
the keys, windows, resizing and closing below are the same for both, and Exit counts and closes both.

## In a console

| Key | Does |
|---|---|
| Any key | Goes to the server |
| Ctrl+] | Gives the keyboard back to the desktop (F10, Alt+number, Alt+0) until you click the console |
| Shift+PageUp, Shift+PageDown, the wheel | Scroll the history |
| Shift+drag | Select; the selection is copied when the button is released |

A paste that would press Enter by itself is confirmed first. Several consoles can be open at once, on the same
server or on others; Window > Tile puts them side by side, Window > Cascade staggers them (beside the server
list when it is docked, [desktop.md](desktop.md)), Window > List (Alt+0) finds one by its title, and each
window can be moved and resized; the server is told the new size. Window >
Close, or the window's close box, ends that session. When the shell ends the window stays, saying how it ended
(its status, or that the connection was lost), until you close it. Alt+0 reaches the desktop only while it has
the keyboard: in a console you are typing in, it goes to the program like any other key.

Exit with consoles still open asks first, then closes every session, each within two seconds.

## Reconnecting, and closing every connection

- **Servers > Reconnect (Alt+R)**, on a console whose session ended (the connection was lost, the shell exited,
  or Close all connections ended it): the same server again, in the same window place, size and number. It is a
  new connection like any other: the host key is checked (through the jump hosts, if any), the credential read,
  a passphrase asked when the key file needs one. If it cannot be opened, a dialog says why and the ended console
  stays as it was. On a console still connected it does nothing but say so. The server is taken from the
  inventory as it is now, so an edited address or user applies; one removed from the inventory is not
  reconnected. Like Alt+0, Alt+R reaches the desktop only while it has the keyboard; in an ended console it does.
- **Servers > Close all connections** asks first, naming how many console sessions, tunnels and health windows
  are open, then ends every server console's session (the windows stay, ready for Alt+R), closes every tunnel
  (those with `keep` too) and every health window with its own connection. Local consoles are not connections
  and stay. Each connection's audit record ends as closed ([audit.md](audit.md), "Connections").

A dropped connection is not reconnected by itself: Turbops does not log in again without you asking. SSH
keepalives (every 30 seconds, three unanswered end the connection) tell a dead connection from a quiet one.

## The channel

`turbops.transport.ssh.SshChannel` follows TurboFrame's channel contract (`turboframe.console.channel`):

- `read()` returns at most 64 KiB, and `b""` once the output ended.
- Past 1 MiB the console has not read, the channel stops reading; the SSH window is 1 MiB too, so a server
  that floods the screen waits.
- `write()` never waits; past 1 MiB not sent yet it raises `ChannelFull` and sends nothing of that call.
- A lost connection ends the output and sets `failure` to a fixed text; keepalives every 30 seconds notice a
  dead connection after three missed answers.
- `close()` closes the session and the connection within two seconds, then drops them; it never raises, and
  calling it again waits for the same close. `exit_status` is the shell's status when the server sent one.

Errors shown to you are fixed texts, never the library's or the server's words.
