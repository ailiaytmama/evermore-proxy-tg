#!/usr/bin/env bash
# Sign only prebuilt unsigned APKs. Run in protected CI signing environment.
set -euo pipefail
umask 077
: "${EVERMORE_SIGNING_KEY_B64:?Missing owner keystore}"
: "${EVERMORE_SIGNING_STORE_PASSWORD:?Missing store password}"
: "${EVERMORE_SIGNING_KEY_PASSWORD:?Missing key password}"
: "${EVERMORE_SIGNING_ALIAS:?Missing key alias}"
: "${EVERMORE_SIGNING_CERT_SHA256:?Missing pinned signer fingerprint}"
expected="${EVERMORE_SIGNING_CERT_SHA256,,}"
[[ "$expected" =~ ^[0-9a-f]{64}$ ]] || { echo 'Invalid signer SHA-256 pin' >&2; exit 1; }
input="$1"; output="$2"
[[ -d "$input" && ! -e "$output" ]]
tools="${ANDROID_HOME:?}/build-tools/35.0.0"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
printf '%s' "$EVERMORE_SIGNING_KEY_B64" | base64 --decode > "$work/owner.jks"
unset EVERMORE_SIGNING_KEY_B64
# Never print secret values or pass passwords as literal command arguments.
keytool -exportcert -keystore "$work/owner.jks" -alias "$EVERMORE_SIGNING_ALIAS" \
  -storepass:env EVERMORE_SIGNING_STORE_PASSWORD > "$work/owner.der"
actual="$(sha256sum "$work/owner.der" | cut -d' ' -f1)"
[[ "$actual" == "$expected" ]] || { echo 'Owner certificate fingerprint mismatch' >&2; exit 1; }
# Deny certificates known to belong to the compromised releases.
revoked="$(dirname "$0")/revoked-android-signers.txt"
# Missing/empty denylist is an unsafe release configuration.
grep -Eq '^[0-9a-f]{64}
  echo 'Compromised Android signing identity rejected' >&2; exit 1
fi
shopt -s nullglob
apks=("$input"/*.apk)
(( ${#apks[@]} >= 1 && ${#apks[@]} <= 2 ))
mkdir "$work/staged"
for apk in "${apks[@]}"; do
  [[ -f "$apk" && ! -L "$apk" ]]
  name="${apk##*/}"
  [[ "$name" =~ ^Evermore(ProxyTG-[0-9]+-(universal|arm64)|VPN-1\.[0-9]+)\.apk$ ]]
  if "$tools/apksigner" verify "$apk" >/dev/null 2>&1; then
    echo 'Refusing pre-signed input APK' >&2; exit 1
  fi
  "$tools/zipalign" -f -P 16 4 "$apk" "$work/aligned.apk"
  "$tools/apksigner" sign --ks "$work/owner.jks" --ks-key-alias "$EVERMORE_SIGNING_ALIAS" \
    --ks-pass env:EVERMORE_SIGNING_STORE_PASSWORD --key-pass env:EVERMORE_SIGNING_KEY_PASSWORD \
    --out "$work/staged/$name" "$work/aligned.apk"
  report="$("$tools/apksigner" verify --print-certs "$work/staged/$name")"
  [[ "$(grep -c '^Signer #[0-9][0-9]* certificate SHA-256 digest:' <<< "$report")" == 1 ]]
  grep -Fxiq -- "Signer #1 certificate SHA-256 digest: $expected" <<< "$report"
  "$tools/zipalign" -c -P 16 4 "$work/staged/$name"
  rm -f -- "$work/aligned.apk" "$work/staged/$name.idsig"
done
if [[ -f "$input/evermore-server-linux-x64" && ! -L "$input/evermore-server-linux-x64" ]]; then
  cp -- "$input/evermore-server-linux-x64" "$work/staged/"
fi
(cd "$work/staged" && sha256sum -- * > SHA256SUMS)
mv "$work/staged" "$output"
echo 'Verified release signing with pinned new certificate'
 "$revoked" || { echo 'Missing revoked signer fingerprint' >&2; exit 1; }
if grep -Fxiq -- "$actual" "$revoked"; then
  echo 'Compromised Android signing identity rejected' >&2; exit 1
fi
shopt -s nullglob
apks=("$input"/*.apk)
(( ${#apks[@]} >= 1 && ${#apks[@]} <= 2 ))
mkdir "$work/staged"
for apk in "${apks[@]}"; do
  [[ -f "$apk" && ! -L "$apk" ]]
  name="${apk##*/}"
  [[ "$name" =~ ^Evermore(ProxyTG-[0-9]+-(universal|arm64)|VPN-1\.[0-9]+)\.apk$ ]]
  if "$tools/apksigner" verify "$apk" >/dev/null 2>&1; then
    echo 'Refusing pre-signed input APK' >&2; exit 1
  fi
  "$tools/zipalign" -f -P 16 4 "$apk" "$work/aligned.apk"
  "$tools/apksigner" sign --ks "$work/owner.jks" --ks-key-alias "$EVERMORE_SIGNING_ALIAS" \
    --ks-pass env:EVERMORE_SIGNING_STORE_PASSWORD --key-pass env:EVERMORE_SIGNING_KEY_PASSWORD \
    --out "$work/staged/$name" "$work/aligned.apk"
  report="$("$tools/apksigner" verify --print-certs "$work/staged/$name")"
  [[ "$(grep -c '^Signer #[0-9][0-9]* certificate SHA-256 digest:' <<< "$report")" == 1 ]]
  grep -Fxiq -- "Signer #1 certificate SHA-256 digest: $expected" <<< "$report"
  "$tools/zipalign" -c -P 16 4 "$work/staged/$name"
  rm -f -- "$work/aligned.apk" "$work/staged/$name.idsig"
done
if [[ -f "$input/evermore-server-linux-x64" && ! -L "$input/evermore-server-linux-x64" ]]; then
  cp -- "$input/evermore-server-linux-x64" "$work/staged/"
fi
(cd "$work/staged" && sha256sum -- * > SHA256SUMS)
mv "$work/staged" "$output"
echo 'Verified release signing with pinned new certificate'
