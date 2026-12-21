#!/usr/bin/env bash
# =====================================================================
#   EVERMORE VPN  —  личный VPN (+ прокси для Telegram) на своём сервере
# =====================================================================
#  Что ставит (Ubuntu 22.04/24.04 или Debian 12, нужен root):
#   1) mtg v2  — MTProto-прокси с FakeTLS. Подключается прямо в Telegram
#      на любом устройстве (телефон, ПК, планшет), без приложений.
#   2) Xray VLESS+Reality — запасной канал, если MTProto начнут резать.
#      Нужен клиент (v2rayNG / Hiddify / Happ / v2RayTun).
#
#  Команды:
#   Установка одной командой (на сервере, от root):
#   curl -fsSL https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/evermore-vpn.sh | bash -s install
#
#   bash evermore-vpn.sh install [--domain сайт] [--mtg-port 8443]
#                                [--reality-port 443] [--no-reality]
#   bash evermore-vpn.sh show      — снова показать ссылки
#   bash evermore-vpn.sh rotate    — новый секрет (старые ссылки умрут)
#   bash evermore-vpn.sh status    — проверить, что всё живо
#   bash evermore-vpn.sh relay <IP_зарубежного_сервера> [порты...]
#        — запускать на ВТОРОМ сервере (внутри страны): пробрасывает
#          порты на зарубежный. Помогает при «белых списках».
#   bash evermore-vpn.sh uninstall
# =====================================================================
set -euo pipefail

DIR=/etc/evermore
MTG_IMG="nineseconds/mtg:2"
XRAY_IMG="ghcr.io/xtls/xray-core:latest"
G1=$'\e[38;5;148m'; G2=$'\e[38;5;106m'; G3=$'\e[38;5;64m'; R=$'\e[0m'; B=$'\e[1m'

banner() {
  printf '%s' "$G1"
  cat <<'EOF'
 ▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄
 █      E V E R M O R E   V P N     █
 █▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄█
EOF
  printf '%s' "$G2"; echo "   ▶ PRESS START                 ● ●"; printf '%s\n' "$R"
}
say()  { printf '%s▸ %s%s\n' "$G2" "$*" "$R"; }
die()  { printf '\e[31m✖ %s%s\n' "$*" "$R" >&2; exit 1; }
need_root() { [ "$(id -u)" = 0 ] || die "Запусти от root (sudo -i)"; }

public_ip() {
  curl -4 -fsS --max-time 5 https://api.ipify.org 2>/dev/null \
  || curl -4 -fsS --max-time 5 https://ifconfig.me 2>/dev/null \
  || hostname -I | awk '{print $1}'
}

install_docker() {
  if ! command -v docker >/dev/null; then
    say "Ставлю Docker…"
    curl -fsSL https://get.docker.com | sh >/dev/null
  fi
  systemctl enable --now docker >/dev/null 2>&1 || true
}

tune_net() {
  say "Включаю BBR и сетевой тюнинг (меньше задержка)…"
  cat >/etc/sysctl.d/99-evermore.conf <<EOF
net.core.default_qdisc=fq
net.ipv4.tcp_congestion_control=bbr
net.ipv4.tcp_fastopen=3
net.ipv4.tcp_slow_start_after_idle=0
net.ipv4.tcp_keepalive_time=300
EOF
  sysctl --system >/dev/null 2>&1 || true
}

open_ports() {
  if command -v ufw >/dev/null && ufw status | grep -q active; then
    for p in "$@"; do ufw allow "$p"/tcp >/dev/null; done
  fi
}

# ---------------- MTProto (mtg) ----------------
mtg_up() {
  local domain="$1" port="$2"
  docker pull -q "$MTG_IMG" >/dev/null
  local secret
  secret=$(docker run --rm "$MTG_IMG" generate-secret --hex "$domain")
  cat >"$DIR/mtg.toml" <<EOF
secret = "$secret"
bind-to = "0.0.0.0:3128"
EOF
  chmod 600 "$DIR/mtg.toml"
  docker rm -f evermore-mtg >/dev/null 2>&1 || true
  docker run -d --name evermore-mtg --restart always \
    --log-opt max-size=5m \
    -v "$DIR/mtg.toml:/config.toml:ro" \
    -p "$port:3128" "$MTG_IMG" run /config.toml >/dev/null
  echo "$domain" >"$DIR/mtg.domain"; echo "$port" >"$DIR/mtg.port"
}

