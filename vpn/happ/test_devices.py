"""Offline billing and authorization tests. No real payment / Telegram calls."""
import base64, json, os, runpy, socket, tempfile, time, uuid
from pathlib import Path
import server

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    os.environ.update(BOT_TOKEN='dummy', EVERMORE_DIR=tmp, EVERMORE_PAYMENTS='1')
    (root/'devices.enabled').touch()
    (root/'happ.enabled').touch()
    (root/'ip').write_text('203.0.113.42')
    (root/'ws.path').write_text('/feed')
    b=runpy.run_path(str(Path(__file__).parent.parent/'bot/bot.py'))['main'].__globals__
    db=b['db']
    expiry=int(time.time())+90*86400
    master=str(uuid.uuid4())
    db.execute("INSERT INTO users (id,name,uuid,expires) VALUES (10,'Owner',?,?)",(master,expiry))
    db.execute("INSERT INTO users (id,name,uuid,expires) VALUES (20,'Other',?,?)",(str(uuid.uuid4()),expiry))
    db.execute('INSERT INTO referrals(guest,host,joined) VALUES(10,20,1)')
    db.commit()
    out=[]
    def record(*args,**kw):
        out.append(args)
        return True
    b.update(tg=record,edit=record,send=record,set_menu=record,notify_admins=record,apk_url=lambda:'',support_url=lambda:'',bot_username=lambda:'testbot')
    class Fake:
        @staticmethod
        def run(*a,**kw):
            return type('Status',(),dict(returncode=0,stderr=''))
    b['subprocess']=Fake
    u=b['user'](10)
    path=b['happ_subscription'](u)
    token=path.split('/')[-1]
    server.DEVICE_SOCKET=str(root/'notify')
    try:
        sock=socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM)
    except PermissionError:
        print("Sandbox: only Unix datagram transport simulated")
        class Channel:
            def __init__(self): self.data=[]
            def bind(self,*a): pass
            def close(self): pass
            def settimeout(self,*a): pass
            def sendto(self,item,dest): self.data.append(item)
            def recv(self,n): return self.data.pop(0)
            def __enter__(self): return self
            def __exit__(self,*a): pass
        sock=Channel()
        server.socket=type("Transport",(),dict(AF_UNIX=1, SOCK_DGRAM=2, socket=lambda *a:sock))
    sock.bind(server.DEVICE_SOCKET)
    sock.settimeout(1)
    def feed(n):
        server.export(root,root/'profiles')
        item=json.loads((root/'profiles').read_text())[token]
        headers={'X-HWID':'phone-test-'+str(n),'X-Device-OS':'iOS'} if n else {}
        return server.authorize(headers,token,item[1])
    def request(n):
        db.execute('DELETE FROM pending_devices')
        db.commit()
        assert not feed(n)
        b['incoming'](*sock.recv(512).decode().split())
        return db.execute('SELECT nonce FROM pending_devices WHERE uid=10').fetchone()[0]
    def approve(n):
        code=request(n)
        b['device_action'](b['user'](20),'devyes',code,0)
        assert not b['bound'](20)
        b['device_action'](u,'devyes',code,0)
        return feed(n)
    b['sync_xray']()
    assert master not in (root/'clients.json').read_text()
    assert not feed(0)
    nonce=request(8)
    b['device_action'](u,'devno',nonce,0)
    assert not b['bound'](10)
    first,second=approve(1),approve(2)
    assert first and second and first!=second and first==feed(1)
    def key(f): return json.loads(base64.b64decode(base64.b64decode(f)[8:]))['id']
    assert key(first)!=master and key(first) in (root/'clients.json').read_text()
    nonce=request(3)
    b['device_action'](u,'devyes',nonce,0)
    assert len(b['bound'](10))==2
    b['device_action'](u,'devdrop',str(b['bound'](10)[0]['id']),0)
    assert not feed(1) and key(first) not in (root/'clients.json').read_text()
    assert feed(2)
    sock.recv(512)
    assert approve(3)
    b['set_kv']('card','TEST')
    def callback(s):
        b['on_callback']({'id':'q','from':{'id':10,'first_name':'Owner'},'message':{'chat':{'id':10},'message_id':9},'data':s})
    b['PAYMENTS']=False
    callback('devpay:2:6')
    assert db.execute('SELECT count(*) FROM pays').fetchone()[0]==0
    b['PAYMENTS']=True
    callback('devpay:2:7')
    callback('devpay:2:3')
    callback('devpay:2:3')
    assert db.execute('SELECT count(*) FROM pays').fetchone()[0]==1
    assert b['limit'](10)==2
    p=db.execute('SELECT * FROM pays').fetchone()
    assert p['amount']==40 and p['months']==0
    callback('paid:1')
    assert not b['settle'](1,True)
    assert b['settle'](1) and not b['settle'](1)
    assert b['limit'](10)==3 and approve(4)
    assert b['user'](10)['expires']==expiry
    assert db.execute('SELECT payment FROM referrals').fetchone()[0] is None
    b.update(kassa_on=lambda:True,kassa_create=lambda *a:('pid','https://example.org'))
    callback('devpay:3:6')
    b['kassa']=lambda *a,**kw:dict(Status='CONFIRMED',Amount=1,PaymentId='pid')
    b['kassa_poll']()
    assert b['limit'](10)==3
    b['kassa']=lambda *a,**kw:dict(Status='CONFIRMED',Amount=12000,PaymentId='pid')
    b['kassa_poll']()
    b['kassa_poll']()
    assert b['limit'](10)==6 and len(b['terms'](10))==4
    for i in [5,6,7]: assert approve(i)
    assert len(b['bound'](10))==6
    db.execute("UPDATE device_terms SET until_ts=0")
    db.commit()
    b['sync_xray']()
    assert len(b['bound'](10))==2 and b['limit'](10)==2
    assert len(json.loads((root/'clients.json').read_text()))==2
    db.execute("INSERT INTO pays(uid,months,amount,status) VALUES(10,1,100,'pending')")
    db.commit()
    b['settle'](3)
    assert b['user'](10)['expires']==expiry+37*86400
    db.close()
    sock.close()
    print('PASS devices, Xray list, manual and automatic orders, expiration, referral')
