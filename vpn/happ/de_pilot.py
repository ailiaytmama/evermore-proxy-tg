#!/usr/bin/python3 -I
"""Optional DE HTTPS endpoint. No edits to the fleet, bot, database or Xray."""
import http.client as hc
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import ipaddress,os,re,socket,ssl,subprocess,sys,tempfile,threading,time
from pathlib import Path

F=Path('/var/lib/evermore-fleet')
D=Path('/var/lib/evermore-de-feed')
CLI=Path('/usr/local/sbin/evermore-de-feed')
UNIT=Path('/etc/systemd/system')
SERVICE='evermore-de-feed.service'
CERT='evermore-de-cert.service'
TIMER='evermore-de-cert.timer'
REQUEST=('X-HWID','User-Agent','X-Device-OS','X-Device-Model')
RESPONSE=('Content-Type','Content-Disposition','Profile-Title','Profile-Update-Interval','Subscription-Userinfo')

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_error(self,code,*args,**kwargs):
        self.answer(code,{},b'',0)
    def answer(self,code,headers,body,size):
        self.close_connection=True
        self.send_response_only(code)
        for key in RESPONSE:
            if key in headers: self.send_header(key,headers[key])
        self.send_header('Cache-Control','private, no-store')
        self.send_header('Content-Length',str(size))
        self.send_header('Connection','close')
        self.end_headers()
        if self.command=='GET': self.wfile.write(body)
    def do_GET(self):
        path=self.path.partition('?')[0]
        if path!='/health' and not re.fullmatch('/sub/[0-9a-f]{64}/?',path):
            return self.send_error(404)
        headers={'Connection':'close'}
        for key in REQUEST:
            if key in self.headers:
                value=self.headers[key]
                if len(value)>1024 or '\r' in value or '\n' in value or len(self.headers.get_all(key))!=1:
                    return self.send_error(400)
                headers[key]=value
        conn=hc.HTTPSConnection(*self.server.upstream,timeout=10,context=self.server.trust)
        try:
            conn.request(self.command,path,headers=headers)
            r=conn.getresponse()
            size=int(r.getheader('Content-Length','-1'))
            if not 0<=size<=131072 or r.status not in (200,403,404,503):
                return self.send_error(502)
            body=r.read()
            if self.command=='GET' and len(body)!=size: return self.send_error(502)
            out={k:r.getheader(k) for k in RESPONSE if r.getheader(k) is not None}
        except TimeoutError:
            return self.send_error(504)
        except (OSError,ValueError,hc.HTTPException):
            return self.send_error(502)
        finally:
            conn.close()
        self.answer(r.status,out,body,size)
    do_HEAD=do_GET

