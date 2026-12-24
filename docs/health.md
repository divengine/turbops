# Health panel

A server's state at a glance, read over SSH with standard commands and nothing installed on it. It only reads:
nothing on the server changes, nothing runs with sudo, and actions such as restarting a service come later, each
with a question and a record.

Status: the reading is done (step T3 in the [roadmap](roadmap.md)); the window that shows it is the next step
(T4).

## What it reads

| Section | Command | Shown |
|---|---|---|
| Load | `cat /proc/loadavg`, then `nproc` | The 1, 5 and 15 minute load, and the CPUs |
| Memory | `cat /proc/meminfo` | Memory available of the total, and swap used |
| Disks | `df -P -k`, without tmpfs, devtmpfs, squashfs, overlay and efivarfs | Each file system: used, free, size |
| Failed units | `systemctl list-units --state=failed --no-legend --plain --no-pager` | The systemd units that failed |
| Errors in the journal | `journalctl -b -p err -n 20 --no-pager -o short-iso` | The last 20 errors since the server started |
| Containers | `docker ps -a --format ...`, or `podman` when there is no docker | Each container, its status and image |
| Certificates | `openssl s_client` and `openssl x509 -enddate`, on the server | When each certificate the inventory lists ends |

Every command runs as `env LC_ALL=C ...`, so what it prints does not depend on the server's language. They are
the same on every server: nothing from the user goes into them but the certificates' targets, which the
inventory checked, passed as arguments. They run without a terminal and with no input, a few at a time, each
within 15 seconds; at most 256 KiB of what each prints is read.

The server's login shell gets the command line, quoted for a POSIX shell (sh, bash, dash, zsh, ksh). Tested on
what Debian/Ubuntu and RHEL print.

## When a command cannot answer

| Shown | When |
|---|---|
| not available | The server lacks the command (`systemctl` without systemd, no docker and no podman, no openssl) |
| not permitted | The user may not run it or see it all: the journal without the `adm` or `systemd-journal` group, docker without the `docker` group |
| could not be read | It failed in another way, or printed something unexpected; with its exit status |
| no answer in time | It did not end within 15 seconds |
| nothing declared | Certificates, when the host lists no `tls` |

"Not available" and "not permitted" are not errors: the rest of the panel is read all the same. Rootless podman
lists only the user's own containers.

## What needs a look

| Section | Worth a look | Needs attention |
|---|---|---|
| Load | The last minute's load above the number of CPUs | |
| Memory | Less than 10% available | Less than 5% |
| Disks | 90% used | 95% |
| Failed units | | Any |
| Errors in the journal | Any | |
| Containers | Exited with a status other than 0 | Unhealthy, or restarting |
| Certificates | Ending within 21 days, or not read | Expired |

## Certificates

The inventory lists the TLS services to look at, with `tls` on each host
([inventory.md](inventory.md#certificates-to-look-at)). openssl asks for them from the server itself: a port
alone on `localhost`, with the host's address as the name; `HOST:PORT` as the server reaches it, with that name.
Turbops does not read certificate files, which usually need root.

## What is kept

Nothing. What the commands print is shown and then dropped: it is not written to a file, a log or the audit
record. Reading is allowed once connected ([security.md](security.md)), so the panel adds no audit record.
Text from the server is cleaned before it is shown: no control or direction characters, at most 300 characters a
line and 50 lines a section.
