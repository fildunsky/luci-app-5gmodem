#!/bin/sh
[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

DEV="$1"
IFACE="$2"
USBDEV="$3"
USB_ID="$4"
same_modem() {
	local path num
	[ -n "$USB_ID" ] || return 0
	path=$(readlink -f "/sys/class/usbmisc/${DEV##*/}/device") &&
		read -r num < "${path%/*}/devnum" && [ "${path##*/}/$num/${DEV##*/}" = "$USB_ID" ]
}
MM_SYNC_AT=$(( $(cut -d. -f1 /proc/uptime) - 120 ))
PERIOD=20
MM_FIX_N=0
FAILS=0
UNKNOWN=0

[ -c "$DEV" ] || exit 1
. /usr/share/5gmodem/lib.sh

probe() {
	_kp_o="/tmp/5gmodem/mbimp-keeper.$$.out"
	sh /usr/share/5gmodem/mbim-client.sh -p -d "$DEV" --query-connection-state=0 > "$_kp_o" 2>&1 </dev/null &
	_kp_p=$!
	_kp_n=0
	while kill -0 "$_kp_p" 2>/dev/null && [ "$_kp_n" -lt 15 ]; do
		sleep 1; _kp_n=$((_kp_n + 1))
	done
	kill -9 "$_kp_p" 2>/dev/null
	wait "$_kp_p" 2>/dev/null
	_kp_p=""
	_kp_r=2
	grep -q "Activation state: 'activated'" "$_kp_o" 2>/dev/null && _kp_r=0
	grep -qE "Activation state: '(deactivated|deactivating|unknown)'" "$_kp_o" 2>/dev/null && _kp_r=1
	rm -f "$_kp_o"
	return $_kp_r
}

mm_report() {
	for _mr_n in "$USBDEV":*/usbmisc/cdc-wdm*; do
		[ -e "$_mr_n" ] && mmcli --report-kernel-event="action=$1,subsystem=usbmisc,name=${_mr_n##*/}" >/dev/null 2>&1
	done
	[ "$1" = add ] && sleep 2
	for _mr_n in "$USBDEV":*/net/*; do
		[ -e "$_mr_n" ] && mmcli --report-kernel-event="action=$1,subsystem=net,name=${_mr_n##*/}" >/dev/null 2>&1
	done
	for _mr_n in "$USBDEV":*/ttyUSB* "$USBDEV":*/tty/ttyUSB* "$USBDEV":*/tty/ttyACM*; do
		[ -e "$_mr_n" ] && mmcli --report-kernel-event="action=$1,subsystem=tty,name=${_mr_n##*/}" >/dev/null 2>&1
	done
}

