# Tunnels

A tunnel forwards a port through a server's SSH connection, as `ssh -L` and `ssh -R` do: a database, an
internal web panel or a test Odoo reached from this machine, or a port of this machine reached from the server.
Tunnels are declared per host in the inventory ([inventory.md](inventory.md), "Tunnels").

## When they open and close

- **With the console.** Connecting to a server (Enter in the server list) opens its console, then the tunnels its
  inventory entry declares, on the same connection. Nothing else opens them.
- **Loopback by default.** A tunnel whose `listen` is a port alone listens on loopback only: `127.0.0.1` on this
  machine, `localhost` on the server. One that listens on another address (`0.0.0.0`, `[::]`, a network address)
  lets other machines through the server: Turbops asks first, naming each one, and opens it only after Yes. No
  opens the others and records the refused ones as `cancelled`.
- **With the console, unless `keep`.** Closing the console window closes its tunnels. A tunnel with `keep = true`
  stays open, and keeps the connection open, until it is closed in the Tunnels window or Turbops exits.
- **On exit.** Exit asks first when consoles or tunnels are open, then closes every tunnel, kept ones too.
- **When the connection is lost,** its tunnels end, recorded as lost.

What could not be opened is said in one dialog, in fixed words: the port is in use or not allowed here, or the
server refused to listen (in use, or not allowed by its settings, such as OpenSSH's `AllowTcpForwarding`).

## The Tunnels window

Servers > Tunnels lists the open tunnels, one a line: host and tunnel (`db1/postgres`), its side, where it
listens and where it goes, the connections going through it now and in all, the bytes out (from the listening
side to `to`) and in, and `keep` when it has it. It looks again every second. **Close tunnel**, or Delete,
closes the selected one.

## How it works

- Turbops moves the bytes itself, so that it can count them. For `local`, it listens on this machine and opens
  each connection to `to` through the server (an SSH `direct-tcpip` channel). For `remote`, it asks the server to
  listen (`tcpip-forward`) and connects each arrival to `to` from this machine.
- A connection whose far end cannot be reached is closed at once and counted; the tunnel stays.
- At most 64 connections at once per tunnel; more are refused. Reaching the far end has 15 seconds.
- Nothing from the server, the system or AsyncSSH is shown or recorded as text: only fixed words.

## The record

Each tunnel is recorded before it opens, as `tunnel.open`, and the record ends when it closes; one whose record
cannot be written is not opened. The fields, results and reasons are in [audit.md](audit.md), "Tunnels".

## Not yet

- Tunnels opened or closed by hand, without a console, or added from the desktop: they are declared in the
  inventory file.
- Through jump hosts: a host with a jump is refused before connecting, as its console is.
- Dynamic forwarding (`ssh -D`, SOCKS) and Unix sockets.
