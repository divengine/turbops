# Manual test of the terminal demo

For a person at a keyboard, once on Linux and once on Windows. About 90 minutes each.

**Use a test server only, never a production one.** The demo is not the product.

**Today, use it to explore.** The full checklist is for the final component inside
TurboFrame (issue 8). The written Windows steps have not been run yet (issue 12).

## 1. Install

You need Python 3.11 or later, Git, and a 64-bit Intel or AMD computer.

Linux:

```bash
git clone https://github.com/divengine/turbops
cd turbops/prototypes/embedded
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-demo.txt
pip install --only-binary :all: --require-hashes --no-deps -r requirements-pyavt.txt
```

Windows, in Windows Terminal with PowerShell:

```powershell
git clone https://github.com/divengine/turbops
cd turbops\prototypes\embedded
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements-demo.txt
.venv\Scripts\python -m pip install --only-binary :all: --require-hashes --no-deps -r requirements-pyavt.txt
```

## 2. A test server

**Linux:** a temporary server on your own computer. It needs `openssh-server`,
vim, tmux, byobu and htop. In another terminal, from `prototypes/embedded`:

```bash
sh server.sh "$HOME/turbops-test" 2299
```

The folder must not exist. Ctrl+C stops the server. It accepts only its own new
key, and only from this computer. Delete the folder when you finish.

Its fingerprint, to compare later: `ssh-keygen -lf "$HOME/turbops-test/host.pub"`

**Windows:** in PowerShell, with WSL and Ubuntu installed. From `prototypes\embedded`:

```powershell
wsl -u root -- sh -c "apt-get update && apt-get install -y openssh-server vim tmux byobu htop && mkdir -p /run/sshd && useradd -m -s /bin/bash -p '*' tester"
wsl -u root -- sh ./server.sh /tmp/turbops-test 2299
```

Leave that window open. In another one, from the same folder:

```powershell
wsl -u root -- chmod 755 /tmp/turbops-test
wsl -u root -- cat /tmp/turbops-test/user | Out-File -Encoding ascii "$HOME\turbops-test-key"
wsl -u root -- ssh-keygen -lf /tmp/turbops-test/host.pub
```

The last line shows the fingerprint to compare. `tester` is a test account inside
WSL. When you finish: `wsl -u root -- userdel -r tester`.

Instead, you can use a test VPS of your own, with a key made for the test and without a passphrase.

## 3. Run

```bash
python demo.py --key "$HOME/turbops-test/user" "$USER@127.0.0.1:2299"          # Linux
```

```powershell
.venv\Scripts\python demo.py --key "$HOME\turbops-test-key" tester@127.0.0.1:2299
```

- Write several servers one after another to have them all in the Session menu.
- On Linux, `--agent` uses your SSH agent in place of `--key`.
- The first time, it shows the server's fingerprint. Compare it, then type `yes`.
- Trusted servers go in `.turbops-demo/known_hosts` in your home folder. Your own SSH files are not changed.
- **Ctrl+]** opens the menu. Every other key goes to the server.

## 4. Checklist

Copy it into issue 8 and fill it in. Write what you saw for every failure.

```text
Tester:            Date:            Commit:
System and version:            Terminal and version:
Keyboard layout:            Server used: temporary / test VPS
```

Connection

- [ ] The fingerprint shown is the one you got in step 2.
- [ ] Anything but `yes` does not connect.
- [ ] After `yes`, the next window does not ask.
- [ ] Change some letters of the key in the demo's `known_hosts`: it does not connect. Put it back.

Screen and keys

- [ ] vim: write, arrows, Escape, save and quit.
- [ ] tmux: split the window, change panes, leave.
- [ ] byobu: opens, F2 makes a window, leave.
- [ ] htop: colours are right, F10 leaves.
- [ ] Accents, ñ, €, and your layout's special keys, AltGr included.
- [ ] Wide text and emoji: `echo 漢字 😀` leaves the cursor in the right place.
- [ ] Ctrl+C stops `sleep 100`. Ctrl+Q does not close the demo.
- [ ] Home, End, Page Up, Page Down, Delete and F1 to F12.

Clipboard and mouse

- [ ] Drag, then paste in another program.
- [ ] Copy in another program, then paste in the window.
- [ ] Two lines pasted in bash wait for Enter.
- [ ] Two lines pasted in `cat` ask first.
- [ ] The mouse works in htop and in vim (`:set mouse=a`).
- [ ] Shift and drag selects inside vim.
- [ ] The wheel shows earlier lines.

Windows

- [ ] Four windows at once; move, resize, tile and change between them.
- [ ] Make the whole terminal smaller and larger with vim and htop open.
- [ ] `yes | head -c 20000000` in one window while typing in another: typing stays usable.

One hour

- [ ] Use it for one hour with four windows: no freeze, no wrong screen.
- [ ] Memory used by Python at the start and after one hour: ____ and ____ MB.
- [ ] Stop the server: the demo says that the sessions ended and does not freeze.

Closing

- [ ] Exit asks if sessions are open.
- [ ] Afterwards your terminal works as before.
- [ ] No `python demo.py` is left on your computer, and no program on the server.

**Accepted if** every box is ticked on both systems, or the owner accepts each failure in writing.

## Known limits

- Joined emoji, such as families, can take several cells.
- Automatic scrolling while you drag is not there.
- A key with a passphrase needs the agent, which the demo offers on Linux only.
- If a server's stored key is of another type than the one it shows, the demo stops and calls it changed.