mtg_link() {
  [ -f "$DIR/mtg.toml" ] || return 0
  local ip port secret
  ip=$(cat "$DIR/ip"); port=$(cat "$DIR/mtg.port")
  secret=$(grep -oP 'secret = "\K[^"]+' "$DIR/mtg.toml")
  echo
  printf '%s%s[ Бонус: прокси для Telegram без VPN — открой ссылку на телефоне ]%s\n' "$B" "$G1" "$R"
  echo "tg://proxy?server=$ip&port=$port&secret=$secret"
  echo "https://t.me/proxy?server=$ip&port=$port&secret=$secret"
}

# ---------------- VLESS + Reality (Xray) ----------------
reality_up() {
  local port="$1" sni="$2"
  docker pull -q "$XRAY_IMG" >/dev/null
  local keys priv pub uuid sid
  keys=$(docker run --rm "$XRAY_IMG" x25519)
  priv=$(echo "$keys" | grep -iE 'private' | awk -F': *' '{print $2}' | tr -d '[:space:]')
  pub=$(echo "$keys"  | grep -iE 'public|password' | head -1 | awk -F': *' '{print $2}' | tr -d '[:space:]')
  [ -n "$priv" ] && [ -n "$pub" ] || die "Не удалось сгенерировать ключи Reality"
  uuid=$(cat /proc/sys/kernel/random/uuid)
  sid=$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')
  cat >"$DIR/xray.json" <<EOF
{
  "log": {"loglevel": "warning"},
  "inbounds": [{
    "listen": "0.0.0.0", "port": 443, "protocol": "vless",
    "settings": {"clients": [{"id": "$uuid", "flow": "xtls-rprx-vision"}], "decryption": "none"},
    "streamSettings": {
      "network": "tcp", "security": "reality",
      "realitySettings": {
        "dest": "$sni:443", "serverNames": ["$sni"],
        "privateKey": "$priv", "shortIds": ["$sid"]
      }
    },
    "sniffing": {"enabled": true, "destOverride": ["http", "tls", "quic"]}
  }],
  "outbounds": [{"protocol": "freedom"}, {"protocol": "blackhole", "tag": "block"}]
}
EOF
  chmod 644 "$DIR/xray.json"  # контейнер Xray работает не от root
  printf '%s\n%s\n%s\n%s\n%s\n' "$uuid" "$pub" "$sid" "$sni" "$port" >"$DIR/reality.meta"
  docker rm -f evermore-xray >/dev/null 2>&1 || true
  docker run -d --name evermore-xray --restart always \
    --log-opt max-size=5m \
    -v "$DIR/xray.json:/etc/xray/config.json:ro" \
    -p "$port:443" "$XRAY_IMG" run -c /etc/xray/config.json >/dev/null
}

reality_link() {
  [ -f "$DIR/reality.meta" ] || return 0
  local ip; ip=$(cat "$DIR/ip")
  mapfile -t m <"$DIR/reality.meta"   # uuid pub sid sni port
  echo
  printf '%s%s[ VPN (VLESS+Reality) — вставь в Happ / v2RayTun / Hiddify ]%s\n' "$B" "$G2" "$R"
  echo "vless://${m[0]}@$ip:${m[4]}?encryption=none&flow=xtls-rprx-vision&security=reality&sni=${m[3]}&fp=chrome&pbk=${m[1]}&sid=${m[2]}&type=tcp#Evermore%20VPN"
}