class Relay(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=64
    def __init__(self,addr,upstream,cert,key,trust=None):
        self.upstream=upstream
        self.trust=trust or ssl.create_default_context()
        self.tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(cert,key)
        self.tls.set_alpn_protocols(['http/1.1'])
        self.slots=threading.BoundedSemaphore(32)
        super().__init__(addr,Handler)
    def process_request(self,request,address):
        if not self.slots.acquire(False):
            request.close()
            return
        try: super().process_request(request,address)
        except Exception:
            self.slots.release()
            raise
    def process_request_thread(self,request,address):
        try:
            request.settimeout(8)
            with self.tls.wrap_socket(request,server_side=True) as secure:
                self.finish_request(secure,address)
        except Exception:
            pass  # No bearer paths, IPs or headers in logs.
        finally:
            request.close()
            self.slots.release()
    def handle_error(self,*a): pass

def require(test,msg):
    if not test: raise RuntimeError(msg)

def ip(value):
    addr=ipaddress.IPv4Address(value)
    require(addr.is_global and not addr.is_multicast,'Public IPv4 required')
    return str(addr)

def run(*args,timeout=30):
    return subprocess.check_output(args,timeout=timeout,text=True).strip()

def save(path,data,mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(),mode)
    os.replace(f.name,path)

def units(origin):
    return {SERVICE:f'''[Unit]
Description=Evermore DE subscription pilot
After=network-online.target
Wants=network-online.target
[Service]
DynamicUser=yes
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
MemoryMax=128M
LoadCredential=cert:{D}/cert
LoadCredential=key:{D}/key
ExecStart=/usr/bin/python3 -IB {CLI} serve {origin}
Restart=on-failure
RestartSec=5
[Install]
WantedBy=multi-user.target
''',CERT:f'''[Unit]
Description=Evermore DE certificate
After=docker.service network-online.target
Requires=docker.service
[Service]
Type=oneshot
TimeoutStartSec=300
ExecStart=/usr/bin/python3 -IB {CLI} renew
ExecStopPost=/usr/bin/python3 -IB {CLI} clean
''',TIMER:'''[Unit]
Description=Check Evermore DE certificate
[Timer]
OnBootSec=15min
OnUnitActiveSec=8h
[Install]
WantedBy=timers.target
'''}

NGINX=b'''worker_processes 1;
error_log /dev/null emerg;
events { worker_connections 512; }
http {
 access_log off;
 server {
  listen 18089;
  location ^~ /.well-known/acme-challenge/ { root /challenge; }
  location / {
   proxy_pass http://127.0.0.1:80;
   proxy_http_version 1.1;
   proxy_set_header Host $http_host;
   proxy_set_header Upgrade $http_upgrade;
   proxy_set_header Connection "upgrade";
   proxy_read_timeout 1h;
  }
 }
}
'''
LABEL='evermore.de.acme'
PROXY='evermore-de-challenge'
CLIENT='evermore-de-certbot'
def rules(address):
    return [('filter','INPUT','-p tcp --dport 18089 -m conntrack --ctorigdstport 80 --ctorigdst '+address+' -m comment --comment evermore-de-acme -j ACCEPT'),
            ('nat','PREROUTING','-p tcp -d '+address+' --dport 80 -m comment --comment evermore-de-acme -j REDIRECT --to-ports 18089')]

def cleanup():
    if not (D/'ip').exists(): return
    for table,chain,rule in reversed(rules(ip((D/'ip').read_text()))):
        cmd=['iptables','-w','5','-t',table]
        result=subprocess.run(cmd+['-C',chain]+rule.split(),stderr=subprocess.DEVNULL)
        require(result.returncode in (0,1),'iptables unavailable')
        if not result.returncode: run(*cmd,'-D',chain,*rule.split())
    for name in (PROXY,CLIENT):
        ids=run('docker','ps','-aq','--filter','name=^/'+name+'$','--filter','label='+LABEL+'=1')
        if ids: run('docker','rm','-f',*ids.split())

def issue(address):
    cleanup()
    with socket.socket() as test: test.bind(('0.0.0.0',18089))
    www=D/'web'
    probe=www/'.well-known/acme-challenge/probe'
    probe.parent.mkdir(mode=0o755,parents=True,exist_ok=True)
    for p in (www,probe.parent.parent,probe.parent): p.chmod(0o755)
    save(probe,b'check',0o644)
    save(D/'nginx.conf',NGINX,0o644)
    (D/'le').mkdir(exist_ok=True,mode=0o700)
    for image in ('certbot/certbot:latest','nginx:alpine'):
        if not run('docker','image','ls','-q',image):
            run('docker','pull',image,timeout=90)
    try:
        run('docker','run','--rm','-d','--network','host','--name',PROXY,'--label',LABEL+'=1',
            '-v',str(www)+':/challenge:ro','-v',str(D/'nginx.conf')+':/etc/nginx/nginx.conf:ro','nginx:alpine')
        require(run('curl','-q','--noproxy','*','-fs','--retry','5','--retry-connrefused','--retry-delay','1','--max-time','3',
            'http://127.0.0.1:18089/.well-known/acme-challenge/probe')=='check','ACME probe failed')
        for table,chain,rule in rules(address):
            run('iptables','-w','5','-t',table,'-I',chain,'1',*rule.split())
        run('docker','run','--rm','--name',CLIENT,'--label',LABEL+'=1',
            '-v',str(D/'le')+':/etc/letsencrypt','-v',str(www)+':/challenge',
            'certbot/certbot:latest','certonly','--non-interactive','--agree-tos','--register-unsafely-without-email',
            '--cert-name','evermore-de','--preferred-profile','shortlived','--webroot','-w','/challenge',
            '--ip-address',address,'--force-renewal',timeout=90)
    finally:
        cleanup()

def renew():
    address=ip((D/'ip').read_text())
    folder=D/'le/live/evermore-de'
    cert,key=folder/'fullchain.pem',folder/'privkey.pem'
    if not cert.exists() or subprocess.run(['openssl','x509','-noout','-in',cert,'-checkend','172800']).returncode:
        issue(address)
    run('openssl','verify','-verify_ip',address,'-untrusted',cert,cert)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert,key)
    if any(not (D/n).exists() or (D/n).read_bytes()!=p.read_bytes() for n,p in [('key',key),('cert',cert)]):
        save(D/'key',key.read_bytes())
        save(D/'cert',cert.read_bytes())
        run('systemctl','try-restart',SERVICE)

