# Turbops

An extensible terminal-based infrastructure operations workspace.

**Status: early development.** `turbops` opens a desktop with the servers of your
inventory, checks their host keys and opens them in SSH consoles in windows
([console](docs/console.md)). Executables for Linux and Windows:
[install](docs/install.md). The first usable delivery is the first table of the
[roadmap](docs/roadmap.md).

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
- [Desktop](docs/desktop.md): running `turbops`, its folder and its keys.
- [Inventory](docs/inventory.md): the hosts file.
- [Host keys](docs/hostkeys.md): how a server's key is checked and trusted.
- [Audit](docs/audit.md): what is recorded, and what never is.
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