show() {
  if [ -f "$DIR/slim.enabled" ]; then slim_show; return; fi
  banner
  reality_link
  alt_links
  plain_links
  mtg_link
  echo
  printf '%sЭти ссылки = доступ. Дал кому-то — у него есть доступ.\n' "$G3"
  printf 'Отозвать у всех: evermore-vpn rotate   ·   показать снова: evermore-vpn show%s\n' "$R"
}


# ---------------- Альтернативные каналы (если основной режут) ----------------
#  A) VLESS + XHTTP + Reality (TCP 2053, маскировка под dl.google.com)
#  B) VLESS + TCP + Reality   (TCP 2083, маскировка под dl.google.com)
#  C) Hysteria2 + salamander  (UDP 4443, трафик выглядит как случайный шум)
cmd_alt() {
  need_root
  [ -f "$DIR/reality.meta" ] && [ -f "$DIR/xray.json" ] || die "Сначала install"
  banner
  mapfile -t m <"$DIR/reality.meta"   # uuid pub sid sni port
  local uuid="${m[0]}" sid="${m[2]}" sni="${m[3]}" port="${m[4]}"
  local priv alt_sni="dl.google.com"
  priv=$(grep -oP '"privateKey": "\K[^"]+' "$DIR/xray.json")
  [ -n "$priv" ] || die "Не нашёл ключ Reality"
  say "Пересобираю Xray: основной + XHTTP:2053 + TCP:2083…"
  cat >"$DIR/xray.json" <<XEOF
{
  "log": {"loglevel": "warning"},
  "inbounds": [
    {
      "listen": "0.0.0.0", "port": 443, "protocol": "vless",
      "settings": {"clients": [{"id": "$uuid", "flow": "xtls-rprx-vision"}], "decryption": "none"},
      "streamSettings": {"network": "tcp", "security": "reality",
        "realitySettings": {"dest": "$sni:443", "serverNames": ["$sni"], "privateKey": "$priv", "shortIds": ["$sid"]}},
      "sniffing": {"enabled": true, "destOverride": ["http", "tls", "quic"]}
    },
    {
      "listen": "0.0.0.0", "port": 2053, "protocol": "vless",
      "settings": {"clients": [{"id": "$uuid"}], "decryption": "none"},
      "streamSettings": {"network": "xhttp", "xhttpSettings": {"path": "/evm", "mode": "auto"},
        "security": "reality",
        "realitySettings": {"dest": "$alt_sni:443", "serverNames": ["$alt_sni"], "privateKey": "$priv", "shortIds": ["$sid"]}},
      "sniffing": {"enabled": true, "destOverride": ["http", "tls", "quic"]}
    },
    {
      "listen": "0.0.0.0", "port": 2083, "protocol": "vless",
      "settings": {"clients": [{"id": "$uuid", "flow": "xtls-rprx-vision"}], "decryption": "none"},
      "streamSettings": {"network": "tcp", "security": "reality",
        "realitySettings": {"dest": "$alt_sni:443", "serverNames": ["$alt_sni"], "privateKey": "$priv", "shortIds": ["$sid"]}},
      "sniffing": {"enabled": true, "destOverride": ["http", "tls", "quic"]}
    }
  ],
  "outbounds": [{"protocol": "freedom"}, {"protocol": "blackhole", "tag": "block"}]
}
XEOF
  chmod 644 "$DIR/xray.json"
  docker rm -f evermore-xray >/dev/null 2>&1 || true
  docker run -d --name evermore-xray --restart always --log-opt max-size=5m \
    -v "$DIR/xray.json:/etc/xray/config.json:ro" \
    -p "$port:443" -p 2053:2053 -p 2083:2083 "$XRAY_IMG" run -c /etc/xray/config.json >/dev/null

  say "Поднимаю Hysteria2 (UDP 4443)…"
  mkdir -p "$DIR/hy"
  if [ ! -f "$DIR/hy/crt" ]; then
    openssl req -x509 -nodes -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 \
      -keyout "$DIR/hy/key" -out "$DIR/hy/crt" -subj "/CN=www.bing.com" -days 3650 >/dev/null 2>&1
  fi
  [ -f "$DIR/hy/pass" ] || head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n' >"$DIR/hy/pass"
  [ -f "$DIR/hy/obfs" ] || head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n' >"$DIR/hy/obfs"
  cat >"$DIR/hy/config.yaml" <<HEOF
listen: :4443
tls:
  cert: /etc/hy/crt
  key: /etc/hy/key
auth:
  type: password
  password: $(cat "$DIR/hy/pass")
obfs:
  type: salamander
  salamander:
    password: $(cat "$DIR/hy/obfs")
masquerade:
  type: proxy
  proxy:
    url: https://www.bing.com
    rewriteHost: true
HEOF
  chmod 755 "$DIR/hy"; chmod 644 "$DIR/hy/"*
  docker rm -f evermore-hy2 >/dev/null 2>&1 || true
  docker run -d --name evermore-hy2 --restart always --log-opt max-size=5m \
    -v "$DIR/hy:/etc/hy:ro" -p 4443:4443/udp \
    tobyxdd/hysteria server -c /etc/hy/config.yaml >/dev/null
  echo alt >"$DIR/alt.enabled"
  open_ports 2053 2083
  if command -v ufw >/dev/null && ufw status | grep -q active; then ufw allow 4443/udp >/dev/null; fi
  sleep 3
  cmd_status
  show
}

