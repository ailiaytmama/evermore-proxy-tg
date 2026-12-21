#!/usr/bin/env bash
# Run once as root on the main Happ controller. Argument: CI public key blob.
set -euo pipefail
umask 077
AUTH=/var/lib/evermore-deploy/.ssh/authorized_keys
WRAP=/usr/local/libexec/evermore-happ-label-dispatch
ROOT=/usr/local/libexec/evermore-happ-label-root
RULE=/etc/sudoers.d/evermore-happ-label
[[ "$EUID" == 0 && "$(cat /var/lib/evermore-fleet/role)" == main ]]
[[ "$#" == 1 && "$1" =~ ^[A-Za-z0-9+/=]+$ ]]
[[ -f "$AUTH" && ! -L "$AUTH" && "$(stat -c %u "$AUTH")" == 0 ]]
[[ ! -e "$WRAP" && ! -L "$WRAP" && ! -e "$ROOT" && ! -L "$ROOT" && ! -e "$RULE" && ! -L "$RULE" ]]
id evermore-deploy >/dev/null
staging="$(mktemp -d)"
trap 'rm -f -- "$staging/root" "$staging/dispatch" "$staging/rule"; rmdir -- "$staging"' EXIT
cat > "$staging/root" <<'HAPP_ROOT_PY'
#!/usr/bin/python3 -I
"""Fixed-scope installer for the Swedish display label in Happ."""
import fcntl
import hashlib
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

HOME = Path('/var/lib/evermore-fleet')
APP = Path('/opt/evermore-happ/server.py')
CLI = Path('/usr/local/sbin/evermore-nodes')
LABEL = re.compile(rb"(?m)^[ \t]*cfg = dict\(v='2', ps='([^'\r\n]*)', add=ip, port='80', id=client, aid='0',")
PLAIN = 'Швеция резерв'.encode()
DESIRED = '🇸🇪 Швеция резерв'.encode()

def need(value, message):
    if not value:
        raise ValueError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def active():
    subprocess.run(['/usr/bin/systemctl', 'is-active', '--quiet', 'evermore-happ.service'],
                   check=True, timeout=12)

def main(mode):
    os.umask(0o077)
    need(os.geteuid() == 0 and (HOME/'role').read_text().strip() == 'main',
         'not the main controller')
    need(not (HOME/'disabled').exists(), 'regional controller disabled')
    with (HOME/'lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        current, controller = APP.read_bytes(), CLI.read_bytes()
        old_hash = sha(current)
        pins = re.findall(rb"(?m)^NEW='([0-9a-f]{64})'$", controller)
        need(pins == [old_hash.encode()] and (HOME/'server.py').read_bytes() == current,
             'exporter version differs from the installed controller pin')
        matches = list(LABEL.finditer(current))
        need(len(matches) == 1 and matches[0][1] in (PLAIN, DESIRED),
             'unexpected Swedish label; no change made')
        active()
        if mode == 'verify':
            print('HAPP_FLAG_READY')
            return
        if matches[0][1] == DESIRED:
            print('HAPP_FLAG_ALREADY_SET')
            return

        lo, hi = matches[0].span(1)
        changed = current[:lo] + DESIRED + current[hi:]
        new_hash = sha(changed)
        before = f"NEW='{old_hash}'".encode()
        anchor = b'PREVIOUS={\n'
        need(controller.count(before) == 1 and controller.count(anchor) == 1,
             'controller does not have the expected upgrade structure')
        previous = f"    '{old_hash}':'{sha(controller)}',\n".encode()
        updated = controller.replace(before, f"NEW='{new_hash}'".encode()).replace(anchor, anchor + previous)
        compile(changed, str(APP), 'exec')
        compile(updated, str(CLI), 'exec')
        with tempfile.TemporaryDirectory(prefix='happ-flag-') as tmp:
            staged = Path(tmp)/'evermore-nodes'
            staged.write_bytes(updated)
            runpy.run_path(str(staged))['upgrade_feed'](changed)
        need(APP.read_bytes() == changed and (HOME/'server.py').read_bytes() == changed
             and CLI.read_bytes() == updated, 'installed files failed verification')
        active()
        print('HAPP_FLAG_APPLIED')

if __name__ == '__main__':
    try:
        need(len(sys.argv) == 2 and sys.argv[1] in ('verify','apply'), 'operation not allowed')
        main(sys.argv[1])
    except subprocess.CalledProcessError:
        sys.exit('STOP: Happ service or its update check failed')
    except Exception as exc:
        sys.exit('STOP: ' + str(exc))
HAPP_ROOT_PY
cat > "$staging/dispatch" <<'HAPP_DISPATCH_SH'
#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND-}" in
  check) printf '%s\n' HAPP_SSH_OK ;;
  verify-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root verify ;;
  ensure-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root apply ;;
  *) printf '%s\n' 'STOP: command not allowed' >&2; exit 64 ;;
esac
HAPP_DISPATCH_SH
cat > "$staging/rule" <<'HAPP_SUDOERS'
evermore-deploy ALL=(root) NOPASSWD: /usr/local/libexec/evermore-happ-label-root verify, /usr/local/libexec/evermore-happ-label-root apply
HAPP_SUDOERS
/usr/sbin/visudo -c -f "$staging/rule" >/dev/null
python3 -I "$staging/root" verify
install -d -o root -g root -m 0755 /usr/local/libexec
install -o root -g root -m 0755 "$staging/root" "$ROOT"
install -o root -g root -m 0755 "$staging/dispatch" "$WRAP"
install -o root -g root -m 0440 "$staging/rule" "$RULE"
if ! python3 -I - "$AUTH" "$1" <<'HAPP_AUTH_PY'
import os
from pathlib import Path
import stat
import sys
import tempfile
p = Path(sys.argv[1])
blob = sys.argv[2]
old = 'restrict,command="/usr/bin/echo HAPP_SSH_OK" ssh-ed25519 ' + blob
new = 'restrict,command="/usr/local/libexec/evermore-happ-label-dispatch" ssh-ed25519 ' + blob
original = p.read_text()
entry = [line for line in original.splitlines() if blob in line.split()]
if len(entry) != 1 or not (entry[0] == old or entry[0].startswith(old + ' ')):
    sys.exit('STOP: expected exactly the existing restricted CI key')
attrs = p.stat()
fd, file = tempfile.mkstemp(prefix='authorized_keys.happ.', dir=p.parent)
try:
    with os.fdopen(fd, 'w') as stream:
        os.fchown(stream.fileno(), attrs.st_uid, attrs.st_gid)
        os.fchmod(stream.fileno(), stat.S_IMODE(attrs.st_mode))
        stream.write(original.replace(entry[0], new + entry[0][len(old):], 1))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(file, p)
finally:
    Path(file).unlink(missing_ok=True)
HAPP_AUTH_PY
then
  rm -f -- "$RULE" "$ROOT" "$WRAP"
  exit 1
fi
printf '%s\n' HAPP_AUTOMATION_READY
