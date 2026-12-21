"""Private HAPP feed. Only the local exporter can read the bot DB."""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import socket
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore

BASE = Path('/etc/evermore')
DATA = Path('/run/evermore-happ/profiles.json')


FLEET = Path('/var/lib/evermore-fleet')
LABELS = {'de':'🇩🇪 Германия', 'nl':'🇳🇱 Нидерланды'}


def satellite_id(client, site):
    # A regional server never receives the original VMess ID.
    raw = hmac.digest(uuid.UUID(client).bytes, ('evermore-v1/'+site).encode(), 'sha256')
    return str(uuid.UUID(bytes=raw[:16], version=4))


def regions(directory, now):
    for site, name in LABELS.items():
        try:
            state = json.loads((directory/(site+'.json')).read_text())
            ip = str(ipaddress.IPv4Address(state['ip']))
            if not re.fullmatch('/[a-f0-9]{32}',state['path']):
                continue
            live = 0 <= now-state['seen'] < 90
            yield site, name, ip, state['path'], live, state['usage']
        except (OSError, KeyError, TypeError, ValueError):
            continue


def export(base=BASE, target=DATA, meter=None, fleet=FLEET):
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
    protected = (base/'devices.enabled').exists()
    profiles = {}
    now=int(time.time())
    nodes = list(regions(fleet, now)) if protected else []
    def profile(client):
        cfg = dict(v='2', ps='Швеция резерв', add=ip, port='80', id=client, aid='0',
                   scy='auto', net='ws', type='none', host='', path=path, tls='')
        entries = [cfg]
        for site, name, address, ws, live, _ in nodes:
            if live:
                entries.append(dict(cfg, ps=name, add=address, path=ws, id=satellite_id(client,site)))
        lines = [b'vmess://' + base64.b64encode(
            json.dumps(c, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        ) for c in entries]
        return base64.b64encode(b'\n'.join(lines)).decode()
    with sqlite3.connect((base/'bot.db').as_uri()+'?mode=ro', uri=True) as db:
        db.execute('BEGIN')
        records=db.execute("SELECT id,uuid,expires FROM users WHERE uuid IS NOT NULL AND expires>?",(now,)).fetchall()
        for uid,key,expiry in records:
            if uuid.UUID(key).version != 4:
                continue
            token = hashlib.sha256(('evermore-happ-v1:'+key).encode()).hexdigest()
            usage = list(totals.get(hashlib.sha256(key.encode()).hexdigest(),[0,0]))
            if not protected:
                profiles[token]=[int(expiry),profile(key),*usage]
                continue
            access={}
            ends=[r[0] for r in db.execute('SELECT until_ts FROM device_terms WHERE uid=? AND until_ts>? ORDER BY until_ts DESC',(uid,now))]
            deadlines=ends
            kinds=set()
            for hw,client,retired,platform in db.execute('SELECT fingerprint,key,retired,platform FROM bindings WHERE uid=? ORDER BY id',(uid,)):
                counters=totals.get(hashlib.sha256(client.encode()).hexdigest(),[0,0])
                usage=[a+b for a,b in zip(usage,counters)]
                for site, _, _, _, _, counters_by_id in nodes:
                    label = hashlib.sha256(satellite_id(client,site).encode()).hexdigest()
                    counts = counters_by_id.get(label,[0,0])
                    usage = [a+b for a,b in zip(usage,counts)]
                if not retired and hw!='native':
                    kind='PC' if platform in ('Windows','macOS','Linux','PC') else ('TV' if platform=='TV' else 'phone')
                    if kind in kinds:
                        if not deadlines: continue
                        until=min(expiry,deadlines.pop(0))
                    else:
                        kinds.add(kind)
                        until=expiry
                    access[hw]=[until,profile(client)]
            profiles[token]=[int(expiry),access,*usage]
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(profiles))
    tmp.chmod(0o640)
    tmp.replace(target)


DEVICE_SOCKET='/run/evermore-devices.sock'
CHECK = Path('/run/evermore-happ-check')


def trace(event):
    # Short operator-initiated test. Never include request data or exceptions.
    try:
        if 0 <= time.time() - CHECK.stat().st_mtime < 180:
            print('HAPP-CHECK', event, flush=True)
    except OSError:
        pass


