# Sourced only after a failed automatic probe. Keep the candidate locked for
# the rest of the poll. Never run network setup or change another modem.
_rescan_allowed() {
	[ -n "$_SN_DEVICE_GEN" ] && [ "$(modem_generation "$_POLL_AM")" = "$_SN_DEVICE_GEN" ] &&
		[ "$(uci -q get '5gmodem.@5gmodem[0].auto_port')" = 1 ] &&
		[ "$(uci -q get "5gmodem.$_hl_sec.no_at")" != 1 ] &&
		[ "$(uci -q get "5gmodem.$_hl_sec.path")" = "$_POLL_AM" ] || return 1
	local net proto
	net=$(uci -q get "5gmodem.$_hl_sec.network")
	proto=$(uci -q get "network.$net.proto")
	case "$proto" in dhcp|dhcpv6|static|qmi|qmiraw|mbim|'') ;; *) return 1 ;; esac
	! mm_owns_path "$_POLL_AM"
}

_rescan_save() (
	local old active
	exec 6>/tmp/5gmodem/ucitx.lock
	flock -n 6 && _rescan_allowed || exit 1
	old=$(uci -q get "5gmodem.$_hl_sec.at_port")
	[ -z "$old" ] || [ "$old" = "$1" ] || [ "$old" = "$2" ] || exit 1
	[ "$(tty_usbpath "$2")" = "$_POLL_AM" ] || exit 1
	uci -q set "5gmodem.$_hl_sec.at_port=$2" || exit 1
	active=$(uci -q get '5gmodem.@5gmodem[0].active_modem')
	if [ "$active" = "$_POLL_AM" ]; then
		uci -q set "5gmodem.@5gmodem[0].at_port=$2"
		uci -q set "5gmodem.@5gmodem[0].device=$2"
	fi
	uci -q commit 5gmodem || exit 1
	echo "$2" > "/tmp/5gmodem/atport_$_MKEY"
	rm -f "$PORTOK" "/tmp/5gmodem/atport_$_MKEY.neg"
)

rescan_at() {
	local old="$1" reason="$2" mark="/tmp/5gmodem/rescan_$_MKEY" now last gen previous candidate skip attempts=0
	case "$old" in /dev/ttyUSB*|/dev/ttyACM*) ;; *) return 1 ;; esac
	[ -n "$_own_ttys" ] && _rescan_allowed || return 1
	now=$(uptime_s)
	if read -r gen previous last 2>/dev/null < "$mark" && [ "$gen:$previous" = "$_SN_DEVICE_GEN:$old" ]; then
		case "$last" in ''|*[!0-9]*) return 1 ;; esac
		[ $((now - last)) -ge 15 ] || return 1
	elif [ "$reason" != blocked ]; then
		# A single timeout during registration is not a reason to switch.
		echo "$_SN_DEVICE_GEN $old $now" > "$mark"
		return 1
	fi
	echo "$_SN_DEVICE_GEN $old $now" > "$mark"
	skip=$(dial_port_for_path "$_POLL_AM")
	for candidate in $(profile_at_candidates "$_POLL_AM" $_own_ttys); do
		case "$candidate" in /dev/ttyUSB*|/dev/ttyACM*) ;; *) continue ;; esac
		[ "$candidate" != "$old" ] && [ "$candidate" != "$skip" ] &&
			[ "$(tty_usbpath "$candidate")" = "$_POLL_AM" ] || continue
		tty_poll_unsafe "$candidate" && continue
		at_dialer_busy "$candidate" && continue
		at_long_busy "$candidate" && continue
		at_lock "$candidate" nowait || continue
		if _rescan_allowed && "$RES/atprobe.sh" "$candidate" model &&
			_rescan_save "$old" "$candidate"; then
			DEVICE=$candidate
			logger -t 5gmodem "AT port for $_POLL_AM changed from $old to $candidate"
			return 0
		fi
		at_unlock
		attempts=$((attempts + 1))
		[ "$attempts" -lt 3 ] || break
	done
	return 1
}
