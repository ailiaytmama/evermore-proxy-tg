#!/usr/bin/env python3
"""Evermore VPN — Telegram-бот.

Работает на том же сервере, что и VPN. Только стандартная библиотека Python.

* доступ по коду-приглашению (владелец выдаёт /invite);
* каждому — личный ключ (VMess UUID), который можно отозвать;
* продление: оплата по СБП, владелец подтверждает кнопкой;
* мини-приложение (GitHub Pages) получает данные пользователя в #хэше ссылки —
  на сервер GitHub они не уходят.
"""
import base64
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid as uuidlib
from datetime import datetime, timezone, timedelta

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CLAIM_CODE = os.environ.get("CLAIM_CODE", "").strip()
DIR = os.environ.get("EVERMORE_DIR", "/etc/evermore")
DB_PATH = os.path.join(DIR, "bot.db")
CLIENTS = os.path.join(DIR, "clients.json")
WEBAPP = os.environ.get("WEBAPP_URL", "https://ailiaytmama.github.io/evermore-proxy-tg/app/")
REPO = "ailiaytmama/evermore-proxy-tg"
API = f"https://api.telegram.org/bot{TOKEN}/"
MSK = timezone(timedelta(hours=3))
PAYMENTS = os.getenv("EVERMORE_PAYMENTS") == "1"
FOREVER = 4102444800  # 2100-01-01

if not TOKEN:
    sys.exit("BOT_TOKEN не задан")

db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row
lock = threading.RLock()
db.executescript("""
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, name TEXT, username TEXT, uuid TEXT,
  expires INTEGER DEFAULT 0, created INTEGER, code TEXT, warned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS codes (code TEXT PRIMARY KEY, days INTEGER, uses INTEGER, created INTEGER);
CREATE TABLE IF NOT EXISTS invite_links (uid INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS referrals (
  guest INTEGER PRIMARY KEY, host INTEGER NOT NULL, joined INTEGER NOT NULL,
  payment INTEGER UNIQUE, CHECK(guest<>host));
CREATE INDEX IF NOT EXISTS referrals_host ON referrals(host);
CREATE TABLE IF NOT EXISTS receipt_queue (
 pid INTEGER PRIMARY KEY, due INTEGER NOT NULL, retries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS payment_wait (
 uid INTEGER PRIMARY KEY, pid INTEGER UNIQUE, started INTEGER, previous INTEGER);
CREATE TABLE IF NOT EXISTS pays (
  id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, months INTEGER, amount INTEGER,
  status TEXT, created INTEGER);
""")
try:
    db.execute("ALTER TABLE pays ADD COLUMN ext TEXT")
except sqlite3.OperationalError:
    pass
db.commit()


# ───────────────────────── хранилище ─────────────────────────
def kv(k, default=None):
    with lock:
        r = db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default


PAYMENTS = kv("manual_switch", "1" if PAYMENTS else "0") == "1"


def set_kv(k, v):
    with lock:
        db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, str(v)))
        db.commit()


def owner_id():
    v = kv("owner")
    return int(v) if v else None


def admins():
    """Владелец + соавторы, которых он добавил через /addadmin."""
    ids = [int(x) for x in (kv("admins", "") or "").split(",") if x.strip().isdigit()]
    o = owner_id()
    return ([o] if o else []) + [i for i in ids if i != o]


def is_admin(uid):
    return uid in admins()


def notify_admins(text, kb=None):
    for a in admins():
        send(a, text, kb)


def user(uid):
    with lock:
        return db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def active(u):
    return u is not None and u["expires"] > time.time()


def fmt_date(ts):
    if ts >= FOREVER:
        return "бессрочно"
    return datetime.fromtimestamp(ts, MSK).strftime("%d.%m.%Y")


def days_left(ts):
    return max(0, int((ts - time.time() + 86399) // 86400))


def read(path, default=""):
    try:
        with open(path) as source:
            return source.read().strip()
    except Exception:
        return default


# ───────────────────────── Telegram API ─────────────────────────
def tg(method, **params):
    data = json.dumps(params).encode()
    req = urllib.request.Request(API + method, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=70) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            res = json.load(e)
        except Exception:
            res = {"ok": False, "description": str(e)}
    except Exception as e:
        res = {"ok": False, "description": str(e)}
    if not res.get("ok"):
        print(f"[tg] {method}: {res.get('description')}", file=sys.stderr, flush=True)
    return res.get("result")


def send(chat, text, kb=None, **kw):
    p = dict(chat_id=chat, text=text, parse_mode="HTML", disable_web_page_preview=True, **kw)
    if kb:
        p["reply_markup"] = {"inline_keyboard": kb}
    return tg("sendMessage", **p)


def edit(chat, msg_id, text, kb=None):
    p = dict(chat_id=chat, message_id=msg_id, text=text, parse_mode="HTML", disable_web_page_preview=True)
    p["reply_markup"] = {"inline_keyboard": kb or []}
    return tg("editMessageText", **p)


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


BOT = {}


def bot_username():
    if "u" not in BOT:
        me = tg("getMe") or {}
        BOT["u"] = me.get("username", "")
    return BOT["u"]


# ───────────────────────── VPN ─────────────────────────
def happ_subscription(u, tls=False):
    """Issue only HTTPS links. Existing imports keep their original endpoint."""
    import hashlib, ipaddress, uuid
    if not active(u) or not u["uuid"] or not os.path.isfile(os.path.join(DIR, "happ.enabled")):
        return ""
    try:
        if uuid.UUID(u["uuid"]).version != 4:
            return ""
        ip = ipaddress.IPv4Address(read(os.path.join(DIR, "ip")))
    except ValueError:
        return ""
    token = hashlib.sha256(("evermore-happ-v1:" + u["uuid"]).encode()).hexdigest()
    return f"https://{ip}:9443/sub/{token}"


def vpn_link(uid_str):
    ip = read(os.path.join(DIR, "ip"))
    path = urllib.parse.quote(read(os.path.join(DIR, "ws.path"), "/"), safe="")
    return f"vmess://{uid_str}@{ip}:80?type=ws&path={path}#Evermore%20VPN"


# Device authorizations live in the bot DB. The HTTPS process has no DB access.
import re
import socket
import grp
DEVICE_SOCKET = '/run/evermore-devices.sock'
DEVICE_MODE = os.path.isfile(os.path.join(DIR,'devices.enabled'))
MONTH = 30*86400
device_sync_lock = threading.Lock()
db.executescript("""
CREATE TABLE IF NOT EXISTS device_terms(uid INTEGER, slot INTEGER CHECK(slot BETWEEN 3 AND 6), until_ts INTEGER NOT NULL, PRIMARY KEY(uid,slot));
CREATE TABLE IF NOT EXISTS device_pay(pid INTEGER PRIMARY KEY, qty INTEGER CHECK(qty BETWEEN 1 AND 4));
CREATE TABLE IF NOT EXISTS bindings(id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER, fingerprint TEXT, platform TEXT, key TEXT UNIQUE, retired INTEGER DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS one_binding ON bindings(uid,fingerprint) WHERE retired=0;
CREATE TABLE IF NOT EXISTS pending_devices(uid INTEGER PRIMARY KEY, fingerprint TEXT, platform TEXT, nonce TEXT, created INTEGER);
""")
def terms(uid):
    with lock:
        return [r[0] for r in db.execute("SELECT until_ts FROM device_terms WHERE uid=? AND until_ts>? ORDER BY until_ts",(uid,time.time()))]


def limit(uid):
    return min(6,3+len(terms(uid)))


def bound(uid):
    with lock:
        return db.execute("SELECT * FROM bindings WHERE uid=? AND retired=0 AND fingerprint!='native' ORDER BY id",(uid,)).fetchall()


def category(platform):
    if platform in ('Windows','macOS','Linux','PC'): return 'PC'
    if platform=='TV': return 'TV'
    return 'phone'


def can_add(uid,platform):
    rows=bound(uid)
    kinds={category(r['platform']) for r in rows}
    return len(rows)<6 and (category(platform) not in kinds or len(rows)-len(kinds)<len(terms(uid)))


def trim_devices(uid):
    kinds=set()
    paid=len(terms(uid))
    for row in bound(uid):
        kind=category(row['platform'])
        if kind not in kinds:
            kinds.add(kind)
        elif paid:
            paid-=1
        else:
            db.execute("UPDATE bindings SET retired=1 WHERE id=?",(row['id'],))


def device_view(uid):
    periods=terms(uid)
    return dict(limit=min(6,3+len(periods)),used=min(len(bound(uid)),min(6,3+len(periods))),ends=periods,
                sales=bool(PAYMENTS and (kassa_on() or manual_on())))


def grant_terms(uid,qty):
    # Credit whole 30-day periods. A late payment at capacity extends the earliest places.
    trim_devices(uid)
    ends=dict(db.execute("SELECT slot,until_ts FROM device_terms WHERE uid=?",(uid,)).fetchall())
    now=int(time.time())
    # Older databases allow four slots. Preserve existing terms, but sell at most three extras.
    active_slots=[n for n in ends if ends[n]>now]
    free=[n for n in range(3,7) if n not in active_slots]
    slots=free[:max(0,3-len(active_slots))]+active_slots
    for _ in range(qty):
        slot=min(slots,key=lambda n:ends.get(n,0))
        end=max(now,ends.get(slot,0))+MONTH
        ends[slot]=end
        db.execute('INSERT OR REPLACE INTO device_terms VALUES (?,?,?)',(uid,slot,end))


def show_devices(u):
    uid=u['id']
    if not DEVICE_MODE:
        return send(uid,"Управление устройствами пока не подключено.")
    with lock, db:
        trim_devices(uid)
        rows=bound(uid)
        periods=terms(uid)
    text=f"📱 <b>Устройства · {len(rows)} из {limit(uid)}</b>\n\nВключены один телефон (Android или iOS), один телевизор и один ПК. Повтор категории — 90 ₽ за 30 дней. До 6 устройств. Привязка автоматическая."
    if periods:
        text+="\nДополнительные места до "+", ".join(fmt_date(t) for t in periods)
    kb=[]
    for row in rows:
        kb.append([dict(text=f"Отключить · {row['platform']} №{row['id']}",callback_data=f"devdel:{row['id']}")])
    with lock:
        blocked=db.execute("SELECT id,platform FROM bindings WHERE uid=? AND retired=2",(uid,)).fetchall()
    for r in blocked:
        kb.append([dict(text=f"Разблокировать {r['platform']} №{r['id']}",callback_data=f"devallow:{r['id']}")])
    kb.append([dict(text="Открыть приложение" ,web_app={"url":webapp_url(u)})])
    send(uid,text,kb)


def incoming(token, fingerprint, platform, deny=lambda:None):
    if not all(re.fullmatch('[a-f0-9]{64}',x) for x in (token,fingerprint)):
        return
    if platform not in ('Android','iOS','Windows','macOS','Linux','TV','PC','HAPP'):
        return
    with lock, db:
        uid=next((r['id'] for r in db.execute("SELECT id,uuid FROM users WHERE expires>? AND uuid IS NOT NULL",(time.time(),))
                  if secrets.compare_digest(hashlib.sha256(('evermore-happ-v1:'+r['uuid']).encode()).hexdigest(),token)),None)
        if uid is None:
            return
        trim_devices(uid)
        blocked=db.execute("SELECT id,platform FROM bindings WHERE uid=? AND fingerprint=? AND retired=2",(uid,fingerprint)).fetchone()
        if blocked:
            deny()
            # Отключённое через /devices устройство не подключается само. Подскажем, как вернуть.
            seen=db.execute("SELECT v FROM kv WHERE k=?",(f"devblk:{blocked['id']}",)).fetchone()
            if seen and time.time()-int(seen[0])<3600:
                return
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)",(f"devblk:{blocked['id']}",str(int(time.time()))))
        full=False
        if not blocked and not any(r['fingerprint']==fingerprint for r in bound(uid)):
            if not can_add(uid,platform):
                full=True
            else:
                db.execute("INSERT INTO bindings(uid,fingerprint,platform,key) VALUES(?,?,?,?)",(uid,fingerprint,platform,str(uuidlib.uuid4())))
        if full:
            deny()
            # Не чаще раза в час: HAPP повторяет запрос при каждом обновлении.
            seen=db.execute("SELECT v FROM kv WHERE k=?",(f"devfull:{uid}",)).fetchone()
            if seen and time.time()-int(seen[0])<3600:
                return
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)",(f"devfull:{uid}",str(int(time.time()))))
    if blocked:
        send(uid,f"🔒 {blocked['platform']} №{blocked['id']} пытается обновить подписку, но вы отключили это устройство в /devices.\n\n"
                 "Если это ваше устройство, разблокируйте его и обновите подписку в HAPP.",
             [[dict(text=f"Разблокировать {blocked['platform']} №{blocked['id']}",callback_data=f"devallow:{blocked['id']}")]])
        return
    if full:
        kind={'PC':'компьютера','TV':'телевизора'}.get(category(platform),'телефона')
        send(uid,f"📵 Новое устройство ({platform}) не подключено: место {kind} уже занято.\n\n"
                 "Отключите старое устройство в /devices"+(" или докупите место" if PAYMENTS else "")+
                 ", затем обновите подписку в HAPP.",[[dict(text="📱 Устройства",callback_data="devices")]])
        return
    # Сначала публикуем профиль, чтобы HAPP получил его без ожидания перезапуска Xray.
    subprocess.run(['systemctl','start','evermore-happ-export.service'],timeout=20,check=True)
    sync_xray()
    subprocess.run(['systemctl','start','evermore-happ-export.service'],timeout=20,check=True)


