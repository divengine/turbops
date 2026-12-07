# Roadmap to 0.1.0

Accepted on 2026-12-07. Twenty-two small pull requests in two stages. A step
starts only when the one before it is reviewed. Scope stays as in [mvp.md](mvp.md).

**Every step:** tests on Linux and Windows in GitHub Actions, including
end-to-end tests where needed. The core imports only the standard library, never
TurboFrame or AsyncSSH. No secret in files, logs or errors. Security rules get their
tests in the step that adds them ([security.md](security.md), [audit.md](audit.md)).

## Stage A: the core, without TurboFrame

| Step | What | Needs |
|---|---|---|
| A1 | Inventory: hosts, groups, profiles ([inventory.md](inventory.md)) | |
| A2 | Configuration, folders for each system, SQLite with a schema version and the `audit` table | |
| A3 | Operations and results: effect, confirmation, timeout, the "unknown" result | |
| A4 | Command line: list and show hosts, with JSON | A1 |
| A5 | Credentials: agent, key file, keyring (optional); passphrase asked, never kept | A1 |
| A6 | Host keys: unknown, changed, revoked, conflicting; explicit trust, recorded before it is saved | A2, A3 |
| A7 | SSH transport (AsyncSSH, outside the core): connect, run, timeout, cancel; the agent on Windows | A3, A5, A6 |
| A8 | Jump hosts: the final host's key is checked too; no agent forwarding | A7 |
| A9 | Connections: keep, close all, typed errors, a cut halfway is "unknown" | A7 |
| A10 | Command line: check a host, with JSON | A4, A9 |
| A11 | Saved commands: defined as argument lists with an effect, previewed | A1, A3 |
| A12 | Audit: all operations, `audit list --json`, retention, leak test | A2, A10 |

Host keys (A6): a changed, revoked or conflicting key blocks the connection. A
`known_hosts` line Turbops cannot read is reported, never skipped silently.
`~/.ssh/known_hosts` is read but never written; new trust goes in Turbops's own file.

## Stage B: with TurboFrame 0.4.0

Starts when TurboFrame 0.4.0 is published.

| Step | What | Needs |
|---|---|---|
| B1 | TurboFrame 0.4.0, pinned by commit | its release |
| B2 | The SSH channel follows TurboFrame's channel contract | B1, A9 |
| B3 | Desktop: the host list, the host key questions | B1, A6, A10 |
| B4 | Several SSH consoles in windows | B2, B3 |
| B5 | Local console, from TurboFrame | B1 |
| B6 | Saved commands in a session: preview, confirm, record | B4, A11, A12 |
| B7 | Web mode: SSH and local consoles off unless turned on | B4 |
| B8 | Speed under load | B4 |
| B9 | Packaging, clean installation, license texts, wiki | B1 to B8 |
| B10 | Acceptance by a person on Linux and Windows, native and web; release only when authorized | all |

The prototype in `prototypes/` stays until what replaces it passes its acceptance.

## Decided

- `~/.ssh/config` is not read in 0.1. Hosts come from the inventory.
- AsyncSSH is a dependency of the package, but not of the core.
- The command line does not run saved commands in 0.1, and does not edit the inventory except to trust a host key.
