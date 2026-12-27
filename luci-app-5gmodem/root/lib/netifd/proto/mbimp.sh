#!/bin/sh
[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

[ -n "$INCLUDE_ONLY" ] || {
	. /lib/functions.sh
	. ../netifd-proto.sh
	init_proto "$@"
}

MBIMP_KEEPER=/usr/share/5gmodem/mbimp-keeper.sh

proto_mbimp_init_config() {
	available=1
	no_device=1
	proto_config_add_string "device:device"
	proto_config_add_string apn
	proto_config_add_string pincode
	proto_config_add_int delay
	proto_config_add_boolean allow_roaming
	proto_config_add_boolean allow_partner
	proto_config_add_string auth
	proto_config_add_string username
	proto_config_add_string password
	proto_config_add_string pdptype
	proto_config_add_string devpath
	proto_config_add_boolean dhcp
	proto_config_add_boolean dhcpv6
	proto_config_add_boolean sourcefilter
	proto_config_add_boolean delegate
	proto_config_add_int mtu
	proto_config_add_int timeout
	proto_config_add_defaults
}

_mbimp_run() {
	local _mr_t="$1"; shift
	local _mr_o="/tmp/5gmodem/mbimp.$$.out"
	"$@" > "$_mr_o" 2>&1 </dev/null &
	local _mr_p=$! _mr_n=0
	while kill -0 "$_mr_p" 2>/dev/null && [ "$_mr_n" -lt "$_mr_t" ]; do
		sleep 1; _mr_n=$((_mr_n + 1))
	done
	local _mr_rc=0
	if kill -0 "$_mr_p" 2>/dev/null; then
		kill -9 "$_mr_p" 2>/dev/null
		_mr_rc=124
	fi
	wait "$_mr_p" 2>/dev/null || [ "$_mr_rc" = 124 ] || _mr_rc=$?
	cat "$_mr_o" 2>/dev/null
	rm -f "$_mr_o"
	return $_mr_rc
}

_mbimp_cli() {
	local _mc_t="$1"; shift
	[ -z "$_MBIMP_ID" ] || [ "$(_mbimp_identity "$_MBIMP_DEV")" = "$_MBIMP_ID" ] || return 1
	_mbimp_run "$_mc_t" /usr/share/5gmodem/mbim-client.sh -p -d "$_MBIMP_DEV" "$@"
}

_mbimp_field() {
	printf '%s\n' "$2" | sed -n "s/^[[:space:]]*$1: *'\\(.*\\)'[[:space:]]*\$/\\1/p" | head -n 1
}

_mbimp_ipcfg() {
	printf '%s\n' "$1" | awk -v want="$2" -v key="$3" '
		/IPv4 configuration available/ { sec = "4"; next }
		/IPv6 configuration available/ { sec = "6"; next }
		sec == want {
			line = $0
			sub(/^[[:space:]]+/, "", line)
			if (index(line, key) == 1) {
				n = index(line, "\047")
				if (n > 0) {
					v = substr(line, n + 1)
					sub(/\047.*$/, "", v)
					if (v != "") print v
				}
			}
		}'
}

# Identify this enumeration, not just a reusable cdc-wdm number.
_mbimp_identity() {
	local path num
	path=$(readlink -f "/sys/class/usbmisc/${1##*/}/device") || return 1
	read -r num < "${path%/*}/devnum" || return 1
	printf '%s/%s/%s\n' "${path##*/}" "$num" "${1##*/}"
}

_mbimp_caps() {
	local budget=20 step=20 now end out
	if [ "$1" = 1e2d:00b3 ]; then budget=35; step=8; fi
	read -r now _ < /proc/uptime
	end=$((${now%%.*} + budget))
	while :; do
		if out=$(_mbimp_cli "$step" --query-device-caps); then
			case "$out" in *"Device ID"*) return 0 ;; esac
		fi
		[ "$1" = 1e2d:00b3 ] && [ -n "$_MBIMP_ID" ] &&
			[ "$(_mbimp_identity "$_MBIMP_DEV")" = "$_MBIMP_ID" ] || return 1
		read -r now _ < /proc/uptime
		budget=$((end - ${now%%.*} - 2))
		[ "$budget" -gt 0 ] || return 1
		[ "$budget" -ge "$step" ] || step=$budget
		sleep 2
	done
}

