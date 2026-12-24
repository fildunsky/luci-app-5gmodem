#!/bin/sh
# Called by USB hotplug on OpenWrt and by an opt-in systemd unit on Linux.
export LC_ALL=C
_catalog_dir=$(dirname "$(readlink -f "$0")")/modem
. "$_catalog_dir/catalog.sh"
port=$1
case "$port" in ''|*[!0-9.-]*|.*|-*) exit 0 ;; esac
dev=/sys/bus/usb/devices/$port
generation=$(cat "$dev/devnum") || exit 0
[ "${2:-$generation}" = "$generation" ] || exit 0
pair() { printf '%s%s' "$(cat "$dev/idVendor")" "$(cat "$dev/idProduct")"; }
id=$(pair)
normal=$(profile_usb_ids "fastboot=$id")
[ -n "$normal" ] || exit 0
if [ -e /etc/openwrt_release ]; then
	state=/tmp/5gmodem
	enabled() { [ "$(uci -q get '5gmodem.@5gmodem[0].fastboot_rescue')" != 0 ]; }
else
	state=/run/5gmodem-rescue
	enabled() { [ -f /etc/5gmodem-direct/fastboot-rescue ]; }
fi
safe() {
	enabled && [ "$(cat "$dev/devnum")" = "$generation" ] && [ "$(pair)" = "$id" ] &&
		[ "$(tr -d ' ' < "$dev/bNumInterfaces")" = 1 ] || return 1
	set -- "$dev"/*:*.0
	[ "$#" = 1 ] && [ ! -e "$1/driver" ] &&
		[ "$(cat "$1/bInterfaceClass")$(cat "$1/bInterfaceSubClass")$(cat "$1/bInterfaceProtocol")" = ff4203 ] || return 1
	quiet
}
quiet() {
	for proc in /proc/[0-9]*/comm; do
		read -r name 2>/dev/null < "$proc" || continue
		case "$name" in fastboot*|edl|edl.py|qdl|fwupdmgr|fwupdtool|QFirehose*) return 1 ;; esac
	done
}
enabled || exit 0
mkdir -p "$state" || exit 1
mark=$state/fbrescue_$port
mkdir "$mark.lock" 2>/dev/null || exit 0
trap 'rmdir "$mark.lock"' EXIT
last=0 count=0 prev=
if [ -f "$mark" ]; then
	read -r last count prev < "$mark" || exit 0
	[ "$prev" != "$generation" ] && [ "$count" -lt 3 ] &&
		[ $(($(cut -d. -f1 /proc/uptime) - last)) -ge 60 ] || exit 0
fi
sleep 3
safe || exit 0
note() { logger -t 5gmodem "fastboot-rescue: $id on $port - $*"; }
record() { echo "$(cut -d. -f1 /proc/uptime) $((count + 1)) $generation" > "$mark"; }
# Never select by list order or a USB serial (sometimes duplicated).
if command -v fastboot >/dev/null && command -v timeout >/dev/null &&
	timeout 4 fastboot devices -l | awk -v p="usb:$port" '$2=="fastboot" {for(i=3;i<=NF;i++) if($i==p)n++} END{exit n!=1}'; then
	safe && record || exit 0
	timeout 8 fastboot -s "usb:$port" reboot >/dev/null 2>&1 || note "reboot not acknowledged"
elif [ -e /etc/openwrt_release ] && [ -w /sys/bus/usb-serial/drivers/generic/new_id ]; then
	# Generic USB serial binds by VID:PID globally. Do not bind a second modem.
	for other in /sys/bus/usb/devices/[0-9]*; do
		[ "$other" != "$dev" ] && [ -f "$other/idVendor" ] || continue
		[ "$(cat "$other/idVendor")$(cat "$other/idProduct")" != "$id" ] || exit 0
	done
	safe && record || exit 0
	generic=/sys/bus/usb-serial/drivers/generic
	echo "${normal%:*} ${id#????} ff" > "$generic/new_id" || exit 1
	# new_id probes synchronously. Do not retain our rule for later flashing.
	if [ -w "$generic/remove_id" ]; then
		echo "${normal%:*} ${id#????}" > "$generic/remove_id" || note "could not drop temporary serial match"
	fi
	for wait in 1 2 3 4 5; do
		set -- "$dev"/*:*.0/ttyUSB*
		[ "$#" = 1 ] && [ -e "$1" ] && break
		sleep 1
	done
	[ "$#" = 1 ] && [ -e "$1" ] || { note "serial driver unavailable"; exit 1; }
	tty=/dev/${1##*/}
	[ -c "$tty" ] && exec 3<>"$tty" || exit 1
	stty raw -echo <&3 || exit 1
	enabled && quiet && [ -e "$1" ] && [ "$(cat "$dev/devnum")" = "$generation" ] && [ "$(pair)" = "$id" ] || exit 0
	printf reboot >&3
	exec 3>&-
else
	note "no targeted Fastboot transport available"
	exit 0
fi
# Cold starts on some boards take around 40 seconds.
for wait in 1 2 3 4 5 6 7 8 9 10; do
	sleep 5
	[ -f "$dev/idProduct" ] && [ "$(pair)" = "${normal%:*}${normal#*:}" ] &&
		{ note "normal USB mode confirmed ($normal)"; exit 0; }
done
note "normal USB mode not confirmed"
