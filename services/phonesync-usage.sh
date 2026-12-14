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

scripts_dir=$(dirname "$(realpath "$0")")/..
phone_config="$HOME/.config/sanand-scripts/phone-ssh.json"
battery_log="$HOME/.local/state/sanand-scripts/phone-battery.jsonl"

phone_host() {
  jq -er '.host | select(type == "string" and test("^[a-zA-Z0-9][a-zA-Z0-9_.@-]*$"))' "$phone_config"
}

battery_sample() {
  local stage="$1" host="$2" data row
  data=$(timeout 20 ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=5 "$host" termux-battery-status) || return 1
  row=$(jq -ec --arg time "$(date --iso-8601=seconds)" --arg stage "$stage" '
    select(.percentage | type == "number") |
    {time:$time,stage:$stage,percentage,charge_counter,voltage,current_average,temperature,plugged,status,cycle}
  ' <<< "$data") || return 1
  install -d -m 700 "$(dirname "$battery_log")" || return 1
  (umask 077; printf '%s\n' "$row" >> "$battery_log")
}

wireless_sync() {
  local host status=0 result
  if [[ ! -r "$phone_config" ]]; then
    log 'idle: no USB phone and no configured SSH transport'
    return 0
  fi
  host=$(phone_host) || { log 'invalid phone SSH binding'; return 1; }
  if ! timeout 10 ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=5 "$host" true; then
    log 'idle wireless: phone unreachable or host not trusted'
    return 0
  fi
  battery_sample before-sync "$host" || log 'battery sample unavailable before sync'
  log 'start wireless inventory and app-export archive'
  "${PHONESYNC_UV:-uv}" run --script "$scripts_dir/phonesync" --transport ssh --files inventory >/dev/null
  result=$?
  log "wireless archive exit=$result"
  if ((result != 0 && result != 2)); then status=$result; fi
  # Partial archive results are reported in the manifest; still collect music events.
  if ! "${PHONESYNC_UV:-uv}" run --script "$scripts_dir/phonemusic" events --transport ssh; then
    log 'failed wireless music-event archive'
    status=1
  fi
  battery_sample after-sync "$host" || log 'battery sample unavailable after sync'
  return "$status"
}

if [[ "${1:-}" == --battery-report ]]; then
  "${PHONESYNC_UV:-uv}" run --no-project python - "$battery_log" <<'PYTHON'
import json, sys
from datetime import datetime
from pathlib import Path

path = Path(sys.argv[1])
if not path.exists():
    print("No battery samples yet")
    raise SystemExit(0)
rows = sorted((json.loads(line) for line in path.read_text().splitlines()), key=lambda r: r["time"])
print("start\tend\tinterval\tminutes\tdrain_mAh\taverage_mA")
for a, b in zip(rows, rows[1:]):
    if not (a["plugged"] == b["plugged"] == "UNPLUGGED" and a["cycle"] == b["cycle"]):
        continue
    minutes = (datetime.fromisoformat(b["time"]) - datetime.fromisoformat(a["time"])).total_seconds() / 60
    if minutes <= 0 or not all(isinstance(r.get("charge_counter"), (int, float)) for r in (a, b)):
        continue
    drain = (a["charge_counter"] - b["charge_counter"]) / 1000
    kind = "sync" if a["stage"] == "before-sync" and b["stage"] == "after-sync" else "between-samples"
    # An unchanged or increasing gauge cannot establish zero/negative drain.
    values = f"{drain:.2f}\t{drain * 60 / minutes:.1f}" if drain > 0 else "unresolved\tunresolved"
    print(f"{a['time']}\t{b['time']}\t{kind}\t{minutes:.2f}\t{values}")
PYTHON
  exit $?
fi

if [[ "${1:-}" == --battery-only ]]; then
  host=$(phone_host) || exit 1
  battery_sample "${2:-manual}" "$host"
  exit $?
fi

if [[ -z "${ANDROID_SERIAL:-}" ]]; then
  wireless_sync
  exit $?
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
    wireless_sync
    exit $?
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
"${PHONESYNC_UV:-uv}" run --script "$scripts_dir/phonesync" --transport adb --sources app_usage --files none >/dev/null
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
