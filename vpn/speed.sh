#!/usr/bin/env bash
# Проверка и ускорение VPN-сервера: включает BBR на сервере и в работающих контейнерах.
#   curl -fsSL https://raw.githubusercontent.com/ailiaytmama/evermore-proxy-tg/main/vpn/speed.sh | bash
#   ... | bash -s check   — только проверить, ничего не менять
#   ... | bash -s undo    — вернуть как было
# Запускать на каждом сервере (Швеция, Германия, Нидерланды). Xray не перезапускается, связь не рвётся.
#
#   ... | bash -s watch  — 45 секунд наблюдения за Xray и WG без изменения настроек
# BBR влияет на новые TCP-соединения. Скорость зависит от сети, маршрута и протокола.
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
channel() {
  local data
  data=$(curl --disable --fail --silent --max-time 15 -o /dev/null \
    -w '%{http_code} %{size_download} %{speed_download}' \
    'https://speed.cloudflare.com/__down?bytes=60000000' </dev/null) || {
      echo 'замер не завершён'; return
    }
  LC_ALL=C awk '$1==200 && $2==60000000 && $3>0 {printf "%.1f Мбит/с\n",$3*8/1e6;exit} {print "нет полного ответа"}' <<<"$data"
}

# Только текущие счётчики ядра. Не читаем ключи, настройки Xray и содержимое пакетов.
sample_routes() {
  python3 -I - "$1" <<'PY'
import re,statistics,subprocess,sys,time
from pathlib import Path
from collections import Counter,defaultdict

def run(*args):
    return subprocess.check_output(args,stderr=subprocess.DEVNULL,text=True,timeout=4).strip()

def pid(name):
    try:
        n=int(run("docker","inspect","-f","{{.State.Pid}}",name))
        return n if n>1 else None
    except (OSError,ValueError,subprocess.SubprocessError):
        return None

def udp(n):
    if not n:return None
    rows=[r.split()[1:] for r in Path(f"/proc/{n}/net/snmp").read_text().splitlines() if r.startswith("Udp:")]
    keys,values=rows
    d=dict(zip(keys,map(int,values)))
    return [d[k] for k in ("InDatagrams","OutDatagrams","RcvbufErrors","SndbufErrors")]

def passive(n):
    for line in Path(f"/proc/{n}/net/snmp").read_text().splitlines():
        if line.startswith("Tcp:"):
            cols=line.split()
            if "PassiveOpens" in cols:index=cols.index("PassiveOpens")
            else:return int(cols[index])
    raise ValueError()

def sockets(n):
    s=run("nsenter","-t",str(n),"-n","ss","-HntieO","state","established","( sport = :8080 or sport = :18443 )")
    data={}
    for line in s.splitlines():
        local=line.split()[2]
        port=int(local.rsplit(":",1)[1])
        fields=dict(re.findall(r"\b(sk|ino|bytes_sent|bytes_received|bytes_retrans|rtt):([\da-fA-F.]+)",line))
        cookie=fields.get("sk") or fields.get("ino")
        if not cookie or cookie=="0":continue
        counts=tuple(int(fields.get(k,"0")) for k in ("bytes_received","bytes_sent","bytes_retrans"))
        data[port,cookie]=(counts,float(fields.get("rtt","0")))
    return data

def watch():
    duration=int(sys.argv[1])
    service="evermore-xray"
    n=pid(service)
    if not n:service="evermore-region"; n=pid(service)
    if not n:
        print("Контейнер Xray не найден");return 1
    wg_name="evermore-de-wg-managed"
    wg=pid(wg_name)
    before=udp(wg)
    opened=passive(n)
    previous=sockets(n)
    totals=defaultdict(Counter)
    samples=defaultdict(list)
    active=defaultdict(set)
    print(f"СТАРТ · {duration} с · учитывается трафик всех клиентов этого узла",flush=True)
    start=time.monotonic()
    while time.monotonic()-start<duration:
        time.sleep(0.25)
        current=sockets(n)
        for key,(counts,rtt) in current.items():
            port,ident=key
            base=previous.get(key,((0,0,0),0))[0]
            diffs=[max(0,a-b) for a,b in zip(counts,base)]
            if not any(diffs):continue
            active[port].add(ident)
            totals[port].update(dict(zip(("rx","tx","repeat"),diffs)))
            if rtt>0:samples[port].append(rtt)
        previous=current
    if n!=pid(service) or wg!=pid(wg_name):
        print("Контейнер изменился, повтори замер");return 1
    print("Новые пассивные открытия TCP во всём контейнере:",passive(n)-opened)
    for i,port in enumerate((8080,18443),1):
        a=totals[port]
        rtt=f"{statistics.median(samples[port]):.1f} мс" if samples[port] else "—"
        pct=f"{100*a['repeat']/a['tx']:.2f}%" if a["tx"]>=200000 else "мало данных"
        print(f"#{i} · {port} · сокетов с трафиком {len(active[port])} · вход/выход {a['rx']}/{a['tx']} Б · медиана RTT {rtt} · доля повторных байт {pct}")
    if before:
        print("#3 · UDP всего в контейнере WG · вход/выход/ошибки буферов приёма и отправки:",*[a-b for a,b in zip(udp(wg),before)])
    print("Короткие сеансы между отсчётами могут не попасть в замер. Это не тест скорости телефона.")
    return 0

try:sys.exit(watch())
except (OSError,IndexError,KeyError,ValueError,subprocess.SubprocessError):
    sys.exit("Не удалось прочитать счётчики. Проверьте Docker, nsenter и ss.")
PY
}

main() {
  [ "$(id -u)" = 0 ] || { echo 'Запустите от root'; exit 1; }
  case "${1:-}" in
    watch) sample_routes 45; exit $? ;;
    check|undo|apply|"") ;;
    *) echo "Режимы: check, watch, apply, undo"; exit 2 ;;
  esac
  if [ "${1:-}" = undo ]; then
    [ -f "$CONF" ] || { echo 'Этот скрипт здесь ничего не менял'; exit 0; }
    old=$(sed -n 's/^# было: //p' "$CONF"); rm -f "$CONF"; apply "${old:-cubic}"; echo "Возвращено: $(state)"; exit 0
  fi
  echo "Сервер:          $(hostname), нагрузка $(cut -d' ' -f1 /proc/loadavg) на $(nproc) ядр."
  echo "Загрузка с Cloudflare на VPS: $(channel)"
  echo "Алгоритм сейчас: $(state)"
  if [ "${1:-}" = check ]; then sample_routes 5; exit $?; fi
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
