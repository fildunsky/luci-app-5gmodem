#!/bin/sh

RES=/usr/share/5gmodem
CFG=5gmodem
RUN=/var/run/5gmodem-mm-inhibit

. /usr/share/5gmodem/lib.sh

# A saved MM profile is not evidence that the modem on another port needs MM.
# Rebinding belongs to resolve/autosetup, which checks ownership before updating UCI.
_mm_candidate() {
	local iface="$1" path="$2" sec owner proto kind intf cls="" expected actual
	[ -n "$path" ] || return 1
	# A disk or hub can occupy the former modem port.
	for intf in "/sys/bus/usb/devices/$path":*/bInterfaceClass; do
		[ -r "$intf" ] || break
		read -r cls < "$intf"
		case "$cls" in 08|09) ;; *) cls=""; break ;; esac
	done
	[ -z "$cls" ] || return 1
	sec=$(secname "$path")
	[ "$(uci5g_get "$sec" mm_exclude)" != 1 ] || return 1
	owner=$(uci5g_get "$sec" network)
	[ -z "$owner" ] || [ "$owner" = "$iface" ] || return 1
	expected=$(ucinet_get "$iface" modem_imei)
	actual=$(uci5g_get "$sec" imei)
	[ -z "$expected" ] || [ -z "$actual" ] || [ "$actual" = "$expected" ] || return 1
	kind=$(uci5g_get "$sec" kind)
	case "$kind" in hilink|tether|fg360) return 1 ;; esac
	proto=$(uci5g_get "$sec" iface_proto)
	if [ -z "$owner" ] && proto_in nomm "$proto"; then return 1; fi
	return 0
}

_mm_attached() {
	local iface="$1" proto="$2" dev path sec node
	dev=$(ucinet_get "$iface" device)
	path=$(ucinet_get "$iface" modem_path)
	[ -n "$path" ] || path=$(ucinet_get "$iface" usbpath)
	if [ -z "$path" ]; then
		sec=$(sec_for_iface "$iface")
		[ -z "$sec" ] || path=$(uci5g_get "$sec" path)
	fi
	if proto_in proxy "$proto"; then
		[ -f /lib/netifd/proto/mbimp.sh ] && [ -c "$dev" ] || return 1
		node=$(readlink -f "/sys/class/usbmisc/${dev##*/}/device" 2>/dev/null)
		if [ -n "$path" ]; then
			case "$node" in */"$path"/*) ;; *) return 1 ;; esac
		elif [ -n "$node" ]; then
			node=${node%/*}; path=${node##*/}
		else
			return 0
		fi
	elif [ -n "$path" ]; then
		usb_path_present "$path" || return 1
	else
		case "$dev" in
			/sys/*) [ -e "$dev" ] || return 1; path=${dev##*/} ;;
			qcom-soc)
				for node in /sys/bus/platform/devices/*/remoteproc; do
					[ -d "$node" ] || continue
					node=${node%/*}
					_mm_candidate "$iface" "${node##*/}" && return 0
				done
				return 1 ;;
			*)
				# Unbound third-party profiles may use an opaque MM UID.
				# Never wake MM just for a known direct or excluded device.
				for path in $("$RES/listmodems.sh" 2>/dev/null | jsonfilter -e '@[*].path'); do
					usb_path_present "$path" && _mm_candidate "$iface" "$path" && return 0
				done
				return 1 ;;
		esac
	fi
	_mm_candidate "$iface" "$path"
}