# One system proxy. Only retire our own process after its last USB client
# leaves. Never replace a daemon already started by MM or another client.
_mbimp_proxy_locked() {
	local dir=/tmp/5gmodem/mbimp-proxy bin pid start identity file
	mkdir -p "$dir" || return 1
	flock 9 || return 1
	# Reject a stale PID, including reuse of the same PID after restart.
	if [ -f "$dir/owner" ]; then
		read -r pid start < "$dir/owner" || pid=
		case "$pid:$start" in *[!0-9:]*|:*|*:|0:*|1:*) pid= ;; esac
		if [ -z "$pid" ] || [ "$(awk '{print $22}' "/proc/$pid/stat" 2>/dev/null)" != "$start" ]; then
			rm -f "$dir/owner" "$dir/pid"
		else
			case " $(pidof mbim-proxy) " in *" $pid "*) ;; *) rm -f "$dir/owner" "$dir/pid" ;; esac
		fi
	fi
	file="$dir/use.$2"
	if [ "$1" = release ]; then
		# A fresh setup may have reclaimed the same interface and USB ID.
		if [ "$4" = orphan ]; then
			[ ! -e "$file" ] || return 0
			identity="$3"
		elif [ -s "$file" ]; then
			read -r identity < "$file" || return 0
			[ "$identity" = "$3" ] || return 0
			rm -f "$file"
		else
			return 0
		fi
		for file in "$dir"/use.*; do [ ! -e "$file" ] || return 0; done
		[ -s "$dir/owner" ] && read -r pid start < "$dir/owner" || return 0
		[ "$4" != orphan ] || [ "$5" = "$pid/$start" ] || return 0
		pidof ModemManager >/dev/null 2>&1 && return 0
		# Never wait for a long connect on another modem under the registry lock.
		if ! flock -n 8 || pidof mbimcli qmicli lpac >/dev/null 2>&1; then
			deferred_owner="$pid/$start"
			return 2
		fi
		[ "$(pidof mbim-proxy)" = "$pid" ] && [ -n "$start" ] &&
			[ "$(awk '{print $22}' "/proc/$pid/stat")" = "$start" ] || return 0
		for file in /sys/class/usbmisc/cdc-wdm*; do
			[ ! -e "$file" ] || [ "$(_mbimp_identity "$file")" = "$identity" ] || return 0
		done
		rm -f "$dir/owner" "$dir/pid"
		kill -TERM "$pid" 2>/dev/null && sleep 1
		return 0
	fi
	printf '%s\n' "$3" > "$file" || return 1
	pidof mbim-proxy >/dev/null 2>&1 && return 0
	for bin in /usr/libexec/mbim-proxy /usr/lib/libmbim/mbim-proxy /usr/lib/mbim-proxy; do
		[ -x "$bin" ] || continue
		rm -f "$dir/pid"
		if command -v start-stop-daemon >/dev/null 2>&1; then
			start-stop-daemon -S -b -m -p "$dir/pid" -x "$bin" -- --no-exit 8>&- 9>&- >/dev/null 2>&1
		else
			( "$bin" --no-exit 8>&- 9>&- </dev/null >/dev/null 2>&1 & echo $! > "$dir/pid" )
		fi
		sleep 1
		[ -s "$dir/pid" ] && read -r pid < "$dir/pid" && [ "$(pidof mbim-proxy)" = "$pid" ] || return 0
		start=$(awk '{print $22}' "/proc/$pid/stat") || return 0
		printf '%s %s\n' "$pid" "$start" > "$dir/owner"
		return 0
	done
	return 0
}

