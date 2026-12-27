# Decisions

The owner reviewed and accepted all thirteen on 2026-12-03, with the conditions below.

| # | Decision | Condition | Status |
|---|---|---|---|
| D1 | Python 3.11+, GPL-3.0-or-later | none | Accepted |
| D2 | The core uses only the standard library | none | Accepted |
| D3 | AsyncSSH for SSH | Must be validated on Windows | Accepted for the first version, subject to the manual test ([results](terminal.md)) |
| D4 | Terminal emulator: pyavt, for now | Compare candidates on Linux and Windows first | Accepted for the first version, behind our own adapter, subject to the manual test ([results](terminal.md)) |
| D5 | Full-screen sessions as an extra mode | Does not replace embedded terminals or close that need | Accepted |
| D6 | TOML inventory, SQLite history | Neither one holds secrets | Accepted |
| D7 | Strict host keys | Unknown and changed are different cases. The first trust is explicit, after the fingerprint is checked through another channel. A changed key stops | Accepted |
| D8 | SSH agent first, never plain files for secrets | keyring stays optional: since C5 (2026-12-25) the keyring library is a dependency, used only by `keyring:` credentials, and Turbops never writes to the keyring | Accepted |
| D9 | Plugins are trusted code, off by default | Never described as a sandbox | Accepted |
| D10 | Remote agent in 0.5 | Only after its own security review | Accepted |
| D11 | TurboFrame pinned by commit | The commit of a published version, with its tag recorded. Since 2026-12-27 v0.8.2, `a6d01203cbeb17f2b9957a08aef5848ed39f4216` (the focused console first, [speed.md](speed.md)), with its `console`, `web` and `hosted` extras, is a dependency of the package (before: v0.7.0 from 2026-12-24, `1757c0159c6849edb04da1849cc9de8596f2e881`; v0.6.1 from 2026-12-23, `8dd23de08d521151d953e63fb2688e7d2ccfdf59`; v0.5.3 from 2026-12-21, `d05cba11e72ecc43b9055d7541b666fe56e56a14`; v0.5.1 from 2026-12-11, `f512d87f57efa531f584106db060caa74f1caf6f`; v0.4.0 from 2026-12-08, `9ecacde26ad9640877e3e4fcbeaa3eb69cd24c98`; v0.2.1 as the `tui` extra). Since C9 (2026-12-26) its `web` and `hosted` extras too, for `turbops --web` and `--web-config` ([web.md](web.md)) | Accepted |
| D12 | GitHub only, not PyPI | No release without useful features | Accepted |
| D13 | Linux and Windows required, macOS by hand | none | Accepted |

## Why, and what else was considered

| # | Reason | Other option |
|---|---|---|
| D1 | Same as TurboFrame and its applications | none |
| D2 | Works without a screen; easy to test | Pydantic |
| D3 | Async, active, compatible license, tested on Linux | Paramiko |
| D4 | pyte failed; the others were not measured | Patch pyte |
| D5 | Useful even if no emulator is good enough yet | Wait |
| D6 | People can edit one; the other can be searched | SQLite for both |
| D7 | The basis of SSH trust | Accept the first key silently |
| D8 | Fewer secrets to keep | Our own encrypted file |
| D9 | Python cannot isolate them | Claim a sandbox |
| D10 | The biggest attack surface | Start with it |
| D11 | The PyPI name is another project | A version range |
| D12 | The PyPI name is taken | Another package name |
| D13 | Same as the other projects | All three required |

## The embedded terminal

It is designed apart from SSH: it takes bytes in, and gives bytes, size changes
and a screen out. It may later become a TurboFrame component. That need is
coordinated in TurboFrame's issue 21; Turbops does not change TurboFrame.
