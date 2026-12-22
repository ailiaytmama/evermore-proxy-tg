#!/usr/bin/env bash
# Offline/local checks only. No live credentials, SSH or payment calls.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo 'Checking server Python and shell syntax'
python3 - <<'PY'
from pathlib import Path
for p in sorted(Path('vpn').rglob('*.py')):
    compile(p.read_bytes(), str(p), 'exec')
PY
find vpn -type f -name '*.sh' -print0 | xargs -0r -n1 bash -n

echo 'Checking executable inline JavaScript in the Mini App'
python3 - <<'PY'
from html.parser import HTMLParser
from pathlib import Path
import subprocess

class Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.active = None
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'script' and 'src' not in attrs:
            kind = (attrs.get('type') or '').strip().lower()
            if kind in ('', 'text/javascript', 'application/javascript', 'module'):
                self.active = (kind, [])

    def handle_endtag(self, tag):
        if tag == 'script' and self.active is not None:
            self.scripts.append(self.active)
            self.active = None

    def handle_data(self, data):
        if self.active is not None:
            self.active[1].append(data)

count = 0
for path in sorted(Path('docs/app').glob('*.html')):
    reader = Scripts()
    reader.feed(path.read_text(encoding='utf-8'))
    reader.close()
    if reader.active is not None:
        raise SystemExit(f'Unclosed inline script: {path}')
    for kind, body in reader.scripts:
        subprocess.run(['node', '--check', '--input-type=' +
                        ('module' if kind == 'module' else 'commonjs')],
                       input=''.join(body), text=True, check=True)
        count += 1
        print(f'PASS {path}', flush=True)
if count < 2:
    raise SystemExit('Expected inline scripts for both Mini App pages')
PY

echo 'Testing Mini App primary and backup HAPP subscription links'
node scripts/test-miniapp-happ.js
node scripts/test-miniapp-promo.js

echo 'Testing bot, referrals and mocked payment provider'
timeout 60s python3 -m unittest discover -s vpn/bot -p 'test_*.py'
for test in test.py test_devices.py test_happ_import.py test_yoo.py test_fleet.py; do
    echo "Testing Happ: $test"
    timeout 60s python3 "vpn/happ/$test"
done