mm_needed() {
	local iface proto pf
	_MM_TEMPORARY=1
	for pf in "$RUN"/*.pause; do [ -e "$pf" ] && return 0; done
	# Take fresh snapshots even on the final check immediately before stop.
	_UCINET_SNAP=$(uci -q show network) || return 2
	[ -n "$_UCINET_SNAP" ] || return 2
	_UCI5G_SNAP=$(uci -q show 5gmodem) || return 2
	_MM_IFACES=$(printf '%s\n' "$_UCINET_SNAP" | sed -nE "s/^network\\.([^.]+)\\.proto='?($(proto_re mm))'?\$/\\1/p")
	for iface in $_MM_IFACES; do
		mm_auto_allowed "$iface" || continue
		proto=$(ucinet_get "$iface" proto)
		_mm_attached "$iface" "$proto" && { _MM_TEMPORARY=0; return 0; }
	done
	# An explicit manual dial or a transition in netifd must survive even if
	# its saved profile is disabled or being moved between ports.
	for iface in $_MM_IFACES; do
		iface_up_or_dialing "$iface" || continue
		_running && return 0
		# A stale netifd status alone must never reactivate a stopped daemon.
		case "$(ucinet_get "$iface" auto)" in 0|false|off|no) ;; *) continue ;; esac
		mm_auto_allowed "$iface" manual || continue
		_mm_attached "$iface" "$(ucinet_get "$iface" proto)" && return 0
	done
	return 1
}

_running() {
	pidof ModemManager >/dev/null 2>&1
}

case "$1" in
	check)
		mm_needed
		case "$?" in
			0) _n=1 ;;
			1) _n=0 ;;
			*) echo '{"error":"config"}'; exit 1 ;;
		esac
		_r=0; _running && _r=1
		printf '{"needed":%d,"running":%d}\n' "$_n" "$_r"
		;;
	apply|grace|boot|"")
		# Serialize the hotplug, configuration and periodic workers. Keep the
		# lock out of procd children by closing it in the init script.
		exec 8>/tmp/5gmodem/mmneed.lock || exit 1
		flock 8 || exit 1
		mm_needed
		_need=$?
		[ "$_need" -le 1 ] || exit 0
		if [ "$_need" = 0 ]; then
			rm -f /tmp/5gmodem/mmneed_idle
			[ "$1" != boot ] || exit 0
			[ "$_MM_TEMPORARY" = 1 ] || /etc/init.d/modemmanager enabled >/dev/null 2>&1 ||
				/etc/init.d/modemmanager enable 8>&- >/dev/null 2>&1
			if ! _running; then
				/etc/init.d/modemmanager start 8>&- >/dev/null 2>&1 || exit 1
				logger -t 5gmodem "ModemManager started: a connected modem is managed by it"
			fi
		else
			# Do not leave an unconditional start queued for the next boot.
			# Changing the boot link does not interrupt an existing connection.
			if [ -n "$_MM_IFACES" ] || printf '%s\n' "$_UCINET_SNAP" | grep -qE "\.proto='($(proto_re direct)|fibocom|xmm|atc)'"; then
				/etc/init.d/modemmanager enabled >/dev/null 2>&1 &&
					/etc/init.d/modemmanager disable 8>&- >/dev/null 2>&1
			fi
			[ "$1" != boot ] || exit 0
			_mi_ok=1
			if [ "$2" != now ]; then
				_mi_now=$(cut -d. -f1 /proc/uptime)
				_mi_was=$(cat /tmp/5gmodem/mmneed_idle 2>/dev/null)
				case "$_mi_was" in
					''|*[!0-9]*) echo "$_mi_now" > /tmp/5gmodem/mmneed_idle; _mi_ok=0 ;;
					*) [ "$_mi_was" -le "$_mi_now" ] && [ $((_mi_now - _mi_was)) -lt 300 ] && _mi_ok=0 ;;
				esac
			fi
			[ "$2" != now ] && [ "$(cut -d. -f1 /proc/uptime)" -lt 300 ] && _mi_ok=0
			if [ "$_mi_ok" = 1 ] && _running; then
				sleep 3
				mm_needed
				[ "$?" = 1 ] || exit 0
				rm -f /tmp/5gmodem/mmneed_idle
				/etc/init.d/modemmanager stop 8>&- >/dev/null 2>&1 || exit 1
				logger -t 5gmodem "ModemManager stopped: no connected modem is managed by it"
			fi
		fi
		;;
esac
exit 0