def check(address):
    args=('curl','-q','--noproxy','*','-sS','--connect-to',address+':443:127.0.0.1:443','--max-time','14')
    require(run(*args,'--retry','4','--retry-delay','1','--retry-connrefused','-f','https://'+address+'/health',timeout=80)=='ok','DE health failed')
    require(run(*args,'-o','/dev/null','-w','%{http_code}','https://'+address+'/sub/'+'0'*64)=='404','Unexpected subscription response')

def off():
    run('systemctl','disable','--now',TIMER)
    run('systemctl','stop',CERT)
    run('systemctl','disable','--now',SERVICE)
    cleanup()
    print('DE PILOT OFF')

def install(address,origin):
    require((F/'role').read_text().strip()=='de' and (F/'identity').read_text().split()[:2]==['de',origin],
            'Только немецкий узел Evermore')
    require(not (Path('/etc/evermore/bot.db')).exists(),'Main server refused')
    require(address!=origin and address in [a.split('/')[0] for a in run('ip','-4','-o','addr','show').split() if '/' in a],'Wrong host address')
    require(run('docker','inspect','--format','{{.State.Running}}','evermore-region')=='true','Region offline')
    require(run('curl','-q','--noproxy','*','-fsS','--max-time','10','https://'+origin+':9443/health')=='ok','DE to SE failed')
    same=CLI.is_file() and CLI.read_bytes()==Path(__file__).read_bytes() and (D/'ip').is_file() and (D/'ip').read_text()==address
    if not same:
        require(not D.exists() and not CLI.exists() and not any((UNIT/n).exists() for n in units(origin)),'Pilot files already exist')
    if same and subprocess.run(['systemctl','is-active','--quiet',SERVICE]).returncode==0:
        check(address)
        run('systemctl','enable','--now',TIMER)
        print('DE HTTPS OK')
        return
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        test.bind(('0.0.0.0',443))
    D.mkdir(mode=0o700,exist_ok=True)
    save(D/'ip',address.encode())
    save(CLI,Path(__file__).read_bytes(),0o755)
    for n,data in units(origin).items(): save(UNIT/n,data.encode(),0o644)
    run('systemctl','daemon-reload')
    try:
        run('systemctl','start',CERT,timeout=330)
        run('systemctl','start',SERVICE)
        check(address)
        run('systemctl','enable',SERVICE)
        run('systemctl','enable','--now',TIMER)
    except Exception:
        off()
        raise
    print('DE HTTPS OK')

if __name__=='__main__':
    os.umask(0o077)
    args=sys.argv[1:]
    try:
        if len(args)==2 and args[0]=='serve':
            c=Path(os.environ['CREDENTIALS_DIRECTORY'])
            Relay(('0.0.0.0',443),(ip(args[1]),9443),c/'cert',c/'key').serve_forever()
        else:
            require(os.geteuid()==0,'root required')
            if args==['off']: off()
            elif args==['renew']: renew()
            elif args==['clean']: cleanup()
            elif len(args)==3 and args[0]=='install': install(ip(args[1]),ip(args[2]))
            else: raise ValueError('install DE_IP MAIN_IP | off')
    except subprocess.SubprocessError as e:
        print('STOP',type(e).__name__,e.cmd[:3])
        sys.exit(1)
    except Exception as e:
        print('STOP',type(e).__name__,str(e)[:140])
        sys.exit(1)