mm_enable() {
	[ -z "$USBDEV" ] || [ "$(uci -q get "5gmodem.$(secname "${USBDEV##*/}").mm_exclude")" != 1 ] || return 0
	command -v mmcli >/dev/null 2>&1 || return 0
	pidof ModemManager >/dev/null 2>&1 || return 0
	_me_p=$(uci -q get "network.$IFACE.modem_path")
	[ -n "$_me_p" ] || return 0
	_me_now=$(cut -d. -f1 /proc/uptime)
	# Same match as "modemswitch.sh mmindex", done here so the -K dump of the found
	# modem is reused: this runs every 20 s, and the helper cost a fork of the whole
	# modemswitch.sh plus a second mmcli -K of the same modem.
	_me_i=""; _me_k=""
	for _me_m in $(mmcli -L 2>/dev/null | grep -oE '/Modem/[0-9]+' | grep -oE '[0-9]+$'); do
		_me_k=$(mmcli -m "$_me_m" -K 2>/dev/null)
		for _me_d in $(printf '%s\n' "$_me_k" | sed -n -e 's/^modem\.generic\.device *: *//p' \
				-e 's/^modem\.generic\.physdev *: *//p'); do
			mm_path_matches "$_me_d" "$_me_p" && { _me_i="$_me_m"; break 2; }
		done
	done
	if [ -z "$_me_i" ]; then
		if [ -n "$USBDEV" ] && [ "$(( _me_now - MM_SYNC_AT ))" -ge 120 ]; then
			MM_SYNC_AT=$_me_now
			mm_report add
		fi
		return 0
	fi
	if [ -n "$USBDEV" ] && ! printf '%s\n' "$_me_k" | grep -qE '^modem\.generic\.ports\.value\[[0-9]+\] *: *[A-Za-z0-9-]+ \(mbim\)'; then
		_me_gap=300
		[ "$MM_FIX_N" = 0 ] && _me_gap=45
		if [ "$(( _me_now - MM_SYNC_AT ))" -ge "$_me_gap" ]; then
			MM_SYNC_AT=$_me_now
			MM_FIX_N=$((MM_FIX_N + 1))
			logger -t 5gmodem "MBIM+MM: ModemManager assembled $_me_p without its MBIM port - re-reporting the ports (the data session is not touched)"
			mm_report remove
			sleep 4
			mm_report add
		fi
		return 0
	fi
	_me_s=$(printf '%s\n' "$_me_k" | sed -n 's/^modem\.generic\.state *: *//p' | head -n 1)
	[ "$_me_s" = "disabled" ] || return 0
	mmcli -m "$_me_i" --enable >/dev/null 2>&1 </dev/null &
	_me_k=$!
	_me_n=0
	while kill -0 "$_me_k" 2>/dev/null && [ "$_me_n" -lt 30 ]; do
		sleep 1; _me_n=$((_me_n + 1))
	done
	kill -9 "$_me_k" 2>/dev/null
	wait "$_me_k" 2>/dev/null
	rm -f /tmp/5gmodem/bands_* 2>/dev/null
	logger -t 5gmodem "MBIM+MM: enabled modem $_me_p in ModemManager (management only, the data session stays with interface $IFACE)"
}

# netifd stops the keeper with TERM on teardown; do not leave a probe running
_kp_p=""
trap '[ -n "$_kp_p" ] && kill -9 "$_kp_p" 2>/dev/null; rm -f "/tmp/5gmodem/mbimp-keeper.$$.out" "/tmp/5gmodem/mbimp-keeper.$IFACE.kick"; exit 0' TERM INT

KICK="/tmp/5gmodem/mbimp-keeper.$IFACE.kick"
FAST_UNTIL=0
rm -f "$KICK"

while :; do
	IFS=' ' read -r _kl_now _ < /proc/uptime; _kl_now=${_kl_now%%.*}
	_kl_wait=$PERIOD
	[ "$_kl_now" -lt "$FAST_UNTIL" ] && _kl_wait=3
	_kl_n=0
	while [ "$_kl_n" -lt "$_kl_wait" ]; do
		if [ -e "$KICK" ]; then
			rm -f "$KICK"
			IFS=' ' read -r _kl_k _ < /proc/uptime
			FAST_UNTIL=$(( ${_kl_k%%.*} + 60 ))
			break
		fi
		sleep 2 &
		wait $!
		_kl_n=$((_kl_n + 2))
	done
	[ -c "$DEV" ] || { logger -t 5gmodem "MBIM+MM: $DEV is gone - leaving interface $IFACE to netifd"; exit 1; }
	same_modem || exit 1
	probe
	case $? in
		0)
			FAILS=0; UNKNOWN=0
			IFS=' ' read -r _kl_u _ < /proc/uptime
			[ "${_kl_u%%.*}" -lt "$FAST_UNTIL" ] || mm_enable ;;
		1)
			UNKNOWN=0
			FAILS=$((FAILS + 1))
			if [ "$FAILS" -ge 2 ]; then
				logger -t 5gmodem "MBIM+MM: the data session on $DEV is no longer active - redialing interface $IFACE"
				exit 1
			fi ;;
		*)
			UNKNOWN=$((UNKNOWN + 1))
			[ "$UNKNOWN" = 6 ] && logger -t 5gmodem "MBIM+MM: $DEV does not answer the session probe for 2 minutes - leaving the session alone" ;;
	esac
done