def device_listener():
    if os.path.exists(DEVICE_SOCKET):
        os.unlink(DEVICE_SOCKET)
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        sock.bind(DEVICE_SOCKET)
        os.chown(DEVICE_SOCKET,0,grp.getgrnam('evermore-happ').gr_gid)
        os.chmod(DEVICE_SOCKET,0o660)
        while True:
            try:
                data,peer=sock.recvfrom(512)
                parts=data.decode('ascii').split()
                def deny():
                    # Only a one-byte negative acknowledgement to our ephemeral local peer.
                    if isinstance(peer,bytes) and re.fullmatch(rb'\x00evermore-[0-9a-f]{32}',peer):
                        try:
                            sock.sendto(b'N',socket.MSG_DONTWAIT,peer)
                        except OSError:
                            pass
                if len(parts)==3:
                    incoming(*parts,deny=deny)
            except Exception:
                print('[devices] request failed',flush=True)


def refresh_devices(uid):
    sync_xray()
    subprocess.run(['systemctl','start','evermore-happ-export.service'],timeout=25,check=True)
    set_menu(user(uid))


def device_action(u,verb,arg,msg):
    uid=u['id']
    if not active(u) or not DEVICE_MODE:
        return send(uid,"Нужна активная подписка.")
    if verb=='devdel' and arg.isdigit():
        return edit(uid,msg,"Отключить устройство? Оно перестанет работать и не подключится снова, пока вы не разблокируете его здесь же, в /devices.",[[dict(text="Да, отключить",callback_data="devdrop:"+arg),dict(text="Назад",callback_data="devices")]])
    result="Запрос устарел. Откройте /devices."
    changed=False
    with lock, db:
        trim_devices(uid)
        if verb=='devallow' and arg.isdigit():
            if db.execute("UPDATE bindings SET retired=1 WHERE uid=? AND id=? AND retired=2",(uid,int(arg))).rowcount:
                result="Разблокировано. Обновите профиль в HAPP."
        if verb=='devdrop' and arg.isdigit():
            if arg!='0':
                changed=db.execute("UPDATE bindings SET retired=CASE WHEN fingerprint='native' THEN 1 ELSE 2 END WHERE id=? AND uid=? AND retired=0",(int(arg),uid)).rowcount
            if changed:
                result="Ключ отключён. Управление — /devices."
    if changed:
        refresh_devices(uid)
    edit(uid,msg,result)


def device_quote(u,target):
    uid=u['id']
    if not DEVICE_MODE or not active(u) or not 3<=target<=6:
        return send(uid,'Для выбора устройств нужна активная подписка.')
    start=limit(uid)
    if target<=start:
        return show_devices(u)
    amount=(target-start)*90
    if not PAYMENTS or not (kassa_on() or manual_on()):
        return send(uid,"Оплата пока выключена. Телефон, телевизор и ПК уже включены в подписку.")
    send(uid,f"📱 Лимит {start} → {target}. Дополнительно мест: {target-start}. Срок каждого — 30 дней от оплаты. Нужна активная основная подписка, она оплачивается отдельно. Автосписаний нет.\n\nК оплате {amount} ₽.",
         [[dict(text=f"Перейти к оплате · {amount} ₽",callback_data=f"devpay:{start}:{target}")]])


def device_receipt(pid,u):
    with lock:
        row=db.execute('SELECT qty FROM device_pay WHERE pid=?',(pid,)).fetchone()
    if row:
        return f"✅ Оплачено дополнительных мест: {row[0]} на 30 дней. Лимит: {limit(u['id'])}. Управление — /devices."
    return f"💳 <b>Оплата принята</b>\n\nПодписка продлена до <b>{fmt_date(u['expires'])}</b>"



def native_key(u,confirm=False):
    uid=u['id']
    if not active(u):
        return ask_code(uid)
    link=happ_subscription(u,tls=True)
    if not link:
        return send(uid,"Подписка недоступна. Обратитесь в поддержку.")
    send(uid,f"Обновите Evermore VPN для Android. Скопируйте ссылку и нажмите «Ссылка» в приложении. Каждая установка занимает место телефона. Управление — /devices. Не пересылайте ссылку.\n<code>{esc(link)}</code>")


def sync_xray(force=False):
    with device_sync_lock:
        _sync_xray(force)


