# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, tools/wiki_shots.py (rasterise, check_private, settle, until, screen, main),
# itself from divengine/divide; changes: Turbops's app and shots, against demo SSH servers on this machine.
"""Screenshots of the wiki, taken from the real Turbops against demo SSH servers on this machine.

    .venv/bin/python tools/wiki_shots.py --out ../turbops.wiki/images [shot ...]

Each shot drives Turbops with Textual's Pilot, exports an SVG and converts it to PNG with rsvg-convert.

Nothing of the user's is shown or used. The demo lives in a temporary folder: a home of its own (HOME,
XDG_CONFIG_HOME; no SSH agent), an inventory of made-up servers (``*.example.com``), a client key made for the
run, and for each server an AsyncSSH server on 127.0.0.1 with a host key made for the run. Each server gives a
real shell on a PTY with a home of its own and a prompt with its made-up name, so full-screen programs (htop,
mc, vim, another Turbops) run as they would over SSH. tools/shots_demo.py leads the made-up names to those
local ports and shows the inventory's path as a user called ``demo`` would see it. Every picture is checked
before it is written: one that shows the user's name, this machine's name, the home folder, the temporary
folder, an IPv4 address outside the documentation ranges, or a text listed in TURBOPS_SHOTS_PRIVATE
(comma-separated, such as the names of your own servers) stops the run.

Needs rsvg-convert (librsvg), the Liberation Mono font, and htop, mc and vim for the shots that run them.
Made on Linux. The SVG fixes are Turbodoo's: Liberation Mono advances 12.0px per cell where Textual lays out
12.2px, hence letter-spacing 0.2px; librsvg drops a span's leading no-break space, hence plain spaces.
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import getpass
import html
import json
import os
import pty
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(TOOLS))
SIZE = (120, 36)
SIZES = {"tiled": (160, 46), "nested": (160, 46)}  # several windows need more room
OUT: Path = Path()
WORK: Path = Path()
PRIVATE: list[str] = []
PASSPHRASE = "correct horse battery staple"

# id: address, user, port, description, credential (None: the profile's)
HOSTS = {
    "web-01": ("web-01.example.com", "deploy", 22, "Public web server (nginx)", None),
    "web-02": ("web-02.example.com", "deploy", 22, "Public web server (nginx)", None),
    "db-01": ("db-01.example.com", "admin", 22, "PostgreSQL primary", None),
    "logs-01": ("logs-01.example.com", "admin", 22, "Central logs", None),
    "files-01": ("files.example.net", "ops", 2222, "File server, office network", "file:~/.ssh/office_ed25519"),
    "ops-desk": ("ops.example.com", "ops", 22, "Administration desktop: Turbops runs here", None),
}
TRUSTED = ("web-01", "web-02", "db-01", "files-01", "ops-desk")  # logs-01 shows an unknown key

ACCESS = """203.0.113.24 - - [08/Dec/2026:09:12:01 +0000] "GET / HTTP/1.1" 200 5120 "-" "Mozilla/5.0"
203.0.113.24 - - [08/Dec/2026:09:12:02 +0000] "GET /assets/site.css HTTP/1.1" 200 1834 "/" "Mozilla/5.0"
198.51.100.7 - - [08/Dec/2026:09:12:40 +0000] "GET /docs/ HTTP/1.1" 200 8810 "-" "curl/8.5.0"
192.0.2.55 - - [08/Dec/2026:09:13:05 +0000] "POST /api/orders HTTP/1.1" 201 312 "-" "shop-client/2.1"
192.0.2.55 - - [08/Dec/2026:09:13:06 +0000] "GET /api/orders/1842 HTTP/1.1" 200 640 "-" "shop-client/2.1"
198.51.100.9 - - [08/Dec/2026:09:14:11 +0000] "GET /wp-login.php HTTP/1.1" 404 153 "-" "scanner/0.1"
203.0.113.80 - - [08/Dec/2026:09:15:27 +0000] "GET /docs/install HTTP/1.1" 200 6240 "/docs/" "Mozilla/5.0"
192.0.2.55 - - [08/Dec/2026:09:15:58 +0000] "GET /api/health HTTP/1.1" 200 17 "-" "monitor/1.4"
"""
NGINX = """server {
    listen 80;
    server_name www.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl;
    http2 on;
    server_name www.example.com;

    ssl_certificate     /etc/ssl/example.com/fullchain.pem;
    ssl_certificate_key /etc/ssl/example.com/privkey.pem;

    root /srv/www/current;
    index index.html;

    location /api/ {
        proxy_pass http://app_servers;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

    location / {
        try_files $uri $uri/ =404;
    }
}
"""
FILES = {
    "web": {"site/index.html": "<h1>Example</h1>\n", "site/assets/site.css": "body { margin: 0 }\n",
            "site/docs/install.html": "<h1>Install</h1>\n", "logs/access.log": ACCESS,
            "logs/error.log": "2026/12/08 09:14:11 [error] 812#812: *41 open() failed (2: No such file)\n",
            "nginx/site.conf": NGINX, "deploy.sh": "#!/bin/sh\nset -e\nrsync -a site/ /srv/www/next/\n",
            "releases/2026-12-01.tar.gz": "", "releases/2026-12-05.tar.gz": "", "releases/2026-12-08.tar.gz": ""},
    "db": {"backups/main-2026-12-06.dump": "x" * 4096, "backups/main-2026-12-07.dump": "x" * 4200,
           "backups/main-2026-12-08.dump": "x" * 4300, "postgresql.conf": "max_connections = 200\n"},
}
PROCESSES = {  # shown by htop: made-up names on sleeping processes
    "web": ["nginx: master process", "nginx: worker process", "nginx: worker process",
            "gunicorn: master [shop]", "gunicorn: worker [shop]", "gunicorn: worker [shop]", "node_exporter"],
    "db": ["postgres: main: checkpointer", "postgres: main: walwriter", "postgres: main: autovacuum launcher",
           "postgres: main: shop shop 192.0.2.30(51522) idle", "node_exporter"],
}
HTOPRC = ("htop_version=3.4.1\nconfig_reader_min_version=3\nfields=0 17 18 38 39 40 2 46 47 49 1\nshow_program_path=0\nhide_userland_threads=1\n"
          "header_layout=two_50_50\ncolumn_meters_0=AllCPUs\ncolumn_meter_modes_0=1\n"
          "column_meters_1=Tasks LoadAverage\ncolumn_meter_modes_1=2 2\nscreen_tabs=0\n"
          "screen:Main=PID PRIORITY NICE M_VIRT M_RESIDENT STATE PERCENT_CPU PERCENT_MEM TIME Command\n"
          ".sort_key=PID\n.sort_direction=1\n")


# ------------------------------------------------------------------ the demo servers
class Shell:
    """A server's shell on a PTY, for one SSH session."""

    def __init__(self, name: str, user: str) -> None:
        self.name, self.user = name, user
        self.size = (80, 24)
        self.term = "xterm-256color"
        self.fd = -1
        self.proc: subprocess.Popen | None = None
        self.chan = None


def server_session(name: str, user: str):
    import asyncssh

    class Session(asyncssh.SSHServerSession):
        def __init__(self) -> None:
            self.shell = Shell(name, user)

        def connection_made(self, chan) -> None:
            self.shell.chan = chan

        def pty_requested(self, term_type, term_size, term_modes) -> bool:
            self.shell.term = term_type or self.shell.term
            self.shell.size = term_size[:2] if term_size[0] else self.shell.size
            return True

        def shell_requested(self) -> bool:
            return True

        def session_started(self) -> None:
            s = self.shell
            master, slave = pty.openpty()
            winsize(slave, s.size)
            home = WORK / "srv" / name
            env = {"HOME": str(home), "USER": user, "LOGNAME": user, "SHELL": "/bin/bash", "TERM": s.term,
                   "LANG": "C.UTF-8", "PATH": f"{WORK / 'bin'}:/usr/local/bin:/usr/bin:/bin",
                   "HISTFILE": "/dev/null", "VIMINIT": "syntax on | set number", "PYTHONPATH": str(WORK / "site"),
                   "TURBOPS_DEMO_ROUTES": os.environ["TURBOPS_DEMO_ROUTES"],
                   "TURBOPS_DEMO_SHOWN": f"{home}=/home/{user}"}
            s.proc = subprocess.Popen(["bash", "--noprofile", "--rcfile", str(WORK / "rc" / name), "-i"],
                                      stdin=slave, stdout=slave, stderr=slave, cwd=home, env=env,
                                      start_new_session=True, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
            os.close(slave)
            s.fd = master
            SHELLS.append(s)
            asyncio.get_running_loop().add_reader(master, self._output)

        def _output(self) -> None:
            s = self.shell
            try:
                data = os.read(s.fd, 65536)
            except OSError:
                data = b""
            if data:
                s.chan.write(data)
                return
            asyncio.get_running_loop().remove_reader(s.fd)
            s.chan.exit(s.proc.wait() if s.proc else 0)

        def data_received(self, data, datatype) -> None:
            if self.shell.fd >= 0:
                os.write(self.shell.fd, data)

        def terminal_size_changed(self, width, height, pixwidth, pixheight) -> None:
            self.shell.size = (width, height)
            if self.shell.fd >= 0:
                winsize(self.shell.fd, self.shell.size)

        def connection_lost(self, exc) -> None:
            end(self.shell)

    class Server(asyncssh.SSHServer):
        def session_requested(self):
            return Session()

    return Server


def winsize(fd: int, size: tuple[int, int]) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", size[1], size[0], 0, 0))


SHELLS: list[Shell] = []


def end(shell: Shell) -> None:
    if shell.proc and shell.proc.poll() is None:
        subprocess.run(["pkill", "-KILL", "-s", str(shell.proc.pid)], check=False)
        shell.proc.wait()
    if shell.fd >= 0:
        try:
            asyncio.get_running_loop().remove_reader(shell.fd)
        except RuntimeError:
            pass
        os.close(shell.fd)
        shell.fd = -1


async def start_servers(client_public: str) -> tuple[list, dict]:
    """One AsyncSSH server per demo host, on 127.0.0.1, each with a host key of its own."""
    import asyncssh

    servers, routes, keys = [], {}, {}
    authorized = asyncssh.import_authorized_keys(client_public)
    for name, (address, user, _port, _what, _cred) in HOSTS.items():
        key = asyncssh.generate_private_key("ssh-ed25519")
        server = await asyncssh.listen("127.0.0.1", 0, server_host_keys=[key], authorized_client_keys=authorized,
                                       server_factory=server_session(name, user), encoding=None,
                                       line_editor=False)
        routes[address] = server.sockets[0].getsockname()[1]
        keys[name] = key.export_public_key().decode().strip()
        servers.append(server)
    os.environ["TURBOPS_DEMO_ROUTES"] = json.dumps(routes)
    return servers, keys


# ------------------------------------------------------------------ the demo's files
def inventory(hosts: dict) -> str:
    lines = ["version = 1", "", "[profiles.default]", 'user = "admin"', 'credential = "file:~/.ssh/id_ed25519"', "",
             "[groups.web]", 'description = "Public web servers"', ""]
    for name, (address, user, port, what, cred) in hosts.items():
        lines += [f"[hosts.{name}]", f'address = "{address}"']
        if user != "admin":
            lines.append(f'user = "{user}"')
        if port != 22:
            lines.append(f"port = {port}")
        if cred:
            lines.append(f'credential = "{cred}"')
        if name.startswith("web"):
            lines.append('groups = ["web"]')
        lines += [f'description = "{what}"', ""]
    return "\n".join(lines)


def known_hosts(keys: dict, names) -> str:
    out = []
    for name in names:
        address, _u, port, _w, _c = HOSTS[name]
        out.append(f"{address if port == 22 else f'[{address}]:{port}'} {keys[name]}")
    return "\n".join(out) + "\n"


def write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def make_demo(keys: dict, client_private: bytes, office_private: bytes) -> None:
    home = WORK / "home" / "demo"
    write(home / ".ssh" / "id_ed25519", client_private.decode())
    write(home / ".ssh" / "office_ed25519", office_private.decode())
    config = home / ".config" / "turbops"
    write(config / "hosts.toml", inventory(HOSTS))
    write(config / "known_hosts", known_hosts(keys, TRUSTED))
    for name, (_a, user, _p, _w, _c) in HOSTS.items():
        srv = WORK / "srv" / name
        kind = "web" if name.startswith("web") else "db" if name.startswith("db") else ""
        for rel, text in FILES.get(kind, {}).items():
            write(srv / rel, text, 0o755 if rel.endswith(".sh") else 0o644)
        write(srv / ".config" / "htop" / "htoprc", HTOPRC)
        starts = "".join(f'( exec -a "{p}" cat < <(exec sleep 1800) ) & DEMO_PIDS="${{DEMO_PIDS:+$DEMO_PIDS,}}$!"\n'
                         for p in PROCESSES.get(kind, []))
        rc = (f"set +m\nDEMO_PIDS=\n{starts}set -m\nexport DEMO_PIDS\n"
              f"PS1='\\[\\e[1;32m\\]{user}@{name}\\[\\e[0m\\]:\\[\\e[1;34m\\]\\w\\[\\e[0m\\]\\$ '\n"
              "alias ls='ls --color=auto'\nalias htop='htop -p \"$DEMO_PIDS\"'\nalias mc='mc -u'\ncd ~\n")
        write(srv / ".config" / "mc" / "ini", "[Panels]\nshow_dot_files=false\n")
        write(WORK / "rc" / name, rc)
    # ops-desk runs its own Turbops, with its own inventory, key and known_hosts
    desk = WORK / "srv" / "ops-desk"
    write(desk / ".ssh" / "id_ed25519", client_private.decode())
    inner = {k: HOSTS[k] for k in ("web-01", "web-02", "db-01")}
    write(desk / ".config" / "turbops" / "hosts.toml", inventory(inner))
    write(desk / ".config" / "turbops" / "known_hosts", known_hosts(keys, inner))
    write(WORK / "site" / "sitecustomize.py",
          f"import sys\nsys.path.insert(0, {str(TOOLS)!r})\nimport shots_demo\nshots_demo.install()\n")
    (WORK / "bin").mkdir(exist_ok=True)
    (WORK / "bin" / "turbops").symlink_to(Path(sys.executable).parent / "turbops")


# ------------------------------------------------------------------ pictures
def rasterise(svg: str, png: Path) -> None:
    svg = re.sub(r'font-family:[^;"]*', "font-family: Liberation Mono; letter-spacing: 0.2px", svg)
    svg = svg.replace("&#160;", " ").replace("<svg ", '<svg xml:space="preserve" ', 1)
    tmp = WORK / (png.stem + ".svg")
    tmp.write_text(svg, encoding="utf-8")
    subprocess.run(["rsvg-convert", str(tmp), "-o", str(png)], check=True)


ALLOWED_IP = ("203.0.113.", "198.51.100.", "192.0.2.")


def check_private(svg: str, name: str) -> None:
    text = html.unescape(re.sub(r"<[^>]+>", "", svg)).replace("\xa0", " ")
    found = [t for t in PRIVATE if t and t.casefold() in text.casefold()]
    found += [ip for ip in re.findall(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", text)
              if not ip.startswith(ALLOWED_IP)]
    if found:
        raise SystemExit(f"{name}: the picture shows {sorted(set(found))}: not saved")


def save(app, name: str) -> None:
    svg = app.export_screenshot(title="turbops")
    check_private(svg, name)
    rasterise(svg, OUT / f"{name}.png")
    print("saved", name, flush=True)


async def settle(pilot, n: int = 6) -> None:
    for _ in range(n):
        await pilot.pause()


def screen(app) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


async def until(pilot, pred, tries: int = 300, step: float = 0.05) -> None:
    for _ in range(tries):
        if pred():
            await settle(pilot, 3)
            return
        await pilot.pause(step)
    raise SystemExit(f"timed out: {pred}\n" + screen(pilot.app))


# ------------------------------------------------------------------ driving Turbops
def consoles(app) -> list:
    from turbops.desktop import console

    return console.consoles(app)


def text_of(window) -> str:
    session = window.view.session
    return session.emulator.text() if session else ""


async def select(pilot, app, host_id: str) -> None:
    servers = app.open_servers()
    servers.list.focus_item(next(n for n, h in enumerate(servers.hosts) if h.id == host_id))
    await settle(pilot)


async def command(pilot, app, cmd: int) -> None:
    app.run_command(cmd)
    await settle(pilot)


async def connect(pilot, app, host_id: str):
    """A console on ``host_id``, once its prompt shows."""
    from turbops.desktop.app import CM_CONNECT

    before = len(consoles(app))
    await select(pilot, app, host_id)
    await command(pilot, app, CM_CONNECT)
    prompt = f"{HOSTS[host_id][1]}@{host_id}:"
    await until(pilot, lambda: len(consoles(app)) > before and prompt in text_of(consoles(app)[-1]), tries=400)
    return consoles(app)[-1]


async def type_in(pilot, window, keys: str, wait_for: str | None = None, tries: int = 300) -> None:
    window.view.session.channel.write(keys.encode())
    if wait_for:
        await until(pilot, lambda: wait_for in text_of(window), tries=tries)
    else:
        await pilot.pause(0.6)
        await settle(pilot)


async def tile(pilot, app, drop_servers: bool = False) -> None:
    from turbops.desktop.app import CM_TILE

    if drop_servers and app.servers is not None and app.servers.is_attached:
        app.servers.close()
        await settle(pilot)
    await command(pilot, app, CM_TILE)
    await pilot.pause(0.8)
    await settle(pilot)


async def focus(pilot, window) -> None:
    window.app.raise_window(window)
    window.view.focus()
    await settle(pilot)


async def close_all(pilot, app) -> None:
    from turbops.desktop import console

    await console.close_all(app)
    await settle(pilot)


def the_app():
    from turbops.core.home import Home
    from turbops.desktop.app import TurbopsApp

    home = Home(WORK / "home" / "demo" / ".config" / "turbops")
    home.prepare()
    return TurbopsApp(home)


# ------------------------------------------------------------------ the shots
async def desktop(pilot, app) -> None:
    await select(pilot, app, "web-01")
    save(app, "desktop")


async def menu(pilot, app) -> None:
    await select(pilot, app, "web-01")
    await pilot.press("f10")
    await until(pilot, lambda: "Check host key" in screen(app))
    save(app, "menu")
    await pilot.press("escape")
    await settle(pilot)


async def add_server(pilot, app) -> None:
    await pilot.press("insert")
    await until(pilot, lambda: "Add a server" in screen(app))
    for text in ("backup-01", "tab", "backup-01.example.com", "tab", "tab", "admin"):
        if text == "tab":
            await pilot.press("tab")
        else:
            for ch in text:
                await pilot.press(ch)
    await settle(pilot)
    save(app, "add-server")
    await pilot.press("escape")
    await settle(pilot)


async def host_key(pilot, app) -> None:
    from turbops.desktop.app import CM_CONNECT

    await select(pilot, app, "logs-01")
    await command(pilot, app, CM_CONNECT)
    await until(pilot, lambda: "Unknown server key" in screen(app))
    save(app, "host-key")
    await pilot.press("escape")
    await settle(pilot)


async def passphrase(pilot, app) -> None:
    from turbops.desktop.app import CM_CONNECT

    await select(pilot, app, "files-01")
    await command(pilot, app, CM_CONNECT)
    await until(pilot, lambda: "assphrase" in screen(app), tries=400)
    for ch in PASSPHRASE[:12]:
        await pilot.press(ch if ch != " " else "space")
    await settle(pilot)
    save(app, "passphrase")
    await pilot.press("escape")
    await settle(pilot)


async def console_shot(pilot, app) -> None:
    web = await connect(pilot, app, "web-01")
    await tile(pilot, app)
    await type_in(pilot, web, "ls\r")
    await type_in(pilot, web, "tail -n 6 logs/access.log\r", "monitor/1.4")
    await focus(pilot, web)
    save(app, "console")
    await close_all(pilot, app)


async def tiled(pilot, app) -> None:
    web1 = await connect(pilot, app, "web-01")
    db = await connect(pilot, app, "db-01")
    web2 = await connect(pilot, app, "web-02")
    await tile(pilot, app)
    await type_in(pilot, web1, "htop\r", "nginx: worker")
    await type_in(pilot, db, "ls -lhgo backups\r", "main-2026-12-08")
    await type_in(pilot, db, "du -sh backups\r")
    await type_in(pilot, web2, "mc ~ ~/site\r", "Left")
    await pilot.pause(1.0)
    await focus(pilot, web2)
    save(app, "consoles-tiled")
    await close_all(pilot, app)


async def mc(pilot, app) -> None:
    web = await connect(pilot, app, "web-01")
    await tile(pilot, app, drop_servers=True)
    await type_in(pilot, web, "mc ~ ~/logs\r", "Left")
    await pilot.pause(1.0)
    await settle(pilot)
    save(app, "mc")
    await close_all(pilot, app)


async def vim(pilot, app) -> None:
    web = await connect(pilot, app, "web-01")
    await tile(pilot, app, drop_servers=True)
    await type_in(pilot, web, "vim nginx/site.conf\r", "server_name")
    await pilot.pause(0.6)
    await settle(pilot)
    save(app, "vim")
    await close_all(pilot, app)


async def nested(pilot, app) -> None:
    desk = await connect(pilot, app, "ops-desk")
    await tile(pilot, app, drop_servers=True)
    await type_in(pilot, desk, "turbops\r", "Servers", tries=600)
    await pilot.pause(1.5)
    await type_in(pilot, desk, "\x1b[B")  # down to web-01 in the inner list
    await type_in(pilot, desk, "\r", "deploy@web-01:", tries=600)  # Enter: a console inside the console
    await type_in(pilot, desk, "htop\r", "nginx: worker", tries=600)
    # the inner Turbops: Ctrl+] gives its keyboard back to its desktop, then F10, right to Window, Tile
    for keys in ("\x1d", "\x1b[21~", "\x1b[C", "t"):
        await type_in(pilot, desk, keys)
    await pilot.pause(1.5)
    await settle(pilot)
    save(app, "nested")
    await close_all(pilot, app)


class Frames:
    """A short screencast: each frame a PNG with how long it stays on screen, joined by ffmpeg into a GIF with
    a palette of its own and no dithering (a text screen has flat colours)."""

    def __init__(self, app, pilot) -> None:
        self.app, self.pilot = app, pilot
        self.frames: list[list] = []  # [png, seconds, svg]

    async def snap(self, seconds: float) -> None:
        await settle(self.pilot, 4)
        svg = self.app.export_screenshot(title="turbops")
        check_private(svg, f"frame {len(self.frames) + 1}")
        if self.frames and self.frames[-1][2] == svg:
            self.frames[-1][1] += seconds
            return
        png = WORK / f"frame{len(self.frames):03d}.png"
        rasterise(svg, png)
        self.frames.append([png, seconds, svg])

    def gif(self, name: str) -> None:
        concat = WORK / "frames.txt"
        lines = ["ffconcat version 1.0"]
        for png, seconds, _ in self.frames:
            lines += [f"file '{png}'", f"duration {seconds:.2f}"]
        lines.append(f"file '{self.frames[-1][0]}'")  # the last frame's duration needs it once more
        concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
        scale = "scale=1000:-1:flags=lanczos"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
                        "-vf", f"{scale},split[a][b];[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
                        "-loop", "0", str(OUT / f"{name}.gif")], check=True)
        print("saved", name, f"({len(self.frames)} frames)", flush=True)


async def tour(pilot, app) -> None:
    rec = Frames(app, pilot)
    await select(pilot, app, "db-01")
    await rec.snap(1.5)
    for key in ("down", "down", "down", "down"):
        await pilot.press(key)
        await rec.snap(0.4)
    web = await connect(pilot, app, "web-01")
    await rec.snap(1.2)
    await type_in(pilot, web, "tail -n 4 logs/access.log\r", "monitor/1.4")
    await rec.snap(2.0)
    db = await connect(pilot, app, "db-01")
    await type_in(pilot, db, "ls -lhgo backups\r", "main-2026-12-08")
    await rec.snap(1.5)
    web2 = await connect(pilot, app, "web-02")
    await rec.snap(1.0)
    await tile(pilot, app)
    await rec.snap(1.5)
    await type_in(pilot, web, "htop\r", "nginx: worker")
    await rec.snap(1.5)
    await type_in(pilot, web2, "mc ~ ~/site\r", "Left")
    await pilot.pause(1.0)
    await focus(pilot, web2)
    await rec.snap(3.5)
    rec.gif("tour")
    await close_all(pilot, app)


SIZES["tour"] = (160, 46)
SHOTS = [desktop, menu, add_server, host_key, passphrase, console_shot, tiled, mc, vim, nested, tour]


async def run(names: set[str]) -> None:
    import asyncssh

    client = asyncssh.generate_private_key("ssh-ed25519")
    office = asyncssh.generate_private_key("ssh-ed25519")
    public = client.export_public_key().decode() + office.export_public_key().decode()
    servers, keys = await start_servers(public)
    make_demo(keys, client.export_private_key(), office.export_private_key(passphrase=PASSPHRASE))
    from shots_demo import install

    install()
    try:
        for fn in SHOTS:
            if names and fn.__name__ not in names:
                continue
            app = the_app()
            async with app.run_test(size=SIZES.get(fn.__name__, SIZE)) as pilot:
                await settle(pilot, 10)
                await fn(pilot, app)
            for shell in list(SHELLS):
                end(shell)
    finally:
        for server in servers:
            server.close()


def configure(work: Path) -> None:
    """The private texts first, then a home of the demo's own and no SSH agent."""
    PRIVATE.extend([str(Path.home()), getpass.getuser(), socket.gethostname(), str(work), "turbops-shots"])
    # more texts no picture may show, such as the names of your own servers: comma-separated
    PRIVATE.extend(t.strip() for t in os.environ.get("TURBOPS_SHOTS_PRIVATE", "").split(",") if t.strip())
    home = work / "home" / "demo"
    home.mkdir(parents=True)
    os.environ.update({"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
                       "TURBOPS_DEMO_SHOWN": f"{home}=/home/demo"})
    for name in ("SSH_AUTH_SOCK", "SSH_AGENT_PID", "TURBOPS_HOME"):
        os.environ.pop(name, None)


def main() -> None:
    global OUT, WORK
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="folder for the PNGs (the wiki's images/)")
    parser.add_argument("shots", nargs="*", help="only these: " + ", ".join(fn.__name__ for fn in SHOTS))
    args = parser.parse_args()
    if not shutil.which("rsvg-convert"):
        sys.exit("rsvg-convert not found in PATH")
    unknown = set(args.shots) - {fn.__name__ for fn in SHOTS}
    if unknown:
        sys.exit(f"unknown shots: {', '.join(sorted(unknown))}")
    OUT = args.out.resolve()
    OUT.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))
    with tempfile.TemporaryDirectory(prefix="turbops-shots-", dir="/tmp") as work:
        WORK = Path(work)
        configure(WORK)
        asyncio.run(run(set(args.shots)))


if __name__ == "__main__":
    main()
