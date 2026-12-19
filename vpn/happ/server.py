"""Private HAPP feed. Only the local exporter can read the bot DB."""
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore

BASE = Path('/etc/evermore')
DATA = Path('/run/evermore-happ/profiles.json')


def export(base=BASE, target=DATA, meter=None):
    totals = {}
    if meter:
        try:
            totals = meter['collect']()
        except (sqlite3.Error, OSError):
            print('HAPP: usage storage unavailable', file=sys.stderr)
    ip = str(ipaddress.IPv4Address((base/'ip').read_text().strip()))
    path = (base/'ws.path').read_text().strip()
    if not path.startswith('/') or not path.isprintable():
        raise ValueError('invalid WS path')
    with sqlite3.connect((base/'bot.db').as_uri()+'?mode=ro', uri=True) as db:
        records = db.execute('SELECT uuid, expires FROM users WHERE uuid IS NOT NULL AND expires > ?', (time.time(),)).fetchall()
    profiles = {}
    for key, expiry in records:
        if uuid.UUID(key).version != 4:
            continue
        token = hashlib.sha256(('evermore-happ-v1:'+key).encode()).hexdigest()
        cfg = dict(v='2', ps='Evermore VPN', add=ip, port='80', id=key, aid='0',
                   scy='auto', net='ws', type='none', host='', path=path, tls='')
        line = b'vmess://' + base64.b64encode(json.dumps(cfg).encode())
        usage = totals.get(hashlib.sha256(key.encode()).hexdigest(), [0,0])
        profiles[token] = [int(expiry), base64.b64encode(line).decode(), *usage]
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(profiles))
    tmp.chmod(0o640)
    tmp.replace(target)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log bearer URLs.

    def do_GET(self):
        status, body, expires = 404, b'', 0
        try:
            if time.time() - DATA.stat().st_mtime > 90:
                raise ValueError('expired snapshot')
            if self.path == '/health':
                status, body = 200, b'ok'
            elif re.fullmatch('/sub/[0-9a-f]{64}', self.path):
                record = json.loads(DATA.read_text()).get(self.path[5:])
                if record and record[0] > time.time():
                    expires, feed = record[:2]
                    upload, download = record[2:4] if len(record)>=4 else (0,0)
                    status, body = 200, feed.encode()
        except (ValueError, OSError):
            status = 503
        self.send_response(status)
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        if expires:
            self.send_header('Profile-Title', 'Evermore VPN')
            self.send_header('Profile-Update-Interval', '6')
            self.send_header('Subscription-Userinfo', f'upload={upload}; download={download}; total=0; expire={expires}')
        self.end_headers()
        if self.command == 'GET':
            self.wfile.write(body)

    do_HEAD = do_GET


class Server(ThreadingHTTPServer):
    slots = BoundedSemaphore(32)

    def process_request(self, request, address):
        if not self.slots.acquire(False):
            request.close()
            return
        request.settimeout(8)
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            with self.context.wrap_socket(request, server_side=True) as conn:
                self.finish_request(conn, address)
        except OSError:
            pass
        finally:
            request.close()
            self.slots.release()


def serve(cert, key, addr=('0.0.0.0', 9443)):
    srv = Server(addr, Handler)
    srv.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.context.load_cert_chain(cert, key)
    return srv


if __name__ == '__main__':
    if sys.argv[1:] == ['export']:
        import runpy
        script = Path(__file__).with_name('meter.py')
        meter = runpy.run_path(str(script)) if script.exists() else None
        export(meter=meter)
    else:
        cred = Path(os.environ['CREDENTIALS_DIRECTORY'])
        serve(cred/'cert', cred/'key').serve_forever()
