#!/usr/bin/env bash
# =====================================================================
#   EVERMORE PROXY TG — серверная версия (Ubuntu 22.04 / 24.04, root)
# =====================================================================
#  Установка одной командой:
#    curl -fsSL https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/server/install.sh | sudo bash
#
#  Потом:  sudo evermore link      — показать ссылку для Telegram
#          sudo evermore status    — работает ли
#          sudo evermore logs      — последние строки лога
#          sudo evermore rotate    — новый ключ (старые ссылки перестанут работать)
#          sudo evermore update    — обновить программу до последней версии
#          sudo evermore mode dd   — простой режим без маскировки (если ee не работает)
#          sudo evermore mode ee   — режим с маскировкой под сайт (по умолчанию)
#          sudo evermore uninstall
# =====================================================================
set -euo pipefail

REPO="ailiaytmama/evermore-proxy-tg"
BIN_URL="https://github.com/$REPO/releases/latest/download/evermore-server-linux-x64"
SCRIPT_URL="https://raw.githubusercontent.com/$REPO/main/server/install.sh"
BIN=/usr/local/bin/evermore-server
CTL=/usr/local/bin/evermore
ENVF=/etc/evermore/server.env
UNIT=/etc/systemd/system/evermore.service
G1=$'\e[38;5;148m'; G2=$'\e[38;5;106m'; R=$'\e[0m'; B=$'\e[1m'

banner() {
  printf '%s' "$G1"
  cat <<'EOF'
 ▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄
 █  E V E R M O R E   P R O X Y  TG  █
 █▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄█
EOF
  printf '%s   ▶ SERVER EDITION              ● ●%s\n\n' "$G2" "$R"
}
say() { printf '%s▸ %s%s\n' "$G2" "$*" "$R"; }
die() { printf '\e[31m✖ %s%s\n' "$*" "$R" >&2; exit 1; }
need_root() { [ "$(id -u)" = 0 ] || die "Нужен root: добавь sudo перед командой"; }

getv() { grep -E "^$1=" "$ENVF" 2>/dev/null | head -1 | cut -d= -f2- ; }
setv() {
  if grep -qE "^$1=" "$ENVF" 2>/dev/null; then sed -i "s|^$1=.*|$1=$2|" "$ENVF"; else echo "$1=$2" >>"$ENVF"; fi
}

public_ip() {
  local ip=""
  for u in https://api.ipify.org https://ifconfig.me/ip https://ipv4.icanhazip.com https://2ip.ru; do
    ip=$(curl -4 -fsS --max-time 5 -A curl "$u" 2>/dev/null | tr -d '[:space:]') || true
    [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] && { echo "$ip"; return; }
  done
  hostname -I | awk '{print $1}'
}

