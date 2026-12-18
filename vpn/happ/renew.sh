#!/bin/bash
set -Eeuo pipefail
cd /opt/evermore-happ
ip=$(cat /etc/evermore/ip)
le=/var/lib/evermore-happ/le
cert="$le/live/evermore-ip/fullchain.pem"
nat=(-m addrtype --dst-type LOCAL -p tcp --dport 80 -m comment --comment evermore-acme -j REDIRECT --to-ports 18089)
input=(-p tcp --dport 18089 -m conntrack --ctorigdstport 80 -m comment --comment evermore-acme -j ACCEPT)
cleanup() {
  iptables -w 5 -t nat -D PREROUTING "${nat[@]}" 2>/dev/null || true
  iptables -w 5 -D INPUT "${input[@]}" 2>/dev/null || true
  for c in evermore-acme-proxy evermore-acme-client; do
    if [[ $(docker inspect -f '{{index .Config.Labels "evermore.owner"}}' "$c" 2>/dev/null || :) == happ ]]; then
      docker rm -f "$c" >/dev/null 2>&1 || true
    fi
  done
}
if [[ ${1:-} == clean ]]; then cleanup; exit; fi
publish_cert() {
  install -m 600 "$le/live/evermore-ip/privkey.pem" "$le/server.key"
  install -m 644 "$cert" "$le/server.pem"
}
if [[ -f $cert ]] && openssl x509 -in "$cert" -checkend 172800 -noout && openssl verify -verify_ip "$ip" -untrusted "$cert" "$cert" >/dev/null; then
  publish_cert
  exit 0
fi
[[ -z $(ss -H -ltn 'sport = :18089') ]] || { echo 'Порт 18089 занят'; exit 1; }
install -d -m 700 "$le"
root=/var/lib/evermore-happ/challenge
install -d -m 755 "$root/.well-known/acme-challenge"
echo test > "$root/.well-known/acme-challenge/probe"
chmod 644 "$root/.well-known/acme-challenge/probe"
trap cleanup EXIT
docker run --rm -d --network host --name evermore-acme-proxy --label evermore.owner=happ \
  -v "$root:/challenge:ro" -v "$PWD/proxy.conf:/etc/nginx/nginx.conf:ro" nginx:alpine >/dev/null
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 --max-time 3 http://127.0.0.1:18089/.well-known/acme-challenge/probe | grep -qx test
iptables -w 5 -I INPUT 1 "${input[@]}"
iptables -w 5 -t nat -I PREROUTING 1 "${nat[@]}"
docker run --rm --name evermore-acme-client --label evermore.owner=happ \
  -v "$le:/etc/letsencrypt" -v "$root:/challenge" certbot/certbot:latest certonly \
  --non-interactive --agree-tos --register-unsafely-without-email --cert-name evermore-ip \
  --preferred-profile shortlived --webroot -w /challenge --ip-address "$ip" --force-renewal
cleanup
trap - EXIT
openssl verify -verify_ip "$ip" -untrusted "$cert" "$cert"
publish_cert
systemctl try-restart evermore-happ.service
