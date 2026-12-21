"""One-time, idempotent label migration for the HAPP DE/NL controller."""
import fcntl
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

HOME = Path('/var/lib/evermore-fleet')
APP = Path('/opt/evermore-happ/server.py')
CLI = Path('/usr/local/sbin/evermore-nodes')
BEFORE = '8180fdd84dfc6150942a881540bd1bf58e96f0955f8f628bcb237698fdc044bf'
BRACKETED = 'f0a62021e701cd32cbe864050d3816136ad0cb2be84c9edb5360c6ade19c8f86'
CLI_BEFORE = '751d94177b6b70034d33bd08de54b3607c40d56d0f25321b9ae7e2d8b056448b'
CLI_BRACKETED = 'c6ed84c3702782bc5315a8995f22dfa248f64c33880942a591f942fd83a6aa44'

AFTER = '83f68a914eb5d6aa309aeb6c870dd841da938753463d8a4f6a321bf0e8b94316'
CLI_AFTER = 'f833f989b09c80616bf4e3fbccc62c045ac53837778af9901233963f2daf47ec'

def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        os.fchmod(tmp.fileno(), path.stat().st_mode & 0o777)
    os.replace(tmp.name, path)

def refresh():
    subprocess.run(['systemctl','restart','evermore-happ-export.service'],check=True,timeout=35)

def migrate():
    if (HOME/'role').read_text().strip() != 'main' or (HOME/'disabled').exists():
        raise SystemExit('Запустите на основном сервере с включёнными регионами.')
    with (HOME/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        edits = {}
        for path in (HOME/'server.py', CLI, APP):
            data = path.read_bytes()
            if path == CLI:
                before, after = (CLI_BEFORE, CLI_BRACKETED), CLI_AFTER
                updated = data.replace(BEFORE.encode(), AFTER.encode()).replace(BRACKETED.encode(), AFTER.encode())
            else:
                before, after = (BEFORE, BRACKETED), AFTER
                updated = data
                for label in ('🇸🇪 Швеция','[Швеция • резерв]'):
                    updated = updated.replace(f"ps='{label}'".encode(), "ps='Швеция резерв'".encode())
            if path.is_symlink() or hashlib.sha256(data).hexdigest() not in (*before,after) or hashlib.sha256(updated).hexdigest()!=after:
                raise SystemExit('Версия отличается, изменений нет. Проверьте '+str(path))
            if data != updated:
                compile(updated, str(path), 'exec')
                edits[path] = (data, updated)
        changed = []
        try:
            for path, (_, updated) in edits.items():
                write(path, updated)
                changed.append(path)
            refresh()
        except BaseException:
            for path in reversed(changed):
                write(path, edits[path][0])
            if changed:
                refresh()
            raise
    print('OK — Швеция резерв')

if __name__ == '__main__':
    if os.getuid() != 0:
        raise SystemExit('Войдите как root')
    migrate()
