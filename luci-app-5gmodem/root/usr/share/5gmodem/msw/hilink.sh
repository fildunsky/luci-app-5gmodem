is_hilink() {
	local sec saved port
	usb_has_wdm "$1" && return 1
	if usb_web_link "$1" && [ "$USB_WEB_MODE" != probe ]; then
		return 0
	fi
	# On these sticks the tty can arrive before Ethernet. Leave it to the
	# web setup path until the data interface appears.
	case "$USB_WEB_MODE" in
		mixed|hybrid)
			for port in /sys/bus/usb/devices/"$1":*/net/*; do
				[ ! -e "$port" ] || return 1
			done
			return 0 ;;
		rndis) return 1 ;;
	esac
	# A dynamically probed panel may have acquired debug ports.
	sec=$(secname "$1")
	saved=$(uci -q get "$CFG.$sec.vidpid")
	[ -n "$saved" ] && [ "$saved" = "$USB_WEB_ID" ] &&
		[ "$(uci -q get "$CFG.$sec.kind")" = hilink ] &&
		hilink_netdev "$1" >/dev/null
}

# Older installs can have a working DHCP client with a missing or stale
# phone tag. Repair only the metadata on that same modem and interface.
restore_web_dhcp() {
	local path="$1" sec="$2" iface="$3" net api
	[ -n "$iface" ] && usb_web_link "$path" && [ "$USB_WEB_EXACT" = 1 ] || return 1
	net=$USB_WEB_NET api=$USB_WEB_API
	[ "$(uci -q get "$CFG.$sec.vidpid")" = "$USB_WEB_ID" ] || return 1
	[ "$(uci -q get "network.$iface.proto")" = dhcp ] &&
		[ "$(uci -q get "network.$iface.device")" = "$net" ] || return 1
	iface_owned_by "$iface" "$path" "$(uci -q get "$CFG.$sec.imei")" || return 1
	uci -q set "$CFG.$sec.kind=hilink"
	uci -q set "$CFG.$sec.netdev=$net"
	uci -q set "$CFG.$sec.iface_proto=dhcp"
	uci -q delete "$CFG.$sec.tether"
	[ "$api" = mt60 ] && uci -q set "$CFG.$sec.hl_api=zte"
	if [ "$(uci -q get "network.$iface.modem_kind")" = tether ]; then
		uci -q delete "network.$iface.modem_kind"
		uci -q delete "network.$iface.modem_tether"
		uci -q commit network
	fi
	uci -q commit "$CFG"
}

is_tether() {
	is_iphone "$1" && return 0
	known_modem_path "$1" && return 1
	[ "$(uci -q get "$CFG.$(secname "$1").kind")" = "tether" ] && return 0
	_it_d="/sys/bus/usb/devices/$1"
	[ -f "$_it_d/idVendor" ] || return 1
	android_phone_path "$1" || for _it_p in "$_it_d"/*:*/ttyUSB* "$_it_d"/*:*/tty/tty* "$_it_d"/*:*/usbmisc/*; do
		[ -e "$_it_p" ] && return 1
	done
	openstick_netdev "$_it_d" >/dev/null && return 0
	_it_cdc=""
	for _it_i in "$_it_d"/*:*; do
		[ -f "$_it_i/bInterfaceClass" ] || continue
		case "$(cat "$_it_i/bInterfaceClass" 2>/dev/null)/$(cat "$_it_i/bInterfaceSubClass" 2>/dev/null)/$(cat "$_it_i/bInterfaceProtocol" 2>/dev/null)" in
			ef/04/01|e0/01/03) return 0 ;;
			02/0d/*|02/06/*) _it_cdc=1 ;;
		esac
	done
	[ -n "$_it_cdc" ] || return 1
	read -r _it_v < "$_it_d/idVendor"
	tether_cdc_vid "$_it_v" || return 1
	hilink_netdev "$1" >/dev/null
}

tether_netdev() {
	if is_iphone "$1"; then iphone_netdev "$1"; else hilink_netdev "$1"; fi
}

ucitx_take() {
	_ut_n=0
	exec 6>/tmp/5gmodem/ucitx.lock 2>/dev/null || return 1
	while ! flock -n 6 2>/dev/null; do
		_ut_n=$((_ut_n + 1))
		[ "$_ut_n" -ge 20 ] && { logger -t 5gmodem "ucitx: lock is busy for 20 s - writing without it"; return 1; }
		sleep 1
	done
	return 0
}

ucitx_drop() {
	flock -u 6 2>/dev/null
	exec 6>&- 2>/dev/null
}

iface_user_off() {
	[ "$(uci -q get "network.$1.disabled")" = 1 ] && return 0
	[ "$(uci -q get "network.$1.auto")" = 0 ] || return 1
	[ "$(uci -q get "network.$1.modem_swapped")" = 1 ] && return 1
	[ "$(uci -q get "network.$1.modem_parked")" = 1 ] && return 1
	return 0
}

hilink_netdev() {
	if usb_web_link "$1"; then
		echo "$USB_WEB_NET"
		return 0
	fi
	for _hd in /sys/bus/usb/devices/"$1":*/net/*; do
		[ -e "$_hd" ] || continue
		basename "$_hd"; return 0
	done
	return 1
}

# A phone must not take the default route from the uplinks the router already has: it goes after the last of them (the
# rule mkiface.sh applies to modems). With no uplink metrics at all it keeps the historical 20.
tether_def_metric() {
	_td_v=20
	_td_z=$(uci -q show firewall 2>/dev/null | sed -n "s/^firewall\.\([^.]*\)\.name='wan'\$/\1/p" | head -1)
	for _td_n in $([ -n "$_td_z" ] && uci -q get "firewall.$_td_z.network"); do
		[ "$_td_n" = "$1" ] && continue
		_td_m=$(uci -q get "network.$_td_n.metric")
		case "$_td_m" in ''|*[!0-9]*) continue ;; esac
		[ $((_td_m + 10)) -gt "$_td_v" ] && _td_v=$((_td_m + 10))
	done
	echo "$_td_v"
}

# A user may already have created a DHCP client on the stick before it was
# recognised. Only reuse a dedicated, unclaimed modem interface on this netdev.
hilink_manual_dhcp() {
	local candidate _UCINET_SNAP
	[ -n "$1" ] || return 1
	ucinet_snapshot
	for candidate in $(printf '%s\n' "$_UCINET_SNAP" | sed -n 's/^network\.\(modem[0-9]*\)=interface$/\1/p'); do
		case "$_UCINET_SNAP" in *"$_UCI_NL"network."$candidate".modem_*) continue ;; esac
		[ "$(ucinet_get "$candidate" device)" = "$1" ] || continue
		[ "$(ucinet_get "$candidate" proto)" = dhcp ] || continue
		[ -z "$(sec_for_iface "$candidate")" ] || continue
		echo "$candidate"
		return 0
	done
	return 1
}

setup_hilink() {
	_hp="$1"; _hd="$2"; _hkind="${3:-hilink}"
	ucitx_take; _h_lk=$?
	_hsec=$(ensure_section "$_hp")
	uci -q set "$CFG.$_hsec.kind=$_hkind"
	_htos=""
	if [ "$_hkind" = tether ]; then
		_htos=$(tether_os "$_hp") && uci -q set "$CFG.$_hsec.tether=$_htos"
		# A phone has no AT modem behind it. A port left from the time it was taken for one (Samsung's CDC-ACM
		# service port) must not stay as the section's AT port.
		_h_oat=$(uci -q get "$CFG.$_hsec.at_port")
		if [ -n "$_h_oat" ]; then
			uci -q delete "$CFG.$_hsec.at_port"
			[ "$(uci -q get "$CFG.@5gmodem[0].at_port")" = "$_h_oat" ] && uci -q delete "$CFG.@5gmodem[0].at_port"
		fi
	else
		uci -q delete "$CFG.$_hsec.tether" 2>/dev/null
	fi
	uci -q set "$CFG.$_hsec.netdev=$_hd"
	_hif=$(uci -q get "$CFG.$_hsec.network")
	[ -n "$_hif" ] || _hif=$(iface_for_imei "$(imei_for_path "$_hp")")
	if [ -z "$_hif" ] && [ "$_hkind" = hilink ]; then
		_hif=$(hilink_manual_dhcp "$_hd")
	fi
	if [ -z "$_hif" ]; then
		_hn=1; _hif="modem"
		while uci -q get "network.$_hif" >/dev/null 2>&1; do
			_hn=$((_hn + 1)); _hif="modem$_hn"
		done
	fi
	_h_pre=$(uci -q show "network.$_hif" 2>/dev/null | grep -v "\.modem_tether=")
	_h_off=""
	[ -n "$_h_pre" ] && iface_user_off "$_hif" && _h_off=1
	uci -q set "network.$_hif=interface"
	uci -q set "network.$_hif.proto=dhcp"
	uci -q set "network.$_hif.device=$_hd"
	if [ "$_hkind" = hilink ] && olax_mt60_usb "$_hp"; then
		uci -q set "$CFG.$_hsec.hl_api=zte"
		uci -q get "network.$_hif.sendclientid" >/dev/null ||
			uci -q set "network.$_hif.sendclientid=hardware"
	fi
	for _hk in apn pdptype usbpath auth username password devpath allow_roaming; do
		uci -q delete "network.$_hif.$_hk" 2>/dev/null
	done
	if [ -z "$(uci -q get "network.$_hif.metric")" ]; then
		if [ "$_hkind" = tether ]; then
			uci -q set "network.$_hif.metric=$(tether_def_metric "$_hif")"
		else
			uci -q set "network.$_hif.metric=20"
		fi
	fi
	[ -n "$_h_off" ] || uci -q delete "network.$_hif.auto" 2>/dev/null
	uci -q delete "network.$_hif.modem_swapped" 2>/dev/null
	uci -q delete "network.$_hif.modem_parked" 2>/dev/null
	uci -q delete "network.$_hif.modem_stale" 2>/dev/null
	if [ "$_hkind" = tether ]; then
		uci -q set "network.$_hif.modem_kind=tether"
		uci -q set "network.$_hif.modem_tether=$_htos"
	else
		uci -q delete "network.$_hif.modem_kind" 2>/dev/null
		uci -q delete "network.$_hif.modem_tether" 2>/dev/null
	fi
	uci -q commit network
	stamp_iface_owner "$_hif" "$_hp"
	_hz=$(uci show firewall 2>/dev/null | sed -n "s/^firewall\.\([^.]*\)\.name='wan'\$/\1/p" | head -1)
	if [ -n "$_hz" ]; then
		case " $(uci -q get "firewall.$_hz.network") " in
			*" $_hif "*) ;;
			*) case "$(uci -q show "firewall.$_hz.network" 2>/dev/null)" in
				*"' '"*) ;;
				*=\'*\ *\')
					_hzl=$(uci -q get "firewall.$_hz.network" | tr -d "'\"")
					uci -q delete "firewall.$_hz.network"
					for _hze in $_hzl; do uci -q add_list "firewall.$_hz.network=$_hze"; done ;;
			   esac
			   uci -q add_list "firewall.$_hz.network=$_hif"
			   uci -q commit firewall
			   logger -t 5gmodem "$_hkind: $_hif added to the wan zone" ;;
		esac
	fi
	uci -q set "$CFG.$_hsec.network=$_hif"
	drop_stale_ifaces "$_hp" "$_hif"
	uci -q set "$CFG.$_hsec.iface_proto=dhcp"
	uci -q commit "$CFG"
	[ "$_h_lk" = 0 ] && ucitx_drop
	_h_post=$(uci -q show "network.$_hif" 2>/dev/null | grep -v "\.modem_tether=")
	_h_live=$(ubus call "network.interface.$_hif" status 2>/dev/null)
	_h_skip=""
	case "$_h_live" in
		*'"up": true'*)
			case "$_h_live" in
				*"\"l3_device\": \"$_hd\""*)
					[ "$_h_pre" = "$_h_post" ] && _h_skip=1 ;;
			esac ;;
	esac
	if [ -n "$_h_off" ]; then
		logger -t 5gmodem "$_hkind: $_hp ($_hd) -> interface $_hif is turned off by the user - device updated, not bringing it up"
	elif [ -n "$_h_skip" ]; then
		logger -t 5gmodem "$_hkind: $_hp ($_hd) is already up on interface $_hif - leaving it alone"
	else
		ifup "$_hif" >/dev/null 2>&1
		logger -t 5gmodem "$_hkind: $_hp ($_hd) -> interface $_hif (dhcp)"
	fi
	echo "$_hif"
}

tether_web_recheck() {
	_tw_n=0
	while [ "$_tw_n" -lt 12 ]; do
		sleep 5
		_tw_n=$((_tw_n + 1))
		usb_path_present "$1" || return 0
		[ "$(uci -q get "$CFG.$(secname "$1").kind")" = tether ] || return 0
		_tw_r=$("$RES/hilink.sh" probe "$1" 2>/dev/null)
		case "$_tw_r" in
			*'"hilink":1'*)
				_tw_c=$(printf '%s' "$_tw_r" | jsonfilter -e '@.classify' 2>/dev/null)
				[ "$_tw_c" = zte ] && uci -q set "$CFG.$(secname "$1").hl_api=zte"
				setup_hilink "$1" "$2" hilink >/dev/null
				rm -f /tmp/5gmodem/listmodems.cache /tmp/5gmodem/listmodems.stamp 2>/dev/null
				logger -t 5gmodem "tether: $1 answers a modem web API (${_tw_c:-unknown}) - it is a stick, not a phone"
				return 0 ;;
		esac
	done
}

_ad_hastty() {
	for _ht in /sys/bus/usb/devices/"$1":*/ttyUSB* /sys/bus/usb/devices/"$1":*/tty/tty*; do
		[ -e "$_ht" ] && return 0
	done
	return 1
}

