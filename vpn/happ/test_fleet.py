"""Offline, isolated tests. No real servers, accounts or ports outside loopback."""
import base64, json, os, sqlite3, ssl, threading, time, uuid, subprocess, http.client
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import fleet as f, server, meter

def uid(): return str(uuid.uuid4())
def decode(feed):
    return [json.loads(base64.b64decode(line[8:])) for line in base64.b64decode(feed).splitlines()]
def fails(fn):
    try: fn()
    except (ValueError,OSError): return
    raise AssertionError('expected rejection')

with TemporaryDirectory() as td:
    root=Path(td)
    f.HOME=f.BASE=root
    f.DATA=server.DATA=root/'profiles.json'
    f.APP=root/'app.py'
    module=Path(server.__file__).read_bytes()
    assert f.sha(module)==f.NEW
    assert f.sha(Path(meter.__file__).read_bytes())==f.METER
    (root/'server.py').write_bytes(module)
    old=b'# old service'
    f.OLD=f.sha(old)
    (root/'original').write_bytes(old)
    f.APP.write_bytes(old)
    (root/'ip').write_text('8.8.8.8')
    (root/'ws.path').write_text('/feed')
    for flag in ('devices.enabled','happ.enabled'): (root/flag).touch()
    db=sqlite3.connect(root/'bot.db')
    db.executescript('''CREATE TABLE users(id,uuid,expires);
    CREATE TABLE bindings(id,uid,fingerprint,key,retired,platform);
    CREATE TABLE device_terms(uid,until_ts);''')
    master,client,retired,extra=uid(),uid(),uid(),uid()
    token=f.sha(('evermore-happ-v1:'+master).encode())
    hwid='test-device-1'
    fp=f.sha((token+':'+hwid).encode())
    expiry=int(time.time())+3600
    db.execute('INSERT INTO users VALUES (1,?,?)',(master,expiry))
    db.executemany('INSERT INTO bindings VALUES (?,1,?,?,?,?)',[
        (1,fp,client,0,'Android'),(2,'old',retired,1,'PC'),(3,'second',extra,0,'iOS')])
    db.commit()
    allowed=root/'clients.json'
    allowed.write_text(json.dumps([client,retired,extra,master]))
    def export(*args):
        server.export(root,f.DATA,dict(collect=lambda:{meter.label(client):[10,20]}),root)
    export()
    assert f.active()=={client}
    original=decode(f.read(f.DATA)[token][1][fp][1])
    assert len(original)==1 and original[0]['id']==client
    assert len({client,server.satellite_id(client,'de'),server.satellite_id(client,'nl')})==3
    key=root/'host'
    f.run('ssh-keygen','-q','-t','ed25519','-N','','-f',str(key))
    pub=f.edkey((root/'host.pub').read_text().split()[1])
    fails(lambda:f.address('127.0.0.1'))
    fails(lambda:f.edkey('abcd'))
    fails(lambda:f.config(['bad'],'/'+'f'*32))
    fails(lambda:f.config([],'/'))
    def send(*cmd,input,timeout):
        assert cmd[0]=='ssh' and 'StrictHostKeyChecking=yes' in cmd
        assert master not in input and client not in input and token not in input
        msg=json.loads(input)
        site=msg['site']
        remote=server.satellite_id(client,site)
        assert msg['keys']==[remote]
        cfg=meter.configure(f.config(msg['keys'],msg['path']))
        assert cfg['inbounds'][0]['settings']['clients'][0]['email']==meter.label(remote)+'@evermore.invalid'
        return json.dumps(dict(site=site,keys=1,usage={meter.label(remote):[3,5]}))
    with patch.object(f,'run',send), patch.object(f,'check_ws') as websocket, patch.object(f,'setup_timer'), patch.object(f,'refresh',side_effect=export) as reload:
        websocket.side_effect=OSError('unreachable')
        fails(lambda:f.add('de','1.1.1.1',pub))
        assert f.APP.read_bytes()==old and not (root/'de.peer').exists()
        websocket.side_effect=None
        reload.side_effect=[ValueError('export failed'),None]
        fails(lambda:f.add('de','1.1.1.1',pub))
        assert f.APP.read_bytes()==old and not (root/'de.json').exists()
        reload.side_effect=export
        f.add('de','1.1.1.1',pub)
        assert f.APP.read_bytes()==module
        fails(lambda:f.add('nl','1.1.1.1',pub))
        f.add('nl','9.9.9.9',pub)
        f.sync()
        export()
        row=f.read(f.DATA)[token]
        assert row[2:]==[16,30] and row[0]==expiry
        links=decode(row[1][fp][1])
        assert links[:1]==original and [c['ps'] for c in links]==['Швеция резерв','🇩🇪 Германия','🇳🇱 Нидерланды']
        for c,site in zip(links[1:],f.SITES):
            assert c['id']==server.satellite_id(client,site) and c['path']==f.read(root/(site+'.peer'))['path']
        print('PASS isolated keys, per-device limits, traffic, enrollment rollback')
        key,cert=root/'tls.key',root/'cert.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1',
            '-out',cert,'-keyout',key],check=True,stderr=subprocess.DEVNULL)
        srv=server.serve(cert,key,('127.0.0.1',0))
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        import io, contextlib
        server.CHECK=root/'check'
        server.CHECK.touch()
        log=io.StringIO()
        with contextlib.redirect_stdout(log):
            for agent,expected in [('Happ',links),('Evermore-Android',original)]:
                conn=http.client.HTTPSConnection(*srv.server_address,context=ssl.create_default_context(cafile=str(cert)))
                conn.request('GET','/sub/'+token,headers={'User-Agent':agent,'X-HWID':hwid})
                resp=conn.getresponse()
                data=resp.read()
                assert resp.status==200 and decode(data)==expected
                assert len(data)==int(resp.getheader('Content-Length'))
                if agent=='Happ': assert 1024<len(data)<1350
                assert 'upload=16; download=30' in resp.getheader('Subscription-Userinfo')
                conn.close()
            conn=http.client.HTTPSConnection(*srv.server_address,context=ssl.create_default_context(cafile=str(cert)))
            conn.request('GET','/sub/'+token)
            resp=conn.getresponse()
            assert resp.status==403 and not resp.read()
            conn.close()
            srv.shutdown()
            srv.server_close()
            os.utime(server.CHECK,(0,0))
            server.trace('EXPIRED')
        output=log.getvalue()
        assert 'GET subscription HTTP=200 ms=' in output and 'device=missing' in output
        assert 'GET subscription HTTP=403' in output and 'TLS=ok' in output
        assert all(x not in output for x in (hwid,token,fp,client,master,'/sub/','127.0.0.1','EXPIRED'))
        print('PASS HTTPS: compact HAPP, original Android, 403, bounded anonymous diagnostics')
        state=root/'de.json'
        f.atomic(state,json.dumps(dict(f.read(state),seen=0)))
        def down(ip,path):
            if ip=='1.1.1.1': raise OSError('offline')
        websocket.side_effect=down
        fails(f.sync)
        export()
        row=f.read(f.DATA)[token]
        assert len(decode(row[1][fp][1]))==2 and row[2:]==[16,30]
        f.off()
        assert f.APP.read_bytes()==old and not (root/'nl.peer').exists()
        assert decode(f.read(f.DATA)[token][1][fp][1])==original
    allowed.write_text('[]')
    assert not f.active()
    allowed.write_text(json.dumps([client]))
    db.execute('UPDATE users SET expires=0')
    db.commit()
    export()
    assert not f.active()
    os.utime(f.DATA,(0,0))
    fails(f.active)
    with patch.object(f,'stop') as stop:
        (root/'lease').touch()
        f.expire()
        stop.assert_not_called()
        os.utime(root/'lease',(0,0))
        f.expire()
        stop.assert_called_once()
    print('PASS stale region, rollback, revoked/expired accounts, stale snapshot, node timeout')

