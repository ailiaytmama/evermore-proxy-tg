#!/usr/bin/python3 -I
"""Two optional HAPP regions. Root operator CLI for Ubuntu 24.04."""
import base64, concurrent.futures, fcntl, hashlib, importlib.util, ipaddress, json
import os, re, secrets, shlex, shutil, socket, subprocess, sys, tempfile, time, uuid
from pathlib import Path

HERE=Path(__file__).resolve()
HOME=Path('/var/lib/evermore-fleet')
CLI=Path('/usr/local/sbin/evermore-nodes')
APP=Path('/opt/evermore-happ/server.py')
BASE=Path('/etc/evermore')
DATA=Path('/run/evermore-happ/profiles.json')
UNIT=Path('/etc/systemd/system')
HOSTKEY=Path('/etc/ssh/ssh_host_ed25519_key.pub')
AUTHORIZED=Path('/root/.ssh/authorized_keys')
SITES=('de','nl')
NAME='evermore-region'
REPO='https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/'
OLD='fc058aa67c9212c22b41ba5d832009f42c5972315090c847ef86102bccf38a44'
NEW='ffab23049166c73a84fda947929d1db97a36e23f0caaac433081b1e104e94397'
CHECK=Path('/run/evermore-happ-check')
PREVIOUS={
    'b879be05501c45f9084774644cd07bdf0a33b17b4673a5c20159ef95fade8585':'c453148881482d1b61b7ac30bca902f6b7607a98b69dd065415af7c090aed2fc',
    '57e2205c47820f6fca6b6a7a391e93c1d5aa11dee90bacb3ddf18820108382fb':'224b9a4ac982990c102242acc4cf1d8d17ea81321c40ae72bcb9ad1fd170f411',
    '8180fdd84dfc6150942a881540bd1bf58e96f0955f8f628bcb237698fdc044bf':'751d94177b6b70034d33bd08de54b3607c40d56d0f25321b9ae7e2d8b056448b',
    'f0a62021e701cd32cbe864050d3816136ad0cb2be84c9edb5360c6ade19c8f86':'c6ed84c3702782bc5315a8995f22dfa248f64c33880942a591f942fd83a6aa44',
    '83f68a914eb5d6aa309aeb6c870dd841da938753463d8a4f6a321bf0e8b94316':'f833f989b09c80616bf4e3fbccc62c045ac53837778af9901233963f2daf47ec',
}
METER='487b3eaa1dedc03537e52ead4b86be139a0c227f1de0d2e992f566b54b254641'
IMAGE='ghcr.io/xtls/xray-core'
def require(ok,reason):
    if not ok: raise ValueError(reason)
def run(*cmd,timeout=30,**kw):
    return subprocess.run(cmd,check=True,timeout=timeout,text=True,stdout=subprocess.PIPE,**kw).stdout.strip()
