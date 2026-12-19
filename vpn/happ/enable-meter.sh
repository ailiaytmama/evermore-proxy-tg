#!/bin/bash
# Upgrade an existing Evermore HAPP installation without touching bot.db or TLS.
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Запустите от root'; exit 1; }
cd "$(dirname "$0")"
exec 8>/run/evermore-meter-install.lock
flock -n 8
dir=/opt/evermore-happ
manager=/usr/local/bin/evermore-vpn
cfg=/etc/evermore/xray.json
name=evermore-xray
[[ -f $dir/server.py && -f $cfg && -f /etc/evermore/happ.enabled && -x $manager ]] || { echo 'Сначала нужна работающая подписка /happ'; exit 1; }
systemctl is-active --quiet evermore-happ.service
systemctl is-active --quiet evermore-happ-export.timer
mount=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/etc/xray/config.json"}}{{.Source}}{{end}}{{end}}' "$name")
[[ "$mount" == "$cfg" ]] || { echo 'Другая конфигурация Xray. Ничего не менял.'; exit 1; }
img=$(docker inspect -f '{{.Image}}' "$name")
backup=$(mktemp -d /root/evermore-meter.XXXXXXXX)
echo "Копия: $backup"
cp -p "$cfg" "$dir/server.py" "$manager" "$backup/"
if [[ -f $dir/meter.py ]]; then cp -p "$dir/meter.py" "$backup/"; fi
cp "$cfg" "$backup/xray.json.new"
python3 -I meter.py configure "$backup/xray.json.new"
python3 - "$manager" "$backup/manager.new" <<'PY'
from pathlib import Path
import sys
s=Path(sys.argv[1]).read_text()
if 'evermore-happ/meter.py' not in s:
    at=s.index('ss_write_config()')
    idx=s.index('  chmod 644 "$DIR/xray.json"',at)
    if idx>s.index('docker rm',at):
        raise SystemExit('Unexpected Xray config generator')
    s=s[:idx]+'''  if [ -f /opt/evermore-happ/meter.py ]; then
    python3 -I /opt/evermore-happ/meter.py configure "$DIR/xray.json"
    python3 -I /opt/evermore-happ/meter.py collect || echo "HAPP: final stats snapshot failed" >&2
  fi
'''+s[idx:]
Path(sys.argv[2]).write_text(s)
PY
bash -n "$backup/manager.new"
python3 -I -m py_compile server.py meter.py
# Validate in the exact deployed image with no published ports before restarting.
chmod 644 "$backup/xray.json.new"
docker run --rm --network none -v "$backup/xray.json.new:/etc/xray/config.json:ro" "$img" run -test -c /etc/xray/config.json
cmp -s "$backup/xray.json" "$cfg" || { echo 'Список клиентов изменился, повторите установку'; exit 1; }
rollback() {
  trap - ERR
  set +e
  echo 'Ошибка. Восстанавливаю предыдущую версию.'
  cp -p "$backup/evermore-vpn" "$manager"
  cp -p "$backup/server.py" "$dir/server.py"
  if [[ -f $backup/meter.py ]]; then cp -p "$backup/meter.py" "$dir/meter.py"; else rm -f "$dir/meter.py"; fi
  cat "$backup/xray.json" > "$cfg"
  docker restart "$name" >/dev/null
  systemctl start evermore-happ-export.service
  systemctl restart evermore-happ.service
  systemctl start evermore-happ-export.timer
  exit 1
}
trap rollback ERR
systemctl stop evermore-happ-export.timer
systemctl start evermore-happ-export.service
install -m 755 "$backup/manager.new" "$manager.meter-new"
mv "$manager.meter-new" "$manager"
install -m 644 meter.py server.py "$dir/"
# Write to the mounted inode. Replacing the path would leave Docker using the old file.
cat "$backup/xray.json.new" > "$cfg"
docker restart "$name" >/dev/null
for i in {1..10}; do
  if python3 -I "$dir/meter.py" check 2>/dev/null; then break; fi
  sleep 1
done
python3 -I "$dir/meter.py" check
systemctl start evermore-happ-export.service
systemctl restart evermore-happ.service
systemctl start evermore-happ-export.timer
ip=$(cat /etc/evermore/ip)
curl --noproxy '*' -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 5 \
  --connect-to "$ip:9443:127.0.0.1:9443" "https://$ip:9443/health" | grep -qx ok
trap - ERR
echo 'HAPP TRAFFIC OK'
