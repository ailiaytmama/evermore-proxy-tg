#!/usr/bin/env bash
# Add one read-only operation to the existing restricted Sweden SSH dispatcher.
set -euo pipefail
umask 077
[[ "$EUID" == 0 && "$(cat /var/lib/evermore-fleet/role)" == main && "$#" == 0 ]]
dispatcher=/usr/local/libexec/evermore-happ-label-dispatch
[[ -f "$dispatcher" && ! -L "$dispatcher" && "$(stat -c %u "$dispatcher")" == 0 ]]
exec 9>/run/lock/evermore-service-diagnostics.lock
flock -n 9
d="$(mktemp -d)"
trap 'rm -f -- "$d/old" "$d/new"; rmdir -- "$d"' EXIT
cat > "$d/old" <<'ORIGINAL'
#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND-}" in
  check) printf '%s\n' HAPP_SSH_OK ;;
  verify-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root verify ;;
  ensure-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root apply ;;
  *) printf '%s\n' 'STOP: command not allowed' >&2; exit 64 ;;
esac
ORIGINAL
cat > "$d/new" <<'DIAGNOSTICS'
#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND-}" in
  check) printf '%s\n' HAPP_SSH_OK ;;
  verify-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root verify ;;
  ensure-sweden-flag) exec /usr/bin/sudo -n /usr/local/libexec/evermore-happ-label-root apply ;;
  evermore-service-health)
    bot=down; happ=down
    if /usr/bin/systemctl is-active --quiet evermore-bot.service; then bot=up; fi
    if /usr/bin/systemctl is-active --quiet evermore-happ.service; then happ=up; fi
    printf 'EVERMORE_HEALTH bot:%s happ:%s\n' "$bot" "$happ"
    ;;
  *) printf '%s\n' 'STOP: command not allowed' >&2; exit 64 ;;
esac
DIAGNOSTICS
if cmp -s "$dispatcher" "$d/new"; then
    echo EVERMORE_DIAGNOSTICS_READY
    exit 0
fi
cmp -s "$dispatcher" "$d/old" || { echo 'STOP: existing dispatcher differs; no change made' >&2; exit 1; }
/bin/sh -n "$d/new"
result="$(/usr/sbin/runuser -u evermore-deploy -- /usr/bin/env SSH_ORIGINAL_COMMAND=evermore-service-health /bin/sh -c "$(cat "$d/new")")"
[[ "$result" =~ ^EVERMORE_HEALTH\ bot:(up|down)\ happ:(up|down)$ ]]
tmp="$(mktemp -- "${dispatcher}.XXXXXX")"
if ! install -o root -g root -m 0755 "$d/new" "$tmp" || ! mv -fT -- "$tmp" "$dispatcher"; then
    rm -f -- "$tmp"
    exit 1
fi
echo EVERMORE_DIAGNOSTICS_READY
