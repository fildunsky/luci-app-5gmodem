#!/bin/sh
# MM calls synchronously after an enable failure. Never call mmcli or take
# over power management in that callback. Direct owners have no MM retry.
export LC_ALL=C
_catalog_dir=$(dirname "$(readlink -f "$0")")/modem
. "$_catalog_dir/catalog.sh"
usb=/sys/bus/usb/devices
mode=$1
case "$mode" in
	kernel)
		path=$2
		case "$path" in ''|*[!0-9.-]*|.*|-*) exit 0 ;; esac
		dev=$usb/$path
		iface=$(uci -q get "5gmodem.m_$(echo "$path" | tr '.-' '__').network") || exit 0
		[ -n "$iface" ] || exit 0 ;;
	direct|/org/freedesktop/ModemManager1/Modem/*)
		[ "$mode" = direct ] || mode=mm
		shift
		for arg in "$@"; do
			port=${arg#/dev/}
			case "$port" in cdc-wdm[0-9]*|wdm[0-9]*) break ;; *) port= ;; esac
		done
		case "$port" in ''|*[!a-z0-9-]*) exit 2 ;; esac
		link=$(readlink -f "/sys/class/usbmisc/$port/device") || exit 2
		parent=${link%/*}
		path=${parent##*/}
		dev=$usb/$path ;;
	*) exit 2 ;;
esac
pair() { echo "$(cat "$dev/idVendor"):$(cat "$dev/idProduct")"; }
vp=$(pair)
[ "$(profile_get "$vp" fcc)" = foxconn ] || exit 1
num=$(cat "$dev/devnum") || exit 1
if [ "$mode" = direct ]; then
	[ "$1" = "$port" ] && [ "$2" = "$num" ] && [ "$3" = "usb/${vp%:*}${vp#*:}" ] || exit 1
elif [ "$mode" = mm ]; then
	case "${0##*/}" in ????:????) [ "${0##*/}" = "$vp" ] || exit 1 ;; esac
fi
log() { logger -t 5gmodem "fcc: $vp on $path - $*"; }
state=/run/5gmodem-direct
[ ! -e /etc/openwrt_release ] || state=/tmp/5gmodem
mkdir -p "$state" || exit 1
case "$num" in ''|*[!0-9]*) exit 1 ;; esac
mark=$state/fcc_${path}_${num}
# Expose only a power-state label to the unprivileged diagnostic collector.
observed() {
	(umask 022; echo "$1" > "$mark.power")
}
same() {
	[ "$(cat "$dev/devnum")" = "$num" ] && [ "$(pair)" = "$vp" ] &&
		[ -c "/dev/$port" ] && [ -d "$dev"/*:*/usbmisc/"$port" ] &&
		[ "$(readlink -f "/sys/class/usbmisc/$port/device")" = "$link" ]
}
blocked() {
	for sw in /sys/class/rfkill/rfkill*; do
		[ -f "$sw/type" ] && [ "$(cat "$sw/type")" = wwan ] || continue
		[ "$(cat "$sw/state")" = 1 ] || return 0
	done
	return 1
}
idle() {
	[ "$(uci -q get "network.$iface.auto")" != 0 ] &&
		[ "$(uci -q get "network.$iface.disabled")" != 1 ] || return 1
	case "$(uci -q get "network.$iface.proto")" in mbim|mbimp|qmi|qmiraw) ;; *) return 1 ;; esac
	status=$(ubus call "network.interface.$iface" status 2>/dev/null) || return 1
	echo "$status" | grep -Eq '"(up|pending)"[[:space:]]*:[[:space:]]*true|"autostart"[[:space:]]*:[[:space:]]*false' && return 1
	! pgrep -f "(umbim|uqmi|qmicli|mbimcli).*[/ ]$port( |$)" >/dev/null 2>&1
}
if [ "$mode" = kernel ]; then
	for delay in 1 1 1 2 2 2 2 2; do
		[ ! -f "$mark" ] && [ "$(cat "$dev/devnum")" = "$num" ] || exit 0
		set -- "$dev"/*:*/usbmisc/*wdm*
		port=${1##*/}
		link=$(readlink -f "/sys/class/usbmisc/$port/device")
		[ "$#" = 1 ] && same && idle && break
		sleep "$delay"
	done
	[ "$#" = 1 ] && idle || exit 0
fi
same || exit 1
blocked && { observed rfkill; log "WWAN blocked by rfkill"; exit 1; }
mkdir "$mark.lock" 2>/dev/null || exit 1
trap 'rmdir "$mark.lock"' EXIT
# An accepted request is not proof of radio power. MM still has to enable it.
if [ -f "$mark" ]; then
	[ "$mode" = mm ] && [ "$(cat "$mark")" = accepted ]
	exit $?
