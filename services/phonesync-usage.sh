#!/usr/bin/env bash
# The phonesync archive writer lock also excludes overlapping manual runs.
set -uo pipefail
log() { printf '%s phonesync-usage: %s\n' "$(date --iso-8601=seconds)" "$*" >&2; }

usb_attached() {
  local attribute
  for attribute in /sys/bus/usb/devices/*/serial; do
    [[ -r "$attribute" ]] && grep -Fxq -- "$ANDROID_SERIAL" "$attribute" 2>/dev/null && return 0
  done
  return 1
}

if [[ -z "${ANDROID_SERIAL:-}" ]]; then
  log 'skip app-usage: configure ANDROID_SERIAL in ~/.config/sanand-scripts/phonesync.env'
  exit 0
fi
if ! state="$(timeout 10 adb -s "$ANDROID_SERIAL" get-state 2>/dev/null)" || [[ "$state" != device ]]; then
  # udev can start this unit before adbd has finished enumerating the USB device.
  if ! usb_attached || ! timeout 15 adb -s "$ANDROID_SERIAL" wait-for-usb-device >/dev/null 2>&1; then
    log 'skip app-usage: phone unavailable or unauthorized'
    exit 0
  fi
fi

log 'start app-usage'
scripts_dir=$(dirname "$(realpath "$0")")/..
"${PHONESYNC_UV:-uv}" run --script "$scripts_dir/phonesync" --sources app_usage --files none >/dev/null
status=$?
if ((status == 0)); then
  log 'ok app-usage'
  # Music events use a separate one-way archive; never sync audio in this timer.
  if ! "${PHONESYNC_UV:-uv}" run --script "$scripts_dir/phonemusic" events --serial "$ANDROID_SERIAL"; then
    log 'failed music-event archive'
    status=1
  fi
else
  log "failed app-usage exit=$status"
fi
exit "$status"
