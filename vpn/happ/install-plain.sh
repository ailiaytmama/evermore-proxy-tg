#!/bin/bash
# Подписка HAPP по обычному HTTP на порту 8880 (рядом с HTTPS :9443, который остаётся).
# Запуск от root на основном сервере: bash vpn/happ/install-plain.sh
set -Eeuo pipefail
[[ $EUID == 0 ]] || { echo 'Запустите от root'; exit 1; }
cd "$(dirname "$0")"
dir=/opt/evermore-happ
base=/etc/evermore
[[ -f $dir/server.py && -f $base/happ.enabled ]] || { echo 'Сначала нужна подписка HAPP (/happ)'; exit 1; }
systemctl is-active --quiet evermore-happ || { echo 'Не запущен evermore-happ'; exit 1; }
if ! systemctl is-active --quiet evermore-happ-plain && [[ -n $(ss -H -ltn 'sport = :8880') ]]; then
  echo 'Порт 8880 занят'; exit 1
fi
python3 -m py_compile plain.py
install -m 644 plain.py "$dir/plain.py"
cat >/etc/systemd/system/evermore-happ-plain.service <<UNIT
[Unit]
Description=Evermore HAPP HTTP
After=network.target evermore-happ-export.service
Wants=evermore-happ-export.service
[Service]
User=evermore-happ
Group=evermore-happ
ExecStart=/usr/bin/python3 -I $dir/plain.py $dir/server.py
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
systemctl daemon-reload
systemctl enable --now evermore-happ-plain
systemctl restart evermore-happ-plain
if command -v ufw >/dev/null && LC_ALL=C ufw status | grep -q 'Status: active'; then ufw allow 8880/tcp >/dev/null; fi
curl --noproxy '*' -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 5 http://127.0.0.1:8880/health | grep -qx ok
touch "$base/plain-sub.enabled"
systemctl restart evermore-bot
ip=$(cat "$base/ip")
echo "HTTP OK   http://$ip:8880/health"
echo 'Пользователям: заново добавить подписку из /happ или мини-приложения (старую https можно удалить).'
