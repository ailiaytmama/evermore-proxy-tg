import sqlite3
import unittest
from collections import Counter
from unittest.mock import Mock, patch
from spin_qa import DAY, ODDS, TestShop, init, prize, transact

class QA(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        init(self.db)
        self.shop = None

    def send(self, kind='state', n=0, amount=None, user='a', ticket=0):
        return transact(self.db,user,dict(kind=kind,nonce=f'{n:032x}',amount=amount),self.shop,lambda _:ticket)

    def test_exact_distribution(self):
        for mode, counts, total in [('normal',{1:420,3:320,5:170,7:70,14:18,30:2},3032)]:
            hist = Counter(prize(mode,t) for t in range(1000))
            self.assertEqual(hist,counts)
            self.assertEqual(sum(hist.elements()),total)
            self.assertEqual(sum(w for d,w in ODDS[mode]),1000)

    def test_shared_wallet(self):
        with patch('time.time',return_value=1800000000):
            self.send('deposit',1,78)
            self.assertEqual(self.send('week',2)['balance'],59)
            self.assertEqual(self.send('normal',3)['balance'],54)
            with self.assertRaises(ValueError):
                self.send('risk',4)
            self.assertEqual(self.send()['balance'],54)
            r=self.send('normal',4)
            self.assertEqual((r['days'],r['balance'],r['expiry']),(1,49,1800000000+9*DAY))
            r=self.send('month',5)
            self.assertEqual((r['balance'],r['expiry']),(0,1800000000+39*DAY))
            self.assertEqual(self.send('month',5),r)
            self.assertEqual(len(r['history']),5)
            self.assertEqual(self.send(user='b')['balance'],0)

    def test_parallel_debits(self):
        import threading
        import time
        from concurrent.futures import ThreadPoolExecutor
        uri='file:evermore-parallel?mode=memory&cache=shared'
        anchor=sqlite3.connect(uri,uri=True)
        self.addCleanup(anchor.close)
        init(anchor)
        transact(anchor,'a',dict(kind='deposit',amount=49,nonce='0'*32))
        gate=threading.Barrier(8)
        def buy(i):
            db=sqlite3.connect(uri,uri=True)
            try:
                gate.wait(timeout=5)
                for _ in range(100):
                    try:
                        transact(db,'a',dict(kind='month',nonce=str(i)*32))
                        return 1
                    except sqlite3.OperationalError as e:
                        if 'locked' not in str(e):
                            raise
                        time.sleep(.002)
                    except ValueError as e:
                        self.assertEqual(str(e),'Недостаточно средств')
                        return 0
                self.fail('busy')
            finally:
                db.close()
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(buy,range(1,9))),1)
        result=transact(anchor,'a',dict(kind='state'))
        self.assertEqual((result['balance'],len(result['history'])),(0,2))

    def test_expired(self):
        self.send('deposit',1,20)
        self.db.execute('UPDATE wallets SET expiry=1')
        self.db.commit()
        with patch('time.time',return_value=1800000000):
            self.assertEqual(self.send('week',2)['expiry'],1800000000+7*DAY)

    def test_insufficient(self):
        self.send('deposit',1,10)
        for k in ['week','month','bad']:
            with self.assertRaises(ValueError):
                self.send(k,2)
        self.assertEqual(self.send('normal',3,ticket=999)['days'],30)
        self.send('normal',4)
        with self.assertRaises(ValueError):
            self.send('normal',5)
        self.assertEqual(self.send()['balance'],0)

    def test_deposits(self):
        for v in [9,0,False,10.5,'100',-1,10001]:
            with self.assertRaises(ValueError):
                self.send('deposit',1,v)
        self.send('deposit',1,49)
        self.send('deposit',1,49)
        for kind in ['week','deposit']:
            with self.assertRaises(ValueError):
                self.send(kind,1,100)
        self.assertEqual(self.send()['balance'],49)

    def test_rollback(self):
        self.send('deposit',1,49)
        self.db.execute("CREATE TRIGGER broken BEFORE INSERT ON ledger BEGIN SELECT raise(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.send('month',2)
        self.assertEqual(self.send()['balance'],49)
        self.assertEqual(self.send()['expiry'],0)

    def start_checkout(self):
        self.shop=TestShop('123','test_fixture')
        self.p=dict(test=True,id='1'*36,recipient={'account_id':'123'},metadata={'qa_order':f'{1:032x}'},
                    amount={'value':'49.00','currency':'RUB'},confirmation={'confirmation_url':'https://yookassa.ru/checkout/'},
                    status='pending',paid=False)
        self.shop.request=Mock(return_value=self.p)
        self.assertEqual(self.send('deposit',1,49)['balance'],0)
        self.assertEqual(self.shop.request.call_args.args[2],f'{1:032x}')

    def test_payment(self):
        self.start_checkout()
        self.assertEqual(self.send('deposit',1,49)['balance'],0)
        self.p.update(status='succeeded',paid=True)
        for k,v in [('test',False),('amount',{}),('id','2'*36),('metadata',{}),('recipient',{})]:
            with patch.dict(self.p,{k:v}),self.assertRaises(ValueError):
                self.send('deposit',1,49)
        for k,v in [('paid',False),('refunded_amount',dict(value='1.00'))]:
            with patch.dict(self.p,{k:v}):
                self.assertEqual(self.send('deposit',1,49)['balance'],0)
        with self.assertRaises(ValueError):
            self.send('deposit',1,49,'b')
        for _ in range(2):
            self.assertEqual(self.send('deposit',1,49)['balance'],49)
        self.assertEqual(self.send('month',2)['balance'],0)
        self.assertEqual(self.send('deposit',1,49)['balance'],0)

    def test_cancel(self):
        self.start_checkout()
        self.p.update(status='canceled')
        self.assertIsNone(self.send('deposit',1,49)['pending'])
        self.assertEqual(self.send()['balance'],0)

    def test_no_live(self):
        with self.assertRaises(ValueError):
            TestShop('123','live_fixture')

if __name__=='__main__':
    unittest.main()
