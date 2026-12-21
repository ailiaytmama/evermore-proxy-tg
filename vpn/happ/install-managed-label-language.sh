#!/usr/bin/env bash
# First-time setup. Existing CI SSH key remains restricted. Does not change labels.
set -euo pipefail
umask 077
[[ "$EUID" == 0 && "$(cat /var/lib/evermore-fleet/role)" == main ]]
[[ "$#" == 0 ]]
ROOT=/usr/local/libexec/evermore-happ-label-root
WRAP=/usr/local/libexec/evermore-happ-label-dispatch
RULE=/etc/sudoers.d/evermore-happ-label
for p in "$ROOT" "$WRAP" "$RULE"; do
    [[ -f "$p" && ! -L "$p" && "$(stat -c %u "$p")" == 0 ]]
done
exec 9>/run/lock/evermore-happ-label-installer.lock
flock -n 9
stage="$(mktemp -d)"
trap 'rm -f -- "$stage"/{old-root,old-dispatch,old-rule,new-root,new-dispatch,new-rule}; rmdir -- "$stage"' EXIT
cat > "$stage/old-root" <<'OLD_ROOT'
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
OLD_ROOT
cat > "$stage/old-dispatch" <<'OLD_DISPATCH'
#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND-}" in
  check) printf '%s\n' HAPP_SSH_OK ;;
  verify-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root verify ;;
  ensure-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root apply ;;
  *) printf '%s\n' 'STOP: command not allowed' >&2; exit 64 ;;
esac
OLD_DISPATCH
cat > "$stage/old-rule" <<'OLD_RULE'
evermore-deploy ALL=(root) NOPASSWD: /usr/local/libexec/evermore-happ-label-root verify, /usr/local/libexec/evermore-happ-label-root apply
OLD_RULE

cmp -s "$ROOT" "$stage/old-root" && cmp -s "$WRAP" "$stage/old-dispatch" && cmp -s "$RULE" "$stage/old-rule" || { echo 'STOP: existing flag automation does not match the reviewed version' >&2; exit 1; }
cat > "$stage/new-root" <<'NEW_ROOT'
#!/usr/bin/python3 -I
"""Fixed-scope Happ label language switch."""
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
ENGLISH = '🇸🇪 Sweden (Backup)'.encode()
LABELS = {
    'ru': "LABELS = {'de':'🇩🇪 Германия', 'nl':'🇳🇱 Нидерланды'}".encode(),
    'en': "LABELS = {'de':'🇩🇪 Germany', 'nl':'🇳🇱 Netherlands'}".encode(),
}
FLEET_LINE = re.compile(rb"(?m)^LABELS[ \t]*=[^\r\n]*$")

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
        fleet = list(FLEET_LINE.finditer(current))
        need(len(matches) == 1 and len(fleet) == 1, 'unexpected label layout')
        current_se = matches[0][1]
        current_fleet = fleet[0][0]
        if current_fleet == LABELS['ru'] and current_se in (PLAIN, DESIRED):
            current_lang = 'ru'
        elif current_fleet == LABELS['en'] and current_se == ENGLISH:
            current_lang = 'en'
        else:
            raise ValueError('unknown or mixed label language')
        active()
        if mode == 'verify':
            print('HAPP_FLAG_READY')
            return
        if mode == 'verify-labels':
            print('HAPP_LABELS_' + current_lang.upper())
            return
        if mode == 'apply' and current_se in (DESIRED, ENGLISH):
            print('HAPP_FLAG_ALREADY_SET')
            return
        lang = 'ru' if mode == 'apply' else mode
        wanted_se = DESIRED if lang == 'ru' else ENGLISH
        wanted_fleet = LABELS[lang]
        if current_se == wanted_se and current_fleet == wanted_fleet:
            print('HAPP_LABELS_' + lang.upper())
            return
        lo, hi = matches[0].span(1)
        changed = current[:lo] + wanted_se + current[hi:]
        changed = FLEET_LINE.sub(lambda _: wanted_fleet, changed, count=1)
        new_hash = sha(changed)
        before = f"NEW='{old_hash}'".encode()
        anchor = b'PREVIOUS={\n'
        need(controller.count(before) == 1 and controller.count(anchor) == 1,
             'controller does not have the expected upgrade structure')
        previous = f"    '{old_hash}':'{sha(controller)}',\n".encode()
        previous_line = re.compile(rb"(?m)^[ \t]*'" + old_hash.encode() + rb"':'[0-9a-f]{64}',[ \t]*\n")
        count = len(previous_line.findall(controller))
        need(count <= 1, 'duplicate rollback metadata')
        pinned = controller.replace(before, f"NEW='{new_hash}'".encode())
        updated = (previous_line.sub(lambda _: previous, pinned, count=1) if count
                   else pinned.replace(anchor, anchor + previous))
        compile(changed, str(APP), 'exec')
        compile(updated, str(CLI), 'exec')
        with tempfile.TemporaryDirectory(prefix='happ-flag-') as tmp:
            staged = Path(tmp)/'evermore-nodes'
            staged.write_bytes(updated)
            runpy.run_path(str(staged))['upgrade_feed'](changed)
        need(APP.read_bytes() == changed and (HOME/'server.py').read_bytes() == changed
             and CLI.read_bytes() == updated, 'installed files failed verification')
        active()
        print('HAPP_FLAG_APPLIED' if mode == 'apply' else 'HAPP_LABELS_' + lang.upper())

