#!/bin/sh
# One tested FG360 profile bit. Keep the preference in OpenWrt, never in the stock partitions.
set -f
base=/usr/share/5gmodem
tmp=/tmp/5gmodem
. "$base/lib.sh"
. "$base/fg360-radio.sh"

profile=SBP_SKIP_GLOBAL_SKU_CA_BAND_CUSTOMIZATION
at_ca() {
	local response
	response=$(LD_LIBRARY_PATH=/opt/telstra/lib "$base/fg360-mipc" "$1") || return 1
	printf '%s\n' "$response" | terminal_ok || return 1
	printf '%s\n' "$response"
}
read_ca() {
	local reply
	reply=$(at_ca "AT+ESBP=7,\"$1\"") || return 1
	printf '%s\n' "$reply" | tr -d '\r' | awk '
		/^\+ESBP:/ { n++; if ($0 ~ /^\+ESBP: *[01]$/) value=substr($0,length($0)) }
		END { if (n != 1 || value == "") exit 1; print value }'
}
write_ca() {
	at_ca "AT+ESBP=5,\"$profile\",$1" >/dev/null && [ "$(read_ca "$profile")" = "$1" ]
}
connected() {
	local info dev
	info=$(ifstatus wan) || return 1
	[ "$(echo "$info" | jsonfilter -e '@.up')" = true ] || return 1
	dev=$(echo "$info" | jsonfilter -e '@.l3_device')
	case "$dev" in ccmni[0-9]*) ;; *) return 1 ;; esac
	ip addr show dev "$dev" | grep -Eq 'inet6? .*scope global'
}
radio_set() {
	TELSTRA_WAIT=5 timeout 12 telstra-cli --nw_radio_state_set "$1" >/dev/null 2>&1
}
radio_is() {
	TELSTRA_WAIT=4 timeout 8 telstra-cli --nw_radio_state_get 2>/dev/null |
		grep -qw "MIPC_NW_RADIO_STATE_$1"
}
bring_up() {
	radio_set 1 || radio_set 1
	sleep 2
	ifup wan && radio_is ON
}
cycle() {
	local n
	ifdown wan || return 1
	sleep 2
	radio_set 0 || { bring_up; return 1; }
	sleep 3
	radio_is OFF || { bring_up; return 1; }
	bring_up || return 1
	# Allow factory recovery even without service if WAN was already down.
	[ "$was_up" = 1 ] || return 0
	for n in $(seq 1 30); do
		connected && return 0
		sleep 2
	done
	return 1
}
allowed() {
	[ -z "$(uci -q changes network)" ] &&
	[ "$(uci -q get '5gmodem.@5gmodem[0].airplane')" != 1 ] &&
	[ ! -d "$tmp/trial-ccci/running" ] &&
	[ ! -d /tmp/telstra-power.lock ] &&
	[ "$(uci -q get network.wan.band_steer)" != 1 ]
}
option=5gmodem.m_ccci.fg360_extended_ca
# Missing means extended on this board only. Preserve an explicit factory choice.
extended() {
	case "$(uci -q get "$option")" in
		''|1) return 0 ;;
		*) return 1 ;;
	esac
}
persist() (
	[ "$automatic" = 0 ] || return 0
	[ "$(uci -q get "$option")" != "$1" ] || return 0
	[ -z "$(uci -q changes 5gmodem)" ] || return 1
	# Keep pending edits out of this commit and discard our delta on failure.
	dir=$(mktemp -d "$tmp/ca-uci.XXXXXX") || return 1
	trap 'rm -f "$dir/5gmodem"; rmdir "$dir"' EXIT
	uci -q -t "$dir" set "$option=$1" || return 1
	uci -q -t "$dir" commit 5gmodem || return 1
	[ "$(uci -q get "$option")" = "$1" ]
)
apply_ca() {
	# A lost reply can still mean the modem accepted the write.
	if write_ca "$1" && cycle && [ "$(read_ca "$profile")" = "$1" ] && persist "$1"; then
		echo applied > "$result"
		return
	fi
	if [ "$(read_ca "$profile")" = "$prior" ] && connected; then
		echo unchanged > "$result"
		return
	fi
	if { write_ca "$prior" || [ "$(read_ca "$profile")" = "$prior" ]; } && cycle && [ "$(read_ca "$profile")" = "$prior" ]; then
		echo reverted > "$result"
	else
		bring_up
		echo failed > "$result"
	fi
}

