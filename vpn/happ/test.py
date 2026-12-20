"""Integration test with isolated DB and TLS on loopback. No Telegram requests."""
import os, ssl, threading, uuid, base64, json, sqlite3, http.client, time, tempfile, subprocess, runpy
from pathlib import Path
import server, meter

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    os.environ.update(EVERMORE_DIR=temp, BOT_TOKEN='test')
    bot = runpy.run_path(str(Path(__file__).parent.parent/'bot/bot.py'))
    (root/'ip').write_text('127.0.0.1')
    (root/'ws.path').write_text('/feed')
    user = {'uuid':str(uuid.uuid4()), 'expires':int(time.time())+3600}
    assert not bot['happ_subscription'](user)
    (root/'happ.enabled').touch()
    db = bot['db']
    db.execute('INSERT INTO users (id,uuid,expires) VALUES (1,:uuid,:expires)',user)
    db.commit()
    server.DATA=root/'data.json'
    server.export(root,server.DATA)
    url = bot['happ_subscription'](user)
    assert url.startswith('https://127.0.0.1:9443/sub/') and user['uuid'] not in url
    path = url.split(':9443')[1]
    cert, key=root/'cert.pem',root/'key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1',
        '-out',cert,'-keyout',key],check=True,stderr=subprocess.DEVNULL)
    srv=server.serve(cert,key,('127.0.0.1',0))
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    ident=meter.label(user['uuid'])
    def counting(epoch,up,down):
        counters={'stat':[
            {'name':f'user>>>{ident}@evermore.invalid>>>traffic>>>uplink','value':str(up)},
            {'name':f'user>>>{ident}@evermore.invalid>>>traffic>>>downlink','value':down},
            {'name':'user>>>'+('b'*64)+'@evermore.invalid>>>traffic>>>downlink','value':12345}]}
        return meter.collect(root/'usage.db',lambda:(epoch,counters),True)
    assert counting('a',100,200)[ident]==[100,200]
    assert counting('a',100,200)[ident]==[100,200]
    assert counting('a',150,500)[ident]==[150,500]
    assert counting('b',10,800)[ident]==[160,1300]
    server.export(root,server.DATA,{'collect':lambda:counting('b',10,800)})
    def get(path,status=200,method='GET'):
        with_context=ssl.create_default_context(cafile=str(cert))
        c=http.client.HTTPSConnection(*srv.server_address,context=with_context,timeout=4)
        c.request(method,path)
        r=c.getresponse()
        assert r.status==status,(r.status,status)
        if status==200 and path.startswith('/sub/'): assert r.getheader('Profile-Update-Interval')=='1'
        if method=='HEAD':
            assert r.getheader('Subscription-Userinfo')==f"upload=160; download=1300; total=0; expire={user['expires']}"
        body=r.read()
        c.close()
        return body
    assert get('/health')==b'ok'
    assert not get(path,200,'HEAD')
    line=base64.b64decode(get(path),validate=True)
    assert line.startswith(b'vmess://')
    cfg=json.loads(base64.b64decode(line[8:],validate=True))
    assert cfg['id']==user['uuid'] and cfg['path']=='/feed' and cfg['port']=='80'
    get('/sub/'+'a'*64,404)
    get('/sub/../bot.db',404)
    db.execute('UPDATE users SET expires=0')
    db.commit()
    server.export(root,server.DATA)
    get(path,404)
    db.execute('UPDATE users SET expires=?',(user['expires']+86400,))
    db.commit()
    server.export(root,server.DATA)
    get(path)
    db.execute('UPDATE users SET uuid=NULL')
    db.commit()
    server.export(root,server.DATA)
    get(path,404)
    os.utime(server.DATA,(1,1))
    get(path,503)
    srv.shutdown()
    srv.server_close()
    db.close()
    print('PASS HTTPS, VMess, HEAD, expiry, renewal, revocation, stale snapshot')
