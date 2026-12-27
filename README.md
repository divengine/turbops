# Turbops

An extensible terminal-based infrastructure operations workspace.

**Status: early development.** `turbops` opens a desktop with the servers of your
inventory, checks their host keys and opens them in SSH consoles in windows, next to
local consoles on your own machine ([console](docs/console.md)), natively or in a browser on this machine
([web mode](docs/web.md)). Executables for Linux and Windows:
[install](docs/install.md). The first usable delivery is the first table of the
[roadmap](docs/roadmap.md).

![The server list, consoles on web-01 and db-01, then four windows tiled with htop and Midnight Commander](https://raw.githubusercontent.com/wiki/divengine/turbops/images/tour.gif)

## The wiki

How to use it, with pictures: [the Turbops wiki](https://github.com/divengine/turbops/wiki).

- [Getting Started](https://github.com/divengine/turbops/wiki/Getting-Started): install, add a server, connect.
- [SSH Consoles](https://github.com/divengine/turbops/wiki/SSH-Consoles) and
  [Keyboard Shortcuts](https://github.com/divengine/turbops/wiki/Keyboard-Shortcuts).
- [Server Management](https://github.com/divengine/turbops/wiki/Server-Management),
  [SSH Authentication](https://github.com/divengine/turbops/wiki/SSH-Authentication),
  [Host Key Verification](https://github.com/divengine/turbops/wiki/Host-Key-Verification).
- [Practical Workflows](https://github.com/divengine/turbops/wiki/Practical-Workflows) and
  [Nested Applications](https://github.com/divengine/turbops/wiki/Nested-Applications): Turbops inside Turbops.
- [Troubleshooting](https://github.com/divengine/turbops/wiki/Troubleshooting) and
  [Current Limitations](https://github.com/divengine/turbops/wiki/Current-Limitations).

The wiki's pictures are made from the real program against demo servers by `tools/wiki_shots.py`.

## What it will be

One desktop in the terminal to look after your own servers: SSH sessions in
windows, a list of your machines, files, scripts, services and logs. The same
operations will also work from the command line.

It is part of the Divengine family and uses
[TurboFrame](https://github.com/divengine/turboframe) for its windows.

## Read next

- [Study](docs/study.md): the tools and libraries compared, and what was measured.
- [MVP](docs/mvp.md): what the first version does and does not do.
- [Roadmap](docs/roadmap.md): the steps to 0.1.0.
- [Accepting 0.1.0](docs/acceptance-0.1.0.md): the test by hand on Linux and Windows, native and in the browser.
- [Desktop](docs/desktop.md): running `turbops`, its folder and its keys.
- [Web mode](docs/web.md): `turbops --web` and `--web-config`, the desktop in a browser, and who gets in.
- [Command line](docs/cli.md): `turbops hosts list`, `show` and `check`, and `turbops audit list`, as text or JSON
  for scripts.
- [Inventory](docs/inventory.md): the hosts file.
- [Host keys](docs/hostkeys.md): how a server's key is checked and trusted.
- [Consoles](docs/console.md): a server in a console window, directly or through jump hosts.
- [Tunnels](docs/tunnels.md): ports forwarded through a server, as `ssh -L` and `ssh -R`.
- [Operations](docs/operations.md): saved commands, run apart or typed in a console, the question each effect asks,
  and the "unknown" result.
- [Health panel](docs/health.md): a server's load, memory, disks, failed units, journal errors, containers and
  certificates, read with standard commands.
- [Audit](docs/audit.md): what is recorded, and what never is.
- [Speed](docs/speed.md): how long a key takes to show with busy consoles, measured.
- [Architecture](docs/architecture.md): the parts and their contracts.
- [Security](docs/security.md): threats, defences and limits.
- [Embedded terminal](docs/terminal.md): what the prototype showed.
- [Terminal handover](docs/terminal-handover.md): for building it in TurboFrame.
- [Manual test](docs/manual-test.md): how to run the terminal demo.
- [Third-party licenses](docs/third-party.md).
- [Decisions](docs/decisions.md): each decision, its reason and its status.

## Develop

```bash
git clone https://github.com/divengine/turbops
cd turbops
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest tests acceptance
```

Python 3.11 or later. Linux and Windows are supported; macOS is run only by hand.
See [CONTRIBUTING.md](CONTRIBUTING.md).

Do not run `pip install turbops` or `pip install turboframe`: those PyPI names
belong to other people. Turbops is distributed from GitHub only.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