[ "$(cat /tmp/sysinfo/board_name)" = telstra,meteor2 ] && fg360_telstra ccci &&
	[ "$(uci -q get 5gmodem.m_ccci.kind)" = fg360 ] &&
	[ "$(uci -q get 5gmodem.m_ccci.path)" = ccci ] &&
	[ "$(uci -q get 5gmodem.m_ccci.network)" = wan ] || exit 1
# Recent Telstra builds own CA in netifd. Never run a second restore on
# ifup, even when the previous 5gmodem preference still exists.
native=/usr/libexec/telstra/set-ca
if [ -x "$native" ] && [ -x /usr/sbin/telstra-ca ] && [ "$(uci -q get network.wan.proto)" = telstra ]; then
	case "$1" in restore|auto) exit 0 ;; status|0|1) ;; *) exit 1 ;; esac
	[ "$(uci -q get '5gmodem.@5gmodem[0].active_modem')" = ccci ] || exit 1
	if [ "$1" = status ]; then
		actual=$(/usr/sbin/telstra-ca) || { echo pending; exit 0; }
		case "$actual" in extended) value=1 ;; factory) value=0 ;; *) exit 1 ;; esac
		desired=$(uci -q get network.wan.lte_ca)
		[ "$desired" = extended ] || desired=factory
		if [ "$desired" = "$actual" ]; then echo "$value"; else echo "$value unsaved"; fi
		exit 0
	fi
	exec 7>"$tmp/telstra-write.lock" || exit 1
	flock -n 7 && allowed || { echo busy; exit 0; }
	target=factory
	if [ "$1" = 1 ]; then
		connected && [ "$(read_ca SBP_CHECKING_CA_WITH_RF_CAP)" = 1 ] || { echo blocked; exit 0; }
		target=extended
	fi
	if "$native" "$target"; then echo pending; else echo busy; fi
	exit 0
fi
result=$tmp/fg360-ca.result
once=$tmp/fg360-ca.boot
automatic=0
case "$1" in
	restore)
		# Do not block netifd or retrigger on our own ifup. Wait outside
		# the radio locks so manual changes always take priority.
		exec 6>"$tmp/fg360-ca.restore" || exit 1
		flock -n 6 || exit 0
		for n in $(seq 1 60); do
			[ ! -e "$once" ] && extended || exit 0
			sleep 4
			if [ -x /usr/sbin/bootguard-ok ] && [ ! -e /tmp/bootguard.ok ]; then continue; fi
			connected && allowed || continue
			sh "$0" auto && exit 0
		done
		exit 1 ;;
	auto) automatic=1; set -- 1 ;;
	status|0|1) ;;
	*) exit 1 ;;
esac
[ "$automatic" = 1 ] || [ "$(uci -q get '5gmodem.@5gmodem[0].active_modem')" = ccci ] || exit 1
exec 8>"$tmp/fg360-ca.lock" || exit 1
flock -n 8 || { [ "$automatic" = 0 ] || exit 1; echo pending; exit 0; }
if [ "$automatic" = 1 ]; then
	[ ! -e "$once" ] && extended || exit 0
	[ -z "$(uci -q changes 5gmodem)" ] || exit 1
fi
prior=$(read_ca "$profile") || exit 1
if [ "$1" = status ]; then
	state=$(cat "$result" 2>/dev/null)
	if extended; then desired=1; else desired=0; fi
	[ "$desired" = "$prior" ] || state=unsaved
	printf '%s %s\n' "$prior" "$state"
	exit 0
fi
exec 7>"$tmp/telstra-write.lock" || exit 1
flock -n 7 && allowed && [ -z "$(uci -q changes 5gmodem)" ] || {
	[ "$automatic" = 0 ] || exit 1
	echo busy; exit 0
}
if [ "$prior" = "$1" ]; then
	persist "$1" || exit 1
	: > "$once"
	echo "$prior"
	exit 0
fi
was_up=0
connected && was_up=1
if [ "$1" = 1 ]; then
	[ "$was_up" = 1 ] && [ "$(read_ca SBP_CHECKING_CA_WITH_RF_CAP)" = 1 ] || {
		[ "$automatic" = 0 ] || exit 1
		echo blocked; exit 0
	}
fi
: > "$result"
: > "$once"
if [ "$automatic" = 1 ]; then
	apply_ca 1
	logger -t 5gmodem "FG360: LTE aggregation restore $(cat "$result")"
	exit 0
fi
# The child inherits both locks. Keep recovery independent of the LuCI request.
( trap '' HUP; apply_ca "$1" ) </dev/null >/dev/null 2>&1 &
echo pending