_mbimp_proxy() {
	local status deferred_owner
	_mbimp_proxy_locked "$@" 9>/tmp/5gmodem/mbimp-proxy.lock 8>/tmp/5gmodem/mbimp-clients.lock
	status=$?
	# An in-flight query can outlive a USB unplug. Retry without holding
	# the shared lock. Recheck all clients and the exact owner each time.
	if [ "$1:$status" = release:2 ]; then
		(
			local attempt
			for attempt in 1 2 3 4 5; do
				sleep 3
				_mbimp_proxy_locked "$@" orphan "$deferred_owner" 9>/tmp/5gmodem/mbimp-proxy.lock 8>/tmp/5gmodem/mbimp-clients.lock
				[ "$?" = 2 ] || break
			done
		) </dev/null >/dev/null 2>&1 &
		return 0
	fi
	return "$status"
}

# After a protocol switch, MM may have left after the last release. Retry
# only for a matching device and the exact daemon started by this handler.
_mbimp_reap_idle() {
	local identity pid start deferred_owner
	identity=$(_mbimp_identity "$2") || return 0
	read -r pid start < /tmp/5gmodem/mbimp-proxy/owner || return 0
	_mbimp_proxy_locked release "$1" "$identity" orphan "$pid/$start" \
		9>/tmp/5gmodem/mbimp-proxy.lock 8>/tmp/5gmodem/mbimp-clients.lock
}

_mbimp_removed() {
	local file="/tmp/5gmodem/mbimp-proxy/use.$1" identity
	[ -s "$file" ] && read -r identity < "$file" || return 0
	case "$identity" in "$2"/*/"$3") ;; *) return 0 ;; esac
	[ -z "$(_mbimp_identity "$3" 2>/dev/null)" ] || return 0
	_mbimp_proxy release "$1" "$identity"
}

_mbimp_mm_detach() {
	command -v mmcli >/dev/null 2>&1 || return 0
	pidof ModemManager >/dev/null 2>&1 || return 0
	local _md_usb="$1" _md_n
	[ -n "$_md_usb" ] || return 0
	for _md_n in "$_md_usb":*/ttyUSB* "$_md_usb":*/tty/ttyUSB* "$_md_usb":*/tty/ttyACM*; do
		[ -e "$_md_n" ] && mmcli --report-kernel-event="action=remove,subsystem=tty,name=${_md_n##*/}" >/dev/null 2>&1
	done
	for _md_n in "$_md_usb":*/net/*; do
		[ -e "$_md_n" ] && mmcli --report-kernel-event="action=remove,subsystem=net,name=${_md_n##*/}" >/dev/null 2>&1
	done
	for _md_n in "$_md_usb":*/usbmisc/cdc-wdm*; do
		[ -e "$_md_n" ] && mmcli --report-kernel-event="action=remove,subsystem=usbmisc,name=${_md_n##*/}" >/dev/null 2>&1
	done
	sleep 2
}

_mbimp_fail() {
	echo "MBIM+MM[$$] $3"
	proto_notify_error "$1" "$2"
	[ "$4" = block ] && proto_block_restart "$1"
	return 1
}