def atomic(path,content,mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(content if isinstance(content,bytes) else content.encode())
    os.chmod(f.name,mode)
    os.replace(f.name,path)
def read(path): return json.loads(path.read_text())
def sha(data): return hashlib.sha256(data).hexdigest()
def load(path):
    spec=importlib.util.spec_from_file_location('helper',path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
def address(s):
    ip=ipaddress.IPv4Address(s)
    require(ip.is_global and not ip.is_multicast,'Нужен публичный IPv4')
    return str(ip)
def edkey(s):
    data=base64.b64decode(s,validate=True)
    require(len(data)==51 and data.startswith(b'\x00\x00\x00\x0bssh-ed25519\x00\x00\x00 '),'Неверный SSH-ключ')
    return s
def fetch(rev,file,digest):
    require(re.fullmatch('[a-f0-9]{40}',rev),'revision')
    data=subprocess.check_output(['curl','-fsSL','--retry','3','--max-time','60',REPO+rev+'/vpn/happ/'+file])
    require(sha(data)==digest,'Ошибка проверки '+file)
    return data
def setup_timer(name,cmd,seconds):
    atomic(UNIT/(name+'.service'),f"""[Unit]
Description=Evermore {cmd}
After=network-online.target docker.service
[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=80
ExecStart=/usr/bin/python3 -I {CLI} {cmd}
""",0o644)
    atomic(UNIT/(name+'.timer'),f"""[Timer]
OnBootSec=10
OnUnitInactiveSec={seconds}
AccuracySec=1s
[Install]
WantedBy=timers.target
""",0o644)
    run('systemctl','daemon-reload')
    run('systemctl','enable','--now',name+'.timer')
def role(name):
    HOME.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(not HOME.is_symlink() and HOME.stat().st_uid==os.getuid() and HOME.stat().st_mode & 0o077==0,'Проверьте права '+str(HOME))
    flag=HOME/'role'
    if flag.exists(): require(flag.read_text()==name,'Здесь уже настроена другая роль')
    else: atomic(flag,name)
    if HERE!=CLI: atomic(CLI,HERE.read_bytes(),0o700)

def init(rev):
    for service in ('evermore-bot','evermore-happ','evermore-happ-export.timer'):
        run('systemctl','is-active','--quiet',service)
    require((BASE/'devices.enabled').exists() and (BASE/'happ.enabled').exists(),'Не включена проверка устройств')
    require(sha(APP.read_bytes()) in (OLD,NEW),'Версия HAPP отличается. Выполните sha256sum /opt/evermore-happ/server.py')
    primary=address((BASE/'ip').read_text().strip())
    image=run('docker','inspect','--format','{{.Image}}','evermore-xray')
    refs=json.loads(run('docker','image','inspect','--format','{{json .RepoDigests}}',image))
    digest=next((x.split(':')[-1] for x in refs or [] if x.startswith(IMAGE+'@sha256:')),None)
    require(digest and re.fullmatch('[0-9a-f]{64}',digest),'Не найден образ Xray из GHCR')
    content=fetch(rev,'server.py',NEW)
    role('main')
    atomic(HOME/'server.py',content)
    if not (HOME/'original').exists(): atomic(HOME/'original',APP.read_bytes())
    for site in SITES:
        key=HOME/site
        if not key.exists(): run('ssh-keygen','-q','-t','ed25519','-N','','-f',str(key))
        pub=edkey(key.with_suffix('.pub').read_text().split()[1])
        print('\n'+site.upper()+' → выполните на НОВОМ VPS:')
        args=shlex.join(['node',rev,site,primary,pub,digest])
        print(f'(set -e; f=$(mktemp); curl -fsSL --retry 3 {REPO}{rev}/vpn/happ/fleet.py -o "$f"; echo "{sha(HERE.read_bytes())}  $f" | sha256sum -c -; python3 -I "$f" {args}; rm -f "$f")')

def node(rev,site,primary,pub,digest):
    require(site in SITES and re.fullmatch('[0-9a-f]{64}',digest),'Проверьте команду')
    require(not (BASE/'bot.db').exists() and not APP.exists(),'Эта команда только для нового сервера')
    address(primary)
    edkey(pub)
    conn=os.environ.get('SSH_CONNECTION','').split()
    require(len(conn)==4 and conn[3]=='22','Подключитесь по SSH через IPv4 на порт 22')
    ip=address(conn[2].removeprefix('::ffff:'))
    require(ip!=primary,'Это основной сервер')
    identity=f'{site} {primary} {pub}'
    if (HOME/'identity').exists():
        require((HOME/'identity').read_text()==identity,'Другой основной сервер')
    else:
        with socket.socket() as test: test.bind(('0.0.0.0',80))
        if shutil.which('docker'):
            require(not run('docker','ps','-aq','--filter','name=^/'+NAME+'$'),'Имя контейнера занято')
    host=edkey(HOSTKEY.read_text().split()[1])
    role(site)
    atomic(HOME/'meter.py',fetch(rev,'meter.py',METER))
    if not shutil.which('docker'):
        os.environ['DEBIAN_FRONTEND']='noninteractive'
        subprocess.run(['apt-get','update','-qq'],check=True)
        subprocess.run(['apt-get','install','-y','docker.io'],check=True)
    run('systemctl','enable','--now','docker')
    image=IMAGE+'@sha256:'+digest
    run('docker','pull',image,timeout=300)
    atomic(HOME/'image',image)
    atomic(HOME/'identity',identity)
    setup_timer('evermore-expire','expire',15)
    keys=AUTHORIZED
    keys.parent.mkdir(mode=0o700,exist_ok=True)
    entry=f'from="{primary}",restrict,command="/usr/bin/python3 -I {CLI} receive" ssh-ed25519 {pub} evermore-{site}'
    require(not keys.is_symlink(),'Проверьте authorized_keys')
    if not keys.exists() or entry not in keys.read_text().splitlines():
        with keys.open('a') as f: f.write('\n'+entry+'\n')
    print('\nВернуть на ОСНОВНОЙ сервер:')
    print(f'{CLI} add {site} {ip} {host}')

def running():
    return run('docker','ps','-q','--filter','name=^/'+NAME+'$',timeout=6)!=''
def stop():
    if running():
        run('docker','rm','-f',NAME,timeout=12,stderr=subprocess.DEVNULL)
def check_ws(ip,path):
    key=base64.b64encode(os.urandom(16)).decode()
    request=(f'GET {path} HTTP/1.1\r\nHost: {ip}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
             f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n')
    with socket.create_connection((ip,80),timeout=4) as conn:
        conn.sendall(request.encode())
        require(conn.makefile('rb').readline(128).startswith(b'HTTP/1.1 101 '),'Нет ответа WebSocket на TCP 80')
def config(ids,path):
    require(re.fullmatch('/[a-f0-9]{32}',path) and isinstance(ids,list) and len(ids)<=2000,'protocol')
    require(all(str(uuid.UUID(i))==i for i in ids),'uuid')
    return dict(log=dict(loglevel='warning'),inbounds=[dict(listen='0.0.0.0',port=8080,protocol='vmess',
        settings=dict(clients=[dict(id=i) for i in ids]),
        streamSettings=dict(network='ws',wsSettings=dict(path=path)))],
        outbounds=[dict(protocol='freedom',settings=dict(domainStrategy='UseIP')),dict(protocol='blackhole',tag='deny')],
        routing=dict(domainStrategy='IPOnDemand',rules=[dict(type='field',ip=[
            '0.0.0.0/8','10.0.0.0/8','100.64.0.0/10','127.0.0.0/8','169.254.0.0/16',
            '172.16.0.0/12','192.168.0.0/16','198.18.0.0/15','224.0.0.0/3',
            '::/128','::1/128','fc00::/7','fe80::/10','ff00::/8'],outboundTag='deny')]))
def expire():
    lease=HOME/'lease'
    if not lease.exists() or not 0<=time.time()-lease.stat().st_mtime<120:
        stop()
def receive():
    import signal
    signal.alarm(45)
    msg=json.loads(sys.stdin.buffer.readline(150000))
    require(msg['site']==(HOME/'role').read_text(),'site')
    require(abs(time.time()-msg['sent'])<50,'Проверьте синхронизацию часов на VPS')
    meter=load(HOME/'meter.py')
    meter.NAME=NAME
    payload=json.dumps(meter.configure(config(msg['keys'],msg['path'])))
    cfg=HOME/'xray.json'
    image=(HOME/'image').read_text()
    usage=HOME/'usage.db'
    alive=running()
    if not alive or not cfg.exists() or cfg.read_text()!=payload:
        nxt=HOME/'next.json'
        atomic(nxt,payload,0o644)
        dest=':/etc/xray/config.json:ro'
        run('docker','run','--rm','--network','none','-v',str(nxt)+dest,image,'run','-test','-c','/etc/xray/config.json',timeout=12)
        if alive: meter.collect(usage)
        subprocess.run(['docker','rm','-f',NAME],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
        nxt.replace(cfg)
        run('docker','run','-d','--name',NAME,'--restart=no','--log-opt','max-size=5m',
            '--security-opt=no-new-privileges','-v',str(cfg)+dest,'-p','80:8080',image,'run','-c','/etc/xray/config.json')
        for _ in range(25):
            try: check_ws('127.0.0.1',msg['path']); break
            except (OSError,ValueError): time.sleep(.2)
        else: raise RuntimeError('Xray startup')
    counts=meter.collect(usage,strict=True)
    atomic(HOME/'lease','ok')
    print(json.dumps(dict(site=msg['site'],usage=counts,keys=len(msg['keys']))))

def active():
    require((BASE/'devices.enabled').exists() and (BASE/'happ.enabled').exists(),'Проверка устройств отключена')
    now=time.time()
    with DATA.open() as stream:
        require(-2<=now-os.fstat(stream.fileno()).st_mtime<60,'Устарели профили HAPP')
        profiles=json.load(stream)
    allowed=set(read(BASE/'clients.json'))
    result=set()
    for expiry,access,*_ in profiles.values():
        require(isinstance(access,dict),'Нет проверки устройств')
        if expiry<=now: continue
        for until,feed in access.values():
            if until<=now: continue
            row=base64.b64decode(feed,validate=True).splitlines()[0]
            require(row.startswith(b'vmess://'),'Неизвестный формат подписки')
            uid=json.loads(base64.b64decode(row[8:],validate=True))['id']
            if uid in allowed: result.add(uid)
    return result

def push(site,peer,clients,server):
    ip=address(peer['ip'])
    ids=sorted(server.satellite_id(i,site) for i in clients)
    msg=json.dumps(dict(site=site,path=peer['path'],keys=ids,sent=int(time.time())))
    config(ids,peer['path'])
    answer=run('ssh','-F','/dev/null','-T','-i',str(HOME/site),
        '-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
        '-o','UserKnownHostsFile='+str(HOME/(site+'.known')),'-o','GlobalKnownHostsFile=/dev/null',
        '-o','HostKeyAlgorithms=ssh-ed25519','-o','ConnectTimeout=5',
        'root@'+ip,'sync',input=msg+'\n',timeout=50)
    reply=json.loads(answer)
    require(reply['site']==site and reply['keys']==len(ids),'Не совпадает ответ узла')
    usage=reply['usage']
    require(isinstance(usage,dict) and all(re.fullmatch('[a-f0-9]{64}',k)
        and isinstance(v,list) and len(v)==2 and all(type(n)==int and 0<=n<2**63 for n in v)
        for k,v in usage.items()),'Ошибка счётчиков')
    check_ws(ip,peer['path'])
    return dict(ip=ip,path=peer['path'],seen=int(time.time()),usage=usage,keys=len(ids))

def server_module():
    path=HOME/'server.py'
    require(sha(path.read_bytes())==NEW,'Изменён файл экспорта')
    return load(path)

def sync():
    if (HOME/'disabled').exists(): return
    server=server_module()
    clients=active()
    def one(site):
        peer=HOME/(site+'.peer')
        if peer.exists():
            state=push(site,read(peer),clients,server)
            atomic(HOME/(site+'.json'),json.dumps(state))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        jobs={s:pool.submit(one,s) for s in SITES}
        failures=[s for s,j in jobs.items() if j.exception()]
    require(not failures,'Не обновлены '+', '.join(failures))

def refresh(restart):
    run('systemctl','start','evermore-happ-export.service')
    if restart: run('systemctl','restart','evermore-happ.service')
    ip=address((BASE/'ip').read_text().strip())
    result=run('curl','--noproxy','*','-fsS','--retry','5','--retry-connrefused','--retry-delay','1',
               '--max-time','4','--connect-to',ip+':9443:127.0.0.1:9443','https://'+ip+':9443/health',timeout=35)
    require(result=='ok','Ошибка проверки /health')

def add(site,ip,pub):
    require(site in SITES,'Код страны de или nl')
    ip=address(ip)
    edkey(pub)
    require(ip!=(BASE/'ip').read_text().strip(),'Нужен адрес нового сервера')
    for s in SITES:
        p=HOME/(s+'.peer')
        if s!=site and p.exists(): require(ip!=read(p)['ip'],'IP уже используется')
    peerfile=HOME/(site+'.peer')
    peer=read(peerfile) if peerfile.exists() else dict(ip=ip,pub=pub,path='/'+secrets.token_hex(16))
    require((peer['ip'],peer['pub'])==(ip,pub),'IP или SSH-ключ изменился. Проверьте узел вручную.')
    before=APP.read_bytes()
    require(sha(before) in (OLD,NEW),'Обнаружена другая версия HAPP')
    atomic(HOME/(site+'.known'),f'{ip} ssh-ed25519 {pub}\n')
    state=push(site,peer,active(),server_module())
    cache=HOME/(site+'.json')
    prev=cache.read_bytes() if cache.exists() else None
    changed=sha(before)!=NEW
    try:
        setup_timer('evermore-fleet','sync',15)
        atomic(cache,json.dumps(state))
        if changed: atomic(APP,(HOME/'server.py').read_bytes(),0o644)
        refresh(changed)
        atomic(peerfile,json.dumps(peer))
        (HOME/'disabled').unlink(missing_ok=True)
    except BaseException:
        if prev is None: cache.unlink(missing_ok=True)
        else: atomic(cache,prev)
        if changed: atomic(APP,before,0o644)
        refresh(changed)
        raise
    print(site.upper(),'OK · HAPP OK')

def off():
    original=(HOME/'original').read_bytes()
    require(sha(original) in (OLD,NEW) and sha(APP.read_bytes()) in (OLD,NEW),'Проверьте версию HAPP')
    atomic(HOME/'disabled','1')
    if (UNIT/'evermore-fleet.timer').exists(): run('systemctl','disable','--now','evermore-fleet.timer')
    for site in SITES:
        (HOME/(site+'.peer')).unlink(missing_ok=True)
        state=HOME/(site+'.json')
        if state.exists():
            cache=read(state)
            cache['seen']=0
            atomic(state,json.dumps(cache))
    changed=APP.read_bytes()!=original
    if changed: atomic(APP,original,0o644)
    refresh(changed)
    print('HAPP OK · дополнительные узлы отключены, дождитесь остановки по таймеру')

def status():
    live=run('systemctl','is-active','evermore-happ')=='active'
    print('HAPP', 'OK' if live and 0<=time.time()-DATA.stat().st_mtime<90 else 'CHECK')
    for site in SITES:
        cache=HOME/(site+'.json')
        if not (HOME/(site+'.peer')).exists(): print(site.upper(),'OFF')
        elif not cache.exists(): print(site.upper(),'WAIT')
        else:
            state=read(cache)
            age=int(time.time()-state['seen'])
            print(site.upper(),'OK' if 0<=age<90 else 'STALE', '·',age,'сек. · ключей',state['keys'])

def check_feed():
    atomic(CHECK,'1')
    print('HAPP CHECK OK — обновите подписку в течение 3 минут')

def install_feed(content,cli):
    compile(content,'server.py','exec')
    compile(cli,'evermore-nodes','exec')
    files=[(HOME/'server.py',content,0o600),(APP,content,0o644),(CLI,cli,0o700)]
    previous=[(p,p.read_bytes(),mode) for p,_,mode in files]
    try:
        for p,data,mode in files: atomic(p,data,mode)
        refresh(True)
    except BaseException:
        for p,data,mode in previous: atomic(p,data,mode)
        refresh(True)
        raise

def upgrade_feed(content):
    require(sha(content)==NEW and not (HOME/'disabled').exists(),'Проверьте версию и состояние узлов')
    old=APP.read_bytes()
    cli=CLI.read_bytes()
    require((HOME/'server.py').read_bytes()==old,'Версии HAPP расходятся')
    if old!=content or cli!=HERE.read_bytes():
        require(PREVIOUS.get(sha(old))==sha(cli),'Версия отличается, изменений нет')
        atomic(HOME/'before-feed.py',old)
        atomic(HOME/'before-feed-cli',cli)
        install_feed(content,HERE.read_bytes())
    else:
        refresh(False)
    check_feed()

def undo_feed():
    old=(HOME/'before-feed.py').read_bytes()
    cli=(HOME/'before-feed-cli').read_bytes()
    require(PREVIOUS.get(sha(old))==sha(cli) and sha(APP.read_bytes())==NEW
            and sha((HOME/'server.py').read_bytes())==NEW,'Проверьте версию HAPP')
    CHECK.unlink(missing_ok=True)
    install_feed(old,cli)
    print('HAPP ROLLBACK OK')

def main(action,*args):
    require(os.getuid()==0,'Войдите как root')
    os.umask(0o077)
    if action=='init': return init(*args)
    if action=='node': return node(*args)
    actions={'add':add,'off':off,'sync':sync,'status':status,
             'upgrade-feed':upgrade_feed,'undo-feed':undo_feed,'check-feed':check_feed} if (HOME/'role').read_text()=='main' else {'receive':receive,'expire':expire}
    require(action in actions,'Неверная команда для этого сервера')
    if action=='upgrade-feed':
        args=(fetch(args[0],'server.py',NEW),)
    with (HOME/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return actions[action](*args)

if __name__=='__main__':
    try: main(*sys.argv[1:])
    except Exception as error:
        print('Ошибка:',error,file=sys.stderr)
        sys.exit(1)
