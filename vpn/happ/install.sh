#!/bin/bash
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Запустите от root'; exit 1; }
cd "$(dirname "$0")"
source_dir=$PWD
umask 022
exec 9>/run/evermore-happ-install.lock
flock -n 9
for c in ss iptables curl openssl docker python3 systemctl; do command -v "$c" >/dev/null || { echo "Не установлен $c"; exit 1; }; done
systemctl is-active --quiet evermore-bot || { echo 'Бот не запущен'; exit 1; }
bot=/opt/evermore-bot/bot.py
dir=/opt/evermore-happ
base=/etc/evermore
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
ip=$(python3 - <<'PY'
import ipaddress
ip=ipaddress.IPv4Address(open('/etc/evermore/ip').read().strip())
if not ip.is_global or ip.is_multicast: raise SystemExit('Нужен публичный IPv4')
print(ip)
PY
)
python3 patch.py "$bot" "$tmp/bot.py"
python3 -m py_compile "$tmp/bot.py" server.py
python3 -c 'from server import export; from pathlib import Path; import sys; export(target=Path(sys.argv[1]))' "$tmp/check.json"
if ! systemctl is-active --quiet evermore-happ && [[ -n $(ss -H -ltn 'sport = :9443') ]]; then
 echo 'Порт 9443 занят'; exit 1
fi
docker port evermore-xray 8080/tcp | grep -qE ':8080$' || { echo 'Проверьте публикацию Xray на 8080'; exit 1; }
for image in nginx:alpine certbot/certbot:latest; do docker pull "$image"; done
install -d -m 755 "$dir"
install -d -m 700 /var/lib/evermore-happ
install -m 644 server.py renew.sh proxy.conf "$dir/"
getent group evermore-happ >/dev/null || groupadd --system evermore-happ
getent passwd evermore-happ >/dev/null || useradd -r -M -g evermore-happ -s /usr/sbin/nologin evermore-happ
cd /etc/systemd/system
cat >evermore-happ-export.service <<UNIT
[Unit]
Description=Prepare active Evermore subscriptions
[Service]
Type=oneshot
Group=evermore-happ
RuntimeDirectory=evermore-happ
RuntimeDirectoryMode=0750
RuntimeDirectoryPreserve=yes
UMask=0027
ExecStart=/usr/bin/python3 -I $dir/server.py export
UNIT
cat >evermore-happ.service <<UNIT
[Unit]
Description=Evermore HAPP HTTPS
After=network.target evermore-happ-export.service
Wants=evermore-happ-export.service
[Service]
User=evermore-happ
Group=evermore-happ
LoadCredential=cert:/var/lib/evermore-happ/le/server.pem
LoadCredential=key:/var/lib/evermore-happ/le/server.key
ExecStart=/usr/bin/python3 -I $dir/server.py
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
InaccessiblePaths=/etc/evermore
MemoryMax=128M
[Install]
WantedBy=multi-user.target
UNIT
cat >evermore-happ-cert.service <<UNIT
[Unit]
Description=Evermore IP certificate renewal
After=docker.service network-online.target
Requires=docker.service
[Service]
Type=oneshot
TimeoutStartSec=180
ExecStart=/bin/bash $dir/renew.sh
ExecStopPost=/bin/bash $dir/renew.sh clean
UNIT
for job in cert export; do
  delay=15s
  if [[ $job == cert ]]; then delay=8h; fi
  cat >"evermore-happ-$job.timer" <<UNIT
[Timer]
OnBootSec=2min
OnUnitActiveSec=$delay
AccuracySec=1s
[Install]
WantedBy=timers.target
UNIT
done
systemctl daemon-reload
systemctl start evermore-happ-cert || { journalctl -u evermore-happ-cert -n 25 --no-pager; exit 1; }
systemctl start evermore-happ-export
systemctl enable --now evermore-happ-{export,cert}.timer
systemctl enable evermore-happ
systemctl restart evermore-happ
curl --noproxy '*' -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 5 \
  --connect-to "$ip:9443:127.0.0.1:9443" "https://$ip:9443/health" | grep -qx ok
if command -v ufw >/dev/null && LC_ALL=C ufw status | grep -q 'Status: active'; then ufw allow 9443/tcp; fi
backup=$(mktemp -d /root/evermore-backup.XXXXXXXX)
cp -p "$bot" "$backup/bot.py"
echo "Копия бота $backup/bot.py"
enabled=$base/happ.enabled
[[ ! -e $enabled ]] || touch "$tmp/enabled"
rollback() {
  cp -p "$backup/bot.py" "$bot"
  [[ -f $tmp/enabled ]] || rm -f "$enabled"
  systemctl restart evermore-bot
  echo 'Вернул старую версию бота'
}
trap rollback ERR
install -m 600 "$tmp/bot.py" "$bot.happ-new"
mv "$bot.happ-new" "$bot"
touch "$enabled"
systemctl restart evermore-bot
sleep 5
systemctl is-active --quiet evermore-bot
trap - ERR
bash "$source_dir/enable-meter.sh"
echo "HAPP OK   https://$ip:9443/health"
echo 'Откройте /happ в боте. Для мини-приложения отправьте /start.'