gen_secret() { head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

download_bin() {
  say "Скачиваю движок Evermore…"
  local tmp; tmp=$(mktemp)
  curl -fL --retry 3 --max-time 120 -o "$tmp" "$BIN_URL" || die "Не скачался $BIN_URL"
  install -m 755 "$tmp" "$BIN"; rm -f "$tmp"
  curl -fsSL --max-time 60 -o "$CTL.tmp" "$SCRIPT_URL" && install -m 755 "$CTL.tmp" "$CTL"; rm -f "$CTL.tmp"
}

write_unit() {
  cat >"$UNIT" <<EOF
[Unit]
Description=Evermore Proxy TG server
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=$ENVF
ExecStart=$BIN
Restart=always
RestartSec=3
DynamicUser=yes
StateDirectory=evermore
Environment=EVERMORE_CACHE=/var/lib/evermore
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
EOF
}

tune_net() {
  cat >/etc/sysctl.d/99-evermore.conf <<EOF
net.core.default_qdisc=fq
net.ipv4.tcp_congestion_control=bbr
net.ipv4.tcp_fastopen=3
net.ipv4.tcp_slow_start_after_idle=0
EOF
  sysctl --system >/dev/null 2>&1 || true
}

full_secret() {
  local s d; s=$(getv EVERMORE_SECRET); d=$(getv EVERMORE_FAKETLS)
  if [ -n "$d" ]; then printf 'ee%s%s' "$s" "$(printf '%s' "$d" | od -An -tx1 | tr -d ' \n')"
  else printf 'dd%s' "$s"; fi
}

cmd_link() {
  local ip port sec
  ip=$(getv EVERMORE_PUBLIC_IP); port=$(getv EVERMORE_PORT); sec=$(full_secret)
  banner
  printf '%s%sТвоя ссылка (открой на телефоне — Telegram сам предложит подключить):%s\n' "$B" "$G1" "$R"
  echo "https://t.me/proxy?server=$ip&port=$port&secret=$sec"
  echo
  echo "Или вручную: Telegram → Настройки → Данные и память → Прокси → MTProto"
  echo "  Сервер: $ip   Порт: $port"
  echo "  Ключ:   $sec"
  echo
  printf '%sКто знает эту ссылку — тот может пользоваться. Отозвать у всех: sudo evermore rotate%s\n' "$G2" "$R"
}

check_telegram() {
  say "Проверяю, видит ли сервер Telegram…"
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 \
    --resolve kws2.web.telegram.org:443:149.154.167.220 https://kws2.web.telegram.org/apiws || true)
  if [ "$code" != "000" ] && [ -n "$code" ]; then
    say "Telegram с сервера доступен (ответ $code) ✔"
  else
    printf '\e[33m⚠ Прямой доступ к Telegram с сервера не прошёл. Прокси попробует запасные пути (Cloudflare).\n  Если не заработает — пришли вывод: sudo evermore logs%s\n' "$R"
  fi
}

cmd_install() {
  need_root
  local port=443 mode=ee domain=ya.ru ip=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --port) port="$2"; shift 2;;
      --mode) mode="$2"; shift 2;;
      --domain) domain="$2"; shift 2;;
      --ip) ip="$2"; shift 2;;
      *) die "Неизвестный параметр: $1";;
    esac
  done
  banner
  command -v curl >/dev/null || { apt-get update -qq && apt-get install -y -qq curl >/dev/null; }
  mkdir -p /etc/evermore; chmod 700 /etc/evermore
  touch "$ENVF"; chmod 600 "$ENVF"
  [ -n "$(getv EVERMORE_SECRET)" ] || setv EVERMORE_SECRET "$(gen_secret)"
  setv EVERMORE_PORT "$port"
  setv EVERMORE_HOST "0.0.0.0"
  setv EVERMORE_DC_IPS "2:149.154.167.220,4:149.154.167.220"
  if [ "$mode" = "dd" ]; then setv EVERMORE_FAKETLS ""; else setv EVERMORE_FAKETLS "$domain"; fi
  [ -n "$ip" ] || ip=$(public_ip)
  setv EVERMORE_PUBLIC_IP "$ip"
  download_bin
  write_unit
  tune_net
  if command -v ufw >/dev/null && ufw status | grep -q active; then ufw allow "$port"/tcp >/dev/null; fi
  systemctl daemon-reload
  systemctl enable --now evermore >/dev/null 2>&1
  systemctl restart evermore
  sleep 2
  systemctl is-active --quiet evermore || { journalctl -u evermore -n 30 --no-pager; die "Сервис не запустился"; }
  say "Сервис запущен ✔"
  check_telegram
  echo
  cmd_link
}

cmd_rotate() { need_root; setv EVERMORE_SECRET "$(gen_secret)"; systemctl restart evermore; say "Ключ заменён."; cmd_link; }
cmd_mode()   {
  need_root
  case "${1:-}" in
    dd) setv EVERMORE_FAKETLS "";;
    ee) setv EVERMORE_FAKETLS "${2:-ya.ru}";;
    *) die "Используй: evermore mode ee [домен] | evermore mode dd";;
  esac
  systemctl restart evermore; say "Режим изменён — ссылка тоже новая:"; cmd_link
}
cmd_update() { need_root; download_bin; systemctl restart evermore; say "Обновлено ✔"; }
cmd_status() { systemctl --no-pager status evermore | head -12; }
cmd_logs()   { journalctl -u evermore -n "${1:-60}" --no-pager; }
cmd_uninstall() {
  need_root
  systemctl disable --now evermore >/dev/null 2>&1 || true
  rm -f "$UNIT" "$BIN" "$CTL" /etc/sysctl.d/99-evermore.conf; rm -rf /etc/evermore
  systemctl daemon-reload; say "Удалено."
}

case "${1:-install}" in
  install)   shift || true; cmd_install "$@";;
  link)      cmd_link;;
  rotate)    cmd_rotate;;
  mode)      shift; cmd_mode "$@";;
  update)    cmd_update;;
  status)    cmd_status;;
  logs)      shift || true; cmd_logs "$@";;
  uninstall) cmd_uninstall;;
  *) banner; sed -n '4,16p' "$0";;
esac
