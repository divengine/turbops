#!/bin/sh
# A real OpenSSH server for the tests: this machine only, with new keys.
# usage: server.sh NEW_FOLDER PORT. The folder must not exist yet; nothing is ever deleted.
set -eu
d=$1
port=$2
mkdir -m 700 "$d"
ssh-keygen -q -t ed25519 -N "" -f "$d/host"
ssh-keygen -q -t ed25519 -N "" -f "$d/user"
cp "$d/user.pub" "$d/authorized"
printf '[127.0.0.1]:%s %s\n' "$port" "$(cut -d' ' -f1,2 "$d/host.pub")" > "$d/known_hosts"
cat > "$d/config" <<C
ListenAddress 127.0.0.1
Port $port
HostKey $d/host
AuthorizedKeysFile $d/authorized
PidFile $d/pid
StrictModes no
PasswordAuthentication no
KbdInteractiveAuthentication no
UsePAM no
PrintMotd no
PrintLastLog no
C
exec /usr/sbin/sshd -D -E "$d/log" -f "$d/config"
