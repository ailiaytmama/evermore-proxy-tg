"""Loopback /happ → device socket → HTTPS test. Real bot DB in a temporary directory.
No Telegram, Xray, production account, or external network access."""
import base64, contextlib, http.client, io, json, os, re, runpy, socket, ssl
import queue, subprocess, tempfile, threading, time, uuid
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import urlsplit
import server

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root/'ip').write_text('127.0.0.1')
    (root/'ws.path').write_text('/feed')
    for flag in ('devices.enabled','happ.enabled'):
        (root/flag).touch()
    for site,ip in [('de','192.0.2.1'), ('nl','192.0.2.2')]:
        (root/(site+'.json')).write_text(json.dumps(dict(ip=ip,path='/'+'1'*32,seen=int(time.time()),usage={})))
    os.environ.update(BOT_TOKEN='dummy', EVERMORE_DIR=tmp)
    bot=runpy.run_path(str(Path(__file__).parent.parent/'bot/bot.py'))['main'].__globals__
    db=bot['db']
    server.DATA=root/'profiles.json'
    server.CHECK=root/'check'
    server.CHECK.touch()
    server.DEVICE_SOCKET=str(root/'devices.sock')
    def export():
        server.export(root,server.DATA,fleet=root)
    def local_run(cmd,**kwargs):
        if cmd[:2]==['systemctl','start']: export()
        else: assert cmd==['/usr/local/bin/evermore-vpn','reload']
        return subprocess.CompletedProcess(cmd,0,stderr='')
    msgs=[]
    bot.update(subprocess=Mock(run=local_run),send=lambda chat,text,*a,**kw:msgs.append(text),
               tg=Mock(side_effect=AssertionError),apk_url=lambda:'',bot_username=lambda:'testbot',support_url=lambda:'')
    paths=[]
    for i,expiry in enumerate((int(time.time())+30*86400,4102444800),1):
        db.execute('INSERT INTO users (id,name,uuid,expires) VALUES (?,?,?,?)',(i,'Test',str(uuid.uuid4()),expiry))
        db.commit()
        bot['on_message']({'chat':dict(id=i,type='private'),'from':dict(id=i,first_name='Test'),'text':'/happ'})
        url=re.search('<code>([^<]+)</code>',msgs[-1])[1]
        encoded=bot['webapp_url'](bot['user'](i)).split('#d=')[1]
        assert json.loads(base64.urlsafe_b64decode(encoded+'==='))['sub']==url
        paths.append((urlsplit(url).path,expiry))
    assert paths[0][0]!=paths[1][0]
    export()
    cert,key=root/'cert',root/'key'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
        '-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1','-out',cert,'-keyout',key],
        check=True,stderr=subprocess.DEVNULL)
    srv=server.serve(cert,key,('127.0.0.1',0))
    ctx=ssl.create_default_context(cafile=str(cert))
    ctx.set_alpn_protocols(['h2','http/1.1'])
    def request(path,hwid,method='GET'):
        with contextlib.closing(http.client.HTTPSConnection(*srv.server_address,context=ctx,timeout=9)) as c:
            headers={'User-Agent':'Happ/Android','X-Device-OS':'Android'}
            if hwid: headers['x-hwid']=hwid
            start=time.monotonic()
            c.connect()
            assert c.sock.selected_alpn_protocol()=='http/1.1'
            c.request(method,path,headers=headers)
            r=c.getresponse()
            data=r.read()
            return r.status,data,r.getheader('Subscription-Userinfo'),round((time.monotonic()-start)*1000)
    try:
        transport=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
    except PermissionError:
        print('AF_UNIX unavailable: substituting in-process queue for datagram transport')
        class Datagram:
            def __init__(self): self.q=queue.Queue()
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def bind(self,path): self.path=path
            def settimeout(self,n): pass
            def sendto(self,item,dest):
                assert dest==self.path
                self.q.put(item)
            def recv(self,n): return self.q.get()[:n]
        transport=Datagram()
        server.socket=Mock(AF_UNIX=socket.AF_UNIX,SOCK_DGRAM=socket.SOCK_DGRAM,socket=lambda *args:transport)
    with transport as channel:
        channel.bind(server.DEVICE_SOCKET)
        def listener():
            while True:
                data=channel.recv(512)
                if data==b'done': return
                bot['incoming'](*data.decode().split())
        th=threading.Thread(target=listener,daemon=True)
        th.start()
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        logs=io.StringIO()
        try:
            for index,(path,expiry) in enumerate(paths,1):
                hw='android-test-'+str(index)
                for suffix in ('','?v=1','/','/?client=happ',''):
                    with contextlib.redirect_stdout(logs):
                        code,data,info,ms=request(path+suffix,hw)
                    print('expiry',expiry,'suffix',repr(suffix),'HTTP',code,'ms',ms)
                    assert code==200 and info.endswith('expire='+str(expiry))
                    rows=base64.b64decode(data,validate=True).splitlines()
                    assert len(rows)==3 and all(line.startswith(b'vmess://') for line in rows)
                    assert json.loads(base64.b64decode(rows[0][8:]))['id']==bot['bound'](index)[0]['key']
                with contextlib.redirect_stdout(logs):
                    assert request(path+'?x-hwid='+hw,None)[0]==403
                    assert request(path+'/extra',hw)[0]==404
                    assert request(path[:-1],hw)[0]==404
                    assert request(path+'?v=2',hw,'HEAD')[:2]==(200,b'')
                    assert request(path+'?hwid='+hw,None)[0]==403
                    assert request('/other?token='+path[5:],hw)[0]==404
                assert len(bot['bound'](index))==1
        finally:
            srv.shutdown()
            srv.server_close()
            channel.sendto(b'done',server.DEVICE_SOCKET)
            th.join(3)
            db.close()
        for marker in ('subscription variant=extra','subscription variant=slash','subscription-invalid','client-other'):
            assert marker in logs.getvalue(),marker
        assert all(secret not in logs.getvalue() for secret in ('android-test-',paths[0][0][5:],paths[1][0][5:],'?client=happ'))
    print('PASS two accounts, Telegram and mini app, device binding, renewals, variants, HWID checks')

# Simulate the negative acknowledgement even on runners without AF_UNIX.
from unittest.mock import patch
fake=Mock()
fake.__enter__=lambda self:self
fake.__exit__=lambda *a:None
fake.recvfrom.return_value=(b'N',server.DEVICE_SOCKET)
with patch.object(server,'socket',Mock(socket=lambda *a:fake,timeout=TimeoutError)):
    with patch.object(server,'trace',Mock()) as trace:
        assert server.authorize({'X-HWID':'test-android'},'f'*64,{}) is None
        trace.assert_called_with('device=denied')
        fake.recvfrom.assert_called_once()
print('PASS immediate local denial')
