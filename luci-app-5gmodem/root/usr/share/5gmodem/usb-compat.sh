#!/bin/sh
# Optional OpenWrt workarounds. No dialer, route or usbcore changes.
state=/tmp/5gmodem/usb-compat
bus=/sys/bus/usb/devices
hnat=/sys/kernel/debug/hnat
hook=$hnat/hook_toggle

identify() {
	local serial
	path=$1
	case "$path" in ''|*[!0-9.-]*) return 1 ;; esac
	echo "$path" | grep -Eq '^[0-9]+-[0-9]+([.][0-9]+)*$' || return 1
	usb=$bus/$path
	sec=5gmodem.m_$(echo "$path" | tr '.-' '__')
	vp="$(cat "$usb/idVendor"):$(cat "$usb/idProduct")"
	echo "$vp" | grep -Eq '^[0-9a-f]{4}:[0-9a-f]{4}$' &&
		[ "$vp" = "$(uci -q get "$sec.vidpid")" ] &&
		[ "$path" = "$(uci -q get "$sec.path")" ] || return 1
	serial=$(uci -q get "$sec.serial")
	[ -z "$serial" ] || [ "$serial" = "$(cat "$usb/serial" 2>/dev/null)" ]
}

power_file() {
	case "$1" in
		usb_awake) file=power/control; target=on; original=auto ;;
		usb_no_lpm) file=power/usb2_hardware_lpm; target=0; original=1 ;;
		*) return 1 ;;
	esac
	[ -w "$file" ] && [ -r "$file" ]
}

value() {
	case "$(cat "$1")" in
		enabled|1) echo 1 ;; disabled|0) echo 0 ;;
		on) echo on ;; auto) echo auto ;;
	esac
}

# Pin the sysfs directory during the operation. Only undo our own changes
# on the same enumeration, even when a replacement uses the same port.
power() (
	cd "$usb" && power_file "$1" || exit 1
	generation=$(cat devnum) || exit 1
	tag="$vp:$generation"
	[ "$vp" = "$(cat idVendor):$(cat idProduct)" ] || exit 1
	saved=$state/$path.$1
	cur=$(value "$file")
	if [ "$2" = 1 ]; then
		[ "$cur" != "$target" ] || exit 0
		[ "$cur" = "$original" ] || exit 1
		echo "$tag" > "$saved" || exit 1
		echo "$target" > "$file" && [ "$(value "$file")" = "$target" ] || exit 1
	else
		[ -f "$saved" ] || exit 0
		if [ "$(cat "$saved")" = "$tag" ] && [ "$cur" = "$target" ]; then
			echo "$original" > "$file" && [ "$(value "$file")" = "$original" ] || exit 1
		fi
		rm -f "$saved"
	fi
)

configured() {
	uci -q show turboacc | grep -q "\.fastpath='mediatek_hnat'$"
}

# Ties between devices and multipath routes are not a single primary.
primary() {
	ip -4 route show default | awk '
	$1=="default" && $2!="from" && !/ (dead|linkdown)( |$)/ {
		d=""; m=0; multi=0
		for(i=2;i<NF;i++) {
			if($i=="dev") d=$(i+1)
			if($i=="metric") m=$(i+1)+0
			if($i=="nexthop") multi=1
		}
		if(!seen || m<best) { seen=1; best=m; dev=d; ambiguous=multi }
		else if(m==best && (dev!=d || multi)) ambiguous=1
	}
	END { if(!ambiguous) print dev }'
}

# Require both netifd and the physical USB parent to agree. A recycled
# wwan index or an old interface binding alone is never sufficient.
matches() (
	dev=$1
	case "$dev" in ''|*[!a-zA-Z0-9_.-]*) exit 1 ;; esac
	awk -v d="$dev" '$1=="ext" && $2=="devices" && $4=="=" && $5==d {found=1}
		END {exit !found}' "$hnat/external_interface" || exit 1
	iface=$(readlink -f "/sys/class/net/$dev/device") || exit 1
	parent=${iface%/*}
	identify "${parent##*/}" && [ "$(readlink -f "$usb")" = "$parent" ] || exit 1
	if [ "$2" = guard ]; then
		[ "$(uci -q get "$sec.hnat_guard")" = "$vp" ] || exit 1
	fi
	net=$(uci -q get "$sec.network")
	case "$net" in ''|*[!a-zA-Z0-9_-]*) exit 1 ;; esac
	for n in "$net" "${net}_4"; do
		st=$(ifstatus "$n" 2>/dev/null) || continue
		[ "$(echo "$st" | jsonfilter -e '@.up')" = true ] &&
			[ "$(echo "$st" | jsonfilter -e '@.l3_device')" = "$dev" ] && exit 0
	done
	exit 1
)

