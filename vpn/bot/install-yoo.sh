#!/bin/bash
set -euo pipefail
umask 077
cd /opt/evermore-bot
systemctl is-active --quiet evermore-bot
d=/etc/systemd/system/evermore-bot.service.d
k=/etc/evermore/yookassa.key
f=$d/90-yookassa.conf
if [[ -e $k || -e $f ]]; then echo 'ЮKassa уже настроена, остановка'; exit 1; fi
b=$(mktemp -d /root/evermore-yoo.XXXXXX)
echo "Backup $b"
cp -p bot.py "$b/bot.py"
cp -p bot.py "$b/new.py"
patch -F0 --batch --forward "$b/new.py" <<'PATCH'
--- /tmp/base.py	2026-12-21 10:54:47.605452739 +0300
+++ bot.py	2026-12-21 10:54:11.887517797 +0300
@@ -742,7 +742,64 @@
 KASSA = "https://securepay.tinkoff.ru/v2/"
 
 
+YSHOP = '1572644'
+YKEY = ''
+if os.getenv('CREDENTIALS_DIRECTORY') and os.path.isfile(os.path.join(os.environ['CREDENTIALS_DIRECTORY'],'yookassa')):
+    with open(os.path.join(os.environ['CREDENTIALS_DIRECTORY'],'yookassa')) as secret:
+        YKEY = secret.read().strip()
+    if not YKEY.startswith('live_'):
+        raise RuntimeError('Expected production YooKassa credential')
+    PAYMENTS = kv('yoo_enabled','0') == '1'
+
+class NoRedirect(urllib.request.HTTPRedirectHandler):
+    def redirect_request(self,*args):
+        return None
+
+def yoo_api(path, body=None, key=None):
+    auth = base64.b64encode((YSHOP+':'+YKEY).encode()).decode()
+    headers = {'Authorization':'Basic '+auth}
+    if body:
+        headers.update({'Content-Type':'application/json','Idempotence-Key':key})
+    req = urllib.request.Request('https://api.yookassa.ru/v3/'+path,
+        json.dumps(body).encode() if body else None,headers)
+    with urllib.request.build_opener(NoRedirect).open(req,timeout=8) as response:
+        return json.load(response)
+
+def yoo_create(pid, amount, months):
+    title = str(months*30)+' дней' if months else 'дополнительные устройства на 30 дней'
+    body = dict(amount=dict(value=f'{amount}.00',currency='RUB'),capture=True,
+        metadata={'order':str(pid)},description=f'Evermore VPN · {title} · EVM-{pid}',
+        confirmation=dict(type='redirect',return_url='https://t.me/'+bot_username()))
+    key = str(uuidlib.uuid4())
+    for attempt in range(2):
+        try:
+            result = yoo_api('payments',body,key)
+            ref = str(uuidlib.UUID(result['id']))
+            url = result['confirmation']['confirmation_url']
+            if (result.get('test') is False and result['recipient']['account_id']==YSHOP
+                and result['amount']==body['amount'] and result['metadata']['order']==str(pid)
+                and url.startswith('https://')):
+                return 'yk:'+ref,url
+            break
+        except Exception as exc:
+            print('[yoo-create]',pid,type(exc).__name__,getattr(exc,'code',None),flush=True)
+    return None,None
+
+def yoo_state(p):
+    ref = str(uuidlib.UUID(p['ext'][3:]))
+    r = yoo_api('payments/'+ref)
+    if (r.get('id')!=ref or r.get('test') is not False or r.get('recipient',{}).get('account_id')!=YSHOP
+        or r.get('metadata',{}).get('order')!=str(p['id'])
+        or r.get('amount')!={'currency':'RUB','value':f"{p['amount']}.00"}):
+        return {}
+    if r['status']=='canceled':
+        return dict(Status='CANCELED')
+    if r['status']=='succeeded' and r.get('paid') is True and r.get('refunded_amount',{}).get('value','0.00')=='0.00':
+        return dict(Status='CONFIRMED',Amount=p['amount']*100,PaymentId=p['ext'])
+    return {}
+
 def kassa_on():
