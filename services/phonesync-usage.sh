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

adb_state() {
  local devices
  devices="$(timeout 10 adb devices)" || return 1
  awk -v serial="$ANDROID_SERIAL" '$1 == serial { print $2; exit }' <<< "$devices"
}

if [[ -z "${ANDROID_SERIAL:-}" ]]; then
  log 'skip app-usage: ANDROID_SERIAL is unset. Configure it in ~/.config/sanand-scripts/phonesync.env.'
  exit 0
fi

state="$(adb_state)" || state=probe-failed
if [[ "$state" != device ]]; then
  if usb_attached; then
    # udev can start this unit before adbd has finished enumerating the USB device.
    if timeout 15 adb -s "$ANDROID_SERIAL" wait-for-usb-device >/dev/null 2>&1; then
      state=device
    else
      state="$(adb_state)" || state=probe-failed
    fi
  elif [[ -z "$state" ]]; then
    log 'idle app-usage: configured phone is not visible over USB. No action while unplugged. If connected, check the data cable, USB debugging, and ANDROID_SERIAL.'
    exit 0
  fi
fi

case "$state" in
  device) ;;
  unauthorized)
    log 'skip app-usage: ADB authorization required. Unlock the phone and approve the USB debugging prompt.'
    exit 0 ;;
  offline)
    log 'skip app-usage: ADB reports the phone is offline. Unlock it, reconnect USB, and check adb devices.'
    exit 0 ;;
  no)
    log 'skip app-usage: ADB reports insufficient USB permissions. Check the Linux ADB udev rules and reconnect the phone.'
    exit 0 ;;
  probe-failed)
    log 'skip app-usage: ADB device check failed. Run adb devices to diagnose it, then reconnect the phone.'
    exit 0 ;;
  *)
    log 'skip app-usage: the configured phone was visible over USB but ADB did not become ready. Check that USB debugging is enabled, reconnect the phone, and run adb devices.'
    exit 0 ;;
esac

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
