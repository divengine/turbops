# Install

Roadmap step S5. Turbops comes as one executable for Linux and one for Windows, each in an archive with the
license texts. No Python needed. Inside each archive, `INSTALL.txt` says the same as this page, shorter.

## Where to get it

From a [GitHub release](https://github.com/divengine/turbops/releases):

| File | For |
|---|---|
| `turbops-VERSION-linux-x86_64.tar.gz` | Linux, 64-bit, glibc 2.35 or later (Ubuntu 22.04, Debian 12, Fedora 36 and later) |
| `turbops-VERSION-windows-x86_64.zip` | Windows 10 or 11, 64-bit |

Other computers (ARM, 32-bit) have no executable yet: install [from source](#from-source).

Each release has one `SHA256SUMS` file for all its files: `sha256sum -c --ignore-missing SHA256SUMS` on Linux;
in PowerShell, `Get-FileHash FILE` and compare it with its line. The build workflow (Actions, build) also keeps
the archives of each build as artifacts for 14 days, each with a `.sha256` file beside it.

## Linux

```bash
tar xzf turbops-*-linux-x86_64.tar.gz
cd turbops-*-linux-x86_64
./turbops --check     # "ok" when everything it needs is there
./turbops
./turbops --web       # the same desktop in a browser on this machine (docs/web.md)
```

To run it from anywhere, copy `turbops` to `~/.local/bin`.

## Windows

Unzip the archive, open Windows Terminal (PowerShell) in its folder, then:

```powershell
.\turbops.exe --check
.\turbops.exe
```

The executable is not signed, so Windows may warn the first time ("More info", "Run anyway"). Use Windows
Terminal; the old console window draws lines and colours poorly.

## The first start

Each start unpacks the program to a temporary folder, which takes a second or two. Turbops's own folder is
created on the first start ([desktop.md](desktop.md)): `~/.config/turbops` on Linux, `%APPDATA%\turbops` on
Windows, or `turbops --home FOLDER`. Your servers go in `hosts.toml` there.

Logging in: the SSH agent (on Linux `ssh-agent`; on Windows the OpenSSH Authentication Agent service) or a
key file; a locked key file's passphrase is asked each time and never kept. A password is asked each time too,
and never saved. A server behind jump hosts is reached through them, each hop checked and logged in to from
here. `keyring:` reads the password or the key's passphrase from the system keyring
([inventory.md](inventory.md)). Pageant is not
supported: AsyncSSH reaches it only through pywin32, which the Windows executable does not carry.

## From source

With Python 3.11 or later:

```bash
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install "turbops @ git+https://github.com/divengine/turbops"
turbops
```

## Updating and removing

Turbops keeps everything of yours in its own folder (servers, trusted host keys, their record, settings),
never next to the executable. So:

- **Updating:** download the new archive, check it against `SHA256SUMS`, and put its executable where the old
  one was (for example `~/.local/bin/turbops`). The folder stays and the new version reads it. Keep the old
  executable under another name if you want a way back.
- **Removing:** delete the executable. Then, only if you want your servers and trusted keys gone too, delete
  Turbops's folder (`~/.config/turbops` on Linux, `%APPDATA%\turbops` on Windows, or the one you gave to
  `--home`). `~/.ssh` is never touched, so nothing is left to clean there.
- **From source:** `pip install --upgrade "turbops @ git+https://github.com/divengine/turbops"` and
  `pip uninstall turbops`, in the same environment; the folder works the same way.

## How the executables are made

`packaging/build.py`, run by `.github/workflows/build.yml` on Ubuntu 22.04 and on Windows, with Python 3.12:

1. PyInstaller makes one file, `turbops` or `turbops.exe`.
2. The file runs `turbops --check`: the desktop, SSH, the console, the web server and its hosted mode load
   (with TurboFrame's login hook, so the sign-in runs none of Turbops's code), and the emulator runs once. The
   build stops if it does not say "ok".
3. The archive gets the executable, `LICENSE.txt`, `INSTALL.txt`, `SOURCE.txt` (the commit it was built
   from) and `licenses/`: each package inside with its own license files, Python's license, and the parts
   built into a package (the Rust parts of pyavt and cryptography, and of pywinpty on Windows, from their SBOMs) with the standard texts
   of their licenses (`packaging/license-texts`, SPDX license list 3.27.0). A license without a text stops
   the build ([third-party.md](third-party.md)).

The workflow runs by hand (Actions, build, Run workflow) and on pull requests that change the packaging.
It never publishes: a release is the owner's decision ([releases/README.md](../releases/README.md)).