+    if YKEY: return True
     return bool(kv("tk_key") and kv("tk_pass"))
 
 
@@ -783,9 +840,18 @@
     """Проверяем незавершённые платежи: оплачено → продлеваем без участия владельца."""
     with lock:
         rows = db.execute("SELECT * FROM pays WHERE status IN ('new','pending') AND ext IS NOT NULL "
-                          "AND created>?", (int(time.time()) - 2 * 86400,)).fetchall()
+                          "AND (ext LIKE 'yk:%' OR created>?)", (int(time.time()) - 2 * 86400,)).fetchall()
     for p in rows:
-        st = kassa("GetState", PaymentId=p["ext"])
+        try:
+            if str(p['ext']).startswith('yk:'):
+                if not YKEY: continue
+                st = yoo_state(p)
+            else:
+                if YKEY and not kv("tk_key"): continue
+                st = kassa("GetState", PaymentId=p["ext"])
+        except Exception as exc:
+            print('[payment-check]',p['id'],type(exc).__name__,flush=True)
+            continue
         status = st.get("Status")
         if status == "CONFIRMED" and str(st.get("Amount")) == str(p["amount"]*100) and str(st.get("PaymentId"))==str(p["ext"]):
             u = settle(p["id"], automatic=True)
@@ -793,7 +859,7 @@
                 send(u["id"], device_receipt(p["id"],u),
                      main_kb(u,p["id"]))
                 set_menu(u)