alt_links() {
  [ -f "$DIR/alt.enabled" ] || return 0
  local ip; ip=$(cat "$DIR/ip")
  mapfile -t m <"$DIR/reality.meta"
  echo
  printf '%s%s[ Вариант A: XHTTP — для Happ / v2RayTun / Hiddify ]%s\n' "$B" "$G2" "$R"
  echo "vless://${m[0]}@$ip:2053?encryption=none&security=reality&sni=dl.google.com&fp=chrome&pbk=${m[1]}&sid=${m[2]}&type=xhttp&path=%2Fevm&mode=auto#Evermore%20VPN%20A"
  echo
  printf '%s%s[ Вариант B: TCP, другая маскировка ]%s\n' "$B" "$G2" "$R"
  echo "vless://${m[0]}@$ip:2083?encryption=none&flow=xtls-rprx-vision&security=reality&sni=dl.google.com&fp=chrome&pbk=${m[1]}&sid=${m[2]}&type=tcp#Evermore%20VPN%20B"
  echo
  printf '%s%s[ Вариант C: Hysteria2 (UDP) — лучше в Hiddify ]%s\n' "$B" "$G2" "$R"
  echo "hysteria2://$(cat "$DIR/hy/pass")@$ip:4443/?insecure=1&sni=www.bing.com&obfs=salamander&obfs-password=$(cat "$DIR/hy/obfs")#Evermore%20VPN%20C"
}


