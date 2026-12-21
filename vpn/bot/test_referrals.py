"""Run from vpn/bot with python3 -m unittest test_referrals."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import runpy
from pathlib import Path


class ReferralTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.dict(os.environ, EVERMORE_DIR=tmp.name, BOT_TOKEN='test', EVERMORE_PAYMENTS='0'):
            self.b = runpy.run_path(str(Path(__file__).with_name('bot.py')))['user'].__globals__
        self.db = self.b['db']
        self.addCleanup(self.db.close)
        self.sent = []
        self.b.update(tg=lambda *a, **k: None, send=lambda *a,**k:self.sent.append(a),
                      sync_xray=lambda:None, apk_url=lambda:'https://example.org',
                      bot_username=lambda:'evermore_test_bot')
        self.msg(10, '/start')
        self.link = '/start ref_'+self.b['referral_info'](10)['token']

    def msg(self, uid, text):
        self.b['on_message']({'chat':dict(id=uid,type='private'),'from':dict(id=uid),'text':text})

    def invoice(self, uid=20, ext=None):
        with self.db:
            return self.db.execute("INSERT INTO pays(uid,months,amount,status,created,ext) VALUES (?,1,100,'pending',strftime('%s','now'),?)",(uid,ext)).lastrowid

    def end(self, uid):
        return self.b['user'](uid)['expires']

    def test_trial_and_manual(self):
        self.msg(20,self.link)
        self.b['trial'](20)
        a = self.end(20)
        self.b['trial'](20)
        self.assertEqual(self.end(20),a)
        self.assertEqual(self.end(10),0)
        self.msg(20,'/pay')
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM pays").fetchone()[0],0)
        pid=self.invoice()
        for p in (pid,pid):
            self.b['pay_decide'](p,True,1,1)
        self.assertEqual(self.end(20),a+37*86400)
        before=self.end(10)
        self.assertGreater(before,0)
        self.b['settle'](self.invoice())
        self.assertEqual(self.end(20),a+67*86400)
        self.assertEqual(self.end(10),before)
        self.msg(10,'/refs')
        self.assertIn('Бонус: +7',self.sent[-1][1])
        self.assertIn(self.link.split()[1],self.sent[-1][1])

    def test_no_rebinding_or_cycles(self):
        self.msg(10,self.link)
        self.msg(30,'/start')
        self.msg(20,self.link)
        other='/start ref_'+self.b['referral_info'](30)['token']
        self.msg(20,other)
        self.msg(10,'/start ref_'+self.b['referral_info'](20)['token'])
        self.assertEqual([tuple(r) for r in self.db.execute('SELECT guest,host FROM referrals')],[(20,10)])

    def test_two_people_and_automatic(self):
        self.b['extend'](10,30)
        before=self.end(10)
        for i in [20,30]:
            self.msg(i,self.link)
            pid=self.invoice(i,str(i))
            self.assertIsNone(self.b['settle'](pid))
        self.b['kassa']=lambda *a,**kw: {'Status':'CONFIRMED','PaymentId':kw['PaymentId'],'Amount':10000}
        self.b['kassa_poll']()
        self.b['kassa_poll']()
        self.assertEqual(self.end(10),before+14*86400)
        self.assertEqual(self.b['referral_info'](10)['paid'],2)

    def test_concurrent(self):
        self.msg(20,self.link)
        p=self.invoice()
        with ThreadPoolExecutor(4) as pool:
            result=list(pool.map(self.b['settle'],[p]*8))
        self.assertEqual(sum(r is not None for r in result),1)

    def test_failed_credit_rolls_back(self):
        self.msg(20,self.link)
        p=self.invoice()
        self.db.execute("CREATE TRIGGER broken BEFORE UPDATE ON users WHEN NEW.id=10 BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(self.b['sqlite3'].IntegrityError):
            self.b['settle'](p)
        self.assertEqual(self.end(20),0)
        self.assertEqual(self.b['referral_info'](10)['paid'],0)
        self.assertEqual(self.db.execute("SELECT status FROM pays").fetchone()[0],'pending')

    def test_existing_start_and_trial(self):
        for uid in (20,30):
            self.msg(uid,'/start')
            if uid==30:
                self.b['trial'](uid)
            self.msg(uid,self.link)
            self.b['settle'](self.invoice(uid))
        self.assertEqual(self.b['referral_info'](10)['total'],0)
        self.assertEqual(self.end(10),0)

    def test_invalid_first_link(self):
        self.msg(20,'/start ref_invalid')
        self.msg(20,self.link)
        self.assertEqual(self.b['referral_info'](10)['total'],0)

    def test_guest_invites_new_friend(self):
        self.msg(20,self.link)
        self.msg(30,'/start ref_'+self.b['referral_info'](20)['token'])
        self.b['settle'](self.invoice(30))
        self.assertEqual(self.b['referral_info'](20)['paid'],1)
        self.assertEqual(self.end(10),0)

    def test_competing_links(self):
        self.msg(30,'/start')
        other='/start ref_'+self.b['referral_info'](30)['token']
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda link:self.msg(20,link), [self.link,other]*4))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM referrals WHERE guest=20").fetchone()[0],1)

    def test_past_payment(self):
        self.msg(20,'/start')
        self.b['settle'](self.invoice())
        self.msg(20,self.link)
        self.assertEqual(self.b['referral_info'](10)['total'],0)

    def test_declined_and_admin_grant(self):
        self.msg(20,self.link)
        self.b['extend'](20,30)
        self.b['pay_decide'](self.invoice(),False,1,1)
        self.assertEqual(self.end(10),0)
        self.assertEqual(self.b['referral_info'](10)['paid'],0)

    def test_code_credit_rollback(self):
        with self.db:
            self.db.execute("INSERT INTO codes VALUES ('GIFT',7,1,1)")
        with patch.dict(self.b, credit=unittest.mock.Mock(side_effect=RuntimeError)):
            with self.assertRaises(RuntimeError):
                self.b['try_code'](self.b['user'](10),'gift')
        self.assertEqual(self.db.execute("SELECT uses FROM codes").fetchone()[0],1)
        self.assertFalse(self.b['user'](10)['code'])

    def test_late_device_payment(self):
        with self.db:
            self.b['grant_terms'](10,3)
            before=self.b['terms'](10)
            self.b['grant_terms'](10,1)
            self.assertEqual(self.b['terms'](10),before[1:]+[before[0]+30*86400])

    def test_reload_retry(self):
        for devices in (False,True):
            for error in (OSError(),unittest.mock.Mock(returncode=1,stderr='')):
                with self.subTest(devices=devices,error=type(error)):
                    path=Path(self.b['CLIENTS'])
                    path.write_text('["previous"]')
                    run=unittest.mock.Mock(side_effect=[error,unittest.mock.Mock(returncode=0,stderr='')])
                    with patch.dict(self.b,DEVICE_MODE=devices,subprocess=unittest.mock.Mock(run=run)):
                        with self.assertRaises((RuntimeError,OSError)):
                            self.b['_sync_xray']()
                        self.b['_sync_xray']()
                        self.assertEqual(run.call_count,2)

    def test_revoked_host_keeps_bonus_without_access(self):
        self.b['trial'](10)
        self.msg(20,self.link)
        self.b['admin'](99,'/revoke',['10'])
        pid=self.invoice()
        self.b['settle'](pid)
        self.assertIsNone(self.b['settle'](pid))
        self.assertEqual(self.end(10),0)
        self.assertIsNone(self.b['user'](10)['uuid'])
        self.assertEqual(self.b['kv']('held_ref:10'),'7')
        self.assertEqual(self.b['days_left'](self.end(20)),37)
        self.b['extend'](10,30)
        self.assertEqual(self.b['days_left'](self.end(10)),37)
        self.assertIsNone(self.b['kv']('held_ref:10'))
        self.b['extend'](10,30)
        self.assertEqual(self.b['days_left'](self.end(10)),67)

    def test_delayed_receipt_after_xray_and_telegram_failure(self):
        self.msg(20,'/start')
        pid=self.invoice()
        self.b.update(sync_xray=unittest.mock.Mock(side_effect=RuntimeError('offline')),
                      send=unittest.mock.Mock(return_value=None),set_menu=lambda u:None)
        self.b['pay_decide'](pid,True,1,1)
        end=self.end(20)
        self.assertGreater(end,0)
        self.assertEqual(self.db.execute("select retries from receipt_queue").fetchone()[0],1)
        with self.db:
            self.db.execute("UPDATE receipt_queue SET due=0")
        send=unittest.mock.Mock(return_value=True)
        self.b['send']=send
        self.b['retry_receipts']()
        self.b['retry_receipts']()
        self.assertEqual(send.call_count,1)
        self.assertIsNone(self.b['settle'](pid))
        self.assertEqual(self.end(20),end)
        self.assertFalse(self.db.execute("select * from receipt_queue").fetchall())

    def test_old_orders_are_checked_and_manual_skipped(self):
        self.msg(20,'/start')
        manual=self.invoice()
        old=self.invoice(20,'yk:old')
        with self.db:
            self.db.execute('UPDATE pays SET created=1')
        state=unittest.mock.Mock(side_effect=[{},dict(Status='CONFIRMED',PaymentId='yk:old',Amount=10000)])
        self.b.update(YKEY='mock',yoo_state=state,set_menu=lambda u:None,notify_admins=lambda *a:None)
        for _ in range(2): self.b['kassa_poll']()
        self.assertEqual(state.call_count,1)
        self.b['old_check'][old]=0
        self.b['kassa_poll']()
        self.assertEqual(self.b['days_left'](self.end(20)),30)
        self.assertEqual(self.db.execute("SELECT status FROM pays WHERE id=?",(manual,)).fetchone()[0],'pending')

    def test_denial_signalled_even_if_throttled(self):
        import hashlib
        self.b['extend'](10,30)
        token=hashlib.sha256(('evermore-happ-v1:'+self.b['user'](10)['uuid']).encode()).hexdigest()
        deny=unittest.mock.Mock()
        with patch.dict(self.b,subprocess=unittest.mock.Mock()):
            self.b['incoming'](token,'1'*64,'Android',deny)
            for _ in range(2): self.b['incoming'](token,'2'*64,'iOS',deny)
        self.assertEqual(deny.call_count,2)
        self.assertEqual(len(self.b['bound'](10)),1)

    def test_https_with_old_http_service_enabled(self):
        root=Path(self.b['DIR'])
        for flag in ['plain-sub.enabled','happ.enabled']: (root/flag).touch()
        (root/'ip').write_text('192.0.2.1')
        self.b['extend'](10,30)
        link=self.b['happ_subscription'](self.b['user'](10))
        self.assertTrue(link.startswith('https://192.0.2.1:9443/sub/'))

    def test_243_device_purchase_sequences(self):
        from itertools import product
        now=1800000000
        with patch('time.time',return_value=now),self.db:
            for uid,seq in enumerate(product((1,2,3),repeat=5),100):
                for i,qty in enumerate(seq):
                    self.b['grant_terms'](uid,qty)
                    ends=self.b['terms'](uid)
                    self.assertLessEqual(len(ends),3)
                    self.assertEqual(sum(end-now for end in ends),sum(seq[:i+1])*30*86400)
