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
    charge={}
    def api(path,body=None,key=None):
        if body:
            charge.update(body,id=str(uuid.uuid4()),recipient=dict(account_id='1572644'),test=False,
                confirmation=dict(confirmation_url='https://example.org'),status='pending',paid=False)
        return charge
    b.update(YKEY='mock',yoo_api=api)
    b['set_kv']('admins','10')
    def probe(uid):
        b['on_message']({'chat':{'type':'private','id':uid},'from':{'id':uid,'first_name':'Test'},'text':'/testpay'})
    probe(20)
    assert not charge
    probe(10)
    assert charge['amount']==dict(value='1.00',currency='RUB')
    original=charge['id']
    probe(10)
    assert charge['id']==original
    charge.update(status='succeeded',paid=True)
    b['kassa_poll']()
    b['kassa_poll']()
    probe(10)
    assert charge['id']==original and b['user'](10)['expires']==expiry+86400
    assert b['user'](20)['expires']==expiry
    print('PASS admin 1 RUB, one day, duplicate blocked, no referral')
    for months,qty,price in [(1,0,179),(3,0,449),(0,1,90)]:
        before=b['user'](10)['expires']
        b['pay_plan'](b['user'](10),months,None,qty)
        assert charge['amount']['value']==f'{price}.00'
        b['kassa_poll']()
        charge.update(status='succeeded',paid=True)
        for k,bad in [('test',True),('recipient',{}),('amount',{}),('metadata',{}),('paid',False),('refunded_amount',dict(value='1.00'))]:
            old=charge.copy()
            charge[k]=bad
            b['kassa_poll']()
            assert db.execute('select status from pays order by id desc').fetchone()[0]=='pending'
            charge.clear()
            charge.update(old)
        b['kassa_poll']()
        b['kassa_poll']()
        assert b['user'](10)['expires']==before+(months*30+7*(months==1))*86400
    assert b['limit'](10)==4
    print('PASS YooKassa')
