# Shared NetworkManager checks for daily-activities and sync-plutonium.
network_state() {
  local mode=$1 devices device type state metered result=unknown
  devices="$(LC_ALL=C nmcli -w 5 -t -f DEVICE,TYPE,STATE device status)" || return 1
  while IFS=: read -r device type state; do
    [[ "$state" == connected* ]] || continue
    if [[ "$mode" == link && "$state" == connected ]]; then
      printf '%s\n' connected
      return
    fi
    [[ "$mode" == unmetered && ( "$type" == wifi || "$type" == ethernet ) ]] || continue
    metered="$(LC_ALL=C nmcli -w 5 -g GENERAL.METERED device show "$device")" || continue
    case "$metered" in
      yes*) result=metered; break ;;
      no*) result=unmetered ;;
    esac
  done <<< "$devices"
  printf '%s\n' "$result"
}

# Keep one retry budget per invocation. Later jobs still probe current state.
network_retry_delay=1
wait_for_network() {
  local mode=$1 logger=$2 reason
  if ! command -v nmcli >/dev/null; then
    network_status=nmcli-unavailable
    return 1
  fi
  if [[ "$mode" == link ]]; then
    reason=no-connected-network
  else
    reason=network-metering-unknown
  fi
  while :; do
    network_status="$(network_state "$mode" 2>/dev/null)" || network_status=unknown
    case "$network_status" in
      connected|unmetered) return 0 ;;
      metered) return 1 ;;
    esac
    ((network_retry_delay <= 512)) || return 1
    "$logger" "WAIT reason=$reason retry_in=${network_retry_delay}s"
    sleep "$network_retry_delay" || return 1
    network_retry_delay=$((network_retry_delay * 2))
  done
}
