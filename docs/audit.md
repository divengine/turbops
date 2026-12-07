# Audit: design

Status: design. Records are kept in SQLite from step A12 of the [roadmap](roadmap.md).
Each earlier step already gives the fields its records will need.

## What a record is

One line per operation that touches a host or its trust:

| Field | Example |
|---|---|
| when | UTC time it started, and how long it took |
| who | The local user name |
| what | Operation id and version, such as `host.check` 1 |
| effect | `read`, `change` or `destroy` |
| where | Host id, address, port, and the jump chain by id |
| parameters | Only the ones the operation marks as safe |
| result | `success`, `failure`, `cancelled` or `unknown`, and a short reason |
| inventory | SHA-256 of the inventory file used |
| version | The Turbops version |

## What is never recorded

Secrets, passphrases, key contents, session text, command output, environment
variables, and parameters that are not marked safe. A parameter that is not marked safe is
kept as `<hidden>`. Free text is cut to 200 characters.

## Rules

- **Allow-list:** an operation names the parameters that may be recorded. Anything else is hidden.
- **No secret can reach it:** credentials are references, and their text form never holds a secret.
  The inventory refuses secrets (A1).
- **Fail closed for changes:** if the record cannot be written, a `change` or `destroy`
  operation does not start. A `read` one goes on with a warning.
- **Local and private:** the file is readable by its user only.
- **Not tamper-proof:** the user can edit or delete it. It is a record, not evidence.
- **Retention:** set in the configuration (A2).

## Which step records what

| Step | Records |
|---|---|
| A1 inventory | Nothing yet. Gives the inventory's SHA-256 and host ids |
| A3 operations | The result type, effect and the list of parameters marked safe |
| A6 host keys | `host.trust`: host, fingerprint, by whom |
| A9 connections | Opened, closed, lost, and with which jump chain |
| A10 check | `host.check` |
| A12 storage | Writes all of the above; `audit list --json` |
| B6 saved commands | `command.send`: the saved command's id, never the session |

## Tests

From A12: a known fake secret goes through every step that records, and is
searched for in the database file and in the logs. It must not be found.
