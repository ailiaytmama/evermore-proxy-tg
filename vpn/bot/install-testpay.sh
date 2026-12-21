#!/bin/bash
set -euo pipefail
umask 077
cd /opt/evermore-bot
systemctl is-active --quiet evermore-bot
test -s /etc/evermore/yookassa.key
if grep -q '/testpay' bot.py; then echo 'Уже установлено'; exit 0; fi
b=$(mktemp -d /root/evermore-testpay.XXXXXX)
echo "Backup $b"
cp -p bot.py "$b/bot.py"
cp -p bot.py "$b/new.py"
patch -F0 --batch --forward "$b/new.py" <<'PATCH'
--- /tmp/before1	2026-12-21 11:03:35.478314046 +0300
+++ bot.py	2026-12-21 11:03:35.499093373 +0300
@@ -509,7 +509,7 @@
         with lock:
             paid=db.execute("SELECT id,months FROM pays WHERE id=? AND uid=? AND status='ok'",(receipt,u["id"])).fetchone()
         if paid:
-            data["receipt"]=[paid["id"],paid["months"]]
+            data["receipt"]=[paid["id"],1 if paid["months"]==-1 else paid["months"]]
     raw = base64.urlsafe_b64encode(json.dumps(data, ensure_ascii=False).encode()).decode().rstrip("=")
     return f"{WEBAPP}#d={raw}"
 
@@ -650,7 +650,7 @@
     # Claim the invoice, mark the referral and credit both users in ONE transaction.
     with lock, db:
         changed = db.execute("""UPDATE pays SET status='ok' WHERE id=? AND amount>0 AND
-            (months>0 OR (months=0 AND EXISTS (SELECT 1 FROM device_pay d WHERE d.pid=pays.id AND pays.amount IN (d.qty*40,d.qty*90))))
+            ((months=-1 AND amount=1 AND ext LIKE 'yk:%') OR months>0 OR (months=0 AND EXISTS (SELECT 1 FROM device_pay d WHERE d.pid=pays.id AND pays.amount IN (d.qty*40,d.qty*90))))
             AND ((?=1 AND ext IS NOT NULL AND status IN ('new','pending'))
               OR (?=0 AND ext IS NULL AND status='pending'))""", (pid, int(automatic), int(automatic)))
         if not changed.rowcount:
@@ -661,15 +661,19 @@
             qty=db.execute("SELECT qty FROM device_pay WHERE pid=?",(pid,)).fetchone()[0]
             grant_terms(uid,qty)
             return user(uid)
-        finish_wait(uid, accepted=True)
-        db.execute("DELETE FROM kv WHERE k=?", (f"wait_used:{uid}",))
-        bonus = db.execute("""UPDATE referrals SET payment=? WHERE guest=? AND payment IS NULL
-          AND NOT EXISTS (SELECT 1 FROM pays WHERE uid=? AND months>0 AND status='ok' AND id<>?)""",
-          (pid,uid,uid,pid)).rowcount
-        credit(uid, p["months"]*30 + 7*bonus)
-        if bonus:
-            host = db.execute("SELECT host FROM referrals WHERE guest=?", (uid,)).fetchone()[0]
-            credit(host, 7)
+        if p["months"] == -1:  # admin-only, one paid day, no referral
+            bonus = 0
+            credit(uid, 1)
+        else:
+            finish_wait(uid, accepted=True)
+            db.execute("DELETE FROM kv WHERE k=?", (f"wait_used:{uid}",))
+            bonus = db.execute("""UPDATE referrals SET payment=? WHERE guest=? AND payment IS NULL
+              AND NOT EXISTS (SELECT 1 FROM pays WHERE uid=? AND months>0 AND status='ok' AND id<>?)""",
+              (pid,uid,uid,pid)).rowcount
+            credit(uid, p["months"]*30 + 7*bonus)
+            if bonus:
+                host = db.execute("SELECT host FROM referrals WHERE guest=?", (uid,)).fetchone()[0]
+                credit(host, 7)
     sync_xray()
     if bonus:
         send(uid, "🎁 К подписке добавлено 7 дней за приглашение!")
@@ -767,6 +771,8 @@
 
 def yoo_create(pid, amount, months):
     title = str(months*30)+' дней' if months else 'дополнительные устройства на 30 дней'
+    if months == -1:
+        title = 'проверка подписки на 1 день'
     body = dict(amount=dict(value=f'{amount}.00',currency='RUB'),capture=True,
         metadata={'order':str(pid)},description=f'Evermore VPN · {title} · EVM-{pid}',
         confirmation=dict(type='redirect',return_url='https://t.me/'+bot_username()))
@@ -898,14 +904,21 @@
         send(chat, text, kb)
 
 
-def pay_plan(u, months, msg_id, qty=0):
+def pay_plan(u, months, msg_id, qty=0, probe=False):
     def reply(text,kb):
         if msg_id is None:
             return send(u["id"],text,kb)
         return edit(u["id"],msg_id,text,kb)
     if not PAYMENTS or not (manual_on() or kassa_on()):
         return pay_menu(u["id"])
-    if qty:
+    if probe:
+        if months!=-1 or qty or not is_admin(u['id']) or not YKEY:
+            return
+        if (u['expires'] or 0)>=FOREVER-86400:
+            return reply('У вас бессрочная подписка. Для проверки нужен администратор с обычным сроком.',[])
+        amount=1
+        title='Проверка · 1 день · реальный платёж'
+    elif qty:
         if months!=0 or not DEVICE_MODE or not active(u) or not 1<=qty<=6-limit(u["id"]):
             return show_devices(u)
         amount=qty*90
@@ -916,6 +929,8 @@
         amount=prices()[0 if months==1 else 1]
         title=f"Подписка · {months} мес."
     with lock,db:
+        if probe and db.execute("SELECT 1 FROM pays WHERE uid=? AND months=-1 AND status IN ('new','pending','ok')",(u['id'],)).fetchone():
+            return send(u['id'],'Проверочный счёт уже создан или оплачен. Повторно платить не нужно.')
         if not qty and db.execute("SELECT 1 FROM pays WHERE uid=? AND months>0 AND status='pending' AND ext IS NULL",(u["id"],)).fetchone():
             return send(u["id"],"Предыдущий перевод ещё проверяется. Повторно платить не нужно.")
         if qty and db.execute("SELECT 1 FROM pays WHERE uid=? AND months=0 AND status IN ('new','pending') AND created>?",(u['id'],time.time()-1800)).fetchone():
@@ -1238,6 +1253,10 @@
     if result is not None:
         send(chat, result)
         return welcome(u) if active(u) else ask_code(chat)
+    if cmd=='/testpay' and is_admin(chat) and chat==m['from']['id']:
+        if not YKEY or not PAYMENTS:
+            return send(chat,'ЮKassa выключена.')
+        return pay_plan(u,-1,None,probe=True)
     if cmd=="/start" and args and re.fullmatch(r"renew[13]_[0-9]{1,9}",args[0]):
         months=int(args[0][5])
         expected=int(args[0].split("_")[1])
PATCH
python3 -m py_compile "$b/new.py"
cmp bot.py "$b/bot.py"
cp -p "$b/new.py" bot.py
if systemctl restart evermore-bot && sleep 5 && systemctl is-active --quiet evermore-bot; then
 echo TESTPAY_OK
else
 cp -p "$b/bot.py" bot.py
 systemctl restart evermore-bot
 echo ROLLBACK
 exit 1
fi
