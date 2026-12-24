#!/usr/bin/env bash
# Создаёт новый ключ подписи Android на компьютере владельца. Ничего никуда не отправляет.
#   bash make-android-key.sh          — ключ для Evermore VPN
#   bash make-android-key.sh proxy    — отдельный ключ для Evermore Proxy TG
# Нужен только openssl: в Windows он есть в Git Bash (git-scm.com).
set -euo pipefail
umask 077
app="${1:-vpn}"
case "$app" in vpn|proxy) ;; *) echo 'Укажите vpn или proxy' >&2; exit 1 ;; esac
command -v openssl >/dev/null || { echo 'Не найден openssl' >&2; exit 1; }
dir="${EVERMORE_KEYS:-$HOME/evermore-keys}/$app"
[[ ! -e "$dir" ]] || { echo "Ключ уже есть: $dir. Второй раз не создаю: приложения с другим ключом не обновляются." >&2; exit 1; }
mkdir -p "$dir"
# Git Bash иначе превращает /CN=... в путь Windows.
export MSYS_NO_PATHCONV=1
cd "$dir"
trap 'rm -f key.pem cert.pem cert.der' EXIT
export EVM_PASS; EVM_PASS="$(openssl rand -hex 24)"
openssl req -x509 -newkey rsa:4096 -sha256 -nodes -days 10950 -subj "/CN=Evermore $app" -keyout key.pem -out cert.pem 2>/dev/null
openssl pkcs12 -export -name evermore -inkey key.pem -in cert.pem -out keystore.p12 -passout env:EVM_PASS
openssl x509 -in cert.pem -outform DER -out cert.der
sha="$(openssl dgst -sha256 -r cert.der | cut -c1-64)"
openssl base64 -A -in keystore.p12 -out 1-ANDROID_KEYSTORE_B64.txt
printf '%s' "$EVM_PASS" > 2-ANDROID_STORE_PASSWORD.txt
printf '%s' "$EVM_PASS" > 3-ANDROID_KEY_PASSWORD.txt
printf 'evermore' > 4-ANDROID_KEY_ALIAS.txt
printf '%s' "$sha" > 5-ANDROID_CERT_SHA256.txt
cat <<TEXT

Готово. Папка: $dir

GitHub → Settings → Environments → android-$app-production
  Secrets (содержимое файлов 1, 2, 3):
    ANDROID_KEYSTORE_B64, ANDROID_STORE_PASSWORD, ANDROID_KEY_PASSWORD
  Variables (файлы 4, 5):
    ANDROID_KEY_ALIAS      evermore
    ANDROID_CERT_SHA256    $sha

Сохраните копию всей папки на флешке. Потеряете ключ — приложение больше нельзя будет обновить.
Файлы 1, 2, 3 и keystore.p12 никому не отправляйте, даже в чат.
TEXT
