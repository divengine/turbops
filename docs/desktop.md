# The desktop

`turbops` opens a TurboFrame desktop in the terminal, with the servers of the inventory. You add, edit and
remove servers there (roadmap step S2), check their host keys (S3) and open them in SSH consoles (S4,
[console.md](console.md)).

## Run it

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install "turbops @ git+https://github.com/divengine/turbops"
turbops
```

`turbops --home FOLDER` uses another folder; `turbops --version` says which version is installed; `turbops
--check` checks that the desktop, SSH and the console load, and exits. The executables: [install.md](install.md).

## Its folder

| System | Folder |
|---|---|
| Linux and other POSIX systems | `$XDG_CONFIG_HOME/turbops`, or `~/.config/turbops` |
| Windows | `%APPDATA%\turbops` |
| Any, when set to an absolute path | `TURBOPS_HOME` |

The first start creates the folder, readable only by you on Linux, and `hosts.toml` with `version = 1` and
nothing else. The format is in [inventory.md](inventory.md). A file Turbops cannot accept is reported by place
and setting, never by value, and no server is shown until it is fixed.

`settings.json`, beside it, keeps the colours chosen in Options > Colors (`palette`, the theme, and `colors`,
the colour depth) and the server list's place: `dock` (`left` while Window > Dock list keeps it at the left
edge), `dock_size` (its width there) and `layout` (where it was and its size when it was free, as TurboFrame's
`layout.capture` gives it), and, only if you add it by hand, `audit_days`: how many days the audit record keeps
a record after it ended (365 when not set; [audit.md](audit.md), "Retention"), and `web_consoles`: false turns
the SSH and local consoles off in the web mode ([web.md](web.md)). Nothing else, and never a secret. Turbops writes it, private to you, when you press
OK in Options > Colors and when you exit; a file it cannot read means the default theme and the default place.

## Colours

Options > Colors is TurboFrame's: the desktop takes each theme as you move through the list, OK keeps it for
the next start, Cancel goes back. The colour depth (automatic, true colour, 256 or 16) is for a terminal that
says less than it can, as often over SSH or tmux, and applies from the next start. The server list is a window
in TurboFrame's cyan palette (since TurboFrame 0.5.0): in the default theme black on cyan with a white frame
while active, the selected server cyan on black while the list has the focus. Every theme draws the palette in
its own colours.

Under `NO_COLOR` (since TurboFrame 0.7.0), a desktop with no theme kept starts in phosphor-white, black and
greys; a theme chosen in Options > Colors still wins.

## Keys

| Key | Does |
|---|---|
| F10 | The menu |
| Alt+X | Exit |
| Alt+number, F6 | That window, the next window |
| Alt+0 | Window > List: every window, the one on top first; type to filter, Enter brings it up |
| Enter, in the server list | Connect to the selected server in a new console window |
| Alt+L | A local console: a shell on this machine ([console.md](console.md)) |
| Alt+R | Servers > Reconnect: the active console's server again, in the same window, once its session ended ([console.md](console.md)) |
| Insert, in the server list | Add a server |
| F4, in the server list | Edit the selected server |
| Delete, in the server list | Remove the selected server, after a question |
| Ctrl+], in a console | Give the keyboard back to the desktop |

Servers > Check host key asks the selected server for its key, without logging in, and compares it with
known_hosts: a new key is trusted only when you type `yes` ([hostkeys.md](hostkeys.md)).

Servers > Reload reads the inventory again after you edit it by hand.

Servers > Tunnels lists the open tunnels with their traffic and closes them; a server's tunnels open with its
console ([tunnels.md](tunnels.md)).

Servers > Health opens a window with the server's health, only read: the one selected in the list, or the one
whose console is on top. Refresh reads it again; Every reads it by itself every 30 seconds, minute or 5
minutes ([health.md](health.md)).

Servers > Saved commands lists the saved commands the inventory offers for that server, shows the line each one
runs, and, after the question its effect asks for (none for a read, Yes or No for a change, the server's id typed
for a destroy), runs the chosen one apart in a window of its own, or types it in the server's open console
without pressing Enter ([operations.md](operations.md)).

## The server list's place

Window > Dock list keeps the server list against the left edge, as tall as the desktop, 40 columns wide the
first time; drag its edge to change the width. Window > Tile and Window > Cascade arrange the other windows
beside it, and it stays there when the terminal changes size. Choose it again and the list is free where it
is. Closed while docked, Servers > List opens it docked again.

Turbops keeps the list's place for the next start: docked and how wide, or, free, where it was and its size.
Consoles are not kept: each session ends with Turbops.

## Adding a server

Servers > Add (or Insert) opens the server dialog: a name (`a-z`, `0-9`, `.`, `_`, `-`), the address (a host
name or IP address, without user or port), the port, the user, and how to log in: the SSH agent, a key
file, chosen with Browse, or a password. Only the key file's path is saved, never the key. A key with a
passphrase: the passphrase is asked when you connect and never kept. A password is asked when you connect too,
and never saved: the inventory only says `credential = "password:"`. **Keyring** takes the password from the system keyring,
under the entry SERVICE/NAME you stored it with; with a key file given too, the keyring holds that key's
passphrase ([inventory.md](inventory.md), "The system keyring"). If something is wrong the dialog stays open with what you
typed and says what to fix. How the file is saved: [inventory.md](inventory.md), "Saved by Turbops".

## Web mode

`turbops --web` opens the same desktop in a browser on this machine, at an address with a secret token;
`turbops --web-config FILE` to the accounts of a file, each signing in ([web.md](web.md)). Everything works in it, consoles included, unless `web_consoles` is false in `settings.json`.