# ---------------- Каналы без TLS (если провайдер режет весь зашифрованный трафик) ----------------
#  D) VLESS + XHTTP без TLS (TCP 8080 — как тестовый файл, который у вас скачался)
#  E) Shadowsocks-2022 (TCP/UDP 8388 — весь трафик выглядит как случайные байты)
cmd_plain() {
  need_root
  [ -f "$DIR/reality.meta" ] && [ -f "$DIR/xray.json" ] || die "Сначала install"
  banner
  mapfile -t m <"$DIR/reality.meta"
  local uuid="${m[0]}" port="${m[4]}"
  [ -f "$DIR/ss.key" ] || head -c 16 /dev/urandom | base64 >"$DIR/ss.key"
  say "Добавляю каналы D (HTTP 8080) и E (Shadowsocks 8388)…"
  UUID="$uuid" SSKEY="$(cat "$DIR/ss.key")" python3 - "$DIR/xray.json" <<'PY'
import json, os, sys
p = sys.argv[1]
c = json.load(open(p))
c["log"] = {"loglevel": "info"}
c["inbounds"] = [i for i in c["inbounds"] if i.get("port") not in (8080, 8388)]
c["inbounds"].append({
  "listen": "0.0.0.0", "port": 8080, "protocol": "vless",
  "settings": {"clients": [{"id": os.environ["UUID"]}], "decryption": "none"},
  "streamSettings": {"network": "xhttp", "xhttpSettings": {"path": "/evm", "mode": "auto"}, "security": "none"},
  "sniffing": {"enabled": True, "destOverride": ["http", "tls", "quic"]}})
c["inbounds"].append({
  "listen": "0.0.0.0", "port": 8388, "protocol": "shadowsocks",
  "settings": {"method": "2022-blake3-aes-128-gcm", "password": os.environ["SSKEY"], "network": "tcp,udp"}})
json.dump(c, open(p, "w"), indent=2)
PY
  chmod 644 "$DIR/xray.json"
  local extra=""
  grep -q '"port": 2053' "$DIR/xray.json" && extra="-p 2053:2053 -p 2083:2083"
  docker rm -f evermore-xray >/dev/null 2>&1 || true
  # shellcheck disable=SC2086
  docker run -d --name evermore-xray --restart always --log-opt max-size=5m \
    -v "$DIR/xray.json:/etc/xray/config.json:ro" \
    -p "$port:443" $extra -p 8080:8080 -p 8388:8388 -p 8388:8388/udp \
    "$XRAY_IMG" run -c /etc/xray/config.json >/dev/null
  echo plain >"$DIR/plain.enabled"
  open_ports 8080 8388
  if command -v ufw >/dev/null && ufw status | grep -q active; then ufw allow 8388/udp >/dev/null; fi
  sleep 3
  cmd_status
  show
}

plain_links() {
  [ -f "$DIR/plain.enabled" ] || return 0
  local ip key; ip=$(cat "$DIR/ip"); key=$(python3 -c 'import urllib.parse,sys;print(urllib.parse.quote(open(sys.argv[1]).read().strip(),safe=""))' "$DIR/ss.key")
  mapfile -t m <"$DIR/reality.meta"
  echo
  printf '%s%s[ Вариант D: XHTTP без TLS (порт 8080) ]%s\n' "$B" "$G2" "$R"
  echo "vless://${m[0]}@$ip:8080?encryption=none&security=none&type=xhttp&path=%2Fevm&mode=auto#Evermore%20VPN%20D"
  echo
  printf '%s%s[ Вариант E: Shadowsocks-2022 (порт 8388) ]%s\n' "$B" "$G2" "$R"
  echo "ss://2022-blake3-aes-128-gcm:$key@$ip:8388#Evermore%20VPN%20E"
}


# ---------------- Только Shadowsocks-2022 (то, что прошло у провайдера) ----------------
ss_write_config() {
  SSKEY="$(cat "$DIR/ss.key")" WSPATH="$(cat "$DIR/ws.path" 2>/dev/null)" VUUID="$(cat "$DIR/vless.uuid" 2>/dev/null)" python3 - "$DIR/xray.json" <<'PY'
import json, os, sys
key = os.environ["SSKEY"]; path = os.environ.get("WSPATH", "")
# Личные ключи друзей, которые выдаёт бот (/etc/evermore/clients.json)
try:
    extra = [u for u in json.load(open("/etc/evermore/clients.json")) if isinstance(u, str)]
except Exception:
    extra = []
inb = [{
    "listen": "0.0.0.0", "port": 8388, "protocol": "shadowsocks",
    "settings": {"method": "2022-blake3-aes-128-gcm", "password": key, "network": "tcp,udp"}}]
if path and os.environ.get("VUUID"):
    # VMess внутри обычного веб-соединения (HTTP → WebSocket), с поддержкой mux.
    inb.append({
        "listen": "0.0.0.0", "port": 8080, "protocol": "vmess",
        "settings": {"clients": [{"id": u} for u in [os.environ["VUUID"]] + extra]},
        "streamSettings": {"network": "ws", "wsSettings": {"path": path}}})
c = {
  "log": {"loglevel": "warning"},
  "inbounds": inb,
  "outbounds": [{"protocol": "freedom"}, {"protocol": "blackhole", "tag": "block"}]
}
json.dump(c, open(sys.argv[1], "w"), indent=2)
PY
  if [ -f /opt/evermore-happ/meter.py ]; then
    python3 -I /opt/evermore-happ/meter.py configure "$DIR/xray.json"
    python3 -I /opt/evermore-happ/meter.py collect || echo "HAPP: final stats snapshot failed" >&2
  fi
  chmod 644 "$DIR/xray.json"
  docker rm -f evermore-xray >/dev/null 2>&1 || true
  local extra=""
  [ -f "$DIR/ws.path" ] && extra="-p 80:8080 -p 8080:8080"
  docker run -d --name evermore-xray --restart always --log-opt max-size=5m \
    -v "$DIR/xray.json:/etc/xray/config.json:ro" \
    -p 8388:8388 -p 8388:8388/udp -p 443:8388 -p 443:8388/udp $extra \
    "$XRAY_IMG" run -c /etc/xray/config.json >/dev/null
}

