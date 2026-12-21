#!/bin/bash
# Apply only to an existing Evermore HAPP VPS. Invalidates legacy per-user VMess keys.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Запустите от root'; exit 1; }
cd "$(dirname "$0")"
exec 9>/run/evermore-happ-install.lock
flock -n 9
umask 077
bot=/opt/evermore-bot/bot.py
app=/opt/evermore-happ/server.py
base=/etc/evermore
flag=$base/devices.enabled
for unit in evermore-bot evermore-happ evermore-happ-export.timer; do
  systemctl is-active --quiet "$unit" || { echo "Не запущен $unit"; exit 1; }
done
[[ -e $base/happ.enabled && -e $base/clients.json && -f $base/bot.db && -f $base/xray.json ]] || { echo 'Нужна установленная версия /happ'; exit 1; }
getent group evermore-happ >/dev/null
test -x /usr/local/bin/evermore-vpn
test "$(docker inspect -f '{{.State.Running}}' evermore-xray)" = true
python3 test_devices.py
python3 test.py
backup=$(mktemp -d /root/evermore-devices.XXXXXXXX)
echo "Копия: $backup"
cp -p "$bot" "$app" "$base/clients.json" "$base/xray.json" "$backup/"
[[ ! -e $flag ]] || touch "$backup/enabled"
# Refuse to overwrite unknown edits. Apply the minimal diff with context if necessary.
if cmp -s "$bot" ../bot/bot.py; then
  cp "$bot" "$backup/next.py"
elif [[ $(sha256sum "$bot" | cut -d" " -f1) == a9fb6fae8652b684613fbaa1d8d12c7ea880ccf9969edce6482ff19f6f88de33 ]]; then
  cp ../bot/bot.py "$backup/next.py"
elif [[ $(sha256sum "$bot" | cut -d" " -f1) == e3a7c2bb77be9cd27f650fbadd2ef05461be802889b4a3c1d3dffbf741dd3952 ]]; then
  cp ../bot/bot.py "$backup/next.py"
elif [[ $(sha256sum "$bot" | cut -d" " -f1) == 6fe5e9e4c6dab0e48eb13633c1dfed429bec2e63fecdd8d24b956c647183f34d ]]; then
  cp ../bot/bot.py "$backup/next.py"
elif [[ $(sha256sum "$bot" | cut -d" " -f1) == 8f5142b551c2c8a270606ca6409405c201bc6be66b789ae1379bc5f0cbe413d6 ]]; then
  cp ../bot/bot.py "$backup/next.py"
elif [[ $(sed -e '$a\' "$bot" | sha256sum | cut -d' ' -f1) == 83f7e4e153f102d565d6cc29884a85671a78632f7dd243b665ab944a827d7dfa ]]; then
  cp ../bot/bot.py "$backup/next.py"
else
  curl -fsSL --retry 2 https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/989909cdd533544e8d8cbc63e3a24b83038a21ed/vpn/bot/bot.py -o "$backup/base.py"
  diff -u "$backup/base.py" ../bot/bot.py > "$backup/changes" || test $? = 1
  patch --batch --forward --fuzz=0 -o "$backup/next.py" "$bot" < "$backup/changes" || { echo 'Неизвестная версия бота. Сервисы не изменены.'; exit 1; }
fi
python3 - "$app" <<'PY'
from pathlib import Path
import sys,hashlib
old=Path(sys.argv[1]).read_text().rstrip()+'\n'
old=old.replace("if not retired:", "if not retired and hw!='native':").replace("                    if hw!='native':\n                        access[hw]", "                    access[hw]")
for label in ('Evermore VPN','🇱🇹 Литва','🇫🇮 Финляндия','🇸🇪 Швеция','[Швеция • резерв]'):
    old=old.replace(f"ps='{label}'","ps='Швеция резерв'")
if old.replace("'Profile-Update-Interval', '6'","'Profile-Update-Interval', '1'").strip()!=Path('server.py').read_text().strip() and hashlib.sha256(old.encode()).hexdigest() not in ('57e2205c47820f6fca6b6a7a391e93c1d5aa11dee90bacb3ddf18820108382fb','83f68a914eb5d6aa309aeb6c870dd841da938753463d8a4f6a321bf0e8b94316','338f643c5b82274d49122ef570dca64a411e5235bd0462e5c4c659f486a0d263','9f20972dbed1b55522be5ad02fbd489346ebd4ead141a11bd6f5d89a6603ac5e'):
    raise SystemExit('Изменённый сервер HAPP. Сервисы не изменены.')
PY
python3 -m py_compile "$backup/next.py" server.py
rollback() {
  trap - ERR INT TERM
  set +e
  echo 'Ошибка активации. Возвращаю прежние ключи и код.'
  systemctl stop evermore-bot evermore-happ evermore-happ-export.timer evermore-happ-export.service
  cp -p "$backup/bot.py" "$bot"
  cp -p "$backup/server.py" "$app"
  [[ -e $backup/enabled ]] || rm -f "$flag"
  cp -p "$backup/clients.json" "$base/clients.json"
  /usr/local/bin/evermore-vpn reload
  systemctl start evermore-bot evermore-happ-export.service evermore-happ-export.timer evermore-happ
  exit 1
}
trap rollback ERR INT TERM
systemctl stop evermore-happ-export.timer evermore-happ evermore-happ-export.service evermore-bot
python3 - "$backup" <<'PY'
import sqlite3,sys
with sqlite3.connect('file:/etc/evermore/bot.db?mode=ro',uri=True) as src, sqlite3.connect(sys.argv[1]+'/bot.db') as dest:
    src.backup(dest)
PY
install -m 600 "$backup/next.py" "$bot"
install -m 644 server.py "$app"
touch "$flag"
rm -f /run/evermore-devices.sock
systemctl start evermore-bot
for n in {1..60}; do
  if [[ -S /run/evermore-devices.sock ]]; then break; fi
  sleep 1
done
test -S /run/evermore-devices.sock
systemctl is-active --quiet evermore-bot
test "$(docker inspect -f '{{.State.Running}}' evermore-xray)" = true
systemctl start evermore-happ-export.service
systemctl start evermore-happ-export.timer evermore-happ
ip=$(cat "$base/ip")
curl --noproxy '*' -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 5 \
  --connect-to "$ip:9443:127.0.0.1:9443" "https://$ip:9443/health" | grep -qx ok
python3 - <<'PY'
import json,sqlite3
from pathlib import Path
root=Path('/etc/evermore')
db=sqlite3.connect('file:/etc/evermore/bot.db?mode=ro',uri=True)
old={u for (u,) in db.execute('SELECT uuid FROM users WHERE uuid IS NOT NULL')}
old.update(k for (k,) in db.execute("SELECT key FROM bindings WHERE fingerprint='native'"))
config=json.loads((root/'xray.json').read_text())
clients={c['id'] for i in config['inbounds'] if i['protocol']=='vmess' for c in i['settings']['clients']}
if old & clients or not set(json.loads((root/'clients.json').read_text())).issubset(clients):
    raise SystemExit('Проверка ключей Xray не пройдена')
if any(not isinstance(r[1],dict) for r in json.loads(Path('/run/evermore-happ/profiles.json').read_text()).values()):
    raise SystemExit('Обнаружен незащищённый профиль')
PY
trap - ERR INT TERM
echo 'DEVICES OK'