proto_mbimp_setup() {
	local interface="$1"
	local allow_partner allow_roaming apn auth delay device devpath password pincode username
	json_get_vars allow_partner allow_roaming apn auth delay device devpath password pincode username
	local dhcp dhcpv6 pdptype timeout
	json_get_vars dhcp dhcpv6 pdptype timeout
	local delegate ip4table ip6table mtu sourcefilter $PROTO_DEFAULT_OPTIONS
	json_get_vars delegate ip4table ip6table mtu sourcefilter $PROTO_DEFAULT_OPTIONS
	local ipv6
	[ ! -e /proc/sys/net/ipv6 ] && ipv6=0 || json_get_var ipv6 ipv6

	[ -n "$ctl_device" ] && device=$ctl_device
	if [ -n "$devpath" ]; then
		local _p
		device=""
		for _p in "$devpath"/usbmisc/cdc-wdm* "$devpath"/*/usbmisc/cdc-wdm* \
		    "$devpath"/*/wwan[0-9]*/wwan[0-9]*mbim* "$devpath"/*/*/wwan[0-9]*/wwan[0-9]*mbim*; do
			[ -e "$_p" ] || continue
			device="/dev/${_p##*/}"
			break
		done
	fi
	[ -n "$device" ] || { proto_set_available "$interface" 0; _mbimp_fail "$interface" NO_DEVICE "No control device specified"; return 1; }
	[ -c "$device" ] || { proto_set_available "$interface" 0; _mbimp_fail "$interface" NO_DEVICE "The control device $device does not exist"; return 1; }
	command -v mbimcli >/dev/null 2>&1 || { _mbimp_fail "$interface" NO_MBIMCLI "mbimcli is not installed (package mbim-utils)" block; return 1; }

	local devname ifname syspath
	devname="$(basename "$device")"
	syspath="$(readlink -f "/sys/class/usbmisc/$devname/device/" || readlink -f "/sys/class/wwan/$devname/device/")"
	ifname="$(ls "$syspath"/net 2>/dev/null | head -n 1)"
	[ -n "$ifname" ] || { proto_set_available "$interface" 0; _mbimp_fail "$interface" NO_IFNAME "Failed to find the network interface of $device"; return 1; }
	[ -n "$apn" ] || { _mbimp_fail "$interface" NO_APN "No APN specified" block; return 1; }

	local _MBIMP_ID="" usb_id=""
	if [ -f "${syspath%/*}/idVendor" ]; then
		local bound
		bound=$(uci -q get "network.$interface.modem_path")
		if [ -n "$bound" ] && [ -z "$devpath" ]; then
			case "$syspath" in
				*/"$bound"/"$bound":*) ;;
				*) _mbimp_fail "$interface" NO_DEVICE "Control device belongs to another USB port"; return 1 ;;
			esac
		fi
		_MBIMP_ID=$(_mbimp_identity "$device") || return 1
		[ "${_MBIMP_ID%%/*}" = "${syspath##*/}" ] || return 1
		usb_id="$(cat "${syspath%/*}/idVendor"):$(cat "${syspath%/*}/idProduct")"
	fi
	if [ -x /usr/share/5gmodem/simwait.sh ] && ! /usr/share/5gmodem/simwait.sh check-interface "$interface"; then
		proto_notify_error "$interface" SIM_MISSING
		proto_block_restart "$interface"
		return 1
	fi

	[ -n "$delay" ] && sleep "$delay"
	[ -z "$_MBIMP_ID" ] || [ "$(_mbimp_identity "$device")" = "$_MBIMP_ID" ] || return 1
	[ -n "$timeout" ] || timeout=30
	_MBIMP_DEV="$device"
	local usbdev="${syspath%/*}"
	if [ -f "$usbdev/idVendor" ]; then
		usbdev="/sys/bus/usb/devices/${usbdev##*/}"
	else
		usbdev=""
	fi
	_mbimp_mm_detach "$usbdev"
	_mbimp_proxy acquire "$interface" "${_MBIMP_ID:-nonusb}" || return 1
	uci_set_state network "$interface" mbimp_identity "${_MBIMP_ID:-nonusb}"
	uci_set_state network "$interface" mbimp_device "$device"

	local out
	echo "MBIM+MM[$$] Reading capabilities"
	if ! _mbimp_caps "$usb_id"; then
		_mbimp_proxy release "$interface" "${_MBIMP_ID:-nonusb}"
		_mbimp_fail "$interface" NO_CAPS "Failed to read modem caps"
		return 1
	fi

	if [ -n "$pincode" ]; then
		echo "MBIM+MM[$$] Sending pin"
		out=$(_mbimp_cli 20 --enter-pin="$pincode")
	fi
	echo "MBIM+MM[$$] Checking pin"
	out=$(_mbimp_cli 20 --query-pin-state)
	if [ "$(_mbimp_field 'PIN state' "$out")" = "locked" ]; then
		case "$(_mbimp_field 'PIN type' "$out")" in
			pin1|puk1|'')
				echo device-locked > "/tmp/5gmodem/mbimp_sim_$interface"
				_mbimp_fail "$interface" PIN_FAILED "PIN required" block
				return 1 ;;
		esac
	fi

	echo "MBIM+MM[$$] Checking subscriber"
	local n=0 ready=""
	while :; do
		if [ -f "/tmp/5gmodem/simwait/$interface" ] && /usr/share/5gmodem/simwait.sh blocked "$interface"; then
			proto_notify_error "$interface" SIM_MISSING
			proto_block_restart "$interface"
			return 1
		fi
		out=$(_mbimp_cli 20 --query-subscriber-ready-status)
		ready=$(_mbimp_field 'Ready state' "$out")
		[ "$ready" = "initialized" ] && { rm -f "/tmp/5gmodem/mbimp_sim_$interface"; break; }
		n=$((n + 3))
		[ "$n" -ge "$timeout" ] && case "$ready" in
			sim-not-inserted|bad-sim|device-locked|failure) echo "$ready" > "/tmp/5gmodem/mbimp_sim_$interface" ;;
		esac
		[ "$n" -ge "$timeout" ] && { _mbimp_fail "$interface" NO_SUBSCRIBER "Subscriber init failed (${ready:-no answer})"; return 1; }
		sleep 3
	done

	echo "MBIM+MM[$$] Register with network"
	local reg="" ok=0
	n=0
	while :; do
		if [ "$(_mbimp_field 'Software radio state' "$(_mbimp_cli 10 --query-radio-state)")" = "off" ]; then
			echo "MBIM+MM[$$] Radio is off - turning it on"
			_mbimp_cli 20 --set-radio-state=on >/dev/null 2>&1
		fi
		out=$(_mbimp_cli 20 --query-registration-state)
		reg=$(_mbimp_field 'Register state' "$out")
		case "$reg" in
			home) ok=1 ;;
			roaming) [ "$allow_roaming" = 1 ] && ok=1 || ok=2 ;;
			partner) [ "$allow_partner" = 1 ] && ok=1 || ok=2 ;;
		esac
		[ "$ok" != 0 ] && break
		n=$((n + 3))
		[ "$n" -ge "$timeout" ] && break
		sleep 3
	done
	if [ "$ok" = 2 ]; then
		_mbimp_fail "$interface" ROAMING_NOT_ALLOWED "Registered in $reg, but roaming is not allowed" block
		return 1
	fi
	if [ "$ok" != 1 ]; then
		_mbimp_fail "$interface" NO_REGISTRATION "Registration failed (state: ${reg:-no answer})"
		return 1
	fi
	echo "MBIM+MM[$$] Registered ($reg, $(_mbimp_field 'Provider name' "$out"))"

	echo "MBIM+MM[$$] Attach to network"
	local pss
	out=$(_mbimp_cli 20 --query-packet-service-state)
	pss=$(_mbimp_field 'Packet service state' "$out")
	if [ "$pss" != "attached" ]; then
		out=$(_mbimp_cli 30 --attach-packet-service)
		pss=$(_mbimp_field 'Packet service state' "$out")
		if [ "$pss" != "attached" ]; then
			echo "MBIM+MM[$$] The modem did not confirm the packet attach (${pss:-no answer}) - trying to connect anyway"
			printf '%s\n' "$out" | grep -iE "error|fail" | head -n 2
		fi
	fi

	pdptype=$(echo "$pdptype" | awk '{print tolower($0)}')
	[ "$ipv6" = 0 ] && pdptype="ipv4"
	case "$pdptype" in ipv4|ipv6|ipv4v6) ;; *) pdptype="ipv4" ;; esac
	local cstr="apn=$apn,ip-type=$pdptype"
	case "$(echo "$auth" | awk '{print tolower($0)}')" in
		pap) cstr="$cstr,auth=PAP" ;;
		chap) cstr="$cstr,auth=CHAP" ;;
		mschapv2) cstr="$cstr,auth=MSCHAPV2" ;;
	esac
	[ -n "$username" ] && cstr="$cstr,username=$username"
	[ -n "$password" ] && cstr="$cstr,password=$password"

	echo "MBIM+MM[$$] Connect to network"
	out=$(_mbimp_cli 20 --query-connection-state=0)
	if [ "$(_mbimp_field 'Activation state' "$out")" = "activated" ]; then
		_mbimp_cli 20 --disconnect=0 >/dev/null 2>&1
	fi
	out=$(_mbimp_cli 60 --connect="$cstr")
	if [ "$(_mbimp_field 'Activation state' "$out")" != "activated" ]; then
		echo "$out" | grep -iE "error|fail" | head -n 2
		_mbimp_fail "$interface" CONNECT_FAILED "Failed to connect bearer"
		return 1
	fi
	local iptype
	iptype=$(_mbimp_field 'IP type' "$out")
	echo "MBIM+MM[$$] Connected (ip type: $iptype)"

	local cfg
	cfg=$(_mbimp_cli 20 --query-ip-configuration=0)
	local zone
	zone="$(fw3 -q network "$interface" 2>/dev/null)"

	echo "MBIM+MM[$$] Setting up $ifname"

	[ -z "$dhcp" ] && dhcp="auto"
	[ -z "$dhcpv6" ] && dhcpv6="auto"

	local a s v4addr v6addr v4static="" v6static="" gw
	[ "$iptype" != "ipv6" ] && {
		v4addr=$(_mbimp_ipcfg "$cfg" 4 "IP [")
		[ -n "$v4addr" ] && [ "$dhcp" != 1 ] && v4static=1
	}
	[ "$iptype" != "ipv4" ] && {
		v6addr=$(_mbimp_ipcfg "$cfg" 6 "IP [")
		[ -n "$v6addr" ] && [ "$dhcpv6" != 1 ] && v6static=1
	}

	# A replacement can inherit both the tty and the network device name.
	if [ -n "$_MBIMP_ID" ] && { [ "$(_mbimp_identity "$device")" != "$_MBIMP_ID" ] ||
	   [ ! -e "$syspath/net/$ifname" ]; }; then
		_mbimp_proxy release "$interface" "$_MBIMP_ID"
		_mbimp_fail "$interface" NO_DEVICE "USB device changed during setup"
		return 1
	fi
	proto_init_update "$ifname" 1
	if [ -n "$v4static" ]; then
		for a in $v4addr; do
			case "$a" in */*) proto_add_ipv4_address "${a%/*}" "${a#*/}" ;; *) proto_add_ipv4_address "$a" 32 ;; esac
		done
		gw=$(_mbimp_ipcfg "$cfg" 4 "Gateway" | head -n 1)
		proto_add_ipv4_route "0.0.0.0" 0 "$gw"
		[ "$peerdns" = 0 ] || for s in $(_mbimp_ipcfg "$cfg" 4 "DNS ["); do proto_add_dns_server "$s"; done
	fi
	if [ -n "$v6static" ]; then
		for a in $v6addr; do
			case "$a" in */*) proto_add_ipv6_address "${a%/*}" "${a#*/}"; proto_add_ipv6_prefix "$a" ;; *) proto_add_ipv6_address "$a" 128 ;; esac
		done
		gw=$(_mbimp_ipcfg "$cfg" 6 "Gateway" | head -n 1)
		proto_add_ipv6_route "::" 0 "$gw"
		[ "$peerdns" = 0 ] || for s in $(_mbimp_ipcfg "$cfg" 6 "DNS ["); do proto_add_dns_server "$s"; done
	fi
	proto_send_update "$interface"

	[ "$iptype" != "ipv6" ] && [ -z "$v4static" ] && [ "$dhcp" != 0 ] && {
		echo "MBIM+MM[$$] Starting DHCP on $ifname"
		json_init
		json_add_string name "${interface}_4"
		json_add_string ifname "@$interface"
		json_add_string proto "dhcp"
		[ "$peerdns" = 0 -a "$dhcp" != 1 ] || {
			json_add_array dns
			for s in $(_mbimp_ipcfg "$cfg" 4 "DNS ["); do json_add_string "" "$s"; done
			json_close_array
		}
		proto_add_dynamic_defaults
		[ -n "$zone" ] && json_add_string zone "$zone"
		[ -n "$ip4table" ] && json_add_string ip4table "$ip4table"
		json_close_object
		ubus call network add_dynamic "$(json_dump)"
	}

	[ "$iptype" != "ipv4" ] && [ -z "$v6static" ] && [ "$dhcpv6" != 0 ] && {
		echo "MBIM+MM[$$] Starting DHCPv6 on $ifname"
		json_init
		json_add_string name "${interface}_6"
		json_add_string ifname "@$interface"
		json_add_string proto "dhcpv6"
		json_add_string extendprefix 1
		[ "$delegate" = "0" ] && json_add_boolean delegate "0"
		[ "$sourcefilter" = "0" ] && json_add_boolean sourcefilter "0"
		[ "$peerdns" = 0 -a "$dhcpv6" != 1 ] || {
			json_add_array dns
			for s in $(_mbimp_ipcfg "$cfg" 6 "DNS ["); do json_add_string "" "$s"; done
			json_close_array
		}
		proto_add_dynamic_defaults
		[ -n "$zone" ] && json_add_string zone "$zone"
		[ -n "$ip6table" ] && json_add_string ip6table "$ip6table"
		json_close_object
		ubus call network add_dynamic "$(json_dump)"
	}

	if [ -z "$mtu" ]; then
		mtu=$(_mbimp_ipcfg "$cfg" 4 "MTU" | head -n 1)
		[ -n "$mtu" ] || mtu=$(_mbimp_ipcfg "$cfg" 6 "MTU" | head -n 1)
	fi
	case "$mtu" in
		''|*[!0-9]*) ;;
		*) [ "$mtu" -ge 576 ] && { echo "MBIM+MM[$$] Setting MTU of $ifname to $mtu"; ip link set "$ifname" mtu "$mtu" 2>/dev/null; } ;;
	esac

	[ -x "$MBIMP_KEEPER" ] && proto_run_command "$interface" "$MBIMP_KEEPER" "$device" "$interface" "$usbdev" "$_MBIMP_ID"
}

proto_mbimp_teardown() {
	local interface="$1"
	local device
	device="$(uci_get_state network "$interface" mbimp_device)"
	local identity _MBIMP_ID=""
	identity=$(uci_get_state network "$interface" mbimp_identity)
	[ "$identity" = nonusb ] || _MBIMP_ID="$identity"
	echo "MBIM+MM[$$] Stopping network"
	proto_kill_command "$interface"
	if [ -n "$identity" ] && [ "$(cat "/tmp/5gmodem/mbimp-proxy/use.$interface" 2>/dev/null)" = "$identity" ] &&
	   [ -n "$device" ] && [ -c "$device" ] && command -v mbimcli >/dev/null 2>&1; then
		_MBIMP_DEV="$device"
		_mbimp_cli 15 --disconnect=0 >/dev/null 2>&1
	fi
	uci_revert_state network "$interface" mbimp_device
	uci_revert_state network "$interface" mbimp_identity
	_mbimp_proxy release "$interface" "$identity"
	# netifd owns the down transition and rejects notify_proto in TEARDOWN.
	return 0
}

[ -n "$INCLUDE_ONLY" ] || add_protocol mbimp
