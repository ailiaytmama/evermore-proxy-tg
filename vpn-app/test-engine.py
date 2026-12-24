#!/usr/bin/env python3
"""Проверка протоколов приложения настоящим Xray, без интернета и рабочих серверов.

  XRAY=/путь/к/xray python3 vpn-app/test-engine.py

Нужен Xray, собранный с xray-mux.patch: с обычным не пройдёт проверка паузы видео.

Поднимает локальный сервер со всеми протоколами, просит код приложения собрать
конфиги (ProfileTest.exportForEngine), запускает каждый и качает через него
тестовый файл по TCP и пакет по UDP.
"""
import base64, http.server, json, os, pathlib, re, shutil, socket, socketserver, struct, subprocess, sys, tempfile, threading, time, urllib.parse

XRAY = os.environ.get('XRAY') or shutil.which('xray') or sys.exit('Укажите XRAY=/путь/к/xray')
HERE = pathlib.Path(__file__).resolve().parent
DIR = pathlib.Path(tempfile.mkdtemp(prefix='evm-engine-'))
ID = '11111111-1111-4111-8111-111111111111'
BODY = os.urandom(300_000)
procs = []


def x(*a):
    return subprocess.run([XRAY, *a], capture_output=True, text=True, check=True).stdout


def pair(text):
    return [line.split(':', 1)[1].strip() for line in text.strip().splitlines()[:2]]


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/video':  # длинный поток для проверки паузы
            self.send_response(200); self.end_headers()
            try:
                for _ in range(80): self.wfile.write(BODY)
            except OSError: pass
            return
        self.send_response(200); self.send_header('Content-Length', str(len(BODY))); self.end_headers(); self.wfile.write(BODY)

    def log_message(self, *a): pass


class Echo(socketserver.BaseRequestHandler):
    def handle(self): self.request[1].sendto(b'echo:' + self.request[0], self.client_address)


def wait(port):
    for _ in range(80):
        try: socket.create_connection(('127.0.0.1', port), .3).close(); return
        except OSError: time.sleep(.1)
    raise SystemExit(f'порт {port} не открылся')


# Адрес этой машины: через WireGuard на 127.0.0.1 попасть нельзя.
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
    s.connect(('192.0.2.1', 9)); LAN = s.getsockname()[0]

web = http.server.ThreadingHTTPServer(('0.0.0.0', 0), Page); threading.Thread(target=web.serve_forever, daemon=True).start()
udp = socketserver.ThreadingUDPServer(('0.0.0.0', 0), Echo); threading.Thread(target=udp.serve_forever, daemon=True).start()

subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '2', '-subj', '/CN=test.local',
                '-addext', 'subjectAltName=DNS:test.local', '-keyout', DIR/'key.pem', '-out', DIR/'cert.pem'], check=True, capture_output=True)
# Reality подменяет сертификат сайта своим, поэтому у сайта он должен быть не короче — берём RSA-4096.
subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:4096', '-nodes', '-days', '2', '-subj', '/CN=test.local',
                '-addext', 'subjectAltName=DNS:test.local', '-keyout', DIR/'site.key', '-out', DIR/'site.pem'], check=True, capture_output=True)