cmd_reload() {
  need_root
  [ -f "$DIR/ss.key" ] || die "Сервер ещё не настроен"
  ss_write_config
  echo "ok"
}

cmd_bot() {
  need_root
  [ -f "$DIR/ws.path" ] || die "Сначала: evermore-vpn ws"
  banner
  local token="${1:-}"
  if [ -z "$token" ]; then
    printf '%sВставь токен бота от @BotFather и нажми Enter:%s ' "$B" "$R"
    read -r token </dev/tty
  fi
  [ -n "$token" ] || die "Токен пустой"
  mkdir -p /opt/evermore-bot
  curl -fsSL "https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/bot/bot.py" -o /opt/evermore-bot/bot.py \
    || die "Не удалось скачать бота"
  local claim; claim=$(head -c 4 /dev/urandom | od -An -tx1 | tr -d ' \n')
  [ -f "$DIR/bot.env" ] && grep -q "^BOT_TOKEN=$token$" "$DIR/bot.env" || {
    echo "BOT_TOKEN=$token" >"$DIR/bot.env"
    echo "CLAIM_CODE=$claim" >>"$DIR/bot.env"
  }
  chmod 600 "$DIR/bot.env"
  cat >/etc/systemd/system/evermore-bot.service <<UNIT
[Unit]
Description=Evermore VPN Telegram bot
After=network-online.target docker.service
Wants=network-online.target

[Service]
EnvironmentFile=$DIR/bot.env
ExecStart=/usr/bin/python3 /opt/evermore-bot/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now evermore-bot >/dev/null 2>&1
  systemctl restart evermore-bot
  sleep 2
  systemctl is-active --quiet evermore-bot || die "Бот не запустился: journalctl -u evermore-bot -n 30"
  claim=$(grep '^CLAIM_CODE=' "$DIR/bot.env" | cut -d= -f2)
  echo
  printf '%s%sБот запущен!%s\n' "$B" "$G1" "$R"
  printf 'Открой своего бота в Telegram и отправь ему:  %s/claim %s%s\n' "$B" "$claim" "$R"
  echo "После этого ты — владелец, и бот сам подскажет, что делать дальше."
}

cmd_bot_update() {
  need_root
  [ -f "$DIR/bot.env" ] || die "Бот ещё не установлен: evermore-vpn bot"
  curl -fsSL "https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/bot/bot.py?$(date +%s)" -o /opt/evermore-bot/bot.py.new \
    || die "Не удалось скачать бота"
  python3 -m py_compile /opt/evermore-bot/bot.py.new || die "В новом bot.py ошибка — оставляю старый"
  mv /opt/evermore-bot/bot.py.new /opt/evermore-bot/bot.py
  if [ -f /opt/evermore-happ/server.py ]; then
    # Сервер подписки HAPP обновляется вместе с ботом.
    curl -fsSL "https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/happ/server.py?$(date +%s)" -o /opt/evermore-happ/server.py.new \
      && python3 -m py_compile /opt/evermore-happ/server.py.new \
      && install -m 644 /opt/evermore-happ/server.py.new /opt/evermore-happ/server.py \
      && systemctl restart evermore-happ
    rm -f /opt/evermore-happ/server.py.new
  fi
  systemctl restart evermore-bot
  sleep 2
  systemctl is-active --quiet evermore-bot && echo "Бот обновлён и работает" || die "Бот не запустился: journalctl -u evermore-bot -n 30"
}