if __name__ == '__main__':
    try:
        need(len(sys.argv) == 2 and sys.argv[1] in ('verify','apply','verify-labels','ru','en'), 'operation not allowed')
        main(sys.argv[1])
    except subprocess.CalledProcessError:
        sys.exit('STOP: Happ service or its update check failed')
    except Exception as exc:
        sys.exit('STOP: ' + str(exc))
NEW_ROOT
cat > "$stage/new-dispatch" <<'NEW_DISPATCH'
#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND-}" in
  check) printf '%s\n' HAPP_SSH_OK ;;
  verify-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root verify ;;
  ensure-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root apply ;;
  verify-label-language) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root verify-labels ;;
  set-label-language-ru) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root ru ;;
  set-label-language-en) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root en ;;
  *) printf '%s\n' 'STOP: command not allowed' >&2; exit 64 ;;
esac
NEW_DISPATCH
cat > "$stage/new-rule" <<'NEW_RULE'
evermore-deploy ALL=(root) NOPASSWD: /usr/local/libexec/evermore-happ-label-root verify, /usr/local/libexec/evermore-happ-label-root apply, /usr/local/libexec/evermore-happ-label-root verify-labels, /usr/local/libexec/evermore-happ-label-root ru, /usr/local/libexec/evermore-happ-label-root en
NEW_RULE

/usr/sbin/visudo -c -f "$stage/new-rule" >/dev/null
/bin/sh -n "$stage/new-dispatch"
/usr/bin/python3 -I "$stage/new-root" verify-labels
put() {
    local temporary
    temporary="$(mktemp -- "${2}.XXXXXX")" || return 1
    if ! install -o root -g root -m "$3" -- "$1" "$temporary" || ! mv -fT -- "$temporary" "$2"; then
        rm -f -- "$temporary"
        return 1
    fi
}
if ! { put "$stage/new-rule" "$RULE" 0440 && put "$stage/new-root" "$ROOT" 0755 &&
       put "$stage/new-dispatch" "$WRAP" 0755 &&
       sudo -n -u evermore-deploy /usr/bin/env SSH_ORIGINAL_COMMAND=verify-label-language "$WRAP"; }; then
    put "$stage/old-dispatch" "$WRAP" 0755
    put "$stage/old-root" "$ROOT" 0755
    put "$stage/old-rule" "$RULE" 0440
    echo 'STOP: language setup failed; original flag automation restored' >&2
    exit 1
fi
echo HAPP_LANGUAGE_AUTOMATION_READY