def authorize(headers,token,access):
    hw=headers.get('X-HWID','').strip()
    if not re.fullmatch(r'[a-zA-Z0-9_=:.-]{8,160}',hw):
        trace('device=invalid' if hw else 'device=missing')
        return None
    fingerprint=hashlib.sha256((token+':'+hw).encode()).hexdigest()
    item=access.get(fingerprint)
    if item and item[0]>time.time():
        return item[1]
    trace('device=checking')
    info=' '.join(headers.get(k,'') for k in ('X-Device-OS','X-Device-Model','User-Agent')).lower()
    platform=next((name for pattern,name in (
        ('android tv|androidtv|smart.?tv|tvbox|tv box|apple.?tv|tvos|google tv|fire tv|bravia|shield|mi box|tizen|webos','TV'),
        ('iphone|ipad|ios','iOS'),('android','Android'),('windows|win32|win64','Windows'),
        ('mac os|macos|darwin','macOS'),('linux','Linux'),('desktop','PC'))
        if re.search(pattern,info)),'HAPP')
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        sock.settimeout(0.3)
        # A refusal may arrive before the first export. Never grant via this channel.
        replies=False
        if hasattr(sock,'recvfrom'):
            try:
                sock.bind(b'\0evermore-'+os.urandom(16).hex().encode())
                replies=True
            except OSError:
                pass
        sock.sendto(f'{token} {fingerprint} {platform}'.encode(),DEVICE_SOCKET)
        sock.settimeout(0.18)
        for _ in range(32):
            if replies:
                try:
                    decision,source=sock.recvfrom(8)
                    if source==DEVICE_SOCKET and decision==b'N':
                        trace('device=denied')
                        return None
                except socket.timeout:
                    pass
            else:
                time.sleep(0.18)
            row=json.loads(DATA.read_text()).get(token)
            if not row or row[0]<=time.time() or not isinstance(row[1],dict): break
            item=row[1].get(fingerprint)
            if item and item[0]>time.time(): return item[1]
    return None


class Handler(BaseHTTPRequestHandler):
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass  # Never log bearer URLs.

    def do_GET(self):
        started = time.monotonic()
        # Match only the path. Query data is never a token or a device credential.
        path, query, _ = self.path.partition('?')
        match = re.fullmatch(r'/sub/([0-9a-f]{64})/?', path)
        if match:
            route = 'subscription'
            token = match.group(1)
            if query or path.endswith('/'):
                trace('subscription variant=extra' if query else 'subscription variant=slash')
        elif path == '/health':
            route = 'health'
        elif path.startswith('/sub/') or path == '/sub':
            route = 'subscription-invalid'
        elif self.headers.get('X-HWID') or 'happ' in self.headers.get('User-Agent','').lower():
            route = 'client-other'
        else:
            route = 'other'
        trace(f'{self.command} {route}')
        status, body, expires = 404, b'', 0
        try:
            if time.time() - DATA.stat().st_mtime > 90:
                raise ValueError('expired snapshot')
            if route == 'health':
                status, body = 200, b'ok'
            elif match:
                record = json.loads(DATA.read_text()).get(token)
                if record and record[0] > time.time():
                    expires, feed = record[:2]
                    upload, download = record[2:4] if len(record)>=4 else (0,0)
                    if isinstance(feed,dict):
                        feed=authorize(self.headers,token,feed)
                    if feed:
                        # The original Android client decodes a single URI.
                        if self.headers.get('User-Agent','').startswith('Evermore-Android'):
                            feed = base64.b64encode(base64.b64decode(feed).splitlines()[0]).decode()
                        status, body = 200, feed.encode()
                    else:
                        status,expires=403,0
        except (ValueError, OSError):
            status = 503
        self.send_response(status)
        if status==403:
            print('HAPP: limit or activation delay' if self.headers.get('X-HWID') else 'HAPP: missing HWID',flush=True)
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('Connection', 'close')
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        if expires and status==200:
            self.send_header('Profile-Title', 'Evermore VPN')
            self.send_header('Content-Disposition', 'attachment; filename="Evermore VPN"')
            self.send_header('Profile-Update-Interval', '1')
            self.send_header('Subscription-Userinfo', f'upload={upload}; download={download}; total=0; expire={expires}')
        self.end_headers()
        if self.command == 'GET':
            # Keep each TLS write small, even for larger multi-region profiles.
            for offset in range(0, len(body), 1024):
                self.wfile.write(body[offset:offset+1024])
        elapsed = round(1000 * (time.monotonic()-started))
        trace(f'{self.command} {route} HTTP={status} ms={elapsed} bytes={len(body) if self.command=="GET" else 0}')

    do_HEAD = do_GET


class Server(ThreadingHTTPServer):
    request_queue_size = 128
    slots = BoundedSemaphore(32)

    def process_request(self, request, address):
        if not self.slots.acquire(False):
            trace('server=busy')
            request.close()
            return
        request.settimeout(8)
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        stage = 'TLS'
        try:
            with self.context.wrap_socket(request, server_side=True) as conn:
                stage = 'HTTP'
                trace('TLS=ok')
                self.finish_request(conn, address)
        except OSError as error:
            trace(f'{stage}={type(error).__name__}')
        finally:
            request.close()
            self.slots.release()


def serve(cert, key, addr=('0.0.0.0', 9443)):
    srv = Server(addr, Handler)
    srv.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv.context.set_alpn_protocols(['http/1.1'])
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