cmd_ws() {
  need_root
  [ -f "$DIR/ss.key" ] || die "Сначала: evermore-vpn plain"
  banner
  say "Включаю маскировку под обычный сайт (WebSocket на порту 80)…"
  [ -f "$DIR/vless.uuid" ] || cat /proc/sys/kernel/random/uuid >"$DIR/vless.uuid"
  [ -f "$DIR/ws.path" ] || echo "/$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')" >"$DIR/ws.path"
  echo slim >"$DIR/slim.enabled"
  ss_write_config
  open_ports 80 8080 443
  sleep 2
  show
}

cmd_slim() {
  need_root
  [ -f "$DIR/ss.key" ] || die "Сначала: evermore-vpn plain"
  banner
  say "Оставляю только рабочий канал (Shadowsocks-2022), остальное выключаю…"
  docker rm -f evermore-mtg evermore-hy2 >/dev/null 2>&1 || true
  ss_write_config
  rm -f "$DIR/alt.enabled" "$DIR/plain.enabled"
  echo slim >"$DIR/slim.enabled"
  sleep 2
  cmd_status
  show
}

slim_show() {
  local ip key; ip=$(cat "$DIR/ip")
  key=$(python3 -c 'import urllib.parse,sys;print(urllib.parse.quote(open(sys.argv[1]).read().strip(),safe=""))' "$DIR/ss.key")
  banner
  if [ -f "$DIR/ws.path" ]; then
    local p; p=$(python3 -c 'import urllib.parse,sys;print(urllib.parse.quote(open(sys.argv[1]).read().strip(),safe=""))' "$DIR/ws.path")
    printf '%s%s[ Evermore VPN — для приложения Evermore VPN (маскировка под сайт) ]%s\n' "$B" "$G1" "$R"
    echo "vmess://$(cat "$DIR/vless.uuid")@$ip:80?type=ws&path=$p#Evermore%20VPN"
    echo
    printf '%s%s[ Запасная — для Happ / v2RayTun / Hiddify ]%s\n' "$B" "$G2" "$R"
  else
    printf '%s%s[ Evermore VPN — вставь в Happ / v2RayTun / Hiddify ]%s\n' "$B" "$G1" "$R"
  fi
  echo "ss://2022-blake3-aes-128-gcm:$key@$ip:443#Evermore%20VPN"
  echo
  printf '%sЭта ссылка = доступ. Отозвать у всех: evermore-vpn rotate   ·   показать снова: evermore-vpn show%s\n' "$G3" "$R"
}

# ---------------- commands ----------------
cmd_install() {
  need_root
  local domain="www.microsoft.com" mtg_port=8443 r_port=443 reality=1
  local r_sni="www.microsoft.com"
  while [ $# -gt 0 ]; do
    case "$1" in
      --domain) domain="$2"; shift 2;;
      --mtg-port) mtg_port="$2"; shift 2;;
      --reality-port) r_port="$2"; shift 2;;
      --reality-sni) r_sni="$2"; shift 2;;
      --no-reality) reality=0; shift;;
      *) die "Неизвестный параметр: $1";;
    esac
  done
  [ "$mtg_port" != "$r_port" ] || die "Порты mtg и Reality должны отличаться"
  banner
  mkdir -p "$DIR"; chmod 700 "$DIR"
  curl -fsSL --max-time 30 -o /usr/local/bin/evermore-vpn \
    https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/evermore-vpn.sh \
    && chmod +x /usr/local/bin/evermore-vpn || true
  public_ip >"$DIR/ip"
  install_docker
  tune_net
  if [ "$reality" = 1 ]; then
    say "Поднимаю VPN (VLESS+Reality) на порту $r_port…"
    reality_up "$r_port" "$r_sni"
  fi
  say "Поднимаю прокси для Telegram (FakeTLS) на порту $mtg_port…"
  mtg_up "$domain" "$mtg_port"
  if [ "$reality" = 1 ]; then
    open_ports "$mtg_port" "$r_port"
  else
    open_ports "$mtg_port"
  fi
  sleep 2
  cmd_status
  show
}

