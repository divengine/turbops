# Testing the first delivery by hand

Roadmap step S6: the owner's own test of the executables, once on Linux and once on Windows. About 30 minutes
each. Write down what fails, with the step's number; a step that cannot be done counts as failed.

**Use test servers first.** Have ready: a server you can log in to with a key in your SSH agent, a key file
with a passphrase that the same or another server accepts, and that server's host key fingerprint, got
another way (on the server: `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`).

Use a fresh folder, so nothing from earlier runs counts: `turbops --home /tmp/turbops-test` (Windows:
`.\turbops.exe --home $env:TEMP\turbops-test`).

## Start

1. `turbops --check` says `ok`, with the version, Python, TurboFrame and AsyncSSH.
2. `turbops --home ...` opens the desktop with an empty server list, saying how to add one. F10 opens the menu.

## Servers

3. Insert: add a server with the SSH agent. It appears in the list.
4. Add a second server with a key file, chosen with Browse. Only the path is saved (look in `hosts.toml`).
5. F4 on a server: change its port or description; it is saved. Escape changes nothing.
6. A wrong value (an address with `user@`, a port of `abc`) keeps the dialog open, says what is wrong, and
   keeps what you typed.
7. Delete removes a server after a question. Close Turbops and start it again: the list is as you left it.

## Host keys

8. Enter on the first server: its key is new, so its fingerprint is shown. Compare it; type anything but
   `yes`: nothing is saved and nothing connects.
9. Enter again and type `yes`: the console opens. `known_hosts` in the Turbops folder has one line;
   `~/.ssh/known_hosts` is unchanged.
10. Change that line in Turbops's `known_hosts` to another key (or point the server's address at another
    machine): Enter says STOP, the key changed, and does not connect.

## Consoles

11. The console works as a terminal: `ls`, `top` (q to quit), `vim` or `nano`, colours, arrows, Tab, Ctrl+C.
12. Resize the window, or Window > Tile: `tput cols; tput lines` give the new size; `top` redraws to it.
13. Open three consoles at once, on the same server and on another. Alt+number and F6 move between them; each
    keeps its own session.
14. Ctrl+] gives the keyboard to the desktop (F10 works); a click on the console gives it back.
15. Shift+drag selects text and copies it; Shift+PageUp scrolls the history. A paste of several lines asks
    first.
16. The key file server: its passphrase is asked, hidden. A wrong one is asked again; the right one connects.
    Cancel connects nothing.
17. `exit` in a console: the window stays and says the program ended with status 0. Close it.
18. Cut the network (or stop sshd's connection) during a session: within about two minutes the console says
    the connection ended; the desktop keeps working.
19. Window > Close on an open console ends only that session.
20. Alt+X with consoles open asks first; Yes closes everything and returns to the shell with the terminal
    as it was.

## Refusals

21. A server with `credential = "keyring:..."` naming nothing stored in the keyring (edit `hosts.toml` by hand,
    then Servers > Reload) is refused, saying so. (Until C5 every `keyring:` was refused, and jump hosts until C1.)
22. With no SSH agent running, a server using the agent says so and opens no window.

## Afterwards

Report each failed step with its number, the system (Linux or Windows, which terminal) and what you saw.
When every step passes on both systems, the first delivery is accepted and the prototype can go.
