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
    server.DATA=root/'profiles'
    class Channel:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def settimeout(self,*args): pass
        def sendto(self,item,dest):
            b['incoming'](*item.decode().split())
            server.export(root,server.DATA)
    server.socket=type("Transport",(),dict(AF_UNIX=1, SOCK_DGRAM=2, socket=lambda *a:Channel()))
    def feed(n,platform):
        server.export(root,server.DATA)
        access=json.loads(server.DATA.read_text())[token][1]
        return server.authorize({'X-HWID':'device-test-'+str(n),'X-Device-OS':platform},token,access)
    b['sync_xray']()
    legacy=str(uuid.uuid4())
    db.execute("INSERT INTO bindings(uid,fingerprint,platform,key) VALUES(10,'native','Evermore Android',?)",(legacy,))
    db.commit()
    b['sync_xray']()
    assert legacy not in (root/'clients.json').read_text() and not b['bound'](10)
    b['native_key'](u)
    assert path in out[-1][1] and 'vmess://' not in out[-1][1]
    first=feed(1,'Android')
    assert first
    b['incoming'](token,'b'*64,'Android')
    assert len(b['bound'](10))==1
    assert b['bound'](10)[0]['key']!=legacy
    print('PASS legacy revoked, /key subscription only, second Android denied')
    assert first and first==feed(1,'Android')
    assert feed(2,'Windows') and feed(3,'Android TV')
    b['incoming'](token,'a'*64,'iOS')
    assert len(b['bound'](10))==3
    assert master not in (root/'clients.json').read_text()
    assert json.loads(base64.b64decode(base64.b64decode(first)[8:]))['ps']=='[Швеция • резерв]'
    b['set_kv']('card','TEST')
    def callback(s):
        b['on_callback']({'id':'q','from':{'id':10,'first_name':'Owner'},'message':{'chat':{'id':10},'message_id':9},'data':s})
    b['PAYMENTS']=False
    callback('devpay:3:6')
    assert db.execute('SELECT count(*) FROM pays').fetchone()[0]==0
    b['PAYMENTS']=True
    callback('devpay:3:7')
    callback('devpay:3:4')
    callback('devpay:3:4')
    assert db.execute('SELECT count(*) FROM pays').fetchone()[0]==1
    assert b['limit'](10)==3
    p=db.execute('SELECT * FROM pays').fetchone()
    assert p['amount']==90 and p['months']==0
    callback('paid:1')
    assert not b['settle'](1,True)
    assert b['settle'](1) and not b['settle'](1)
    assert b['limit'](10)==4 and feed(4,'iOS')
    assert b['user'](10)['expires']==expiry
    assert db.execute('SELECT payment FROM referrals').fetchone()[0] is None
    b.update(kassa_on=lambda:True,kassa_create=lambda *a:('pid','https://example.org'))
    callback('devpay:4:6')
    b['kassa']=lambda *a,**kw:dict(Status='CONFIRMED',Amount=1,PaymentId='pid')
    b['kassa_poll']()
    assert b['limit'](10)==4
    b['kassa']=lambda *a,**kw:dict(Status='CONFIRMED',Amount=18000,PaymentId='pid')
    b['kassa_poll']()
    b['kassa_poll']()
    assert b['limit'](10)==6 and len(b['terms'](10))==3
    for i in [5,6]: assert feed(i,'Windows')
    assert len(b['bound'](10))==6
    db.execute("UPDATE device_terms SET until_ts=0")
    db.commit()
    b['sync_xray']()
    assert len(b['bound'](10))==3 and b['limit'](10)==3
    assert len(json.loads((root/'clients.json').read_text()))==3
    db.execute("INSERT INTO pays(uid,months,amount,status) VALUES(10,1,100,'pending')")
    db.commit()
    b['settle'](3)
    assert b['user'](10)['expires']==expiry+37*86400
    def snapshot(uid,receipt=None):
        raw=b['webapp_url'](b['user'](uid),receipt).split('#d=')[1]
        return json.loads(base64.urlsafe_b64decode(raw+'==='))
    assert snapshot(10,3)['receipt']==[3,1] and 'receipt' not in snapshot(20,3)
    b.update(kassa_on=lambda:False)
    b['set_kv']('price3',480)
    def order(amount):
        b['on_message']({'chat':{'type':'private','id':10},'from':{'id':10,'first_name':'Owner'},'text':'/start renew3_'+str(amount)})
    order(270)
    assert db.execute('SELECT max(id) FROM pays').fetchone()[0]==3
    order(480)
    assert db.execute('SELECT amount FROM pays WHERE id=4').fetchone()[0]==480
    assert 'receipt' not in snapshot(10,4)
    callback('paid:4')
    assert b['settle'](4) and not b['settle'](4)
    assert snapshot(10,4)['receipt']==[4,3]
    assert b['user'](10)['expires']==expiry+127*86400
    print('PASS checkout, outdated price, owner-only receipt, duplicate confirmation')
    from unittest.mock import patch
    b.update(kassa_on=lambda:False)
    db.execute("INSERT INTO users (id,name) VALUES (30,'Grace')")
    def submit():
        pid=db.execute("INSERT INTO pays(uid,months,amount,status,created) VALUES(30,1,180,'new',?)",(int(time.time()),)).lastrowid
        db.commit()
        b['pay_done'](b['user'](30),pid,9)
        return pid
    def end():
        return b['user'](30)['expires']
    now=int(time.time())
    with patch('time.time',return_value=now):
        pid=submit()
        assert end()==now+43200
        again=submit()
        b['pay_done'](b['user'](30),pid,9)
        assert not b['settle'](again)
        b['pay_decide'](pid,False,9,10)
        assert end()==0
        pid=submit()
        assert end()==0
        assert b['settle'](pid) and end()==now+30*86400
        pid=submit()
    with patch('time.time',return_value=now+3600):
        assert b['settle'](pid) and end()==now+60*86400+3600
        assert not b['settle'](pid)
        db.execute("UPDATE users SET expires=0 WHERE id=30")
        pid=submit()
    with patch('time.time',return_value=now+50000):
        assert not b['active'](b['user'](30))
        assert b['settle'](pid) and end()==now+50000+30*86400
        before=end()
        pid=submit()
        b['pay_decide'](pid,False,9,10)
        assert end()==before
    print('PASS 12h grace, rejection, retries, bonus, late confirmation, paid time preserved')
    b["set_kv"]("owner",10)
    b["admin"](20,"/manual_off",[])
    assert b["PAYMENTS"]
    b["admin"](10,"/manual_off",[])
    assert not b["PAYMENTS"]
    b["admin"](10,"/manual_on",[])
    assert not b["PAYMENTS"]
    b["admin"](10,"/manual_on",["confirm"])
    assert b["PAYMENTS"] and b["kv"]("manual_switch")=="1"
    db.close()

    print('PASS devices, Xray list, manual and automatic orders, expiration, referral')
