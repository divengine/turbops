# Third-party licenses

Checked on 2026-12-03 for what the demo uses. Nothing is copied into this repository.

**Since 2026-12-08** the package itself depends on TurboFrame (0.7.0 since 2026-12-24) with its `console` extra, which brings
pyavt 0.1.2 and, on Windows only, pywinpty (MIT, with compiled Rust parts of its own). The demo keeps
TurboFrame 0.2.1. TurboFrame's own list for a frozen binary is in its docs/third-party.md, "The console in a
frozen binary"; the executables (roadmap step S5) carry those texts. AsyncSSH (`>=2.24.2,<3`) is a dependency
of the package too, used only outside the core, with its `bcrypt` extra (since S4) to read key files locked
with a passphrase.

**Since C9 (2026-12-26)** TurboFrame comes with its `web` extra too, for `turbops --web` ([web.md](web.md)):
aiohttp (Apache-2.0 AND MIT; it carries llhttp, MIT) and what it needs: yarl, multidict, frozenlist, propcache
(Apache-2.0), aiosignal (Apache 2.0), aiohappyeyeballs (PSF-2.0), attrs (MIT) and idna (BSD-3-Clause). The page's
terminal (xterm.js, MIT) is served from TurboFrame's package. With the `hosted` extra, for `--web-config`:
argon2-cffi and argon2-cffi-bindings (MIT; the bindings carry the Argon2 reference code, CC0-1.0 or Apache-2.0),
cffi (MIT-0), pycparser (BSD-3-Clause) and ruamel.yaml (MIT). The executables carry their license files like the
others.

**The executables** (S5, [install.md](install.md)) carry a `licenses` folder made by `packaging/licenses.py`
at build time: every package inside with its own license files, Python's license, PyInstaller's (its
bootloader is in the executable, under GPL-2.0 with the bootloader exception), and the parts listed in the
SBOMs of pyavt (24 Rust parts) and cryptography (41, OpenSSL among them) with the standard texts of their
licenses. bcrypt has Rust parts too but its wheel carries no list of them; they are named here from its
source when issue 13 is closed. The Windows executable also carries pywinpty (since C8, the local console)
with its DLLs; its own license files go in `licenses`, and its wheel lists the 43 parts built into it, which
go in its `components.txt` like the others (checked in the 0.0.3 Windows build). This is a reading of the licenses, not legal advice.

| Package | Version | License | Where it is used |
|---|---|---|---|
| TurboFrame | 0.7.0 (package), 0.2.1 (demo) | GPL-3.0-or-later | windows, console |
| pywinpty | 3.x, Windows only | MIT | TurboFrame's local console (Servers > Local console) |
| Textual | 8.2.8 | MIT | windows |
| textual-vision | 0.0.1 | Apache-2.0 | windows |
| AsyncSSH | 2.24.2 | EPL-2.0 or GPL-2.0-or-later (we use the GPL) | SSH |
| cryptography | 51.0.0 | Apache-2.0 or BSD-3-Clause | SSH |
| bcrypt | 5.1.0 | Apache-2.0 (with compiled Rust parts of its own) | key files locked with a passphrase |
| pyavt | 0.1.2 | Apache-2.0 | the console's emulator, inside TurboFrame |
| aiohttp | 3.14.5 | Apache-2.0 AND MIT | the web mode's server, inside TurboFrame |
| argon2-cffi | 25.1.0 | MIT | the hosted mode's password hashes, inside TurboFrame |
| ruamel.yaml | 0.19.1 | MIT | the hosted mode's file, inside TurboFrame |
| rich 15.0.0, markdown-it-py 4.3.0, mdit-py-plugins 0.7.0, mdurl 0.1.2, linkify-it-py 2.2.0, platformdirs 4.14.9 | | MIT | with Textual |
| Pygments | 2.21.0 | BSD-2-Clause | with Textual |
| typing_extensions | 4.16.0 | PSF-2.0 | with Textual and AsyncSSH |
| cffi | 2.1.1 | MIT-0 | with cryptography |
| pycparser | 3.12 | BSD-3-Clause | with cffi |
| keyring | 25.7.0 (since C5) | MIT | `keyring:` credentials |
| jaraco.classes 3.4.0, jaraco.functools 4.6.0, jaraco.context 6.1.2, more-itertools 11.2.1 | | MIT | with keyring |
| SecretStorage 3.5.0, Linux only | | BSD-3-Clause | with keyring: the Secret Service |
| jeepney 0.9.0, Linux only | | MIT | with SecretStorage: D-Bus |
| pywin32-ctypes, Windows only | 0.2.x | BSD-3-Clause | with keyring: the Credential Manager |
| importlib_metadata, backports.tarfile, Python 3.11 only | | Apache-2.0, MIT | with keyring |

## Inside pyavt

Its package carries a list of 24 Rust parts. All have a license and all fit GPL-3.0-or-later:

| License | Parts |
|---|---|
| Apache-2.0 | avt |
| MIT | darling, darling_core, darling_macro, derive-into, rgb, strsim |
| MIT or Apache-2.0 | fnv, heck, ident_case, libc, once_cell, proc-macro2, the five pyo3 parts, quote, syn, unicode-width |
| Zlib, Apache-2.0 or MIT | bytemuck |
| Apache-2.0 with the LLVM exception | target-lexicon |
| (MIT or Apache-2.0) and Unicode-3.0 | unicode-ident |

Seven were compared with crates.io and agree: avt, unicode-width, rgb, bytemuck,
pyo3, derive-into and unicode-ident. None of those seven was withdrawn. The rest
come from pyavt's own list. Only the Linux package for Python 3.12 was read.

**Before shipping a program with pyavt inside:** pyavt's package carries only its own
license text. We must add the texts of the MIT, Zlib and Unicode parts ourselves.
This is a reading of the licenses, not legal advice.

The Python list is from one Linux installation with Python 3.14. What is left is in issue 13.