def _sync_xray(force=False):
    """Записываем ключи активных пользователей и перезапускаем Xray, если список изменился."""
    with lock, db:
        rows=db.execute("SELECT id,uuid FROM users WHERE expires>? AND uuid IS NOT NULL",(time.time(),)).fetchall()
        if DEVICE_MODE:
            want=[]
            for row in rows:
                trim_devices(row["id"])
                want.extend(b["key"] for b in bound(row["id"]))
            want.sort()
        else:
            want=sorted(row["uuid"] for row in rows)
    try:
        with open(CLIENTS) as current:
            have = sorted(json.load(current))
    except Exception:
        have = None
    if want == have and not force:
        return
    tmp = CLIENTS + ".tmp"
    with open(tmp, "w") as updated:
        json.dump(want, updated)
    os.replace(tmp, CLIENTS)
    try:
        r = subprocess.run(["/usr/local/bin/evermore-vpn", "reload"], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("Xray reload failed")
    except (OSError, RuntimeError):
        # Force the next synchronization to retry the reload.
        if have is not None:
            with open(tmp,"w") as old:
                json.dump(have,old)
            os.replace(tmp,CLIENTS)
        else:
            os.unlink(CLIENTS)
        raise
    print(f"[xray] reload → {r.returncode} {r.stderr.strip()[-200:]}", flush=True)


APK = {"t": 0, "url": f"https://github.com/{REPO}/releases"}


def apk_url():
    if time.time() - APK["t"] < 3600:
        return APK["url"]
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases?per_page=100",
                                     headers={"User-Agent": "evermore-bot"})
        rels = json.load(urllib.request.urlopen(req, timeout=15))
        best = None
        for r in rels:
            tag = r.get("tag_name", "")
            if not tag.startswith("vpn-v"):
                continue
            try:
                n = tuple(int(x) for x in tag[5:].split("."))
            except ValueError:
                continue
            a = next((x for x in r.get("assets", []) if x["name"].endswith(".apk")), None)
            if a and (best is None or n > best[0]):
                best = (n, a["browser_download_url"])
        if best:
            APK["url"] = best[1]
        APK["t"] = time.time()
    except Exception as e:
        print(f"[apk] {e}", flush=True)
    return APK["url"]


def support_url():
    o = owner_id()
    ou = user(o) if o else None
    if ou and ou["username"]:
        return f"https://t.me/{ou['username']}"
    return f"https://t.me/{bot_username()}?start=help"


def prices():
    return int(kv("price1", 179)), int(kv("price3", 449))


def referral_info(uid):
    with lock, db:
        row = db.execute("SELECT token FROM invite_links WHERE uid=?", (uid,)).fetchone()
        if row:
            token = row[0]
        else:
            token = secrets.token_urlsafe(16)
            db.execute("INSERT INTO invite_links VALUES (?,?)", (uid, token))
        total, paid = db.execute("SELECT count(*),count(payment) FROM referrals WHERE host=?", (uid,)).fetchone()
        return dict(token=token, total=total, paid=paid)


def show_refs(u):
    r = referral_info(u["id"])
    held=int(kv(f"held_ref:{u['id']}","0"))
    note=f"Из них {held} дн. ждут восстановления подписки.\n" if held else ""
    link = f"https://t.me/{bot_username()}?start=ref_{r['token']}"
    send(u["id"], f"👥 <b>Рефералы</b>\nПриглашено: {r['total']} · Оплатили: {r['paid']} · Бонус: +{7*r['paid']} дн.\n\n"
         f"{note}Только для новых пользователей. Друг должен впервые запустить бота по вашей ссылке. После первой оплаты друга вы оба получите по 7 дней. Пробный период и продления не учитываются.\n\n"
         + link, main_kb(u) if active(u) else None, disable_notification=True)


def webapp_url(u, receipt=None):
    p1, p3 = prices()
    data = {
        "n": u["name"] or "",
        "e": u["expires"],
        "l": vpn_link(u["uuid"]) if u["uuid"] else "",
        "sub": happ_subscription(u),
        "devices": device_view(u["id"]) if DEVICE_MODE else None,
        "a": apk_url(),
        "b": bot_username(),
        "s": support_url(),
        "p": p1 if PAYMENTS else 0,
        "plans": [p1,p3],
        "checkout": bool(PAYMENTS and (manual_on() or kassa_on())),
        "paused": not PAYMENTS,
        "ref": referral_info(u["id"]),
    }
    if receipt is not None:
        with lock:
            paid=db.execute("SELECT id,months FROM pays WHERE id=? AND uid=? AND status='ok'",(receipt,u["id"])).fetchone()
        if paid:
            data["receipt"]=[paid["id"],1 if paid["months"]==-1 else paid["months"]]
    raw = base64.urlsafe_b64encode(json.dumps(data, ensure_ascii=False).encode()).decode().rstrip("=")
    return f"{WEBAPP}#d={raw}"


def set_menu(u):
    """Кнопка «Открыть VPN» слева от поля ввода — с личными данными пользователя."""
    if active(u):
        tg("setChatMenuButton", chat_id=u["id"],
           menu_button={"type": "web_app", "text": "Открыть VPN", "web_app": {"url": webapp_url(u)}})
    else:
        tg("setChatMenuButton", chat_id=u["id"], menu_button={"type": "commands"})


# ───────────────────────── экраны ─────────────────────────
def main_kb(u,receipt=None):
    return [
        [{"text": "📱 Открыть приложение", "web_app": {"url": webapp_url(u,receipt)}}],
        *([[{"text":"💳 Продлить подписку","callback_data":"pay"}]] if PAYMENTS else []),
        *([[{"text":"📱 Устройства","callback_data":"devices"}]] if DEVICE_MODE else []),
        [{"text":"👥 Рефералы","callback_data":"refs"}],
        [{"text": "💬 Связаться с поддержкой", "url": support_url()}],
    ]


def welcome(u):
    left = "∞" if u["expires"] >= FOREVER else str(days_left(u["expires"]))
    text = (
        f"🐺 <b>Evermore VPN</b>\n\n"
        f"Подписка активна до <b>{fmt_date(u['expires'])}</b>"
        + (f" · осталось {left} дн." if u["expires"] < FOREVER else "") + "\n\n"
        "1️⃣ <b>Откройте приложение</b> кнопкой ниже\n\n"
        "2️⃣ Нажмите «Установка» и следуйте шагам — это пара минут\n\n"
        "3️⃣ Готово! Пользуйтесь Evermore VPN 🙌\n\n"
        "Возникли вопросы? Напишите в поддержку — обязательно поможем 🧑‍💻"
    )
    send(u["id"], text, main_kb(u))
    set_menu(u)


def eligible(u):
    uid = u["id"]
    return (kv("public_trial","1") == "1" and kv(f"eligible:{uid}") and not is_admin(uid)
            and not (u["uuid"] or u["expires"] or u["code"] or kv(f"trial:{uid}"))
            and not db.execute("SELECT 1 FROM pays WHERE uid=?", (uid,)).fetchone())


def lapsed(u):
    """Подписка была, но закончилась (не отозвана администратором) — можно продлить оплатой."""
    return bool(u and not active(u) and (u["expires"] or 0) > 0 and u["uuid"])


def ask_code(chat):
    with lock:
        u = user(chat)
        available = eligible(u)
    if PAYMENTS and lapsed(u):
        return send(chat, "⌛️ Подписка закончилась. Продлите её, и VPN снова заработает.",
                    [[{"text": "💳 Продлить подписку", "callback_data": "pay"}],
                     [{"text": "💬 Связаться с поддержкой", "url": support_url()}]])
    if available:
        return send(chat, "Запустите пробный период или пришлите код приглашения.",
                    [[{"text":"Бесплатно на 72 часа","callback_data":"trial"}]])
    send(chat,"Пришлите код приглашения.")


def trial(uid):
    with lock, db:
        u = user(uid)
        granted = eligible(u)
        if granted:
            now = int(time.time())
            db.execute("INSERT INTO kv VALUES (?,?)", (f"trial:{uid}",str(now)))
            db.execute("UPDATE users SET expires=?,uuid=?,warned=1 WHERE id=?",
                       (now+259200,str(uuidlib.uuid4()),uid))
    if granted:
        sync_xray()
    u = user(uid)
    return welcome(u) if active(u) else ask_code(uid)


def upsert_user(frm, token=None):
    uid = frm["id"]
    name = (frm.get("first_name", "") + " " + frm.get("last_name", "")).strip()
    # Register and bind in a single transaction. Only the inserting request can bind.
    result = None
    now = int(time.time())
    with lock, db:
        created = db.execute("""INSERT INTO users (id,name,username,created) VALUES (?,?,?,?)
                                ON CONFLICT(id) DO NOTHING""",
                             (uid, name, frm.get("username"), now)).rowcount
        if not created:
            db.execute("UPDATE users SET name=?, username=? WHERE id=?", (name, frm.get("username"), uid))
            if token is not None:
                result = "Вы уже зарегистрированы. Приглашение действует только при первом запуске. Ваша ссылка для друзей — /refs."
        else:
            db.execute("INSERT OR IGNORE INTO kv VALUES (?,?)", (f"eligible:{uid}", "1"))
            if token is not None:
                bound = db.execute("""INSERT INTO referrals(guest,host,joined)
                    SELECT ?, l.uid, ? FROM invite_links l JOIN users u ON u.id=l.uid
                    WHERE l.token=? AND l.uid<>?
                    AND NOT EXISTS (SELECT 1 FROM pays WHERE uid=?)
                    ON CONFLICT(guest) DO NOTHING""", (uid, now, token, uid, uid)).rowcount
                result = ("🎁 Приглашение принято! После вашей первой оплаты вы оба получите по 7 дней."
                          if bound else "Ссылка недействительна. Вы зарегистрированы без приглашения.")
        return user(uid), result


WAIT_SECONDS = 12 * 3600


