#!/usr/bin/env bash
# Synthetic signing only. No artifact upload, no release publication.
set -euo pipefail
umask 077
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
root="$(cd "$(dirname "$0")/.." && pwd)"
tools="$ANDROID_HOME/build-tools/35.0.0"
mkdir "$work/unsigned" "$work/sign"
cat > "$work/AndroidManifest.xml" <<'XML'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="test.evermore.signing">
<uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/>
<application android:hasCode="false"/>
</manifest>
XML
"$tools/aapt2" link -I "$ANDROID_HOME/platforms/android-35/android.jar" --manifest "$work/AndroidManifest.xml" -o "$work/unsigned/EvermoreVPN-1.999.apk"
cp "$root/scripts/sign-android-release.sh" "$work/sign/"
cp "$root/scripts/revoked-android-signers.txt" "$work/sign/"
# Release must fail with no key.
if env -u EVERMORE_SIGNING_KEY_B64 bash "$work/sign/sign-android-release.sh" "$work/unsigned" "$work/missing"; then
  echo 'Missing-key test unexpectedly succeeded' >&2; exit 1
fi
test ! -e "$work/missing"
export EVERMORE_SIGNING_STORE_PASSWORD="$(openssl rand -hex 24)"
export EVERMORE_SIGNING_KEY_PASSWORD="$EVERMORE_SIGNING_STORE_PASSWORD"
export EVERMORE_SIGNING_ALIAS="fixture"
keytool -genkeypair -storetype PKCS12 -keyalg RSA -keysize 2048 -validity 1 -dname 'CN=Ephemeral CI fixture' -keystore "$work/test.jks" -alias "$EVERMORE_SIGNING_ALIAS" -storepass:env EVERMORE_SIGNING_STORE_PASSWORD -keypass:env EVERMORE_SIGNING_KEY_PASSWORD >/dev/null 2>&1
export EVERMORE_SIGNING_KEY_B64="$(base64 -w0 "$work/test.jks")"
keytool -exportcert -keystore "$work/test.jks" -alias "$EVERMORE_SIGNING_ALIAS" -storepass:env EVERMORE_SIGNING_STORE_PASSWORD > "$work/test.der"
fingerprint="$(sha256sum "$work/test.der" | cut -d' ' -f1)"
export EVERMORE_SIGNING_CERT_SHA256="$(printf '%064d' 0)"
if bash "$work/sign/sign-android-release.sh" "$work/unsigned" "$work/wrong-pin"; then echo 'Wrong pin test unexpectedly succeeded' >&2; exit 1; fi
test ! -e "$work/wrong-pin"
export EVERMORE_SIGNING_CERT_SHA256="$fingerprint"
printf '# empty test denylist\n' > "$work/sign/revoked-android-signers.txt"
if bash "$work/sign/sign-android-release.sh" "$work/unsigned" "$work/missing-list"; then echo 'Missing denylist test unexpectedly succeeded' >&2; exit 1; fi
test ! -e "$work/missing-list"
cp "$root/scripts/revoked-android-signers.txt" "$work/sign/"
printf '%s\n' "$fingerprint" >> "$work/sign/revoked-android-signers.txt"
if bash "$work/sign/sign-android-release.sh" "$work/unsigned" "$work/revoked"; then echo 'Revoked pin test unexpectedly succeeded' >&2; exit 1; fi
test ! -e "$work/revoked"
cp "$root/scripts/revoked-android-signers.txt" "$work/sign/"
bash "$work/sign/sign-android-release.sh" "$work/unsigned" "$work/signed"
(cd "$work/signed" && sha256sum -c SHA256SUMS)
if bash "$work/sign/sign-android-release.sh" "$work/signed" "$work/resigned"; then echo 'Pre-signed APK test unexpectedly succeeded' >&2; exit 1; fi
test ! -e "$work/resigned"
unset EVERMORE_SIGNING_KEY_B64 EVERMORE_SIGNING_STORE_PASSWORD EVERMORE_SIGNING_KEY_PASSWORD
echo '6 signing tests passed (missing key, wrong pin, missing denylist, revoked pin, valid signer and digest, pre-signed input rejection)'