fi
proxy=
if [ "$mode" != kernel ] || pidof qmi-proxy >/dev/null || pidof mbim-proxy >/dev/null; then proxy=-p; fi
mbim=
case "$(readlink -f "$link/driver")" in
	*/cdc_mbim) mbim=--device-open-mbim ;;
	*/qmi_wwan*) ;;
	*) exit 1 ;;
esac
command -v qmicli >/dev/null || { log "qmicli unavailable"; exit 2; }
# BusyBox builds without timeout also need a bounded dispatcher.
bounded() {
	if [ "$mode" = mm ]; then
		# The dispatcher kills its helper at five seconds. No background jobs.
		same || return 1
		case "$*" in *--dms-foxconn-*) limit=2 ;; *) limit=1 ;; esac
		if command -v timeout >/dev/null; then timeout "$limit" "$@" 2>/dev/null
		else "$@" 2>/dev/null; fi
		return
	fi
	same || return 1
	if command -v timeout >/dev/null; then timeout 4 "$@" 2>/dev/null; return; fi
	"$@" 2>/dev/null &
	pid=$!
	(sleep 4; kill -9 "$pid" 2>/dev/null) >/dev/null 2>&1 &
	timer=$!
	wait "$pid" 2>/dev/null; rc=$?
	kill "$timer" 2>/dev/null
	return "$rc"
}
# Explicit MM and Linux direct requests own their existing connection
# policy. A kernel hotplug probe may only borrow a listening MBIM proxy.
if [ "$mode" = kernel ] && [ -n "$mbim" ] && [ -n "$proxy" ]; then
	exec 5>/tmp/5gmodem/mbimp-clients.lock || exit 1
	flock -s -n 5 || exit 1
	awk '$4 == "00010000" && $8 == "@mbim-proxy" { ok=1 } END { exit !ok }' /proc/net/unix || exit 1
fi
qmi() { bounded qmicli $proxy $mbim -d "/dev/$port" "$1"; }
radio() {
	report=$(qmi --dms-get-operating-mode) || { echo unknown; return; }
	case "$report" in
		*"HW restricted: 'yes'"*) echo hardware-disabled ;;
		*"Mode: 'online'"*) echo online ;;
		*"Mode: 'factory-test'"*) echo factory-test ;;
		*"Mode: 'low-power'"*) echo low-power ;;
		*) echo offline-or-unknown ;;
	esac
}
power=$(radio)
observed "$power"
case "$power" in
	online) log "radio already online"; exit 0 ;;
	low-power) ;;
	*) log "$power, no authentication attempted"; exit 1 ;;
esac
if [ -n "$mbim" ] && command -v mbimcli >/dev/null; then
	info=$(bounded mbimcli $proxy -d "/dev/$port" --query-radio-state) || exit 1
	case "$info" in
		*"Hardware radio state: 'off'"*) observed hardware-disabled; log "hardware-disabled"; exit 1 ;;
		*"Hardware radio state: 'on'"*"Software radio state: 'off'"*) ;;
		*) log "MBIM radio not available for recovery"; exit 1 ;;
	esac
fi
enable_radio() {
	if [ -n "$mbim" ]; then bounded mbimcli $proxy -d "/dev/$port" --set-radio-state=on
	else qmi --dms-set-operating-mode=online; fi >/dev/null
}
if [ "$mode" = direct ]; then
	# Explicit connect on the reserved Linux port. Try normal enable first.
	blocked && exit 1
	enable_radio
	power=$(radio)
	observed "$power"
	[ "$power" != online ] || exit 0
	[ "$power" = low-power ] || exit 1
elif [ "$mode" = kernel ]; then
	idle || exit 0
fi
same && ! blocked || exit 1
echo attempted > "$mark" || exit 1
if ! qmi --dms-foxconn-set-fcc-authentication=0 >/dev/null; then
	log "authentication failed or unsupported"
	exit 1
fi
echo accepted > "$mark"
if [ "$mode" = mm ]; then
	log "authentication accepted, awaiting ModemManager power check"
	exit 0
fi
if [ "$mode" = direct ] && ! blocked; then enable_radio; fi
if [ "$mode" = kernel ]; then
	sleep 2
	idle || { log "authentication accepted, netifd owns verification"; exit 0; }
fi
power=$(radio)
observed "$power"
log "after authentication radio=$power"
[ "$power" = online ]
