#!/usr/bin/env bash
# Проверка и ускорение VPN-сервера: включает BBR на сервере и в работающих контейнерах.
#   curl -fsSL https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/speed.sh | bash
#   ... | bash -s check   — только проверить, ничего не менять
#   ... | bash -s undo    — вернуть как было
# Запускать на каждом сервере (Швеция, Германия, Нидерланды). Xray не перезапускается, связь не рвётся.
#
# Зачем: обычный алгоритм Linux (cubic) при потере 0,3–1% пакетов, типичной для мобильной сети,
# роняет соединение до 2–6 Мбит/с. BBR на тех же потерях держит полную скорость канала.
set -uo pipefail
CONF=/etc/sysctl.d/99-evermore-speed.conf
CC=net.ipv4.tcp_congestion_control

pids() { # процессы контейнеров: у каждого своя сеть и своя настройка
  command -v docker >/dev/null || return 0
  docker ps -q </dev/null 2>/dev/null | while read -r id; do docker inspect -f '{{.State.Pid}}' "$id" </dev/null; done
}
apply() { # $1 — алгоритм: на сервере и внутри контейнеров, действует на новые соединения
  sysctl -qw "$CC=$1" || return 1
  local p; for p in $(pids); do nsenter -t "$p" -n sysctl -qw "$CC=$1" </dev/null || return 1; done
}
state() {
  local p out; out="сервер $(sysctl -n $CC)"
  for p in $(pids); do out="$out, контейнер $(nsenter -t "$p" -n sysctl -n $CC </dev/null)"; done
  echo "$out"
}
losses() { # повторные отправки клиентам по открытым соединениям
  local p
  { ss -Htin state established 2>/dev/null; for p in $(pids); do nsenter -t "$p" -n ss -Htin state established </dev/null 2>/dev/null; done; } | awk '
    { s=r=t=0; for(i=1;i<=NF;i++){ if($i~/^bytes_sent:/){split($i,a,":");s=a[2]} if($i~/^bytes_retrans:/){split($i,a,":");r=a[2]} if($i~/^rtt:/){split($i,a,/[:\/]/);t=a[2]} }
      if(s>200000 && t>8){n++;S+=s;R+=r;T+=t} }
    END{ if(n) printf "%.2f%% (соединений %d, средняя задержка %d мс)\n",100*R/S,n,T/n; else print "мало данных: запустите загрузку через VPN и повторите проверку" }'
}

main() {
  [ "$(id -u)" = 0 ] || { echo 'Запустите от root'; exit 1; }
  if [ "${1:-}" = undo ]; then
    [ -f "$CONF" ] || { echo 'Этот скрипт здесь ничего не менял'; exit 0; }
    old=$(sed -n 's/^# было: //p' "$CONF"); rm -f "$CONF"; apply "${old:-cubic}"; echo "Возвращено: $(state)"; exit 0
  fi
  echo "Сервер:          $(hostname), нагрузка $(cut -d' ' -f1 /proc/loadavg) на $(nproc) ядр."
  echo "Канал сервера:   $(curl -s -m 12 -o /dev/null -w '%{speed_download}' 'https://speed.cloudflare.com/__down?bytes=60000000' </dev/null | awk '{ if($1>0) printf "%d Мбит/с\n",$1*8/1e6; else print "измерить не удалось" }')"
  echo "Потери к людям:  $(losses)"
  echo "Алгоритм сейчас: $(state)"
  [ "${1:-}" = check ] && exit 0
  modprobe tcp_bbr 2>/dev/null
  grep -qw bbr /proc/sys/net/ipv4/tcp_available_congestion_control || { echo 'ОШИБКА: в ядре этого сервера нет BBR, ничего не менял'; exit 1; }
  if [ ! -f "$CONF" ]; then
    printf '# Создано vpn/speed.sh\n# было: %s\n%s=bbr\n' "$(sysctl -n $CC)" "$CC" >"$CONF"
    echo tcp_bbr >/etc/modules-load.d/evermore-bbr.conf
  fi
  apply bbr || { echo 'ОШИБКА: не удалось включить BBR'; exit 1; }
  echo "Стало:           $(state)"
  echo 'Готово. Переподключите VPN: BBR действует на новые соединения.'
}
main "$@"