try_at_debug() {
	olax_mt60_usb "$1" && return 1
	_ad_sec=$(secname "$1")
	[ "$(uci -q get "$CFG.$_ad_sec.at_debug")" = "0" ] && return 1
	hl_brovi "$_ad_sec" && return 1
	if usb_web_path "$1"; then
		case "$USB_WEB_API" in yota|netgear|asr|at) return 1 ;; esac
	fi
	[ -n "$("$RES/listmodems.sh" 2>/dev/null | jsonfilter -e "@[@.path=\"$1\"].tty[0]" 2>/dev/null)" ] && return 1
	_ad_w=0
	while [ "$_ad_w" -lt 25 ]; do
		"$RES/hilink.sh" probe "$1" 2>/dev/null | grep -q '"hilink":1' && break
		sleep 3
		_ad_w=$((_ad_w + 1))
	done
	if [ -z "$(uci -q get "$CFG.$_ad_sec.model")" ]; then
		case "$("$RES/hilink.sh" devname "$1" 2>/dev/null)" in
			*-325*)
				logger -t 5gmodem "hilink: $1 is a Brovi -325 (ASR), its debug AT port is silent - staying on the web API"
				return 1 ;;
		esac
	fi
	_ad_hastty "$1" && return 1
	_ad_ok=""
	_ad_t=0
	while [ "$_ad_t" -lt 3 ]; do
		"$RES/hilink.sh" mode debug "$1" 2>/dev/null | grep -q '"success":true' && { _ad_ok=1; break; }
		sleep 4
		_ad_t=$((_ad_t + 1))
	done
	[ -n "$_ad_ok" ] || return 1
	logger -t 5gmodem "hilink: $1 switched to debug mode (AT ports exposed)"
	_ad_n=0
	while [ "$_ad_n" -lt 40 ]; do
		sleep 1
		_ad_hastty "$1" && break
		_ad_n=$((_ad_n + 1))
	done
	"$RES/listmodems.sh" --refresh >/dev/null 2>&1
	"$RES/hilink.sh" connect "$1" >/dev/null 2>&1
	return 0
}
