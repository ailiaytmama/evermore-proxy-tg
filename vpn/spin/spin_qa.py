"""Local Evermore QA server. Never imports the live bot or opens its DB."""
import base64
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

APP = Path(__file__).resolve().parents[2] / "docs" / "app"
ORIGIN = "http://127.0.0.1:8787"
DB = Path.home() / ".evermore-spin-qa.sqlite3"
DAY = 86400
PLANS = {"week": (19, 7), "month": (49, 30)}
ODDS = {
    "normal": [(1,420),(3,320),(5,170),(7,70),(14,18),(30,2)],
}

def prize(mode, ticket):
    for days, weight in ODDS[mode]:
        if ticket < weight:
            return days
        ticket -= weight
    raise ValueError("Неверный билет")

def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS wallets(
      uid TEXT PRIMARY KEY, balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0),
      expiry INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS ledger(
      uid TEXT NOT NULL, nonce TEXT NOT NULL, kind TEXT NOT NULL, delta INTEGER NOT NULL,
      days INTEGER NOT NULL, created INTEGER NOT NULL, PRIMARY KEY(uid,nonce));
    CREATE TABLE IF NOT EXISTS invoices(
      nonce TEXT PRIMARY KEY, uid TEXT NOT NULL, amount INTEGER NOT NULL,
      created INTEGER NOT NULL, ref TEXT UNIQUE, url TEXT, status TEXT DEFAULT 'new');
    """)

def snapshot(db, uid):
    balance, expiry = db.execute("SELECT balance,expiry FROM wallets WHERE uid=?", (uid,)).fetchone()
    history = db.execute("SELECT kind,delta,days,created FROM ledger WHERE uid=? ORDER BY rowid DESC LIMIT 20",(uid,)).fetchall()
    pending = db.execute("SELECT nonce,amount,url FROM invoices WHERE uid=? AND status IN ('new','pending') ORDER BY rowid DESC LIMIT 1",(uid,)).fetchone()
    return dict(balance=balance, expiry=expiry, history=history, pending=pending)

def book(db, uid, nonce, kind, delta, days, now):
    if not db.execute("""UPDATE wallets SET balance=balance+?,
        expiry=CASE WHEN ?>0 THEN max(expiry,?)+? ELSE expiry END
        WHERE uid=? AND balance+?>=0""",(delta,days,now,days*DAY,uid,delta)).rowcount:
        raise ValueError("Недостаточно средств")
    db.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?)",(uid,nonce,kind,delta,days,now))

class TestShop:
    def __init__(self, shop, key):
        if not shop.isdigit() or not key.startswith("test_") or len(key)<10:
            raise ValueError("Нужны реквизиты тестового магазина ЮKassa")
        self.shop = shop
        self.auth = "Basic "+base64.b64encode(f"{shop}:{key}".encode()).decode()

    def request(self, path, body=None, nonce=None):
        headers = {"Authorization":self.auth, "Content-Type":"application/json"}
        if nonce:
            headers["Idempotence-Key"] = nonce
        req = urllib.request.Request("https://api.yookassa.ru/v3/"+path,
                                     json.dumps(body).encode() if body else None, headers)
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args):
                return None
        with urllib.request.build_opener(NoRedirect).open(req, timeout=12) as res:
            return json.load(res)

    def verify(self, payment, nonce, amount, ref=None):
        pid = payment.get("id","")
        if (payment.get("test") is not True or not re.fullmatch(r"[a-f0-9-]{36}",pid)
            or (ref and pid!=ref) or payment.get("recipient",{}).get("account_id")!=self.shop
            or payment.get("amount")!={"currency":"RUB","value":f"{amount}.00"}
            or payment.get("metadata",{}).get("qa_order")!=nonce):
            raise ValueError("Ответ тестового магазина не прошёл проверку")
        return pid

    def create(self, nonce, amount):
        body = dict(amount=dict(currency="RUB", value=f"{amount}.00"),capture=True,
                    description="Evermore VPN — тестовое пополнение без выдачи услуг",
                    metadata=dict(qa_order=nonce),
                    confirmation=dict(type="redirect",return_url=ORIGIN+"/spin.html"))
        p = self.request("payments",body,nonce)
        pid = self.verify(p,nonce,amount)
        url = p["confirmation"]["confirmation_url"]
        parts = urlsplit(url)
        if parts.scheme!="https" or parts.netloc not in ("yookassa.ru","yoomoney.ru"):
            raise ValueError("Неизвестный адрес тестовой кассы")
        return pid,url

    def check(self, nonce, amount, ref):
        p = self.request("payments/"+ref)
        self.verify(p,nonce,amount,ref)
        if p.get("status")=="canceled":
            return "canceled"
        if (p.get("status")=="succeeded" and p.get("paid") is True
            and p.get("refunded_amount",{}).get("value","0.00")=="0.00"):
            return "paid"
        return "pending"

def transact(db, uid, data, shop=None, draw=secrets.randbelow):
    kind = data["kind"]
    if kind not in (*ODDS,*PLANS,"deposit","state"):
        raise ValueError("Unsupported operation")
    nonce = data.get("nonce","")
    amount = data.get("amount")
    now = int(time.time())
    if kind!="state" and not re.fullmatch("[0-9a-f]{32}",nonce):
        raise ValueError("Неверный номер операции")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT OR IGNORE INTO wallets(uid) VALUES(?)",(uid,))
        if kind=="state":
            return snapshot(db,uid)
        prior = db.execute("SELECT kind,delta,days FROM ledger WHERE uid=? AND nonce=?",(uid,nonce)).fetchone()
        if prior:
            if prior[0]!=kind or (kind=="deposit" and prior[1]!=amount):
                raise ValueError("Номер операции уже занят")
            return dict(snapshot(db,uid),days=prior[2],status="paid")
        inv = db.execute("SELECT uid,amount,created,ref,url,status FROM invoices WHERE nonce=?",(nonce,)).fetchone()
        if inv and (kind!="deposit" or inv[:2]!=(uid,amount)):
            raise ValueError("Номер счёта уже занят")
        if kind in PLANS or kind in ODDS:
            cost,days = PLANS[kind] if kind in PLANS else (5,prize(kind,draw(1000)))
            book(db,uid,nonce,kind,-cost,days,now)
            return dict(snapshot(db,uid),days=days,status="paid")
        if kind!="deposit" or type(amount)!=int or not 10<=amount<=10000:
            raise ValueError("Пополнение от 10 до 10 000 ₽")
        if not shop:
            if inv:
                raise ValueError("Для проверки счёта нужен тестовый магазин")
            book(db,uid,nonce,kind,amount,0,now)
            return dict(snapshot(db,uid),status="paid")
        if not inv:
            if snapshot(db,uid)["pending"]:
                raise ValueError("Сначала проверьте предыдущий счёт")
            db.execute("INSERT INTO invoices(nonce,uid,amount,created) VALUES(?,?,?,?)",(nonce,uid,amount,now))
        elif inv[5]=="canceled":
            return dict(snapshot(db,uid),status="canceled")
    # Keep network I/O outside the SQLite transaction. Reuse the same provider key.
    if not inv or not inv[3]:
        if inv and now-inv[2]>=23*3600:
            with db:
                db.execute("UPDATE invoices SET status='canceled' WHERE nonce=? AND status='new'",(nonce,))
            return dict(snapshot(db,uid),status="canceled")
        ref,url = shop.create(nonce,amount)
        with db:
            db.execute("UPDATE invoices SET ref=?,url=?,status='pending' WHERE nonce=? AND status='new'",(ref,url,nonce))
        return dict(snapshot(db,uid),status="pending")
    status = shop.check(nonce,amount,inv[3])
    with db:
        db.execute("BEGIN IMMEDIATE")
        if status!="pending":
            changed = db.execute("UPDATE invoices SET status=? WHERE nonce=? AND status='pending'",(status,nonce)).rowcount
            if changed and status=="paid":
                book(db,uid,nonce,kind,amount,0,now)
        status = db.execute("SELECT status FROM invoices WHERE nonce=?",(nonce,)).fetchone()[0]
        return dict(snapshot(db,uid),status=status)

class Handler(BaseHTTPRequestHandler):
    def reply(self, body, code=200, mime="application/json", cookie=None):
        self.send_response(code)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'self'; base-uri 'none'")
        if cookie:
            self.send_header("Set-Cookie",f"spin_session={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.headers.get("Host")!=ORIGIN[7:] or self.path not in ("/","/index.html","/spin.html"):
            return self.send_error(404)
        page = APP / ("spin.html" if self.path=="/spin.html" else "index.html")
        html = page.read_text(encoding="utf-8").replace('<script src="https://telegram.org/js/telegram-web-app.js"></script>',"")
        self.reply(html,mime="text/html",cookie=None if self.session() else secrets.token_hex(32))

    def session(self):
        m = re.search(r"(?:^|; *)spin_session=([0-9a-f]{64})(?:;|$)",self.headers.get("Cookie",""))
        return m[1] if m else None

    def do_POST(self):
        uid = self.session()
        if (self.path!="/qa" or not uid or self.headers.get("Origin")!=ORIGIN
            or self.headers.get("Host")!=ORIGIN[7:] or self.headers.get("Content-Type")!="application/json"):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length",0))
            if not 0<size<=2048:
                return self.send_error(400)
            data = json.loads(self.rfile.read(size))
            db = sqlite3.connect(self.server.dbpath)
            try:
                state = transact(db,uid,data,self.server.shop)
            finally:
                db.close()
            self.reply(json.dumps(dict(state,provider=bool(self.server.shop))))
        except (KeyError,TypeError,json.JSONDecodeError):
            self.reply(json.dumps(dict(error="Ошибка данных")),400)
        except ValueError as exc:
            self.reply(json.dumps(dict(error=str(exc))),409)
        except Exception:
            self.reply(json.dumps(dict(error="Нет подтверждения. Повторите проверку.")),503)

if __name__=="__main__":
    shop = None
    if os.getenv("SPIN_TEST_SHOP") or os.getenv("SPIN_TEST_KEY"):
        shop = TestShop(os.getenv("SPIN_TEST_SHOP",""),os.getenv("SPIN_TEST_KEY",""))
    server = ThreadingHTTPServer(("127.0.0.1",8787),Handler)
    server.shop = shop
    server.dbpath = DB if not shop else DB.with_name(".evermore-spin-yoo-qa.sqlite3")
    with sqlite3.connect(server.dbpath) as connection:
        init(connection)
    connection.close()
    print(ORIGIN, "ЮKassa TEST" if shop else "Локальная имитация")
    server.serve_forever()