def finish_wait(uid, accepted=False):
    # Caller owns transaction. Only undo our own temporary expiry.
    w = db.execute("SELECT * FROM payment_wait WHERE uid=?", (uid,)).fetchone()
    if not w:
        return
    deadline = w["started"] + WAIT_SECONDS
    now = int(time.time())
    end = w["previous"]
    if accepted:
        end = max(end, w["started"]) + min(WAIT_SECONDS, max(0, now - w["started"]))
    db.execute("UPDATE users SET expires=?, warned=0 WHERE id=? AND expires=?",
               (end, uid, max(deadline, w["previous"])))
    db.execute("DELETE FROM payment_wait WHERE uid=?", (uid,))


def credit(uid, days):
    # Caller holds the lock and owns the transaction.
    u = user(uid)
    if not u:
        raise ValueError("Unknown subscription")
    # Independent gifts/credits must survive a subsequent rejection.
    finish_wait(uid)
    u = user(uid)
    held=int(kv(f"held_ref:{uid}", "0"))
    if days is not None:
        days += held
    db.execute("DELETE FROM kv WHERE k IN (?,?)",(f"held_ref:{uid}",f"revoked:{uid}"))
    base = max(int(time.time()), u["expires"] or 0)
    end = FOREVER if days is None or base >= FOREVER else base + days * 86400
    db.execute("UPDATE users SET expires=?, warned=0, uuid=COALESCE(uuid, ?) WHERE id=?",
               (end, str(uuidlib.uuid4()), uid))


def extend(uid, days):
    with lock, db:
        credit(uid, days)
    sync_xray()
    return user(uid)


def settle(pid, automatic=False):
    # Claim the invoice, mark the referral and credit both users in ONE transaction.
    with lock, db:
        changed = db.execute("""UPDATE pays SET status='ok' WHERE id=? AND amount>0 AND
            ((months=-1 AND amount=1 AND ext LIKE 'yk:%') OR months>0 OR (months=0 AND EXISTS (SELECT 1 FROM device_pay d WHERE d.pid=pays.id AND pays.amount IN (d.qty*40,d.qty*90))))
            AND ((?=1 AND ext IS NOT NULL AND status IN ('new','pending'))
              OR (?=0 AND ext IS NULL AND status='pending'))""", (pid, int(automatic), int(automatic)))
        if not changed.rowcount:
            return None
        p = db.execute("SELECT * FROM pays WHERE id=?", (pid,)).fetchone()
        uid = p["uid"]
        # Save delivery intent in the same transaction as the credit.
        db.execute("INSERT INTO receipt_queue(pid,due) VALUES (?,?)",(pid,int(time.time())+120))
        if p["months"]==0:
            qty=db.execute("SELECT qty FROM device_pay WHERE pid=?",(pid,)).fetchone()[0]
            grant_terms(uid,qty)
            return user(uid)
        if p["months"] == -1:  # admin-only, one paid day, no referral
            bonus = 0
            credit(uid, 1)
        else:
            finish_wait(uid, accepted=True)
            db.execute("DELETE FROM kv WHERE k=?", (f"wait_used:{uid}",))
            bonus = db.execute("""UPDATE referrals SET payment=? WHERE guest=? AND payment IS NULL
              AND NOT EXISTS (SELECT 1 FROM pays WHERE uid=? AND months>0 AND status='ok' AND id<>?)""",
              (pid,uid,uid,pid)).rowcount
            credit(uid, p["months"]*30 + 7*bonus)
            if bonus:
                host = db.execute("SELECT host FROM referrals WHERE guest=?", (uid,)).fetchone()[0]
                h=user(host)
                deferred=bool(kv(f"revoked:{host}") or
                    (not h["uuid"] and not h["expires"] and kv(f"trial:{host}")))
                if deferred:
                    db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)",
                               (f"held_ref:{host}",str(int(kv(f"held_ref:{host}","0"))+7)))
                else:
                    credit(host, 7)
    try:
        sync_xray()
    except Exception as exc:
        # The invoice is already paid. Housekeeping retries the sync independently.
        print("[paid-sync]",pid,type(exc).__name__,flush=True)
    if bonus:
        send(uid, "🎁 К подписке добавлено 7 дней за приглашение!")
        h = user(host)
        if deferred:
            send(host, "🎁 За друга сохранено 7 дней. Добавим их при восстановлении подписки.")
        else:
            set_menu(h)
            send(host, "🎁 Друг впервые оплатил подписку! Вам начислено 7 дней.", main_kb(h))
    return user(uid)


def try_code(u, code):
    code = code.strip().upper()
    with lock, db:
        c = db.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not c or c["uses"] <= 0:
            return False
        db.execute("UPDATE codes SET uses=uses-1 WHERE code=?", (code,))
        db.execute("UPDATE users SET code=? WHERE id=?", (code, u["id"]))
        credit(u["id"], c["days"])
    sync_xray()
    u = user(u["id"])
    send(u["id"], f"✅ Код принят! Доступ открыт на <b>{c['days']} дн.</b>")
    if True:
        notify_admins(f"👋 Новый пользователь по коду <code>{code}</code>: {esc(u['name'])}"
                f"{' @' + u['username'] if u['username'] else ''} (id <code>{u['id']}</code>)")
    welcome(u)
    return True


# ───────────────────────── оплата ─────────────────────────
BANK_KEYS = ["Получатель", "Номер счета", "БИК", "Банк-получатель", "Корр. счет", "Назначение платежа", "ИНН", "КПП"]


def parse_bank(text):
    """Реквизиты в формате «Ключ:» и значение на этой же или следующей строке."""
    out, key = {}, None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.lower().startswith("реквизиты"):
            continue
        k, sep, v = line.partition(":")
        if sep and k.strip() in BANK_KEYS:
            key = k.strip()
            if v.strip():
                out[key] = v.strip()
                key = None
        elif key:
            out[key] = (out.get(key, "") + " " + line).strip()
    return out


def bank():
    try:
        return json.loads(kv("bank", "") or "{}")
    except Exception:
        return {}


def kop(pid):
    """Копейки делают сумму каждого платежа уникальной — по ней платёж легко найти в выписке."""
    return 10 + pid % 90


def money(amount, pid):
    with lock:
        if db.execute("SELECT 1 FROM device_pay WHERE pid=?",(pid,)).fetchone():
            return f"{amount} ₽"
    return f"{amount},{kop(pid):02d} ₽"


# ───────────────────────── Т-Касса (СБП с фиксированной суммой) ─────────────────────────
KASSA = "https://securepay.tinkoff.ru/v2/"


YSHOP = '1572644'
YKEY = ''
if os.getenv('CREDENTIALS_DIRECTORY') and os.path.isfile(os.path.join(os.environ['CREDENTIALS_DIRECTORY'],'yookassa')):
    with open(os.path.join(os.environ['CREDENTIALS_DIRECTORY'],'yookassa')) as secret:
        YKEY = secret.read().strip()
    if not YKEY.startswith('live_'):
        raise RuntimeError('Expected production YooKassa credential')
    PAYMENTS = kv('yoo_enabled','0') == '1'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def yoo_api(path, body=None, key=None):
    auth = base64.b64encode((YSHOP+':'+YKEY).encode()).decode()
    headers = {'Authorization':'Basic '+auth}
    if body:
        headers.update({'Content-Type':'application/json','Idempotence-Key':key})
    req = urllib.request.Request('https://api.yookassa.ru/v3/'+path,
        json.dumps(body).encode() if body else None,headers)
    with urllib.request.build_opener(NoRedirect).open(req,timeout=8) as response:
        return json.load(response)

def yoo_create(pid, amount, months):
    title = str(months*30)+' дней' if months else 'дополнительные устройства на 30 дней'
    if months == -1:
        title = 'проверка подписки на 1 день'
    body = dict(amount=dict(value=f'{amount}.00',currency='RUB'),capture=True,
        metadata={'order':str(pid)},description=f'Evermore VPN · {title} · EVM-{pid}',
        confirmation=dict(type='redirect',return_url='https://t.me/'+bot_username()))
    key = str(uuidlib.uuid4())
    for attempt in range(2):
        try:
            result = yoo_api('payments',body,key)
            ref = str(uuidlib.UUID(result['id']))
            url = result['confirmation']['confirmation_url']
            if (result.get('test') is False and result['recipient']['account_id']==YSHOP
                and result['amount']==body['amount'] and result['metadata']['order']==str(pid)
                and url.startswith('https://')):
                return 'yk:'+ref,url
            break
        except Exception as exc:
            print('[yoo-create]',pid,type(exc).__name__,getattr(exc,'code',None),flush=True)
    return None,None

def yoo_state(p):
    ref = str(uuidlib.UUID(p['ext'][3:]))
    r = yoo_api('payments/'+ref)
    if (r.get('id')!=ref or r.get('test') is not False or r.get('recipient',{}).get('account_id')!=YSHOP
        or r.get('metadata',{}).get('order')!=str(p['id'])
        or r.get('amount')!={'currency':'RUB','value':f"{p['amount']}.00"}):
        return {}
    if r['status']=='canceled':
        return dict(Status='CANCELED')
    if r['status']=='succeeded' and r.get('paid') is True and r.get('refunded_amount',{}).get('value','0.00')=='0.00':
        return dict(Status='CONFIRMED',Amount=p['amount']*100,PaymentId=p['ext'])
    return {}