cmd_rotate() {
  need_root
  if [ -f "$DIR/slim.enabled" ]; then
    head -c 16 /dev/urandom | base64 >"$DIR/ss.key"
    [ -f "$DIR/vless.uuid" ] && cat /proc/sys/kernel/random/uuid >"$DIR/vless.uuid"
    ss_write_config
    say "Ключ заменён — старая ссылка больше не работает."; show; return
  fi
  [ -f "$DIR/mtg.domain" ] || die "Сначала install"
  say "Меняю секреты — все старые ссылки перестанут работать…"
  mtg_up "$(cat "$DIR/mtg.domain")" "$(cat "$DIR/mtg.port")"
  if [ -f "$DIR/reality.meta" ]; then
    mapfile -t m <"$DIR/reality.meta"
    reality_up "${m[4]}" "${m[3]}"
  fi
  show
}

cmd_status() {
  for c in evermore-mtg evermore-xray evermore-hy2; do
    if docker inspect "$c" >/dev/null 2>&1; then
      st=$(docker inspect -f '{{.State.Status}}' "$c")
      printf '%s● %-14s %s%s\n' "$G1" "$c" "$st" "$R"
    fi
  done
}

cmd_relay() {
  need_root
  local target="${1:-}"; shift || true
  [ -n "$target" ] || die "Укажи IP зарубежного сервера: relay 1.2.3.4 [443 8443]"
  local ports=("$@"); [ ${#ports[@]} -gt 0 ] || ports=(443 8443)
  banner
  say "Ретранслятор: этот сервер → $target (порты ${ports[*]})"
  echo 'net.ipv4.ip_forward=1' >/etc/sysctl.d/98-evermore-relay.conf
  sysctl --system >/dev/null 2>&1 || true
  for p in "${ports[@]}"; do
    iptables -t nat -C PREROUTING -p tcp --dport "$p" -j DNAT --to-destination "$target:$p" 2>/dev/null \
      || iptables -t nat -A PREROUTING -p tcp --dport "$p" -j DNAT --to-destination "$target:$p"
    iptables -t nat -C POSTROUTING -p tcp -d "$target" --dport "$p" -j MASQUERADE 2>/dev/null \
      || iptables -t nat -A POSTROUTING -p tcp -d "$target" --dport "$p" -j MASQUERADE
    open_ports "$p"
  done
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq iptables-persistent >/dev/null 2>&1 || true
  netfilter-persistent save >/dev/null 2>&1 || iptables-save >/etc/iptables/rules.v4 || true
  say "Готово. В ссылках замени IP зарубежного сервера на IP этого: $(public_ip)"
}

cmd_uninstall() {
  need_root
  docker rm -f evermore-mtg evermore-xray >/dev/null 2>&1 || true
  rm -rf "$DIR" /etc/sysctl.d/99-evermore.conf
  say "Удалено."
}

case "${1:-}" in
  install)   shift; cmd_install "$@";;
  show)      show;;
  rotate)    cmd_rotate;;
  alt)       cmd_alt;;
  plain)     cmd_plain;;
  slim)      cmd_slim;;
  ws)        cmd_ws;;
  reload)    cmd_reload;;
  bot)       shift; cmd_bot "$@";;
  bot-update) cmd_bot_update;;
  status)    cmd_status;;
  relay)     shift; cmd_relay "$@";;
  uninstall) cmd_uninstall;;
  *) banner; sed -n '2,25p' "$0";;
esac

