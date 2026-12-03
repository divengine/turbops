# Decisions

All are **proposed** until the owner reviews them.

| # | Decision | Why | Other option |
|---|---|---|---|
| D1 | Python 3.11+, GPL-3.0-or-later | Same as TurboFrame and its applications | none considered |
| D2 | The core uses only the standard library | Works without a screen; easy to test | Pydantic |
| D3 | AsyncSSH for SSH | Async, active, compatible license, tested | Paramiko |
| D4 | No terminal emulator chosen yet | pyte failed; the others are not measured | Choose pyte and patch it |
| D5 | Full-screen session as a fallback | Useful even if D4 fails | Stop the project |
| D6 | TOML inventory, SQLite for history | People can edit one; the other is searched | SQLite for both |
| D7 | Strict host keys; a changed key stops | The basis of SSH trust | Accept the first key silently |
| D8 | Agent first, keyring optional, never plain files | Fewer secrets to keep | An own encrypted file |
| D9 | Plugins are trusted code, off by default | Python cannot isolate them | Claim a sandbox |
| D10 | Agent only in 0.5, after its own review | Biggest attack surface | Start with it |
| D11 | TurboFrame pinned by commit, as the `tui` extra | The PyPI name is another project | Version range |
| D12 | GitHub only, not PyPI | The PyPI name is taken | Another package name |
| D13 | Linux and Windows required, macOS by hand | Same as the other projects | All three |
