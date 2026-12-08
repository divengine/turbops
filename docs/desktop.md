# The desktop

`turbops` opens a TurboFrame desktop in the terminal. Roadmap step S1: for now it shows the servers of the
inventory; the server dialog (S2), host keys (S3) and SSH consoles (S4) follow.

## Run it

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install "turbops @ git+https://github.com/divengine/turbops"
turbops
```

`turbops --home FOLDER` uses another folder; `turbops --version` says which version is installed.

## Its folder

| System | Folder |
|---|---|
| Linux and other POSIX systems | `$XDG_CONFIG_HOME/turbops`, or `~/.config/turbops` |
| Windows | `%APPDATA%\turbops` |
| Any, when set to an absolute path | `TURBOPS_HOME` |

The first start creates the folder, readable only by you on Linux, and `hosts.toml` with `version = 1` and
nothing else. The format is in [inventory.md](inventory.md). A file Turbops cannot accept is reported by place
and setting, never by value, and no server is shown until it is fixed.

## Keys

| Key | Does |
|---|---|
| F10 | The menu |
| Alt+X | Exit |
| Alt+number, F6 | That window, the next window |
| Enter, in the server list | Shows the selected server |

Servers > Reload reads the inventory again after you edit it.

## Web mode

Turbops has no web mode yet. When it comes (roadmap step C9), SSH and local consoles stay off in it unless
turned on.