# Exercise actual command generation and SSH key files, with network,
# privileged host paths, Docker and systemd isolated.
import io, contextlib, shlex
from types import SimpleNamespace
with TemporaryDirectory() as td:
    root=Path(td)
    f.HOME=root/'main'
    f.CLI=root/'evermore-nodes'
    f.APP=root/'app.py'
    f.BASE=root
    f.UNIT=root
    f.AUTHORIZED=root/'.ssh'/'authorized_keys'
    f.HOSTKEY=root/'host.pub'
    f.run('ssh-keygen','-q','-t','ed25519','-N','','-f',str(root/'host'))
    f.APP.write_bytes(module)
    (root/'ip').write_text('8.8.8.8')
    for flag in ('devices.enabled','happ.enabled'): (root/flag).touch()
    real=f.run
    def shell(*cmd,**kwargs):
        if cmd[0]=='ssh-keygen': return real(*cmd,**kwargs)
        if cmd[:3]==('docker','image','inspect'): return json.dumps([f.IMAGE+'@sha256:'+'1'*64])
        if cmd[0] in ('docker','systemctl'): return ''
        raise AssertionError(cmd[0])
    def fetch(rev,file,sha):
        data=Path(f.__file__).with_name(file).read_bytes()
        assert f.sha(data)==sha
        return data
    with patch.object(f,'run',shell),patch.object(f,'fetch',fetch),patch.object(f.shutil,'which',return_value='/docker'):
        out=io.StringIO()
        with contextlib.redirect_stdout(out): f.init('a'*40)
        cmds=[line for line in out.getvalue().splitlines() if line.startswith('(set -e')]
        assert len(cmds)==2
        for line,site in zip(cmds,f.SITES):
            subprocess.run(['bash','-n','-c',line],check=True)
            assert ' node '+'a'*40+' '+site+' ' in line and f.sha(Path(f.__file__).read_bytes()) in line
        args=shlex.split(cmds[0].split(' node ')[1].split(';')[0])
        f.HOME=root/'de'
        f.APP=root/'empty'
        with patch.dict(os.environ,SSH_CONNECTION='8.8.4.4 42101 1.1.1.1 22'), patch.object(f.socket,'socket'):
            for _ in range(2):
                out=io.StringIO()
                with contextlib.redirect_stdout(out): f.node(*args)
        assert f.AUTHORIZED.read_text().count('restrict,command=')==1
        assert 'from="8.8.8.8"' in f.AUTHORIZED.read_text()
        assert out.getvalue().splitlines()[-1].startswith(str(f.CLI)+' add de 1.1.1.1 ')
        request=dict(site='de',sent=int(time.time()),keys=[uid()],path='/'+'b'*32)
        src=SimpleNamespace(buffer=io.BytesIO(json.dumps(request).encode()))
        out=io.StringIO()
        with patch.object(f.sys,'stdin',src), patch('signal.alarm'),patch.object(f,'check_ws'),patch.object(f.subprocess,'run'),patch.object(f,'load',return_value=meter),patch.object(meter,'collect',return_value={}),contextlib.redirect_stdout(out):
            f.receive()
        assert json.loads(out.getvalue())['keys']==1 and (f.HOME/'lease').exists()
        assert f.read(f.HOME/'xray.json')['inbounds'][0]['settings']['clients'][0]['id']==request['keys'][0]
        print('PASS generated Termius syntax, Ed25519 key pinning, restricted SSH entry, simulated node setup')
