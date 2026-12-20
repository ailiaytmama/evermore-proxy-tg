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