def kassa_on():
    if YKEY: return True
    return bool(kv("tk_key") and kv("tk_pass"))


def kassa(method, **params):
    """Запрос к API Т-Кассы. Подпись: SHA-256 от значений полей + Password, отсортированных по имени."""
    params["TerminalKey"] = kv("tk_key")
    sign = {k: v for k, v in params.items() if not isinstance(v, (dict, list))}
    sign["Password"] = kv("tk_pass")
    params["Token"] = hashlib.sha256("".join(str(sign[k]).lower() if isinstance(sign[k], bool) else str(sign[k])
                                             for k in sorted(sign)).encode()).hexdigest()
    req = urllib.request.Request(KASSA + method, data=json.dumps(params).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.load(r)
    except Exception as e:
        res = {"Success": False, "Message": str(e)}
    if not res.get("Success"):
        print(f"[kassa] {method}: {res.get('ErrorCode')} {res.get('Message')} {res.get('Details')}", flush=True)
    return res


def kassa_create(pid, amount_rub, months):
    """Создаёт платёж и возвращает ссылку СБП (открывает банк с готовой суммой) или страницу оплаты."""
    r = kassa("Init", Amount=int(amount_rub * 100), OrderId=f"EVM-{pid}-{int(time.time())}",
              Description=f"Evermore VPN, {months} мес." if months else "Evermore VPN, дополнительные устройства на 30 дней", PayType="O")
    if not r.get("Success"):
        return None, None
    pay_id = str(r["PaymentId"])
    url = r.get("PaymentURL")
    q = kassa("GetQr", PaymentId=pay_id, DataType="PAYLOAD")
    if q.get("Success") and q.get("Data"):
        url = q["Data"]
    return pay_id, url


def deliver_receipt(pid, immediate=False):
    now=int(time.time())
    with lock,db:
        row=db.execute("""SELECT p.uid,q.retries,q.due FROM receipt_queue q
                          JOIN pays p ON p.id=q.pid WHERE q.pid=? AND p.status='ok'""",(pid,)).fetchone()
        if not row or (row['due']>now and not (immediate and row['retries']==0)):
            return
        delay=min(3600,120*2**min(5,row['retries']))
        db.execute('UPDATE receipt_queue SET due=?,retries=retries+1 WHERE pid=?',(now+delay,pid))
    try:
        u=user(row['uid'])
        if not send(u['id'],device_receipt(pid,u),main_kb(u,pid) if active(u) else None):
            return
        with lock,db:
            db.execute("DELETE FROM receipt_queue WHERE pid=?",(pid,))
    except Exception as exc:
        print("[receipt]",pid,type(exc).__name__,flush=True)


def retry_receipts():
    with lock:
        ids=[r[0] for r in db.execute("SELECT pid FROM receipt_queue WHERE due<=? ORDER BY due LIMIT 5",(time.time(),))]
    for pid in ids:
        deliver_receipt(pid)


def receipt_loop():
    while True:
        try:
            retry_receipts()
        except Exception as exc:
            print("[receipt]",type(exc).__name__,flush=True)
        time.sleep(30)


# Keep checking older unresolved provider invoices in small batches.
# Manual payments (ext IS NULL) never enter this path.
old_check={}
def kassa_poll():
    """Проверяем незавершённые платежи: оплачено → продлеваем без участия владельца."""
    with lock:
        all_open=db.execute("SELECT * FROM pays WHERE status IN ('new','pending') AND ext IS NOT NULL ORDER BY id DESC").fetchall()
    now=int(time.time())
    cutoff=now-7*86400
    rows=[p for p in all_open if p['created']>cutoff]
    stale=[p for p in all_open if p['created']<=cutoff and old_check.get(p['id'],0)<=now][:2]
    for p in stale:
        old_check[p['id']]=now+3600
    rows.extend(stale)
    for p in rows:
        try:
            if str(p['ext']).startswith('yk:'):
                if not YKEY: continue
                st = yoo_state(p)
            else:
                if YKEY and not kv("tk_key"): continue
                st = kassa("GetState", PaymentId=p["ext"])
        except Exception as exc:
            print('[payment-check]',p['id'],type(exc).__name__,
                  type(getattr(exc,'reason',None)).__name__,flush=True)
            continue
        status = st.get("Status")
        if status == "CONFIRMED" and str(st.get("Amount")) == str(p["amount"]*100) and str(st.get("PaymentId"))==str(p["ext"]):
            u = settle(p["id"], automatic=True)
            if u:
                deliver_receipt(p["id"],immediate=True)
                set_menu(u)
                notify_admins(f"✅ Оплачено: EVM-{p['id']} · {p['amount']} ₽ · "
                              f"{esc(u['name'])}{' @' + u['username'] if u['username'] else ''} → до {fmt_date(u['expires'])}")
        elif status in ("REJECTED", "CANCELED", "DEADLINE_EXPIRED", "AUTH_FAIL"):
            with lock:
                db.execute("UPDATE pays SET status='cancel' WHERE id=? AND status IN ('new','pending')", (p["id"],))
                db.commit()


def kassa_loop():
    while True:
        try:
            if kassa_on():
                kassa_poll()
        except Exception as e:
            print(f"[kassa] {e!r}", flush=True)
        time.sleep(15)


def manual_on():
    return bool(kv("sbp_phone") or kv("card") or bank())


def pay_menu(chat, msg_id=None):
    if not PAYMENTS:
        return send(chat,"Оплата отключена.")
    p1, p3 = prices()
    if not kassa_on() and not manual_on():
        text = "💳 Оплата пока не настроена. Напишите владельцу — продлит вручную."
        kb = [[{"text": "💬 Связаться с поддержкой", "url": support_url()}]]
    else:
        text = "💳 <b>Продление подписки</b>\n\nВыберите срок:"
        kb = [[{"text": f"1 месяц — {p1} ₽", "callback_data": "plan:1"}],
              [{"text": f"3 месяца — {p3} ₽", "callback_data": "plan:3"}]]
    if msg_id:
        edit(chat, msg_id, text, kb)
    else:
        send(chat, text, kb)


def pay_plan(u, months, msg_id, qty=0, probe=False):
    def reply(text,kb):
        if msg_id is None:
            return send(u["id"],text,kb)
        return edit(u["id"],msg_id,text,kb)
    if not PAYMENTS or not (manual_on() or kassa_on()):
        return pay_menu(u["id"])
    if probe:
        if months!=-1 or qty or not is_admin(u['id']) or not YKEY:
            return
        if (u['expires'] or 0)>=FOREVER-86400:
            return reply('У вас бессрочная подписка. Для проверки нужен администратор с обычным сроком.',[])
        amount=1
        title='Проверка · 1 день · реальный платёж'
    elif qty:
        if months!=0 or not DEVICE_MODE or not active(u) or not 1<=qty<=6-limit(u["id"]):
            return show_devices(u)
        amount=qty*90
        title=f"Дополнительные места · {qty} × 30 дней"
    else:
        if months not in (1,3):
            return pay_menu(u["id"])
        amount=prices()[0 if months==1 else 1]
        title=f"Подписка · {months} мес."
    with lock,db:
        if probe and db.execute("SELECT 1 FROM pays WHERE uid=? AND months=-1 AND status IN ('new','pending','ok')",(u['id'],)).fetchone():
            return send(u['id'],'Проверочный счёт уже создан или оплачен. Повторно платить не нужно.')
        if not qty and db.execute("SELECT 1 FROM pays WHERE uid=? AND months>0 AND status='pending' AND ext IS NULL",(u["id"],)).fetchone():
            return send(u["id"],"Предыдущий перевод ещё проверяется. Повторно платить не нужно.")
        if qty and db.execute("SELECT 1 FROM pays WHERE uid=? AND months=0 AND status IN ('new','pending') AND created>?",(u['id'],time.time()-1800)).fetchone():
            return send(u["id"],"У вас уже есть счёт на устройства. Проверьте предыдущее сообщение.")
        pid=db.execute("INSERT INTO pays(uid,months,amount,status,created) VALUES(?,?,?,'new',?)",
                       (u["id"],months,amount,int(time.time()))).lastrowid
        if qty:
            db.execute("INSERT INTO device_pay VALUES(?,?)",(pid,qty))
    if kassa_on():
        ext, url = (yoo_create if YKEY else kassa_create)(pid, amount, months)
        if url:
            with lock:
                db.execute("UPDATE pays SET ext=?, status='pending' WHERE id=?", (ext, pid))
                db.commit()
            return reply(
                        f"💳 <b>{title}</b>\n\nК оплате: <b>{amount} ₽</b>\n\n"
                        "Нажмите кнопку — откроется форма оплаты с уже готовой суммой. "
                        "После подтверждения оплаты заказ активируется автоматически.",
                        [[{"text": f"⚡️ Оплатить {amount} ₽", "url": url}],
                         ] if YKEY else [[{"text": f"Оплатить {amount} ₽", "url": url}],[{"text":"Отмена","callback_data":f"cancel:{pid}"}]])
        if YKEY or not manual_on():
            with lock,db:
                db.execute("UPDATE pays SET status='cancel' WHERE id=? AND status='new'",(pid,))
            return reply("Не удалось создать платёж. Попробуйте через минуту или напишите в поддержку.",
                        [[{"text": "💬 Связаться с поддержкой", "url": support_url()}]])
    b = bank()
    sum_ = money(amount, pid)
    text = f"💳 <b>{title}</b>\n\nСумма: <b>{sum_}</b>\n" \
           "<i>Переведите именно эту сумму, с копейками — так мы найдём ваш платёж.</i>\n"
    if qty:
        text=f"💳 <b>{title}</b> · EVM-{pid}\n\nК оплате <b>{sum_}</b>. Пришлите чек после перевода.\n"
    ways = []
    if kv("sbp_phone"):
        ways.append(f"⚡️ <b>По СБП</b> (по номеру телефона)\n"
                    f"Телефон: <code>{esc(kv('sbp_phone'))}</code>\n"
                    f"Банк: {esc(kv('sbp_bank', ''))} · {esc(kv('sbp_name', ''))}")
    if kv("card"):
        ways.append(f"💳 <b>На карту</b>\n"
                    f"Номер: <code>{esc(kv('card'))}</code>\n"
                    f"Получатель: {esc(kv('card_name', ''))}")
    if b:
        ways.append("🏦 <b>По реквизитам счёта</b>\n" + "".join(
            f"{esc(k)}: <code>{esc(b[k])}</code>\n" for k in BANK_KEYS if b.get(k)).rstrip())
    if len(ways) > 1:
        text += "\nЛюбым удобным способом:\n"
    for w in ways:
        text += "\n" + w + "\n"
    text += "\nНажмите на строку, чтобы скопировать. После перевода нажмите «Я оплатил» — " \
            "заказ будет активирован после проверки платежа."
    if not qty:
        text += "\nНа время ручной проверки возможен доступ до 12 часов. Повторная заявка его не продлевает."
    reply(text, [[{"text": "✅ Я оплатил", "callback_data": f"paid:{pid}"}],
                                  [{"text": "Отмена", "callback_data": f"cancel:{pid}"}]])


def pay_done(u, pid, msg_id):
    uid = u["id"]
    now = int(time.time())
    note = ""
    if not PAYMENTS or not manual_on() or kassa_on():
        return send(uid, "Ручная проверка недоступна. Если уже оплатили, обратитесь в поддержку.")
    with lock, db:
        p = db.execute("SELECT * FROM pays WHERE id=? AND uid=? AND ext IS NULL AND amount>0", (pid, uid)).fetchone()
        if not p or p["status"] != "new":
            return
        if p["months"] and db.execute("SELECT 1 FROM pays WHERE uid=? AND months>0 AND status='pending' AND ext IS NULL",(uid,)).fetchone():
            return send(uid, "Платёж уже проверяется. Если перевели дважды, напишите в поддержку.")
        db.execute("UPDATE pays SET status='pending' WHERE id=?", (pid,))
        if p["months"] in (1,3):
            # One advance per successful base payment, including the first attempt.
            used = db.execute("SELECT 1 FROM kv WHERE k=?", (f"wait_used:{uid}",)).fetchone()
            prev = user(uid)["expires"] or 0
            if not used and prev < FOREVER:
                db.execute("INSERT INTO kv VALUES(?,?)",(f"wait_used:{uid}",str(pid)))
                db.execute("INSERT INTO payment_wait VALUES(?,?,?,?)",(uid,pid,now,prev))
                deadline = now + WAIT_SECONDS
                if prev < deadline:
                    db.execute("UPDATE users SET expires=?, warned=2, uuid=COALESCE(uuid,?) WHERE id=?",
                               (deadline,str(uuidlib.uuid4()),uid))
                until = datetime.fromtimestamp(deadline, MSK).strftime("%d.%m %H:%M")
                note = f"На время проверки доступ до {until} МСК, если подписка не действует дольше. При отказе временный доступ снимается. После подтверждения начислим полный срок. /happ\n"
    if note:
        try:
            sync_xray()
            set_menu(user(uid))
        except Exception:
            note = "Обновление доступа задерживается. Обратитесь в поддержку.\n"
    edit(u["id"], msg_id, f"⏳ Платёж <code>EVM-{pid}</code> на {money(p['amount'], pid)} отправлен на проверку.\n\n"
                          "📎 Пришлите сюда скриншот перевода — так проверим быстрее.\n"
                          f"{note}Как только платёж подтвердят, придёт сообщение.")
    if True:
        notify_admins(f"💰 <b>Платёж EVM-{pid}</b>\n{esc(u['name'])}"
                f"{' @' + u['username'] if u['username'] else ''} (id <code>{u['id']}</code>)\n"
                f"Сумма: <b>{money(p['amount'], pid)}</b> · {str(p['months'])+' мес.' if p['months'] else 'доп. устройства на 30 дней'}\n\nДеньги пришли?",
             [[{"text": "✅ Подтвердить", "callback_data": f"ok:{pid}"},
               {"text": "❌ Отклонить", "callback_data": f"no:{pid}"}]])


def pay_decide(pid, ok, msg_id, who):
    o = who
    if ok:
        u = settle(pid)
        if not u:
            return
        deliver_receipt(pid,immediate=True)
        set_menu(u)
        done = f"✅ EVM-{pid}: подтверждено"
        edit(o, msg_id, done) or send(o, done)
    else:
        with lock, db:
            if not db.execute("UPDATE pays SET status='rejected' WHERE id=? AND status='pending' AND ext IS NULL", (pid,)).rowcount:
                return
            p = db.execute("SELECT * FROM pays WHERE id=?", (pid,)).fetchone()
            if p["months"]:
                finish_wait(p["uid"])
        if p["months"]:
            sync_xray()
            set_menu(user(p["uid"]))
        send(p["uid"], f"❌ Платёж <code>EVM-{pid}</code> не найден. Если вы точно оплатили — напишите в поддержку.",
             [[{"text": "💬 Связаться с поддержкой", "url": support_url()}]])
        edit(o, msg_id, f"❌ EVM-{pid}: отклонено") or send(o, f"❌ EVM-{pid}: отклонено")


# ───────────────────────── команды владельца ─────────────────────────
ADMIN_HELP = (
    "🛠 <b>Панель владельца</b>\n\n"
    "/invite <i>дней</i> <i>штук</i> — код-приглашение (по умолч. 30 дней, 1 активация)\n"
    "/pending — платежи на проверке\n"
    "/users — все пользователи\n"
    "/extend <i>id</i> <i>дней</i> — продлить вручную\n"
    "/revoke <i>id</i> — отключить и забрать ключ\n"
    "/setpay <i>телефон</i> <i>банк</i> <i>имя</i> — реквизиты СБП\n"
    "/setkassa <i>TerminalKey</i> <i>пароль</i> — Т-Касса: СБП с готовой суммой и автопродление\n"
    "/delkassa — отключить Т-Кассу\n"
    "/setcard <i>номер карты</i> <i>имя</i> — оплата на карту\n"
    "/delcard — убрать карту\n"
    "/setbank — реквизиты счёта (с новой строки вставьте блок «Реквизиты для пополнения счета»)\n"
    "/delbank, /delpay — убрать счёт / СБП\n"
    "/setprice <i>1 мес</i> <i>3 мес</i> — цены в рублях\n"
    "/say <i>текст</i> — сообщение всем с активной подпиской\n"
    "/addadmin <i>id</i>, /deladmin <i>id</i> — соавторы (только владелец)"
)


def admin(chat, cmd, args, raw_text=""):
    global PAYMENTS
    if cmd in ('/yoo_on','/yoo_off'):
        if chat!=owner_id() or not YKEY:
            return send(chat,'Нужен владелец и ключ ЮKassa на сервере.')
        enabled = cmd=='/yoo_on'
        if enabled:
            try:
                me=yoo_api('me')
                if me.get('test') is not False or me.get('account_id')!=YSHOP or me.get('status')!='enabled':
                    return send(chat,'Проверьте магазин ЮKassa.')
            except Exception:
                return send(chat,'Не удалось проверить магазин ЮKassa.')
        set_kv('yoo_enabled',int(enabled))
        PAYMENTS=enabled
        return send(chat,'ЮKassa включена' if enabled else 'Новые платежи выключены')
    if YKEY and cmd in ('/manual_on','/manual_off','/setkassa','/delkassa'):
        return send(chat,'ЮKassa · /yoo_on или /yoo_off')
    if cmd in ("/manual_on", "/manual_off"):
        if chat != owner_id():
            return send(chat, "Только владелец может переключить оплату.")
        if kassa_on():
            return send(chat, "Настроена Т-Касса. Для ручной оплаты сначала отключите её через /delkassa.")
        enabled = cmd == "/manual_on"
        if enabled and manual_on() and args != ["confirm"]:
            return send(chat, "Уже есть реквизиты. Сверьте их через /admin перед включением и отправьте /manual_on confirm.")
        set_kv("manual_switch", int(enabled))
        PAYMENTS = enabled
        return send(chat, "Ручной режим включён. Проверьте /admin и укажите реквизиты через /setpay." if enabled else "Приём новых платежей выключен. Для сверки используйте /pending.")
    if cmd == "/pending":
        with lock:
            rows = db.execute("SELECT * FROM pays WHERE status='pending' AND ext IS NULL ORDER BY id LIMIT 20").fetchall()
        if not rows:
            return send(chat, "Нет платежей на проверке.")
        for row in rows:
            pid = row["id"]
            when = datetime.fromtimestamp(row["created"], MSK).strftime("%d.%m %H:%M")
            send(chat, f"Заказ EVM-{pid} · {when} МСК · ID {row['uid']} · {money(row['amount'], pid)}. Сверьте зачисление в банке.",
                 [[{"text":"✅ Подтвердить","callback_data":f"ok:{pid}"},{"text":"❌ Отклонить","callback_data":f"no:{pid}"}]])
        return
    if not PAYMENTS and cmd.startswith(("/set","/del")) and cmd not in ("/deladmin","/delkassa","/setprice"):
        return send(chat,"Настройки оплаты отключены.")
    if cmd == "/admin" and not PAYMENTS and chat != owner_id():
        return send(chat,"/trial · /refs · /invite · /users · /extend · /revoke · /say · /addadmin · /deladmin")
    if cmd == "/admin":
        sp = kv("sbp_phone")
        p1, p3 = prices()
        acc = bank().get("Номер счета")
        send(chat, ADMIN_HELP + f"\n\n{'ЮKassa' if YKEY else 'Т-Касса'}: {'✅' if kassa_on() and PAYMENTS else 'нет'} · Карта: {('…' + kv('card')[-4:]) if kv('card') else 'нет'} · Счёт: {('…' + acc[-4:]) if acc else 'нет'} · СБП: {esc(sp) if sp else 'нет'} · цены: {p1} / {p3} ₽")
    elif cmd == "/invite":
        days = int(args[0]) if args and args[0].isdigit() else 30
        uses = int(args[1]) if len(args) > 1 and args[1].isdigit() else 1
        code = "EVM" + secrets.token_hex(3).upper()
        with lock:
            db.execute("INSERT INTO codes VALUES (?,?,?,?)", (code, days, uses, int(time.time())))
            db.commit()
        send(chat, f"🎟 Код: <code>{code}</code>\n{days} дн. · активаций: {uses}\n\n"
                   f"Готовая ссылка для друга:\nhttps://t.me/{bot_username()}?start={code}")
    elif cmd == "/users":
        with lock:
            rows = db.execute("SELECT * FROM users ORDER BY expires DESC").fetchall()
        lines = []
        for r in rows:
            st = ("🟢 " + ("∞" if r["expires"] >= FOREVER else f"{days_left(r['expires'])} дн.")) if active(r) else "⚪️ нет"
            lines.append(f"{st} · {esc(r['name'])}{' @' + r['username'] if r['username'] else ''} · <code>{r['id']}</code>")
        send(chat, "👥 <b>Пользователи</b>\n\n" + ("\n".join(lines) or "пока никого"))
    elif cmd == "/extend" and len(args) >= 2 and args[0].isdigit() and args[1].isdigit():
        if not user(int(args[0])):
            return send(chat, "Нет такого пользователя")
        u = extend(int(args[0]), int(args[1]))
        send(chat, f"✅ {esc(u['name'])}: до {fmt_date(u['expires'])}")
        send(u["id"], f"🎁 Подписка продлена до <b>{fmt_date(u['expires'])}</b>", main_kb(u))
        set_menu(u)
    elif cmd == "/revoke" and args and args[0].isdigit():
        uid = int(args[0])
        if is_admin(uid):
            return send(chat, "Администратора отключить нельзя — сначала /deladmin")
        with lock:
            db.execute("UPDATE bindings SET retired=1 WHERE uid=?",(uid,))
            db.execute("DELETE FROM pending_devices WHERE uid=?",(uid,))
            finish_wait(uid)
            db.execute("UPDATE users SET expires=0, uuid=NULL WHERE id=?", (uid,))
            db.execute("INSERT OR REPLACE INTO kv VALUES (?, '1')",(f"revoked:{uid}",))
            # Отключённый вручную не должен получить пробные 72 часа заново.
            db.execute("INSERT OR IGNORE INTO kv VALUES (?,?)", (f"trial:{uid}", "revoked"))
            db.commit()
        sync_xray()
        u = user(uid)
        if u:
            set_menu(u)
        send(chat, "🚫 Доступ отключён, ключ удалён")
    elif cmd == "/setpay" and len(args) >= 2:
        set_kv("sbp_phone", args[0])
        set_kv("sbp_bank", args[1])
        set_kv("sbp_name", " ".join(args[2:]))
        send(chat, f"✅ СБП: {esc(args[0])}, {esc(args[1])}, {esc(' '.join(args[2:]))}")
    elif cmd == "/setbank":
        b = parse_bank(raw_text.split(None, 1)[1] if len(raw_text.split(None, 1)) > 1 else "")
        if not b.get("Номер счета") or not b.get("БИК"):
            return send(chat, "Не нашёл номер счёта и БИК. Отправьте /setbank и с новой строки весь блок реквизитов.")
        set_kv("bank", json.dumps(b, ensure_ascii=False))
        send(chat, "✅ Реквизиты сохранены:\n\n" + "\n".join(f"{esc(k)}: <code>{esc(v)}</code>" for k, v in b.items()))
    elif cmd == "/setkassa" and len(args) >= 2:
        set_kv("tk_key", args[0])
        set_kv("tk_pass", args[1])
        tg("deleteMessage", chat_id=chat, message_id=MSG_ID.get("id"))
        r = kassa("GetState", PaymentId="1")
        ok = r.get("ErrorCode") != "204" and "Token" not in str(r.get("Message", ""))
        send(chat, "✅ Т-Касса подключена. Сообщение с паролем я удалил из чата.\n"
                   + ("" if ok else f"⚠️ Касса ответила: {esc(str(r.get('Message')))} {esc(str(r.get('Details', '')))} — проверьте ключ и пароль."))
    elif cmd == "/delkassa":
        set_kv("tk_key", "")
        set_kv("tk_pass", "")
        send(chat, "Т-Касса отключена")
    elif cmd == "/setcard" and args:
        digits = "".join(ch for ch in "".join(a for a in args if any(c.isdigit() for c in a)) if ch.isdigit())
        name = " ".join(a for a in args if not any(c.isdigit() for c in a))
        if len(digits) < 16:
            return send(chat, "Номер карты — 16 цифр. Пример: /setcard 2200 1234 5678 9012 Тимофей О.")
        set_kv("card", " ".join(digits[i:i + 4] for i in range(0, len(digits), 4)))
        set_kv("card_name", name)
        send(chat, f"✅ Карта: <code>{esc(kv('card'))}</code> · {esc(name)}")
    elif cmd == "/delcard":
        set_kv("card", "")
        send(chat, "Карта убрана")
    elif cmd == "/delbank":
        set_kv("bank", "")
        send(chat, "Реквизиты счёта убраны")
    elif cmd == "/delpay":
        set_kv("sbp_phone", "")
        send(chat, "СБП убран")
    elif cmd == "/setprice" and len(args) >= 2 and args[0].isdigit() and args[1].isdigit():
        set_kv("price1", args[0])
        set_kv("price3", args[1])
        send(chat, f"✅ Цены: 1 мес — {args[0]} ₽, 3 мес — {args[1]} ₽")
    elif cmd in ("/addadmin", "/deladmin") and args and args[0].isdigit():
        if chat != owner_id():
            return send(chat, "Это может только владелец.")
        ids = [i for i in admins() if i != owner_id()]
        t = int(args[0])
        ids = (ids + [t]) if cmd == "/addadmin" and t not in ids else [i for i in ids if i != t or cmd == "/addadmin"]
        set_kv("admins", ",".join(map(str, ids)))
        send(chat, "✅ Администраторы: " + ", ".join(f"<code>{i}</code>" for i in admins()))
        if cmd == "/addadmin":
            u = user(t)
            if u and not active(u):
                extend(t, None)
            send(t, "🛠 Вас назначили администратором Evermore VPN. Команды — /admin")
    elif cmd == "/say" and args:
        text = " ".join(args)
        with lock:
            rows = db.execute("SELECT id FROM users WHERE expires>?", (int(time.time()),)).fetchall()
        sent = 0
        for r in rows:
            if r["id"] != chat:
                send(r["id"], "📣 " + esc(text))
                sent += 1
                time.sleep(0.05)
        send(chat, f"Отправлено: {sent}")
    else:
        send(chat, ADMIN_HELP)
    return None


# ───────────────────────── обработка апдейтов ─────────────────────────
MSG_ID = {}


def on_message(m):
    chat = m["chat"]["id"]
    MSG_ID["id"] = m.get("message_id")
    if m["chat"].get("type") != "private":
        return
    text = (m.get("text") or "").strip()
    parts = text.split()
    cmd = parts[0].split("@")[0].lower() if parts and parts[0].startswith("/") else ""
    args = parts[1:]
    token = args[0][4:] if cmd == "/start" and args and args[0].startswith("ref_") else None
    u, result = upsert_user(m["from"], token)
    if result is not None:
        send(chat, result)
        return welcome(u) if active(u) else ask_code(chat)
    if cmd=='/testpay' and is_admin(chat) and chat==m['from']['id']:
        if not YKEY or not PAYMENTS:
            return send(chat,'ЮKassa выключена.')
        return pay_plan(u,-1,None,probe=True)
    if cmd=="/start" and args and re.fullmatch(r"renew[13]_[0-9]{1,9}",args[0]):
        months=int(args[0][5])
        expected=int(args[0].split("_")[1])
        if not PAYMENTS or prices()[0 if months==1 else 1]!=expected or expected<=0:
            return pay_menu(chat)
        return pay_plan(u,months,None)
    if cmd=="/devices" or (cmd=="/start" and args[:1]==["devices"]):
        return show_devices(u) if active(u) else ask_code(chat)
    if cmd=="/start" and args and re.fullmatch("slots[3-6]",args[0]):
        return device_quote(u,int(args[0][-1]))
    if DEVICE_MODE and (cmd=="/key" or (cmd=="/start" and args[:1]==["nativekey"])):
        return native_key(u)
    if cmd == "/refs" or (cmd == "/start" and args[:1] == ["refs"]):
        return show_refs(u)
    if cmd == "/trial" and is_admin(chat):
        if chat == owner_id() and args in (["on"],["off"]):
            set_kv("public_trial",int(args==["on"]))
        return send(chat,"72 ч включены" if kv("public_trial","1")=="1" else "72 ч выключены")
    if cmd == "/pay" and not PAYMENTS:
        return pay_menu(chat)
    if (cmd == "/pay" or (cmd == "/start" and args[:1] == ["pay"])) and lapsed(u):
        return pay_menu(chat)

    if not text and (m.get("photo") or m.get("document")):
        with lock:
            p = db.execute("SELECT * FROM pays WHERE uid=? AND status='pending' ORDER BY id DESC LIMIT 1",
                           (chat,)).fetchone()
        if p:
            for a in admins():
                tg("copyMessage", chat_id=a, from_chat_id=chat, message_id=m["message_id"],
                   caption=f"🧾 Чек к платежу EVM-{p['id']} · {money(p['amount'], p['id'])} · {u['name']}",
                   reply_markup={"inline_keyboard": [[{"text": "✅ Подтвердить", "callback_data": f"ok:{p['id']}"},
                                                      {"text": "❌ Отклонить", "callback_data": f"no:{p['id']}"}]]})
            send(chat, "🧾 Скриншот получен, проверяем.")
            return
    if cmd == "/claim":
        if owner_id() is None and CLAIM_CODE and args and args[0] == CLAIM_CODE:
            set_kv("owner", chat)
            u = extend(chat, None)
            send(chat, "👑 Готово, вы — владелец. Ваш доступ бессрочный.\n\n"
                       "Дальше: задайте реквизиты СБП и цены, затем выдайте друзьям коды.\n\n" + ADMIN_HELP)
            welcome(u)
        else:
            send(chat, "Неверный код.")
        return

    if is_admin(chat) and cmd and cmd not in ("/start", "/happ", "/key", "/pay", "/help"):
        admin(chat, cmd, args, text)
        return

    if cmd == "/start":
        arg = args[0] if args else ""
        if arg == "pay" and active(u):
            return pay_menu(chat)
        if arg and arg not in ("pay", "help") and not active(u):
            if try_code(u, arg):
                return
            send(chat, "❌ Код не подошёл или уже использован.")
        if active(u):
            welcome(u)
        else:
            ask_code(chat)
        return

    if not active(u):
        if text and not text.startswith("/") and try_code(u, text):
            return
        if text and not text.startswith("/"):
            send(chat, "❌ Код не подошёл или уже использован.")
        ask_code(chat)
        set_menu(u)
        return

    if cmd == "/happ":
        link = happ_subscription(u)
        if not link:
            send(chat, "Подписка HAPP пока недоступна. Обратитесь в поддержку.")
            return
        send(chat, "🔐 <b>Подписка HAPP для телефона и ПК</b>\n\n"
             f"<code>{esc(link)}</code>\n\n"
             "Скопируйте ссылку целиком и добавьте в HAPP через «+» → «Из буфера обмена». "
             "Выберите Evermore VPN. Не передавайте ссылку другим людям." +
             ("\n\nПривязка автоматическая. Включите передачу HWID в HAPP. При первом подключении может понадобиться повторное обновление. Управление /devices." if DEVICE_MODE else ""))
        return
    if cmd == "/key":
        send(chat, f"🔑 Ваш ключ (вставьте в Evermore VPN → «Ссылка»):\n\n<code>{esc(vpn_link(u['uuid']))}</code>")
    elif cmd == "/pay":
        pay_menu(chat)
    else:
        send(chat, "Извините, я не совсем понял ваш запрос 😔\n\nНапишите в поддержку — обязательно поможем",
             [[{"text": "💬 Связаться с поддержкой", "url": support_url()}]])


def on_callback(q):
    tg("answerCallbackQuery", callback_query_id=q["id"])
    chat = q["from"]["id"]
    msg_id = q["message"]["message_id"]
    data = q.get("data", "")
    if q["message"]["chat"]["id"] != chat:
        return
    u, _ = upsert_user(q["from"])
    if data=="devices":
        return show_devices(u) if active(u) else ask_code(chat)
    if re.fullmatch(r"dev(del|drop|allow):[0-9]{1,15}",data):
        return device_action(u,*data.split(":"),msg_id)
    if re.fullmatch("devpay:[3-6]:[4-6]",data):
        start,target=map(int,data.split(":")[1:])
        if not DEVICE_MODE or not active(u) or start>=target or start!=limit(chat):
            return device_quote(u,target)
        return pay_plan(u,0,msg_id,target-start)
    if data == "trial":
        return trial(chat)
    if data == "refs":
        return show_refs(u)
    if data == "pay":
        pay_menu(chat)
    elif data.startswith("plan:"):
        pay_plan(u, int(data[5:]), msg_id)
    elif data.startswith("paid:"):
        pay_done(u, int(data[5:]), msg_id)
    elif data.startswith("cancel:"):
        with lock:
            db.execute("UPDATE pays SET status='cancel' WHERE id=? AND uid=? AND status='new'", (int(data[7:]), chat))
            db.commit()
        edit(chat, msg_id, "Оплата отменена.")
    elif data[:3] in ("ok:", "no:") and is_admin(chat):
        pay_decide(int(data[3:]), data.startswith("ok:"), msg_id, chat)


# ───────────────────────── фон: сроки ─────────────────────────
def housekeeping():
    while True:
        try:
            now = time.time()
            with lock:
                rows = db.execute("SELECT * FROM users WHERE expires>0 AND expires<?", (int(now + 3 * 86400),)).fetchall()
            for u in rows:
                left = u["expires"] - now
                with lock:
                    waiting = db.execute("SELECT 1 FROM payment_wait WHERE uid=?", (u["id"],)).fetchone()
                if left <= 0 and waiting and u["warned"] < 3:
                    send(u["id"], "Временный доступ истёк. Платёж ещё проверяется, повторно платить не нужно.")
                    set_menu(u)
                    lvl = 3
                elif left <= 0 and u["warned"] < 3:
                    send(u["id"], "⌛️ Подписка закончилась. Продлите, чтобы VPN снова заработал.",
                         [[{"text":"💳 Продлить подписку","callback_data":"pay"}]] if PAYMENTS else None)
                    set_menu(u)
                    lvl = 3
                elif 0 < left <= 86400 and u["warned"] < 2:
                    send(u["id"], "⏰ Подписка закончится <b>завтра</b>.",
                         [[{"text":"💳 Продлить подписку","callback_data":"pay"}]] if PAYMENTS else None)
                    lvl = 2
                elif 86400 < left <= 3 * 86400 and u["warned"] < 1:
                    send(u["id"], f"⏰ Подписка закончится через {days_left(u['expires'])} дн. ({fmt_date(u['expires'])}).",
                         [[{"text":"💳 Продлить подписку","callback_data":"pay"}]] if PAYMENTS else None)
                    lvl = 1
                else:
                    continue
                with lock:
                    db.execute("UPDATE users SET warned=? WHERE id=? AND expires=?", (lvl, u["id"], u["expires"]))
                    db.commit()
            sync_xray()
        except Exception as e:
            print(f"[house] {e}", flush=True)
        time.sleep(30)


def main():
    print(f"Evermore bot @{bot_username()} запущен", flush=True)
    tg("setMyCommands", commands=[
        {"command": "start", "description": "Главное меню"},
        *([{"command":"devices","description":"Управление устройствами"}] if DEVICE_MODE else []),
        {"command": "key", "description": "Мой ключ"},
        *([{"command": "happ", "description": "Подписка HAPP для телефона и ПК"}]
          if os.path.isfile(os.path.join(DIR, "happ.enabled")) else []),
        {"command": "refs", "description": "Рефералы"},
        *([{"command":"pay","description":"Продлить подписку"}] if PAYMENTS else []),
    ])
    sync_xray()
    if DEVICE_MODE:
        threading.Thread(target=device_listener,daemon=True).start()
    threading.Thread(target=housekeeping, daemon=True).start()
    threading.Thread(target=receipt_loop,daemon=True).start()
    threading.Thread(target=kassa_loop, daemon=True).start()
    offset = 0
    while True:
        ups = tg("getUpdates", offset=offset, timeout=50, allowed_updates=["message", "callback_query"])
        if ups is None:
            time.sleep(3)
            continue
        for up in ups:
            offset = up["update_id"] + 1
            try:
                if "message" in up:
                    on_message(up["message"])
                elif "callback_query" in up:
                    on_callback(up["callback_query"])
            except Exception as e:
                print(f"[update] {e!r}", flush=True)


if __name__ == "__main__":
    main()