sync_guard() {
	local owned=$state/hnat current token
	[ -r "$hook" ] || { rm -f "$owned"; return 0; }
	current=$(value "$hook")
	token=$(ls -id "$hook" | awk '{print $1}')
	[ -n "$token" ] || return 1
	if ! configured; then
		rm -f "$owned"
		return 0
	fi
	if [ "$1" != cleanup ] && matches "$(primary)" guard; then
		[ "$current" != 0 ] || return 0
		[ "$current" = 1 ] && echo "$token" > "$owned" || return 1
		echo 0 > "$hook" && [ "$(value "$hook")" = 0 ] || return 1
	elif [ -f "$owned" ]; then
		if [ "$(cat "$owned")" = "$token" ] && [ "$current" = 0 ]; then
			echo 1 > "$hook" && [ "$(value "$hook")" = 1 ] || return 1
		fi
		rm -f "$owned"
	fi
	return 0
}

case "$1" in
profile)
	identify "$2" && [ "$3" = "$vp" ] && cd "$usb" || exit 1
	for key in usb_awake usb_no_lpm; do
		power_file "$key" && echo "$key=1"
	done
	if [ -w "$hook" ] && [ -r "$hnat/external_interface" ] && configured; then
		echo hnat_guard=1
	fi
	exit 0 ;;
diagnose)
	[ -r "$hook" ] || { echo 'MediaTek HNAT not exposed'; exit 0; }
	echo "HNAT: $(cat "$hook")"
	[ "$(value "$hook")" = 1 ] || exit 0
	for d in $(awk '$1=="ext" && $2=="devices" && $4=="=" {print $5}' "$hnat/external_interface"); do
		if matches "$d" diagnose; then
			echo "WARNING: MediaTek HNAT includes USB modem $d. TCP/UDP may fail even when ping works."
		fi
	done
	exit 0 ;;
esac

mkdir -p "$state" || exit 1
exec 8>"$state/lock" || exit 1
flock 8 || exit 1
case "$1" in
set)
	identify "$2" && [ "$vp" = "$3" ] || exit 1
	key=$4
	case "$key" in usb_awake|usb_no_lpm|hnat_guard) ;; *) exit 1 ;; esac
	old=$(uci -q get "$sec.$key")
	case "$5" in
		1) uci -q set "$sec.$key=$vp" || exit 1 ;;
		0) [ "$old" = "$vp" ] || exit 0
		   uci -q delete "$sec.$key" || exit 1 ;;
		*) exit 1 ;;
	esac
	if [ "$key" = hnat_guard ]; then
		{ [ "$5" = 0 ] || { [ -w "$hook" ] && [ -r "$hnat/external_interface" ] && configured; }; } && sync_guard
	else
		power "$key" "$5"
	fi
	[ "$?" = 0 ] && uci -q commit 5gmodem && exit 0
	uci -q revert "$sec.$key"
	if [ "$key" = hnat_guard ]; then sync_guard
	elif [ "$old" = "$vp" ]; then power "$key" 1
	else power "$key" 0; fi
	exit 1 ;;
sync) sync_guard ;;
apply|cleanup)
	for dir in "$bus"/[0-9]*-*; do
		[ -z "$2" ] || [ "${dir##*/}" = "$2" ] || continue
		[ -f "$dir/idVendor" ] && identify "${dir##*/}" || continue
		for key in usb_awake usb_no_lpm; do
			if [ "$1" = cleanup ]; then power "$key" 0
			elif [ "$(uci -q get "$sec.$key")" = "$vp" ]; then power "$key" 1; fi
		done
	done
	if [ -f "$state/hnat" ] || [ -e "$hook" ]; then sync_guard "$1"; fi ;;
*) exit 1 ;;
esac