der = subprocess.run(['openssl', 'x509', '-in', DIR/'cert.pem', '-outform', 'der'], check=True, capture_output=True).stdout
import hashlib
PIN = hashlib.sha256(der).hexdigest()
procs.append(subprocess.Popen(['openssl', 's_server', '-accept', '22443', '-tls1_3', '-key', DIR/'site.key', '-cert', DIR/'site.pem', '-www', '-quiet', '-alpn', 'h2,http/1.1'],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
wait(22443)

priv, pub = pair(x('x25519'))
spriv, spub = pair(x('wg')); cpriv, cpub = pair(x('wg'))
SS = base64.b64encode(os.urandom(16)).decode()
reality = dict(show=False, target='127.0.0.1:22443', serverNames=['test.local'], privateKey=priv, shortIds=['ab12'])
tls = dict(certificates=[dict(certificateFile=str(DIR/'cert.pem'), keyFile=str(DIR/'key.pem'))])
hy_tls = dict(tls, alpn=['h3'])
vless = dict(clients=[dict(id=ID)], decryption='none')


def inb(port, proto, settings, **stream):
    return dict(listen='127.0.0.1', port=port, protocol=proto, settings=settings, streamSettings=stream)


server = dict(log=dict(loglevel='warning'), inbounds=[
    inb(22001, 'vmess', dict(clients=[dict(id=ID)]), network='ws', wsSettings=dict(path='/evm')),
    inb(22002, 'vless', vless, network='grpc', security='reality', realitySettings=reality, grpcSettings=dict(serviceName='evm')),
    inb(22003, 'vless', dict(clients=[dict(id=ID, flow='xtls-rprx-vision')], decryption='none'), network='tcp', security='reality', realitySettings=reality),
    inb(22004, 'vless', vless, network='xhttp', security='reality', realitySettings=reality, xhttpSettings=dict(path='/x')),
    inb(22005, 'trojan', dict(clients=[dict(password='p+w')]), network='tcp', security='tls', tlsSettings=tls),
    dict(listen='127.0.0.1', port=22006, protocol='shadowsocks', settings=dict(method='2022-blake3-aes-128-gcm', password=SS, network='tcp,udp')),
    dict(listen='127.0.0.1', port=22007, protocol='wireguard', settings=dict(secretKey=spriv, address=['10.9.0.1/32'], noKernelTun=True,
                                                                        peers=[dict(publicKey=cpub, allowedIPs=['10.9.0.2/32'])])),
    inb(22008, 'hysteria', dict(version=2, users=[dict(auth='hy pass')]), network='hysteria', security='tls', tlsSettings=hy_tls,
        hysteriaSettings=dict(version=2), finalmask=dict(udp=[dict(type='salamander', settings=dict(password='obfs-key'))])),
], outbounds=[dict(protocol='freedom', settings=dict(finalRules=[dict(action='allow')]))])
(DIR/'server.json').write_text(json.dumps(server))

q = urllib.parse.quote
happ = lambda name, out, **kw: json.dumps(dict(remarks=name, inbounds=[dict(tag='socks', port=10808, protocol='socks')],
    outbounds=[dict(out, tag='proxy'), dict(tag='direct', protocol='freedom'), dict(tag='block', protocol='blackhole')], **kw))
ws_out = dict(protocol='vmess', settings=dict(vnext=[dict(address='127.0.0.1', port=22001, users=[dict(id=ID, security='auto')])]),
              streamSettings=dict(network='ws', wsSettings=dict(path='/evm')))
rs = dict(serverName='test.local', fingerprint='chrome', publicKey=pub, shortId='ab12')
geo = dict(routing=dict(rules=[dict(type='field', domain=['geosite:category-ads-all'], outboundTag='block'), dict(type='field', network='tcp,udp', outboundTag='proxy')]))
grpc_out = lambda host: dict(protocol='vless', settings=dict(vnext=[dict(address=host, port=22002, users=[dict(id=ID, encryption='none')])]),
              streamSettings=dict(network='grpc', security='reality', realitySettings=rs, grpcSettings=dict(serviceName='evm')))
wg_out = dict(protocol='wireguard', settings=dict(secretKey=cpriv, address=['10.9.0.2/32'], peers=[dict(publicKey=spub, endpoint='127.0.0.1:22007')], mtu=1280))
R = f'security=reality&sni=test.local&fp=chrome&pbk={pub}&sid=ab12'
profiles = [
    happ('🇸🇪 JSON', ws_out), happ('🇸🇪 JSON', grpc_out('127.0.0.1'), **geo), happ('🇩🇪 JSON', wg_out),
    happ('🇩🇪 JSON по имени', grpc_out('node.example.test')),
    f'vmess://{ID}@127.0.0.1:22001?type=ws&path=%2Fevm#Ссылка',
    f'vless://{ID}@127.0.0.1:22002?type=grpc&serviceName=evm&{R}#Ссылка',
    f'vless://{ID}@127.0.0.1:22003?type=tcp&flow=xtls-rprx-vision&{R}#Ссылка',
    f'vless://{ID}@127.0.0.1:22004?type=xhttp&path=%2Fx&{R}#Ссылка',
    happ('JSON', dict(protocol='trojan', settings=dict(servers=[dict(address='127.0.0.1', port=22005, password='p+w')]),
                      streamSettings=dict(network='tcp', security='tls', tlsSettings=dict(serverName='test.local', pinnedPeerCertSha256=PIN, allowInsecure=True)))),
    f'ss://2022-blake3-aes-128-gcm:{q(SS, safe="")}@127.0.0.1:22006#Ссылка',
    f'wireguard://{q(cpriv, safe="")}@127.0.0.1:22007?publickey={q(spub, safe="")}&address=10.9.0.2%2F32&mtu=1280#Ссылка',
    f'hysteria2://hy%20pass@127.0.0.1:22008?sni=test.local&obfs=salamander&obfs-password=obfs-key&pinSHA256={PIN}#Ссылка',
]
(DIR/'profiles.json').write_text(json.dumps(profiles))


def socks(port, cmd):
    s = socket.create_connection(('127.0.0.1', port), 10); s.settimeout(12)
    s.sendall(b'\5\1\2'); assert s.recv(2) == b'\5\2', 'вход без пароля'
    s.sendall(b'\1\4user\6pass-1'); assert s.recv(2) == b'\1\0', 'пароль'
    ip = socket.inet_aton(LAN if cmd == 1 else '0.0.0.0')
    s.sendall(b'\5' + bytes([cmd]) + b'\0\1' + ip + struct.pack('>H', web.server_port if cmd == 1 else 0))
    r = s.recv(10); assert r[1] == 0, f'отказ {r[1]}'
    return s, struct.unpack('>H', r[8:10])[0]


def tcp(port):
    s, _ = socks(port, 1)
    t = time.time(); s.sendall(b'GET / HTTP/1.1\r\nHost: t\r\nConnection: close\r\n\r\n')
    data = b''
    while not data.endswith(BODY) and (chunk := s.recv(65536)): data += chunk
    assert data.endswith(BODY), f'получено {len(data)} байт'
    return round((time.time() - t) * 1000)


def paused_video(port):
    """Плеер открыл два видео и перестал читать: остальные соединения обязаны работать."""
    held = []
    for _ in range(2):
        s, _ = socks(port, 1); s.sendall(b'GET /video HTTP/1.1\r\nHost: t\r\n\r\n'); held.append(s)
    time.sleep(1)
    try:
        for _ in range(3): tcp(port)
    except OSError as e: raise AssertionError('видео на паузе остановило остальные соединения') from e
    finally: [s.close() for s in held]


def udp_check(port):
    s, relay = socks(port, 3)
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.settimeout(6)
    head = b'\0\0\0\1' + socket.inet_aton(LAN) + struct.pack('>H', udp.server_address[1])
    u.sendto(head + b'hi', ('127.0.0.1', relay))
    assert u.recv(2000).endswith(b'echo:hi')


bad = 0
try:
    log = open(DIR/'server.log', 'w')
    procs.append(subprocess.Popen([XRAY, 'run', '-c', DIR/'server.json'], stdout=log, stderr=log)); wait(22001)
    if not os.environ.get('SKIP_GRADLE'):
        cmd = [str(HERE/'gradlew'), '-p', str(HERE), '--no-daemon', '-q', *os.environ.get('GRADLE_ARGS', '').split(),
               ':app:testDebugUnitTest', '--tests', '*ProfileTest*', '--rerun']
        subprocess.run(cmd, check=True, env=dict(os.environ, EVM_E2E_DIR=str(DIR)))
    for i in range(len(profiles)):
        c = json.loads((DIR/f'client-{i}.json').read_text())
        (DIR/'c.json').write_text(json.dumps(c['config']))
        clog = open(DIR/f'client-{i}.log', 'w+')
        p = subprocess.Popen([XRAY, 'run', '-c', DIR/'c.json'], stdout=clog, stderr=clog)
        try:
            wait(21000 + i); ms = tcp(21000 + i); udp_check(21000 + i); paused_video(21000 + i)
            print(f'PASS {c["name"]}: 300 КБ за {ms} мс, UDP есть, пауза видео не мешает')
        except (Exception, SystemExit) as e:
            bad += 1; clog.seek(0)
            print(f'FAIL {c["name"]}: {type(e).__name__} {e}\n' + ''.join(clog.readlines()[-8:]))
        finally:
            p.kill(); p.wait()
finally:
    for p in procs: p.kill()
if bad: sys.exit(f'Не прошло: {bad}. Журналы: {DIR}')
shutil.rmtree(DIR)
print('Все протоколы работают')