-                notify_admins(f"✅ Оплачено через СБП: EVM-{p['id']} · {p['amount']} ₽ · "
+                notify_admins(f"✅ Оплачено: EVM-{p['id']} · {p['amount']} ₽ · "
                               f"{esc(u['name'])}{' @' + u['username'] if u['username'] else ''} → до {fmt_date(u['expires'])}")
         elif status in ("REJECTED", "CANCELED", "DEADLINE_EXPIRED", "AUTH_FAIL"):
             with lock:
@@ -859,18 +925,18 @@
         if qty:
             db.execute("INSERT INTO device_pay VALUES(?,?)",(pid,qty))
     if kassa_on():
-        ext, url = kassa_create(pid, amount, months)
+        ext, url = (yoo_create if YKEY else kassa_create)(pid, amount, months)
         if url:
             with lock:
                 db.execute("UPDATE pays SET ext=?, status='pending' WHERE id=?", (ext, pid))
                 db.commit()
             return reply(
                         f"💳 <b>{title}</b>\n\nК оплате: <b>{amount} ₽</b>\n\n"
-                        "Нажмите кнопку — откроется ваш банк с уже готовой суммой. "
+                        "Нажмите кнопку — откроется форма оплаты с уже готовой суммой. "
                         "После подтверждения оплаты заказ активируется автоматически.",
-                        [[{"text": f"⚡️ Оплатить {amount} ₽ по СБП", "url": url}],
-                         [{"text": "Отмена", "callback_data": f"cancel:{pid}"}]])
-        if not manual_on():
+                        [[{"text": f"⚡️ Оплатить {amount} ₽", "url": url}],
+                         ] if YKEY else [[{"text": f"Оплатить {amount} ₽", "url": url}],[{"text":"Отмена","callback_data":f"cancel:{pid}"}]])
+        if YKEY or not manual_on():
             with lock,db:
                 db.execute("UPDATE pays SET status='cancel' WHERE id=? AND status='new'",(pid,))
             return reply("Не удалось создать платёж. Попробуйте через минуту или напишите в поддержку.",
@@ -997,6 +1063,22 @@
 
 def admin(chat, cmd, args, raw_text=""):
     global PAYMENTS
+    if cmd in ('/yoo_on','/yoo_off'):
+        if chat!=owner_id() or not YKEY:
+            return send(chat,'Нужен владелец и ключ ЮKassa на сервере.')
+        enabled = cmd=='/yoo_on'
+        if enabled:
+            try:
+                me=yoo_api('me')
+                if me.get('test') is not False or me.get('account_id')!=YSHOP or me.get('status')!='enabled':
+                    return send(chat,'Проверьте магазин ЮKassa.')
+            except Exception:
+                return send(chat,'Не удалось проверить магазин ЮKassa.')
+        set_kv('yoo_enabled',int(enabled))
+        PAYMENTS=enabled
+        return send(chat,'ЮKassa включена' if enabled else 'Новые платежи выключены')
+    if YKEY and cmd in ('/manual_on','/manual_off','/setkassa','/delkassa'):
+        return send(chat,'ЮKassa · /yoo_on или /yoo_off')
     if cmd in ("/manual_on", "/manual_off"):
         if chat != owner_id():
             return send(chat, "Только владелец может переключить оплату.")
@@ -1027,7 +1109,7 @@
         sp = kv("sbp_phone")
         p1, p3 = prices()
         acc = bank().get("Номер счета")
-        send(chat, ADMIN_HELP + f"\n\nТ-Касса: {'✅' if kassa_on() else 'нет'} · Карта: {('…' + kv('card')[-4:]) if kv('card') else 'нет'} · Счёт: {('…' + acc[-4:]) if acc else 'нет'} · СБП: {esc(sp) if sp else 'нет'} · цены: {p1} / {p3} ₽")
+        send(chat, ADMIN_HELP + f"\n\n{'ЮKassa' if YKEY else 'Т-Касса'}: {'✅' if kassa_on() and PAYMENTS else 'нет'} · Карта: {('…' + kv('card')[-4:]) if kv('card') else 'нет'} · Счёт: {('…' + acc[-4:]) if acc else 'нет'} · СБП: {esc(sp) if sp else 'нет'} · цены: {p1} / {p3} ₽")
     elif cmd == "/invite":
         days = int(args[0]) if args and args[0].isdigit() else 30
         uses = int(args[1]) if len(args) > 1 and args[1].isdigit() else 1
PATCH
python3 -m py_compile "$b/new.py"
python3 - "$b/key" <<'PY'
import getpass,sys,json,base64,urllib.request as u,sqlite3
db=sqlite3.connect('file:/etc/evermore/bot.db?mode=ro',uri=True)
if db.execute("select 1 from kv where k='yoo_enabled' and v='1'").fetchone():sys.exit('Already enabled')
class Safe(u.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
with open('/dev/tty','r') as tty:
    if not tty.isatty():sys.exit('TTY required')
key=getpass.getpass('Секретный ключ ЮKassa (ввод скрыт): ').strip()
if not key.startswith('live_'):sys.exit('Нужен боевой ключ')
req=u.Request('https://api.yookassa.ru/v3/me',headers={'Authorization':'Basic '+base64.b64encode(('1572644:'+key).encode()).decode()})
with u.build_opener(Safe).open(req,timeout=15) as response:m=json.load(response)
if m.get('account_id')!='1572644' or m.get('test') is not False or m.get('status')!='enabled':sys.exit('Магазин не подтверждён')
print('Shop OK',m.get('payment_methods'))
with open(sys.argv[1],'x') as out:out.write(key)
PY
rollback(){
 trap - ERR
 cp -p "$b/bot.py" bot.py
 rm -f "$f" "$k" "$b/key"
 systemctl daemon-reload
 systemctl restart evermore-bot
 echo ROLLBACK
 exit 1
}
trap rollback ERR
mkdir -p "$d"
install -m 600 "$b/key" "$k"
rm "$b/key"
printf '[Service]\nLoadCredential=yookassa:%s\n' "$k" > "$f"
cp -p "$b/new.py" bot.py
systemctl daemon-reload
systemctl restart evermore-bot
sleep 5
systemctl is-active --quiet evermore-bot
echo 'YOO OK · Приём новых платежей выключен'
