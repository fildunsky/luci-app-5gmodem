#!/bin/sh

_NP_WN=""; _NP_WN_DONE=""
wan_nets() {
	[ -n "$_NP_WN_DONE" ] && { printf '%s\n' "$_NP_WN"; return; }
	uplink_nets "$_IFDUMP"
}
# list reads the uplink set twice; routes do not change there, so scan once
wan_nets_cache() { _NP_WN=$(wan_nets); _NP_WN_DONE=1; }

. /usr/share/5gmodem/atlock.sh
. /usr/share/5gmodem/lib.sh

_IFDUMP=""
ifdump_snapshot() { _IFDUMP=$(ubus call network.interface dump 2>/dev/null); }

_IFMAP=""
ifmap_build() {
	[ -n "$_IFDUMP" ] || return 0
	_IFMAP=$(printf '%s\n' "$_IFDUMP" | awk '
		function flush() { if (name != "") printf "%s|%s|%s|%s\n", name, up, dev, ip4 }
		/"interface": "/ {
			flush()
			name = $0; sub(/.*"interface": "/, "", name); sub(/".*/, "", name)
			up = "false"; dev = ""; ip4 = ""; inact = 0; want4 = 0; gotup = 0
			next
		}
		inact { next }
		/"inactive"/ { inact = 1; next }
		!gotup && /"up": / { up = ($0 ~ /true/) ? "true" : "false"; gotup = 1; next }
		dev == "" && /"l3_device": "/ {
			dev = $0; sub(/.*"l3_device": "/, "", dev); sub(/".*/, "", dev); next
		}
		/"ipv4-address": \[/ { if (ip4 == "" && $0 !~ /\]/) want4 = 1; next }
		/"ipv6-address"/ { want4 = 0 }
		want4 && /"address": "/ {
			ip4 = $0; sub(/.*"address": "/, "", ip4); sub(/".*/, "", ip4)
			want4 = 0; next
		}
		want4 && /\]/ { want4 = 0; next }
		END { flush() }
	' 2>/dev/null)
}
_IFNL='
'
_ifmap_get() {
	_imx="$_IFNL$_IFMAP$_IFNL"
	case "$_imx" in
		*"$_IFNL$1|"*) : ;;
		*) return 1 ;;
	esac
	_img="${_imx#*"$_IFNL$1|"}"
	_img="${_img%%"$_IFNL"*}"
	case "$2" in
		up)  printf '%s' "${_img%%|*}" ;;
		dev) _img="${_img#*|}"; printf '%s' "${_img%%|*}" ;;
		ip4) printf '%s' "${_img##*|}" ;;
	esac
	return 0
}

_NETMAP=""; _M5MAP=""
ucimap_build() {
	[ -n "$_UCINET_SNAP" ] && _NETMAP=$(printf '%s\n' "$_UCINET_SNAP" | awk '
		/^network\./ {
			line = substr($0, 9)
			dot = index(line, "."); if (!dot) next
			sec = substr(line, 1, dot - 1)
			rest = substr(line, dot + 1)
			eq = index(rest, "="); if (!eq) next
			key = substr(rest, 1, eq - 1)
			val = substr(rest, eq + 1)
			gsub(/^\x27|\x27$/, "", val)
			seen[sec] = 1
			if (key == "proto") p[sec] = val
			else if (key == "device") d[sec] = val
			else if (key == "disabled") x[sec] = val
			else if (key == "metric") m[sec] = val
		}
		END { for (s in seen) printf "%s|%s|%s|%s|%s\n", s, p[s], d[s], x[s], m[s] }
	' 2>/dev/null)
	[ -n "$_UCI5G_SNAP" ] && _M5MAP=$(printf '%s\n' "$_UCI5G_SNAP" | awk '
		/^5gmodem\.m_/ {
			line = substr($0, 9)
			dot = index(line, "."); if (!dot) next
			sec = substr(line, 1, dot - 1)
			rest = substr(line, dot + 1)
			eq = index(rest, "="); if (!eq) next
			key = substr(rest, 1, eq - 1)
			val = substr(rest, eq + 1)
			gsub(/^\x27|\x27$/, "", val)
			seen[sec] = 1
			if (key == "network") n[sec] = val
			else if (key == "path") pt[sec] = val
			else if (key == "parked") pk[sec] = val
			else if (key == "kind") k[sec] = val
		}
		END { for (s in seen) printf "%s|%s|%s|%s|%s\n", s, n[s], pt[s], pk[s], k[s] }
	' 2>/dev/null)
}
_map_field() {
	_mfx="$_IFNL$1$_IFNL"
	case "$_mfx" in
		*"$_IFNL$2|"*) : ;;
		*) return 1 ;;
	esac
	_mfv="${_mfx#*"$_IFNL$2|"}"
	_mfv="${_mfv%%"$_IFNL"*}"
	while [ "$3" -gt 1 ]; do set -- "$1" "$2" $(($3 - 1)); _mfv="${_mfv#*|}"; done
	printf '%s' "${_mfv%%|*}"
	return 0
}
_NP_WLS=""; _NP_WLS_DONE=""
_np_wlsnap() {
	[ -n "$_NP_WLS_DONE" ] || { _NP_WLS_DONE=1; _NP_WLS=$(uci -q show wireless 2>/dev/null); }
	printf '%s' "$_NP_WLS"
}

ucinet_get() {
	if [ -n "$_NETMAP" ]; then
		case "$2" in
			proto)    _map_field "$_NETMAP" "$1" 1; return ;;
			device)   _map_field "$_NETMAP" "$1" 2; return ;;
			disabled) _map_field "$_NETMAP" "$1" 3; return ;;
			metric)   _map_field "$_NETMAP" "$1" 4; return ;;
		esac
	fi
	if [ -n "$_UCINET_SNAP" ]; then
		_uci_snap_get "$_UCINET_SNAP" "network.$1.$2"
		return
	fi
	uci -q get "network.$1.$2" 2>/dev/null
}
uci5g_get() {
	if [ -n "$_M5MAP" ]; then
		case "$1" in m_*)
			case "$2" in
				network) _map_field "$_M5MAP" "$1" 1; return ;;
				path)    _map_field "$_M5MAP" "$1" 2; return ;;
				parked)  _map_field "$_M5MAP" "$1" 3; return ;;
				kind)    _map_field "$_M5MAP" "$1" 4; return ;;
			esac ;;
		esac
	fi
	if [ -n "$_UCI5G_SNAP" ]; then
		_uci_snap_get "$_UCI5G_SNAP" "5gmodem.$1.$2"
		return
	fi
	uci -q get "5gmodem.$1.$2" 2>/dev/null
}
_IFO_NAME=""; _IFO_DEV=""; _IFO_IP=""
_if_scan() {
	_IFO_NAME="$1"; _IFO_DEV=""; _IFO_IP=""
	[ -n "$1" ] || return 0
	if [ -n "$_IFMAP" ]; then
		_IFO_DEV=$(_ifmap_get "$1" dev)
		_IFO_IP=$(_ifmap_get "$1" ip4)
		return 0
	fi
	[ -n "$_IFDUMP" ] || return 0
	_ifo=$(printf '%s' "$_IFDUMP" | jsonfilter -e "@.interface[@.interface=\"$1\"]" 2>/dev/null)
	[ -n "$_ifo" ] || return 0
	_ifo="${_ifo%%\"inactive\"*}"
	case "$_ifo" in
		*'"l3_device": "'*) _ifx="${_ifo#*\"l3_device\": \"}"; _IFO_DEV="${_ifx%%\"*}" ;;
	esac
	case "$_ifo" in
		*'"ipv4-address": [ { "address": "'*)
			_ifx="${_ifo#*\"ipv4-address\": [ { \"address\": \"}"
			_IFO_IP="${_ifx%%\"*}" ;;
	esac
	return 0
}

ifup_state() {
	if [ -n "$_IFO_NAME" ] && [ "$1" = "$_IFO_NAME" ]; then
		case "$2" in
			'@["l3_device"]')              printf '%s\n' "$_IFO_DEV"; return ;;
			'@["ipv4-address"][0].address') printf '%s\n' "$_IFO_IP"; return ;;
		esac
	fi
	if [ -n "$_IFMAP" ]; then
		case "$2" in
			'@["l3_device"]')
				_ifmap_get "$1" dev; printf '\n'; return ;;
			'@["ipv4-address"][0].address')
				_ifmap_get "$1" ip4; printf '\n'; return ;;
		esac
	fi
	if [ -n "$_IFDUMP" ]; then
		printf '%s' "$_IFDUMP" \
			| jsonfilter -e "@.interface[@.interface=\"$1\"]${2#@}" 2>/dev/null | head -1
		return
	fi
	ifstatus "$1" 2>/dev/null | jsonfilter -e "$2" 2>/dev/null
}
json_esc() {
	case "$1" in
		*\\*|*\"*) printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' ;;
		*)         printf '%s' "$1" ;;
	esac
}

_svc_json() {
	_sv_r=0
	if [ -n "$1" ] && [ -x "/etc/init.d/$1" ]; then
		svc_running "$1" && _sv_r=1
	fi
	_sv_ver=""
	if [ -n "$1" ]; then
		_sv_vf="/tmp/5gmodem/svcver_$1"
		_sv_db=/lib/apk/db/installed
		[ -f "$_sv_db" ] || _sv_db=/usr/lib/opkg/status
		if [ -s "$_sv_vf" ] && [ ! "$_sv_db" -nt "$_sv_vf" ]; then
			read -r _sv_ver < "$_sv_vf"
		else
			if command -v opkg >/dev/null 2>&1; then
				_sv_ver=$(opkg list-installed "$1" 2>/dev/null \
					| awk '{sub(/-r[0-9]+$/, "", $3); print $3; exit}')
			else
				_sv_ver=$(apk info -v 2>/dev/null | grep "^$1-[0-9]" | head -1 \
					| sed "s/^$1-//; s/-r[0-9]*$//")
			fi
			printf '%s\n' "$_sv_ver" > "$_sv_vf"
		fi
	fi
	_sv_ip=""
	if [ "$1" = "zerotier" ] && [ "$_sv_r" = 1 ]; then
		for _sv_if in $(ls /sys/class/net 2>/dev/null | grep '^zt'); do
			_sv_ip=$(ip -4 -o addr show dev "$_sv_if" 2>/dev/null \
				| awk '{split($4, a, "/"); print a[1]; exit}')
			[ -n "$_sv_ip" ] && break
		done
	fi
	printf '{"running":%s,"version":"%s","ip":"%s"}' \
		"$_sv_r" "$(json_esc "$_sv_ver")" "$(json_esc "$_sv_ip")"
}

_LM_SNAP=""
lm_snapshot() { _LM_SNAP=$("/usr/share/5gmodem/listmodems.sh" 2>/dev/null); }
_lm() {
	[ -n "$_LM_SNAP" ] && { printf '%s' "$_LM_SNAP"; return; }
	"/usr/share/5gmodem/listmodems.sh" 2>/dev/null
}

iface_ip() {
	local name addr
	for name in "$1" "${1}_4" "${1}_6"; do
		addr=$(ifup_state "$name" '@["ipv4-address"][0].address')
		case "$addr" in ''|0.0.0.0|169.254.*) continue ;; esac
		[ "$name" = "$1" ] || ! ucinet_has "$name" || continue
		printf '%s\n' "$addr"
		return 0
	done
}

_MS_MAP=""; _MS_OWNERS=""
ms_map_build() {
	local pair iface owner seen=""
	_MS_MAP=" $(uplink_modem_map) "
	_MS_OWNERS=" "
	for pair in $_MS_MAP; do
		iface=${pair%%=*}
		case " $seen " in *" $iface "*) continue ;; esac
		seen="$seen $iface"
		owner=$(uplink_modem_owner "$iface" "$_MS_MAP" "$PRESENT_PATHS") || continue
		_MS_OWNERS="$_MS_OWNERS$iface=$owner "
	done
}
modem_section() {
	[ -n "$1" ] || return 1
	case "$_MS_OWNERS" in
		*" $1="*)
			_msv="${_MS_OWNERS#* $1=}"
			printf '%s' "${_msv%% *}"
			return 0 ;;
	esac
	[ -z "$_MS_MAP" ] || return 1
	sec_for_iface "$1"
}
is_modem() {
	[ -n "$(modem_section "$1")" ] && return 0
	case "$_MS_MAP" in *" $1="*) return 1 ;; esac
	[ -n "$1" ] && [ "$1" = "$(uci5g_get "@5gmodem[0]" network)" ] && return 0
	return 1
}
modem_path_for() {
	s=$(modem_section "$1")
	if [ -n "$s" ]; then uci5g_get "$s" path; return; fi
	[ "$1" = "$(uci5g_get "@5gmodem[0]" network)" ] && uci5g_get "@5gmodem[0]" active_modem
}
modem_atport_for() {
	s=$(modem_section "$1")
	if [ -n "$s" ]; then
		_ap=$(uci5g_get "$s" at_port)
		if [ -z "$_ap" ] && [ "$(uci5g_get "$s" path)" = "$(uci5g_get "@5gmodem[0]" active_modem)" ]; then
			_ap=$(uci5g_get "@5gmodem[0]" at_port)
		fi
		printf '%s\n' "$_ap"; return
	fi
	[ "$1" = "$(uci5g_get "@5gmodem[0]" network)" ] && uci5g_get "@5gmodem[0]" at_port
}
_WLD=""; _WLD_DONE=""
_is_wifi_cfg() {
	if [ -z "$_WLD_DONE" ]; then
		_WLD_DONE=1
		_WLD=$(uci -q show wireless 2>/dev/null)
	fi
	for _wc_s in $(printf '%s\n' "$_WLD" \
		| sed -n "s/^wireless\.\([^.=]*\)\.network=\(.*\)$/\1 \2/p" | tr -d "'" \
		| awk -v n="$1" '{for (i = 2; i <= NF; i++) if ($i == n) { print $1; break }}'); do
		case "$_WLD" in
			*"wireless.$_wc_s.mode='sta'"*) return 0 ;;
		esac
	done
	return 1
}

iface_type() {
	i="$1"
	is_modem "$i" && { echo modem; return; }
	dev=$(ifup_state "$i" '@["l3_device"]')
	case "$dev" in phy*-sta*|wlan*) echo wifi; return;; esac
	_is_wifi_cfg "$i" && { echo wifi; return; }
	case "$i" in wan|wan6) echo wan; return;; esac
	[ -n "$dev" ] || dev=$(ucinet_get "$i" device)
	case "$dev" in eth*|br-*|lan*|wan*) echo wan; return ;; esac
	echo other
}

_npri_at() {
	at_query "$1" "$2" 5 3
	_na_rc=$?
	[ "$_na_rc" = 2 ] && logger -t 5gmodem "netpri: port busy, taking the operator name from cache"
	return 0
}

operator_cached() {
	if [ -s "/tmp/5gmodem/op_$1" ]; then operator_clean "$(cat "/tmp/5gmodem/op_$1")"; return; fi
	cf="/tmp/5gmodem/netpri_op_$1"
	if [ -f "$cf" ] && [ -z "$(find "$cf" -mmin +30 2>/dev/null)" ]; then
		operator_clean "$(cat "$cf")"; return
	fi
}

_operator_port() {
	[ -c "$1" ] && [ "$1" != "$3" ] || return 1
	case "$2" in
		[0-9]*-[0-9]*) [ "$(tty_usbpath "$1")" = "$2" ] || return 1 ;;
	esac
	! tty_poll_unsafe "$1"
}

operator_probe() {
	local dial="" cands port path
	i="$1"
	is_modem "$i" || return
	_op_sec=$(modem_section "$i")
	if [ -n "$_op_sec" ] && [ "$(uci5g_get "$_op_sec" kind)" = "hilink" ]; then
		_op_p=$(uci5g_get "$_op_sec" path)
		_op_n=$(/usr/share/5gmodem/hilink.sh json "$_op_p" 2>/dev/null \
			| jsonfilter -e '@.operator_name' 2>/dev/null)
		[ -n "$_op_n" ] && printf '%s' "$_op_n" > "/tmp/5gmodem/netpri_op_$i"
		return
	fi
	_op_mmo=""
	[ "$(ucinet_get "$i" proto)" = "modemmanager" ] && _op_mmo=1
	if [ -z "$_op_mmo" ] && command -v mm_owns_path >/dev/null 2>&1; then
		_op_mp=$(modem_path_for "$i")
		[ -n "$_op_mp" ] && mm_owns_path "$_op_mp" && _op_mmo=1
	fi
	if [ -n "$_op_mmo" ]; then
		_op_path=$(modem_path_for "$i")
		mi=""
		[ -n "$_op_path" ] && mi=$(/usr/share/5gmodem/modemswitch.sh mmindex "$_op_path" 2>/dev/null)
		if [ -n "$mi" ]; then
			_mk=$(mmcli -m "$mi" -K 2>/dev/null)
			nm=$(printf '%s\n' "$_mk" | sed -n 's/^modem\.3gpp\.operator-name *: *//p' | head -1)
			_mc=$(printf '%s\n' "$_mk" | sed -n 's/^modem\.3gpp\.operator-code *: *//p' | head -1)
			[ "$_mc" = "--" ] && _mc=""
			[ -n "$nm" ] && [ "$nm" != "--" ] && {
				printf '%s' "$(opname_pretty "$_mc" "$nm")" > "/tmp/5gmodem/netpri_op_$i"; return; }
		fi
		return
	fi
	path=$(modem_path_for "$i")
	if command -v bg_at_off >/dev/null 2>&1 && bg_at_off ${path:+"$path"}; then
		return
	fi
	# A live device node can have been reassigned to another modem since
	# the last scan. Do not mix the stale hint into the fresh port list.
	[ -z "$path" ] || dial=$(dial_port_for_path "$path")
	cands=$(modem_atport_for "$i")
	if ! _operator_port "$cands" "$path" "$dial"; then
		[ -n "$path" ] && [ -x /usr/share/5gmodem/listmodems.sh ] || return
		cands=$(drop_dial_port "$path" $(_lm | jsonfilter -e "@[@.path=\"$path\"].tty[*]" 2>/dev/null))
	fi
	for port in $cands; do
		_operator_port "$port" "$path" "$dial" || continue
		name=$(_npri_at "$port" "AT+COPS=3,0;+COPS?" | tr -d '\r' \
			| sed -n 's/.*+COPS[^"]*"\([^"]*\)".*/\1/p' | head -1)
		name=$(printf '%s' "$name" | awk '{
			if (NF>0 && NF%2==0) { h=NF/2; same=1;
				for(j=1;j<=h;j++) if($j!=$(j+h)) same=0;
				if(same){ s=$1; for(j=2;j<=h;j++) s=s" "$j; print s; next } }
			print }')
		num=""
		if [ -z "$name" ] || echo "$name" | grep -qE '^[0-9 ]*$'; then
			_operator_port "$port" "$path" "$dial" || continue
			num=$(_npri_at "$port" "AT+COPS=3,2;+COPS?" | tr -d '\r' \
				| sed -n 's/.*+COPS[^"]*"\([0-9]\{4,\}\)".*/\1/p' | head -1)
			[ -n "$num" ] && name=$(awk -F';' '/^'"$num"';/{print $3}' \
				/usr/share/5gmodem/mccmnc.dat 2>/dev/null | head -1 | tr -d '\r' \
				| sed 's/^ *//;s/ *$//')
		else
			name=$(opname_pretty "$num" "$name")
		fi
		[ -n "$name" ] && { printf '%s' "$name" > "/tmp/5gmodem/netpri_op_$i"; return; }
	done
}

model_for() {
	is_modem "$1" || return
	path="$2"
	prod=""; vidpid=""; lmmodel=""
	if [ -n "$path" ]; then
		_mf_i=0
		while IFS= read -r _mf_l; do
			_mf_i=$((_mf_i + 1))
			case "$_mf_i" in
				1) prod="$_mf_l" ;;
				2) vidpid="$_mf_l" ;;
				3) lmmodel="$_mf_l" ;;
			esac
		done <<MF_EOF
$(_lm | jsonfilter -e "@[@.path=\"$path\"].product" -e "@[@.path=\"$path\"].vidpid" -e "@[@.path=\"$path\"].model" 2>/dev/null)
MF_EOF
	fi
	sec=$(modem_section "$1")
	if [ -n "$sec" ]; then
		_m=$(uci5g_get "$sec" model)
		if [ -n "$_m" ] && [ -n "$vidpid" ] && ! _model_vendor_ok "$_m" "$vidpid"; then
			_m=""
		fi
		_mvp=$(uci5g_get "$sec" model_vp)
		if [ -n "$_m" ] && [ -n "$_mvp" ] && [ -n "$vidpid" ] && [ "$_mvp" != "$vidpid" ]; then
			_m=""
		fi
		[ -n "$_m" ] && { model_alias "$_m" "$vidpid"; return; }
	fi
	if [ -n "$lmmodel" ] && [ "$lmmodel" != "$prod" ]; then echo "$lmmodel"; return; fi
	if [ -z "$prod" ] && [ -n "$sec" ]; then prod=$(uci5g_get "$sec" product); fi

	case "$vidpid" in
		2c7c:0121) echo "Quectel EC21"; return ;;
		2c7c:0125) echo "Quectel EC25"; return ;;
		2c7c:0296) echo "Quectel BG96"; return ;;
		2c7c:0203) echo "Quectel BG95-M3"; return ;;
		2c7c:0700) echo "Quectel BG95"; return ;;
		2c7c:0306) echo "Quectel EP06"; return ;;
		2c7c:0512) echo "Quectel EG12"; return ;;
		2c7c:0620) echo "Quectel EM160R"; return ;;
		2c7c:0800) echo "Quectel RM500Q"; return ;;
		2c7c:0801)
			case "$prod" in RG520N*|RM520N*) echo "Quectel $prod" ;; *) echo "Quectel 5G" ;; esac
			return ;;
		2c7c:0900) echo "Quectel RM500U"; return ;;
		2c7c:0901) echo "Quectel EC200U"; return ;;
		2c7c:6005) echo "Quectel EC200A"; return ;;
		2dee:4d57) echo "MeigLink SLM770A"; return ;;
	esac
	case "$prod" in
		VOS_5G|RXMG1|RXM-G1) echo "Compal RXM-G1"; return ;;
		FM350*) echo "Fibocom $prod"; return ;;
	esac

	case "$prod" in
		''|[Aa]ndroid|USB*|[Mm]odem|*Composite*|*[Dd]evice\ [Bb]us*)
			case "${vidpid%%:*}" in
				2c7c) echo "Quectel"; return ;;
				1bc7) echo "Telit"; return ;;
				2cb7) echo "Fibocom"; return ;;
				0e8d) case "$vidpid" in 0e8d:712*) echo "Fibocom"; return ;; esac ;;
				1e2d) echo "Cinterion"; return ;;
				12d1) echo "Huawei"; return ;;
				19d2) echo "ZTE"; return ;;
				2dee) echo "MeigLink"; return ;;
				0489) echo "Foxconn"; return ;;
			esac
			;;
	esac
	echo "$prod"
}

ssid_for() {
	dev=$(ifup_state "$1" '@["l3_device"]'); [ -n "$dev" ] || return
	ubus call network.wireless status 2>/dev/null \
		| jsonfilter -e "@[*].interfaces[@.ifname=\"$dev\"].config.ssid" 2>/dev/null | head -1
}

label_for() {
	i="$1"
	case "${2:-$(iface_type "$i")}" in
	wan)  case "$i" in wan|wan6) echo "WAN" ;; *) echo "$i" ;; esac ;;
	wifi) s=$(ssid_for "$i"); [ -n "$s" ] && echo "$s" || echo "Wi-Fi" ;;
	modem)
		op=$(operator_cached "$i")
		[ -n "$op" ] && echo "$op" || echo "$i" ;;
	*) echo "$i" ;;
	esac
}

_metric_base() {
	[ "$(uci5g_get "@5gmodem[0]" mwan3_metrics)" = "1" ] && echo 10 || echo 100
}

# Dynamic DHCP children may be the only interface with an L3 device.
# A separately configured network ending in _4 or _6 has its own policy.
_policy_dev() {
	local name device
	for name in "$1" "${1}_4" "${1}_6"; do
		device=$(ifup_state "$name" '@["l3_device"]')
		[ -n "$device" ] || continue
		[ "$name" = "$1" ] || ! ucinet_has "$name" || continue
		printf '%s' "$device"
		return 0
	done
	return 1
}

_add_default_route() {
	local dev="$3" gateway table args child peer onlink=""
	[ -n "$dev" ] && [ "$(_policy_dev "$1")" = "$dev" ] || return 1
	if [ -z "$_rd_k4" ]; then
		table=$(ucinet_get "$1" ip4table)
		args=""; [ -z "$table" ] || args="table $table"
		for child in "$1" "${1}_4"; do
			if [ "$child" != "$1" ]; then
				ucinet_has "$child" && continue
				peer=$(ifup_state "$child" '@["l3_device"]')
				[ -z "$peer" ] || [ "$peer" = "$dev" ] || continue
			fi
			gateway=$(ifup_state "$child" '@.route[@.target="0.0.0.0"].nexthop')
			case "$gateway" in
				0.0.0.0) onlink=1; gateway="" ;;
				'') [ -z "$(ifup_state "$child" '@.route[@.target="0.0.0.0"].target')" ] || onlink=1 ;;
				*) break ;;
			esac
		done
		if [ -n "$gateway$onlink" ] || is_p2p_dev "$dev"; then
			route_add_default -4 "$dev" "$2" "$gateway" "$args" && _rd_k4=$RAD_METRIC
		fi
	fi
	[ -z "$_rd_k6" ] || return 0
	for child in "$1" "${1}6" "${1}_6"; do
		[ "$child" != "${1}_6" ] || ! ucinet_has "$child" || continue
		gateway=$(ifup_state "$child" '@.route[@.target="::"].nexthop')
		case "$gateway" in ''|::) continue ;; esac
		if [ "$child" != "$1" ]; then
			peer=$(ifup_state "$child" '@["l3_device"]')
			[ -z "$peer" ] || [ "$peer" = "$dev" ] || continue
		fi
		table=$(ucinet_get "$child" ip6table)
		[ -n "$table" ] || table=$(ucinet_get "$1" ip6table)
		args=""; [ -z "$table" ] || args="table $table"
		route_add_default -6 "$dev" "$2" "$gateway" "$args" && _rd_k6=$RAD_METRIC
		break
	done
}
_route_tables() {
	# A dynamic _6 child has no UCI table of its own. A configured
	# network with that name is ranked separately.
	if [ "$1" = "-4" ]; then
		_rt_l="$(ucinet_get "$2" ip4table)"
	else
		_rt_l="$(ucinet_get "$2" ip6table) $(ucinet_get "${2}6" ip6table)"
	fi
	_rt_o="main"
	for _rt_t in $_rt_l; do
		case " $_rt_o " in *" $_rt_t "*) continue ;; esac
		_rt_o="$_rt_o $_rt_t"
	done
	echo "$_rt_o"
}

_default_metrics() {
	for _dm_t in $3; do
		_dm_a=""; [ "$_dm_t" = "main" ] || _dm_a="table $_dm_t"
		ip "$1" route show default $_dm_a 2>/dev/null | awk -v dev="$2" '
			$1 == "default" && $2 != "from" {
				d=""; m=0
				for (i=2; i<NF; i++) {
					if ($i=="dev") d=$(i+1)
					if ($i=="metric") m=$(i+1)
				}
				if (d==dev) print m
			}'
	done
}

_del_default_family() {
	for _dd_t in $3; do
		_dd_a=""; [ "$_dd_t" = "main" ] || _dd_a="table $_dd_t"
		# A matching metric in another routing table is not a replacement.
		_dd_routes=$(ip "$1" route show default $_dd_a 2>/dev/null | awk -v dev="$2" '
			$1 == "default" && $2 != "from" && index(" " $0 " ", " dev " dev " ")')
		printf '%s\n' "$_dd_routes" | grep -qE " metric $4( |$)" || continue
		printf '%s\n' "$_dd_routes" | while read -r _dd_ln; do
			_dd_m=0
			case "$_dd_ln" in *" metric "*) _dd_m=${_dd_ln##* metric }; _dd_m=${_dd_m%% *} ;; esac
			[ "$_dd_m" = "$4" ] && continue
			if [ "$_dd_m" = "0" ]; then
				ip "$1" route del default dev "$2" $_dd_a 2>/dev/null
			else
				ip "$1" route del default dev "$2" metric "$_dd_m" $_dd_a 2>/dev/null
			fi
		done
	done
}

# Never remove another device's route to obtain its metric. During a swap
# route_add_default can use a free slot next to the desired one. Retry only
# those slots once all other uplinks have had a chance to move.
_NP_RETRY=""
_rerank_default_route() {
	local t4 t6 old4 old6 _rd_k4="" _rd_k6=""
	t4=$(_route_tables -4 "$1")
	t6=$(_route_tables -6 "$1")
	old4=$(_default_metrics -4 "$3" "$t4" | tr '\n' ' ')
	old6=$(_default_metrics -6 "$3" "$t6" | tr '\n' ' ')
	case " $old4" in *" $2 "*) _rd_k4=$2 ;; esac
	case " $old6" in *" $2 "*) _rd_k6=$2 ;; esac
	if [ -z "$_rd_k4" ] || { [ -n "$old6" ] && [ -z "$_rd_k6" ]; }; then
		_add_default_route "$1" "$2" "$3"
	fi
	if [ -z "$_rd_k4$_rd_k6" ]; then
		logger -t 5gmodem "netpri: $1 ($3) keeps its old default route - adding one with metric $2 failed"
		return 1
	fi
	# _del_default_family checks the replacement again in each table.
	[ -z "$_rd_k4" ] || _del_default_family -4 "$3" "$t4" "$_rd_k4"
	[ -z "$_rd_k6" ] || _del_default_family -6 "$3" "$t6" "$_rd_k6"
	if [ "${_rd_k4:-$2}" != "$2" ] || [ "${_rd_k6:-$2}" != "$2" ]; then
		_NP_RETRY="$_NP_RETRY $1:$2:$3"
	fi
	return 0
}

_retry_metrics() {
	local entry iface metric dev
	for entry in $_NP_RETRY; do
		iface=${entry%%:*}; entry=${entry#*:}
		metric=${entry%%:*}; dev=${entry#*:}
		[ "$(_policy_dev "$iface")" = "$dev" ] || continue
		_rerank_default_route "$iface" "$metric" "$dev"
	done
	_NP_RETRY=""
}

_rerank_iface_routes() {
	for _rr_fam in -4 -6; do
		for _rr_t in $(_route_tables "$_rr_fam" "$3"); do
			_rr_a=""; [ "$_rr_t" = main ] || _rr_a="table $_rr_t"
			ip "$_rr_fam" route show $_rr_a 2>/dev/null | while read -r _rr_ln; do
				case "$_rr_ln " in *" dev $1 "*) ;; *) continue ;; esac
				case "$_rr_ln" in
					default*) continue ;;
					*" metric "*) ;;
					*) continue ;;
				esac
				_rr_cur=$(printf '%s' "$_rr_ln" | sed -n 's/.*metric \([0-9]*\).*/\1/p')
				[ -n "$_rr_cur" ] || continue
				[ "$_rr_cur" = "$2" ] && continue
				_rr_pfx=${_rr_ln%% *}
				_rr_new=$(printf '%s' "$_rr_ln" | sed "s/metric $_rr_cur/metric $2/")
				ip "$_rr_fam" route add $_rr_new $_rr_a 2>/dev/null
				ip "$_rr_fam" route show $_rr_a 2>/dev/null | awk -v p="$_rr_pfx" -v d="$1" -v m="$2" '
					$1==p && index($0 " ", " dev " d " ") && index($0 " ", " metric " m " ") {ok=1}
					END {exit !ok}' || continue
				ip "$_rr_fam" route del "$_rr_pfx" dev "$1" metric "$_rr_cur" $_rr_a 2>/dev/null
			done
		done
	done
}

# Like mihomo unified-delay: two requests over one connection, the second one
# is timed, so DNS, TCP and TLS setup stay out of the number. Prints
# "<http_code> <seconds>" of the last answered request (the first one if the
# second failed), nothing if neither got an answer. $1 = URL, rest = curl options.
_curl_rtt() {
	_cr_u="$1"; shift
	curl -s "$@" -o /dev/null -o /dev/null -w '%{http_code} %{time_starttransfer}\n' \
		"$_cr_u" "$_cr_u" 2>/dev/null \
		| awk '$1 != "" && $1 != "000" { c = $1; t = $2 } END { if (c != "") print c, t }'
}

_clash_ping() {
	command -v curl >/dev/null 2>&1 || return 1
	_cp_h="$1"
	[ -n "$_cp_h" ] || return 1
	_cp_ctl=$(sed -n 's/^external-controller:.*:\([0-9]*\).*/\1/p' \
		/opt/clash/config.yaml /etc/clash/config.yaml 2>/dev/null | head -1)
	[ -n "$_cp_ctl" ] || _cp_ctl=9090
	_cp_sec=$(sed -n 's/^ *secret *: *\(.*\)$/\1/p' \
		/opt/clash/config.yaml /etc/clash/config.yaml 2>/dev/null | head -1 | tr -d '"'"'"' ')
	# the secret goes to curl through stdin (-K -), not argv
	_cp_curl() {
		if [ -n "$_cp_sec" ]; then
			printf 'header = "Authorization: Bearer %s"\n' "$(curl_kq "$_cp_sec")" | curl -q --noproxy '*' -K - "$@"
		else
			curl -q --noproxy '*' "$@"
		fi
	}
	# deadline: up to 4 groups x 2 URLs x 4 s made a blocked site cost ~30 s, and the page waits on it
	_cp_end=$(( $(cut -d. -f1 /proc/uptime) + 8 ))
	# Only ask actual proxy groups. Preserve spaces and encode UTF-8 bytes
	# before using a controller-provided name as a URL component.
	_cp_groups=$(_cp_curl -s -m 3 "http://127.0.0.1:$_cp_ctl/proxies" 2>/dev/null |
		jsonfilter -e '@.proxies[@.type="URLTest"].name' -e '@.proxies[@.type="Selector"].name' \
			-e '@.proxies[@.type="Fallback"].name' -e '@.proxies[@.type="LoadBalance"].name' 2>/dev/null)
	_cp_n=0
	while IFS= read -r _cp_name; do
		case "$_cp_name" in GLOBAL|DIRECT|REJECT*|PASS*|COMPATIBLE|''|.|..) continue ;; esac
		case "$_cp_name" in
			*[!A-Za-z0-9_.-]*) _cp_g=$(printf '%s' "$_cp_name" | hexdump -v -e '/1 "%02X"' | sed 's/../%&/g') ;;
			*) _cp_g=$_cp_name ;;
		esac
		[ -n "$_cp_g" ] || continue
		_cp_n=$((_cp_n + 1)); [ "$_cp_n" -gt 4 ] && break
		for _cp_u in "https%3A%2F%2F$_cp_h%2Fgenerate_204" "https%3A%2F%2F$_cp_h%2F"; do
			_cp_left=$(( _cp_end - $(cut -d. -f1 /proc/uptime) ))
			[ "$_cp_left" -gt 0 ] || return 1
			[ "$_cp_left" -lt 4 ] || _cp_left=4
			_cp_d=$(_cp_curl -s -m $((_cp_left + 1)) \
				"http://127.0.0.1:$_cp_ctl/proxies/$_cp_g/delay?timeout=${_cp_left}000&url=$_cp_u" 2>/dev/null \
				| sed -n 's/.*"delay":\([0-9]*\).*/\1/p')
			[ -n "$_cp_d" ] && { printf '{"ok":1,"ms":%s,"via":"proxy"}\n' "$_cp_d"; return 0; }
		done
	done <<EOF
$_cp_groups
EOF
	return 1
}

live_dev() {
	uplink_primary "$1"
}

_iface_by_dev() {
	[ -n "$1" ] || return 0
	_ibd_kid=""
	_ibd_rest="$_IFMAP$_IFNL"
	while [ -n "$_ibd_rest" ]; do
		_ibd_l="${_ibd_rest%%"$_IFNL"*}"
		_ibd_rest="${_ibd_rest#*"$_IFNL"}"
		_ibd_n="${_ibd_l%%|*}"
		_ibd_d="${_ibd_l#*|}"; _ibd_d="${_ibd_d#*|}"; _ibd_d="${_ibd_d%%|*}"
		[ "$_ibd_d" = "$1" ] || continue
		case "$_ibd_n" in
			*_4|*_6) [ -n "$_ibd_kid" ] || _ibd_kid=$(uplink_policy_net "$_ibd_n") ;;
			*) printf '%s' "$_ibd_n"; return 0 ;;
		esac
	done
	printf '%s' "$_ibd_kid"
}

# Logical uplinks can share an L3 device. Keep its default route if any
# eligible uplink still uses it.
manual_uplink_prune() {
	local target="$1" device="$2" selected="$3" manual="$4" iface
	for iface in $(wan_nets); do
		[ "$iface" != "$target" ] || continue
		uplink_manual_blocked "$iface" "$selected" "$manual" && continue
		[ "$(_policy_dev "$iface")" != "$device" ] || return 0
	done
	uplink_drop_main_defaults "$device"
}

# Save the explicit selection independently of the configured route priorities.
manual_uplink_select() {
	_manual=$(uci -q get 5gmodem.health.manual)
	_manual_selected=$(uci -q get 5gmodem.health.manual_selected)
	local requested=""
	if uplink_manual_blocked "$1" "" "$_manual"; then requested=$1; fi
	[ "$requested" != "$_manual_selected" ] || return 0
	if [ -n "$requested" ]; then
		uci -q set "5gmodem.health.manual_selected=$requested" || return 1
	else
		uci -q delete 5gmodem.health.manual_selected || return 1
	fi
	uci -q commit 5gmodem || return 1
	_manual_selected=$requested
}

netpri_hidden() { uplink_is_hidden "$1" "$_NP_HIDDEN"; }

_NP_HIDDEN=$(uci -q get 5gmodem.health.hidden_uplinks)

netpri_prepare_rank() {
	_NP_RESERVED=""
	_NP_FIXED_DEVS=""
	_NP_FORCE_FIRST=""
	[ -n "$_NP_HIDDEN" ] || return 0
	ifdump_snapshot
	ifmap_build
	local active_dev n m dev hidden_best="" rank
	active_dev=$(live_dev)
	for n in $_NP_HIDDEN; do
		dev=$(_policy_dev "$n")
		if [ -n "$dev" ]; then
			_NP_FIXED_DEVS="$_NP_FIXED_DEVS $dev"
			m=$(_default_metrics -4 "$dev" main | sort -n | head -1)
			case "$m" in
				''|*[!0-9]*) ;;
				*) if [ -z "$hidden_best" ] || [ "$m" -lt "$hidden_best" ]; then hidden_best=$m; fi ;;
			esac
		fi
		m=$(ucinet_get "$n" metric)
		case "$m" in ''|*[!0-9]*) continue ;; esac
		_NP_RESERVED="$_NP_RESERVED $m"
	done
	[ -n "$1" ] && [ -n "$hidden_best" ] || return 0
	# A drag can preserve an already selected visible path, but it must not
	# promote a visible route over a currently active hidden interface on its own.
	[ "$2" = select ] || ! netpri_fixed_device "$active_dev" || return 0
	rank=$(netpri_rank_slot "$(_metric_base)")
	[ "$rank" -ge "$hidden_best" ] || return 0
	dev=$(netpri_main_route_device "$1")
	if [ -z "$dev" ] || netpri_fixed_device "$dev" || [ "$hidden_best" -eq 0 ]; then
		echo '{"error":"cannot switch away from hidden interface"}'
		return 1
	fi
	_NP_FORCE_FIRST=$((hidden_best - 1))
}

# Promote the new primary before changing persisted priorities or disarming a
# manual uplink. If this fails, keep the previous main route.
netpri_promote_before_commit() {
	[ -n "$_NP_FORCE_FIRST" ] || return 0
	local dev previous previous_iface previous_metric
	dev=$(netpri_main_route_device "$1") || return 1
	previous=$(live_dev)
	previous_iface=$(_iface_by_dev "$previous")
	previous_metric=$(live_dev metric)
	_rerank_default_route "$1" "$_NP_FORCE_FIRST" "$dev"
	[ "$(live_dev)" = "$dev" ] && return 0
	if [ -n "$previous_iface" ] && [ -n "$previous_metric" ] && ! netpri_fixed_device "$previous"; then
		_rerank_default_route "$previous_iface" "$previous_metric" "$previous"
	fi
	echo '{"error":"cannot switch away from hidden interface"}'
	return 1
}

netpri_main_route_device() {
	local dev
	[ -z "$(ucinet_get "$1" ip4table)" ] || return 1
	dev=$(_policy_dev "$1")
	[ -n "$dev" ] && [ -n "$(_default_metrics -4 "$dev" main)" ] || return 1
	printf '%s\n' "$dev"
}

netpri_reselect_after_hide() {
	local old_hidden="$1" active n dev next="" best="" metric state manual
	ifdump_snapshot
	ifmap_build
	active=$(_iface_by_dev "$(live_dev)")
	netpri_hidden "$active" && ! uplink_is_hidden "$active" "$old_hidden" || return 0
	metric=$(ucinet_get "$active" metric)
	case "$metric" in ''|*[!0-9]*) return 0 ;; esac
	[ "$metric" -gt 0 ] || return 0
	manual=$(uci -q get 5gmodem.health.manual)
	for n in $(wan_nets); do
		netpri_hidden "$n" && continue
		uplink_manual_blocked "$n" "" "$manual" && continue
		state=""
		[ ! -r "/tmp/5gmodem/health/$n" ] || read -r state _ < "/tmp/5gmodem/health/$n"
		case "$state" in down|gone) continue ;; esac
		dev=$(netpri_main_route_device "$n") || continue
		metric=$(_default_metrics -4 "$dev" main | sort -n | head -1)
		case "$metric" in ''|*[!0-9]*) continue ;; esac
		if [ -z "$next" ] || [ "$metric" -lt "$best" ]; then next=$n; best=$metric; fi
	done
	[ -z "$next" ] || "$0" order --select "$next" >/dev/null
}

netpri_fixed_device() {
	case " $_NP_FIXED_DEVS " in *" $1 "*) return 0 ;; *) return 1 ;; esac
}

netpri_clear_demoted() {
	local file iface
	for file in /tmp/5gmodem/health/*.demoted; do
		[ -f "$file" ] || continue
		iface=${file##*/}; iface=${iface%.demoted}
		netpri_hidden "$iface" || rm -f "$file"
	done
}

netpri_rank_slot() {
	local rank="$1"
	while :; do
		case " $_NP_RESERVED " in
			*" $rank "*) rank=$((rank + 10)) ;;
			*) printf '%s\n' "$rank"; return ;;
		esac
	done
}

netpri_save_failed() {
	echo '{"result":"error","error":"save_failed","saved":false}'
	exit 1
}

# The selected route comes first. Do not demote working links if the
# selected device disappeared or neither address family could be promoted.
netpri_apply_plan() {
	local selected="$1" first="${2%:*}" target="" seen="" entry n rank dev primary
	shift
	for entry in "$@"; do
		n=${entry%:*}; rank=${entry##*:}
		[ -z "$selected" ] || [ -n "$target" ] || [ "$n" = "$selected" ] || break
		dev=$(_policy_dev "$n")
		[ -n "$dev" ] || continue
		netpri_fixed_device "$dev" && continue
		case " $seen " in *" $dev "*) continue ;; esac
		if uplink_manual_blocked "$n" "$_manual_selected" "$_manual"; then
			manual_uplink_prune "$n" "$dev" "$_manual_selected" "$_manual"
			continue
		fi
		seen="$seen $dev"
		if [ -z "$_NP_FORCE_FIRST" ] || [ "$n" != "$first" ]; then
			if ! _rerank_default_route "$n" "$rank" "$dev"; then
				[ "$n" != "$selected" ] || break
			fi
		fi
		[ "$n" != "$selected" ] || target=$dev
		_rerank_iface_routes "$dev" "$rank" "$n"
	done
	_retry_metrics
	uplink_notify netpri
	[ -n "$selected" ] || return 0
	primary=$(live_dev)
	[ -n "$primary" ] || primary=$(uplink_primary "" -6)
	if [ -z "$target" ] || [ "$primary" != "$target" ]; then
		echo '{"result":"error","error":"switch_failed","saved":true,"switched":false}'
		return 1
	fi
}

# Both the priority list and the small modem card read the same verdict.
# Do not query the modem, run probes or start operator discovery here.
_netpri_health() {
	_np_h=""
	if [ "$_HEALTH_ON" = "1" ] && [ -f "/tmp/5gmodem/health/$n" ]; then
		if read -r _np_hst _np_hf _np_ho _np_hms _np_hs 2>/dev/null < "/tmp/5gmodem/health/$n"; then
			# netifd temporarily removes ccmni during a redial. The built-in
			# modem is still present, so retain its card without stale IPs.
			if [ "$_np_hst" = gone ] && [ "$n" = wan ] && [ "$t" = modem ] && fg360_telstra; then
				_np_hst=down
				ip=""
			fi
			_np_gr=120
			[ -f "/tmp/5gmodem/health/$n.heal" ] && _np_gr=600
			if [ "$_np_hst" = "gone" ] && [ "$t" != modem ] && [ $(( _NOW_S - ${_np_hs:-0} )) -gt "$_np_gr" ]; then
				return 1
			fi
			_np_h=",\"health\":\"$_np_hst\",\"hms\":${_np_hms:-0}"
			if [ "$_np_hst" = up ] && [ "$_HEALTH_FO" = 1 ] &&
			   [ -f "/tmp/5gmodem/health/.access_$n" ] &&
			   read -r _np_access _ < "/tmp/5gmodem/health/.access_$n" &&
			   [ "$_np_access" = limited ]; then
				_np_h="$_np_h,\"limited\":true"
			fi
			if [ -f "/tmp/5gmodem/health/$n.heal" ] \
			   && read -r _np_hstep _np_hlast _np_hn 2>/dev/null < "/tmp/5gmodem/health/$n.heal"; then
				_np_hk=modem
				case "$(_np_wlsnap)" in *".network='$n'"*) _np_hk=wifi ;; esac
				if [ "$_np_hk" = modem ] && [ "$(printf '%s\n' "$_M5MAP" \
						| awk -F'|' -v i="$n" '$2==i {print $5; exit}')" = hilink ]; then
					_np_hk=hilink
				fi
				_np_h="$_np_h,\"healstep\":${_np_hstep:-0},\"healn\":${_np_hn:-0},\"healmax\":6,\"healfor\":$(( _NOW_S - ${_np_hlast:-0} )),\"healkind\":\"$_np_hk\""
			fi
		fi
	fi
	return 0
}

case "$1" in
verdict)
	n="$2"
	case "$n" in ''|*[!A-Za-z0-9_-]*) echo '[]'; exit 0 ;; esac
	if netpri_hidden "$n" || [ ! -f "/tmp/5gmodem/health/$n" ]; then echo '[]'; exit 0; fi
	uci5g_sec_snapshot health
	_HEALTH_ON=$(uci5g_sec_get enabled)
	_HEALTH_FO=$(uci5g_sec_get failover)
	_NOW_S=$(uptime_s)
	t=modem
	_netpri_health
	uplink_manual_blocked "$n" "$(uci5g_sec_get manual_selected)" "$(uci5g_sec_get manual)" && _np_h="$_np_h,\"manual\":1"
	printf '[{"iface":"%s"%s}]\n' "$n" "$_np_h"
	;;
visibility)
	ucinet_snapshot
	wan_nets_cache
	printf '['
	sep=""
	for n in $( { wan_nets; printf '%s\n' "$_NP_HIDDEN"; uci -q show wireless |
		sed -n "s/^wireless\.\([^.]*\)\.mode='sta'$/\1/p" |
		while read -r sta; do uci -q get "wireless.$sta.network"; done; } |
		tr ' ' '\n' | sort -u); do
		case "$n" in ''|lo|loopback|lan|*[!A-Za-z0-9._-]*) continue ;; esac
		ucinet_has "$n" || netpri_hidden "$n" || continue
		visible=true; netpri_hidden "$n" && visible=false
		proto=$(ucinet_get "$n" proto)
		printf '%s{"iface":"%s","proto":"%s","visible":%s}' "$sep" "$(json_esc "$n")" "$(json_esc "$proto")" "$visible"
		sep=,
	done
	printf ']\n'
	;;

setvisibility)
	shift
	for n in "$@"; do
		case "$n" in ''|*[!A-Za-z0-9._-]*) exit 1 ;; esac
	done
	uci -q get 5gmodem.health >/dev/null || uci -q set 5gmodem.health=health || exit 1
	uci -q set "5gmodem.health.hidden_uplinks=$*" && uci -q commit 5gmodem || exit 1
	new_hidden="$*"
	for n in $_NP_HIDDEN "$@"; do
		case "$n" in ''|*[!A-Za-z0-9._-]*) continue ;; esac
		if ! uplink_is_hidden "$n" "$new_hidden" || ! netpri_hidden "$n"; then
			rm -f "/tmp/5gmodem/stats/base.$n"
		fi
	done
	rm -f /tmp/5gmodem/stats_ifaces
	old_hidden=$_NP_HIDDEN
	_NP_HIDDEN=$new_hidden
	netpri_reselect_after_hide "$old_hidden" || logger -t 5gmodem "netpri: kept the current route while hiding a card"
	;;

adoptzone)
	_az="$2"
	netpri_hidden "$_az" && exit 1
	[ -n "$_az" ] || exit 1
	ucinet_has "$_az" || exit 1
	_azs=$(uci -q show wireless 2>/dev/null \
		| sed -n "s/^wireless\.\([^.]*\)\.network='$_az'\$/\1/p" | head -1)
	{ [ -n "$_azs" ] && [ "$(uci -q get "wireless.$_azs.mode")" = "sta" ]; } || exit 1
	case " $(wan_nets | tr '\n' ' ') " in *" $_az "*) exit 0 ;; esac
	_azz=$(uci show firewall 2>/dev/null | sed -n "s/^firewall\.\([^.]*\)\.name='wan'\$/\1/p" | head -1)
	[ -n "$_azz" ] || exit 1
	note_foreign_uci firewall "netpri adoptzone"
	case "$(uci -q show "firewall.$_azz.network" 2>/dev/null)" in
		*"' '"*) ;;
		*=\'*\ *\')
			_azc=$(uci -q get "firewall.$_azz.network" | tr -d "'\"")
			uci -q delete "firewall.$_azz.network"
			for _aze in $_azc; do
				uci add_list "firewall.$_azz.network=$_aze"
			done ;;
	esac
	uci add_list "firewall.$_azz.network=$_az"
	uci commit firewall
	/etc/init.d/firewall reload >/dev/null 2>&1
	logger -t 5gmodem "adoptzone: $_az added to the wan zone (Wi-Fi uplink from the join wizard)"
	exit 0
	;;
list)
	ifdump_snapshot
	ifmap_build
	uci5g_snapshot
	ucinet_snapshot
	ucimap_build
	lm_snapshot
	_NOW_S=$(uptime_s)
	_HEALTH_ON=$(uci5g_get health enabled)
	_HEALTH_FO=$(uci5g_get health failover)
	_manual=$(uci5g_get health manual)
	_LIVE_DEV=$(live_dev)
	wan_nets_cache
	printf '['
	first=1
	NEEDREFRESH=0
	PRESENT_PATHS=" $(_lm | jsonfilter -e '@[*].path' 2>/dev/null | tr '\n' ' ') "
	ms_map_build
	for n in $(wan_nets | tr ' ' '\n' | sort | uniq); do
		[ -n "$n" ] || continue
		netpri_hidden "$n" && continue
		ucinet_has "$n" || continue
		_if_scan "$n"
		case "$n" in
			*6)
				if ucinet_has "${n%6}"; then
					_sat_p=$(ucinet_get "$n" proto)
					_sat_d=$(ucinet_get "$n" device)
					case "$_sat_p" in
						dhcpv6|6in4|6to4|6rd) continue ;;
					esac
					case "$_sat_d" in
						@*) continue ;;
					esac
				fi ;;
		esac
		[ "$(ucinet_get "$n" disabled)" = "1" ] && continue
		t=$(iface_type "$n")
		if [ "$t" = modem ]; then
			_any_path=""; _any_present=""; _any_parked=""
			_ms_list=""
			_msr=" $_MS_MAP"
			while :; do
				case "$_msr" in
					*" $n="*) _msr="${_msr#* "$n"=}"
					          _ms_list="$_ms_list ${_msr%% *}" ;;
					*) break ;;
				esac
			done
			[ -n "$_ms_list" ] || _ms_list=$(_uci5g_dump \
				| sed -n "s/^5gmodem\.\(m_[^.]*\)\.network='\?$n'\?\$/\1/p")
			for _ms in $_ms_list; do
				_mp=$(uci5g_get "$_ms" path)
				if [ -z "$_mp" ]; then
					[ "$(uci5g_get "$_ms" parked)" = "1" ] && _any_parked=1
					continue
				fi
				_any_path=1
				case "$PRESENT_PATHS" in *" $_mp "*) _any_present=1 ;; esac
				[ -n "$_any_present" ] && break
			done
			if [ -z "$_any_present" ] && { [ -n "$_any_path" ] || [ -n "$_any_parked" ]; }; then
				[ -z "$(iface_ip "$n")" ] && continue
				t=other
			fi
		fi
		ip=$(iface_ip "$n")
		_np_dev=$(ucinet_get "$n" device)
		case "$_np_dev" in
			''|qcom-soc) : ;;
			/*) [ -e "$_np_dev" ] || [ -n "$ip" ] || continue ;;
			*)  [ -e "/sys/class/net/$_np_dev" ] || [ -n "$ip" ] || continue ;;
		esac
		[ "$t" = wan ] && [ -z "$ip" ] && continue
		_np_label=$(label_for "$n" "$t")
		[ "$t" = modem ] && [ "$_np_label" = "$n" ] && NEEDREFRESH=1
		_np_alias=""
		case "$t" in
			modem)
				_np_path=$(modem_path_for "$n")
				if [ -n "$_np_path" ]; then
					_np_alias=$(_lm | jsonfilter -e "@[@.path=\"$_np_path\"].alias" 2>/dev/null | head -1)
				fi
				sub="$_np_alias"
				[ -n "$sub" ] || sub=$(model_for "$n" "$_np_path")
				[ -n "$sub" ] || sub="$n" ;;
			wifi)  sub="$n" ;;
			*)     sub=$(_policy_dev "$n")
			       [ -n "$sub" ] || sub=$(ucinet_get "$n" device)
			       [ -n "$sub" ] || sub="$n" ;;
		esac
		_np_s=$(modem_section "$n")
		if [ -n "$_np_s" ] && [ "$(uci5g_get "$_np_s" kind)" = "hilink" ]; then
			_np_wan=$(/usr/share/5gmodem/hilink.sh json "$(uci5g_get "$_np_s" path)" 2>/dev/null \
				| jsonfilter -e '@.ipaddr' 2>/dev/null)
			[ -n "$_np_wan" ] && ip="$_np_wan"
		fi
		m=$(ucinet_get "$n" metric); case "$m" in ''|*[!0-9]*) m=0 ;; esac
		_netpri_health || continue
		if [ -n "$_LIVE_DEV" ]; then
			_np_ld=$(_policy_dev "$n")
			[ "$_np_ld" = "$_LIVE_DEV" ] && _np_h="$_np_h,\"live\":1"
		fi
		_np_tp=""
		[ -n "$_np_s" ] && _np_tp=$(uci5g_get "$_np_s" path)
		if [ -n "$_np_tp" ]; then
			_np_plmn=$(printf '%s' "$_LM_SNAP" | jsonfilter -e "@[@.path=\"$_np_tp\"].operator_plmn" 2>/dev/null)
			case "$_np_plmn" in
				*[!0-9]*) ;;
				?????|??????) _np_h="$_np_h,\"operator_plmn\":\"$_np_plmn\"" ;;
			esac
		fi
		if [ -n "$_np_s" ] && [ "$(uci5g_get "$_np_s" kind)" = tether ] && ! known_modem_path "$_np_tp"; then
			if [ -n "$_np_tp" ]; then
				_np_to=$(tether_os "$_np_tp")
			else
				_np_to=$(uci5g_get "$_np_s" tether)
			fi
			_np_h="$_np_h,\"tether\":\"${_np_to:-phone}\""
		fi
		[ -n "$_np_alias" ] && _np_h="$_np_h,\"sub_alias\":true"
		uplink_manual_blocked "$n" "" "$_manual" && _np_h="$_np_h,\"manual\":1"
		[ "$first" = 1 ] || printf ','
		first=0
		printf '{"iface":"%s","type":"%s","sub":"%s","label":"%s","ip":"%s","metric":%s%s}' \
			"$n" "$t" "$(json_esc "$sub")" "$(json_esc "$_np_label")" "$ip" "$m" "$_np_h"
	done
	if [ "$first" != 1 ] && [ "$_HEALTH_ON" = "1" ]; then
		_np_ev=""
		[ -s /tmp/5gmodem/health/.last_event ] && \
			read -r _np_ev < /tmp/5gmodem/health/.last_event 2>/dev/null
		for n in $_NP_HIDDEN; do
			case "$_np_ev" in *"$n"*) _np_ev=""; break ;; esac
		done
		printf ',{"event":"%s","failover":%s}' "$(json_esc "$_np_ev")" \
			"$([ "$_HEALTH_FO" = "1" ] && echo 1 || echo 0)"
	fi
	_wz=" $(wan_nets | tr '\n' ' ') "
	for _oi in $(printf '%s' "$_IFDUMP" | jsonfilter -e '@.interface[*].interface' 2>/dev/null); do
		case "$_oi" in loopback|lan) continue ;; esac
		netpri_hidden "$_oi" && continue
		case "$_wz" in *" $_oi "*) continue ;; esac
		ucinet_has "$_oi" || continue
		_osec=$(uci -q show wireless 2>/dev/null \
			| sed -n "s/^wireless\.\([^.]*\)\.network='$_oi'\$/\1/p" | head -1)
		[ -n "$_osec" ] || continue
		[ "$(uci -q get "wireless.$_osec.mode")" = "sta" ] || continue
		_if_scan "$_oi"
		_oip=$(iface_ip "$_oi")
		[ -n "$_oip" ] || continue
		_ossid=$(uci -q get "wireless.$_osec.ssid")
		[ "$first" = 1 ] || printf ','
		first=0
		printf '{"iface":"%s","type":"wifi","sub":"%s","label":"%s","ip":"%s","metric":9999,"nozone":1}' \
			"$(json_esc "$_oi")" "$(json_esc "$_oi")" "$(json_esc "${_ossid:-Wi-Fi}")" "$(json_esc "$_oip")"
	done
	if [ -n "$_NP_HIDDEN" ]; then
		_np_active=$(_iface_by_dev "$_LIVE_DEV")
		netpri_hidden "$_np_active" || _np_active=""
		[ "$first" = 1 ] || printf ','
		printf '{"event":"","visibility":true,"hidden_active":"%s"}' "$(json_esc "$_np_active")"
	fi
	printf ']\n'
	if [ "$NEEDREFRESH" = 1 ]; then
		stamp=/tmp/5gmodem/netpri_refresh
		if [ ! -f "$stamp" ] || [ -n "$(find "$stamp" -mmin +1 2>/dev/null)" ]; then
			: > "$stamp"
			# redirect the subshell itself, see docs/subsystems/internet-priority.md#background-refresh-and-rpcd
			( unset _AT_LOCK_HELD; exec 7>&- 8>&- 9>&-; /usr/share/5gmodem/netpri.sh refresh & ) >/dev/null 2>&1 </dev/null &
		fi
	fi
	;;

status)
	ifdump_snapshot
	ifmap_build
	_st_act=$(_iface_by_dev "$(live_dev)")
	netpri_hidden "$_st_act" && _st_act=""
	uci5g_sec_snapshot health
	_st_en=$(uci5g_sec_get enabled); [ "$_st_en" = "1" ] || _st_en=0
	_st_fo=$(uci5g_sec_get failover); [ "$_st_fo" = "1" ] || _st_fo=0
	printf '{"active":"%s","failover":%s,"enabled":%s,"base":%s}\n' \
		"$(json_esc "$_st_act")" "$_st_fo" "$_st_en" "$(_metric_base)"
	;;

refresh)
	uci5g_snapshot; ucinet_snapshot; ms_map_build
	for n in $(wan_nets); do
		[ -n "$n" ] || continue
		netpri_hidden "$n" && continue
		[ "$(iface_type "$n")" = modem ] && operator_probe "$n"
	done
	;;

op)
	uci5g_snapshot; ucinet_snapshot; ms_map_build
	I="${2:-$(uci -q get 5gmodem.@5gmodem[0].network)}"; [ -n "$I" ] || I=modem
	netpri_hidden "$I" && exit 0
	if [ "$3" = fresh ]; then
		rm -f "/tmp/5gmodem/netpri_op_$I"
		if [ "$I" = "$(uci -q get 5gmodem.@5gmodem[0].network)" ]; then
			rm -f "/tmp/5gmodem/op_$I"
			/usr/share/5gmodem/5gmodem.sh cached 10 >/dev/null 2>&1
		fi
	fi
	OP=$(operator_cached "$I")
	[ -n "$OP" ] || { operator_probe "$I" 2>/dev/null; OP=$(operator_cached "$I"); }
	printf '%s' "$OP"
	;;

set)
	CH="$2"
	netpri_hidden "$CH" && { echo '{"error":"hidden interface"}'; exit 1; }
	[ -n "$CH" ] || { echo '{"error":"no interface"}'; exit 1; }
	case " $(wan_nets) " in
		*" $CH "*) ;;
		*) echo '{"error":"not a wan uplink"}'; exit 1 ;;
	esac
	netpri_prepare_rank "$CH" select || exit 1
	netpri_promote_before_commit "$CH" || exit 1
	manual_uplink_select "$CH" || exit 1
	note_foreign_uci network "netpri set"
	CHANGED=0
	_mb=$(netpri_rank_slot "$(_metric_base)")
	_mset=$((_mb + 10))
	_mb=${_NP_FORCE_FIRST:-$_mb}
	_np_plan=""
	for n in $(wan_nets); do
		[ -n "$n" ] || continue
		netpri_hidden "$n" && continue
		ucinet_has "$n" || continue
		if [ "$n" = "$CH" ]; then
			NEW=$_mb
		else
			NEW=$(netpri_rank_slot "$_mset")
			_mset=$((NEW + 10))
			_np_plan="$_np_plan $n:$NEW"
		fi
		OLD=$(ucinet_get "$n" metric)
		[ "x$OLD" = "x$NEW" ] && continue
		uci -q set "network.$n.metric=$NEW" || netpri_save_failed
		CHANGED=1
	done
	netpri_clear_demoted
	_np_changed=false; [ "$CHANGED" = 1 ] && _np_changed=true
	if [ "$CHANGED" = 1 ]; then uci -q commit network || netpri_save_failed; fi
	netpri_apply_plan "$CH" "$CH:$_mb" $_np_plan || exit 1
	echo '{"result":"ok","saved":true,"switched":true,"active":"'"$CH"'","changed":'"$_np_changed"',"mode":"live-route"}'
	;;

reapply)
	_ra_n="$2"
	[ -n "$_ra_n" ] || exit 0
	_ra_en=$(uci -q get 5gmodem.health.enabled)
	[ "$(uci -q get 5gmodem.@5gmodem[0].widget_netpri)" = "0" ] && _ra_en=0
	case " $(wan_nets) " in *" $_ra_n "*) ;; *) exit 0 ;; esac
	_ra_manual=$(uci -q get 5gmodem.health.manual)
	_ra_selected=$(uci -q get 5gmodem.health.manual_selected)
	if uplink_manual_blocked "$_ra_n" "$_ra_selected" "$_ra_manual"; then
		_ra_d=$(_policy_dev "$_ra_n")
		[ -z "$_ra_d" ] || manual_uplink_prune "$_ra_n" "$_ra_d" "$_ra_selected" "$_ra_manual"
		exit 0
	fi
	[ "$_ra_en" = "1" ] && exit 0
	_ra_m=$(uci -q get "network.$_ra_n.metric")
	case "$_ra_m" in ''|*[!0-9]*) exit 0 ;; esac
	_ra_d=$(_policy_dev "$_ra_n"); [ -n "$_ra_d" ] || exit 0
	exec 9>"/tmp/5gmodem/health.lock"
	flock 9
	_rerank_default_route "$_ra_n" "$_ra_m" "$_ra_d"
	_rerank_iface_routes "$_ra_d" "$_ra_m" "$_ra_n"
	uplink_notify netpri
	;;

worder)
	shift
	_wo=""
	for _wk in "$@"; do
		case "$_wk" in
			p:*|s:*|speed) _wo="${_wo:+$_wo }$_wk" ;;
		esac
	done
	if [ -n "$_wo" ]; then
		uci -q set "5gmodem.@5gmodem[0].widget_order=$_wo"
	else
		uci -q delete "5gmodem.@5gmodem[0].widget_order" 2>/dev/null
	fi
	_WRNL='
'
	_wo_reorder() {
		[ -n "$4" ] || return 0
		_wr_pairs=""
		_wr_i=0
		while [ "$(uci -q get "5gmodem.@$1[$_wr_i]" 2>/dev/null)" = "$1" ]; do
			_wr_v=$(uci -q get "5gmodem.@$1[$_wr_i].$2")
			_wr_x=""
			[ -n "$3" ] && _wr_x=$(uci -q get "5gmodem.@$1[$_wr_i].$3")
			_wr_pairs="${_wr_pairs}${_wr_v}~${_wr_x}${_WRNL}"
			_wr_i=$((_wr_i + 1))
		done
		[ "$_wr_i" -gt 1 ] || return 0
		_wr_out=""
		for _wr_want in $4; do
			_wr_rest=""; _wr_hit=""
			_wr_old="$_wr_pairs"
			while [ -n "$_wr_old" ]; do
				_wr_l="${_wr_old%%${_WRNL}*}"; _wr_old="${_wr_old#*${_WRNL}}"
				if [ -z "$_wr_hit" ]; then
					case "$_wr_l" in
						"$_wr_want~"*) _wr_hit="$_wr_l"; continue ;;
					esac
				fi
				_wr_rest="${_wr_rest}${_wr_l}${_WRNL}"
			done
			[ -n "$_wr_hit" ] && { _wr_out="${_wr_out}${_wr_hit}${_WRNL}"; _wr_pairs="$_wr_rest"; }
		done
		_wr_out="${_wr_out}${_wr_pairs}"
		_wr_i=0
		while [ -n "$_wr_out" ]; do
			_wr_l="${_wr_out%%${_WRNL}*}"; _wr_out="${_wr_out#*${_WRNL}}"
			uci -q set "5gmodem.@$1[$_wr_i].$2=${_wr_l%%~*}"
			[ -n "$3" ] && uci -q set "5gmodem.@$1[$_wr_i].$3=${_wr_l#*~}"
			_wr_i=$((_wr_i + 1))
		done
	}
	_wo_ping=""; _wo_svc=""
	for _wk in $_wo; do
		case "$_wk" in
			p:*)          _wo_ping="${_wo_ping:+$_wo_ping }${_wk#p:}" ;;
			s:ssclash-go) _wo_svc="${_wo_svc:+$_wo_svc }ssclash" ;;
			s:ssclash)    _wo_svc="${_wo_svc:+$_wo_svc }clash" ;;
			s:*)          _wo_svc="${_wo_svc:+$_wo_svc }${_wk#s:}" ;;
		esac
	done
	_wo_reorder pingwidget host mode "$_wo_ping"
	_wo_reorder svcwidget service "" "$_wo_svc"
	uci -q commit 5gmodem
	echo '{"ok":1}'
	;;

order)
	shift
	_select=0
	if [ "$1" = --select ]; then _select=1; shift; fi
	[ -n "$1" ] || { echo '{"error":"no order"}'; exit 1; }
	_ord=""
	_wz=" $(wan_nets) "
	_requested=""
	if [ "$_select" = 1 ]; then
		case "$_wz" in *" $1 "*) _requested=$1 ;; *) echo '{"error":"not a wan uplink"}'; exit 1 ;; esac
	fi
	for _oi in "$@"; do
		netpri_hidden "$_oi" && { echo '{"error":"hidden interface"}'; exit 1; }
		case "$_wz" in
			*" $_oi "*) _ord="$_ord $_oi" ;;
			*) logger -t 5gmodem "netpri order: '$_oi' is not a wan-zone uplink - skipping" ;;
		esac
	done
	[ -n "$_ord" ] || { echo '{"error":"no valid interfaces"}'; exit 1; }
	_first_uplink=${_ord# }
	_first_uplink=${_first_uplink%% *}
	_action=drag
	[ "$_select" = 0 ] || _action=select
	netpri_prepare_rank "$_first_uplink" "$_action" || exit 1
	netpri_promote_before_commit "$_first_uplink" || exit 1
	_current_selection=$(uci -q get 5gmodem.health.manual_selected)
	if [ "$_select" = 0 ] && netpri_hidden "$_current_selection"; then
		manual_uplink_select "$_current_selection" || exit 1
	elif [ "$_select" = 1 ] || [ "$_current_selection" = "$_first_uplink" ]; then
		manual_uplink_select "$_first_uplink" || exit 1
	else
		manual_uplink_select "" || exit 1
	fi
	netpri_clear_demoted
	note_foreign_uci network "netpri order"
	_rank=$(_metric_base)
	_np_plan=""
	for n in $_ord $(wan_nets); do
		[ -n "$n" ] || continue
		case " $_seen_o " in *" $n "*) continue ;; esac
		_seen_o="$_seen_o $n"
		netpri_hidden "$n" && continue
		ucinet_has "$n" || continue
		_rank=$(netpri_rank_slot "$_rank")
		target_rank=$_rank
		[ "$n" != "$_first_uplink" ] || target_rank=${_NP_FORCE_FIRST:-$_rank}
		_np_plan="$_np_plan $n:$target_rank"
		uci -q set "network.$n.metric=$target_rank" || netpri_save_failed
		_rank=$((_rank + 10))
	done
	uci -q commit network || netpri_save_failed
	netpri_apply_plan "$_requested" $_np_plan || exit 1
	if [ "$_select" = 1 ]; then
		echo '{"result":"ok","changed":true,"mode":"order","saved":true,"switched":true}'
	else
		echo '{"result":"ok","changed":true,"mode":"order","saved":true}'
	fi
	;;

ping)
	# The page never waits for a probe: a blocked site takes up to ~20 s, and uhttpd runs only
	# 3 CGI scripts at once (max_requests 3), so waiting probes stalled the whole page. The probe
	# runs detached and writes /tmp/5gmodem/ping/<host>.json; the page gets the last result at
	# once, "busy":1 while a fresh one is being taken, and "pending":1 before the first one.
	# the host comes from the page: letters, digits, dot, dash, colon only, and never an option
	case "${2:-}" in -*|*[!A-Za-z0-9.:_-]*) echo '{"ok":0}'; exit 0 ;; esac
	[ "${#2}" -le 120 ] || { echo '{"ok":0}'; exit 0; }
	if [ -z "$NETPRI_PING_FG" ]; then
		_pg_h="${2:-youtube.com}"
		_pg_d=/tmp/5gmodem/ping
		_pg_k=$(printf '%s' "$_pg_h" | tr -c 'A-Za-z0-9.-' '_')
		_pg_f="$_pg_d/$_pg_k.json"; _pg_l="$_pg_d/$_pg_k.lock"
		mkdir -p "$_pg_d" 2>/dev/null
		if [ "$3" != background ]; then
			read -r _pg_up _ < /proc/uptime
			printf '%s\n' "${_pg_up%%.*}" > "$_pg_d/$_pg_k.ui"
		fi
		# a lock left by a killed probe (busybox "-mmin +1" means two minutes or more)
		[ -d "$_pg_l" ] && [ -n "$(find "$_pg_l" -maxdepth 0 -mmin +1 2>/dev/null)" ] && rmdir "$_pg_l" 2>/dev/null
		# a result younger than 15 s is the answer: the page re-asks every second while "busy", and
		# a shorter window started a new probe on every re-ask over a slow link
		_pg_fresh=""
		if [ -s "$_pg_f" ]; then
			_pg_a=$(( $(date +%s) - $(date -r "$_pg_f" +%s 2>/dev/null || echo 0) ))
			[ "$_pg_a" -ge 0 ] && [ "$_pg_a" -lt 15 ] && _pg_fresh=1
		fi
		if [ -z "$_pg_fresh" ] && mkdir "$_pg_l" 2>/dev/null; then
			(
				_pg_link=""
				[ ! -f /tmp/5gmodem/uplink.primary ] || read -r _pg_link < /tmp/5gmodem/uplink.primary
				NETPRI_PING_FG=1 sh /usr/share/5gmodem/netpri.sh ping "$_pg_h" > "$_pg_f.tmp" 2>/dev/null
				# Only serialize the final write, never the network probe.
				(
					exec 5>/tmp/5gmodem/uplink.lock || exit 1
					flock 5 || exit 1
					_pg_now=""
					[ ! -f /tmp/5gmodem/uplink.primary ] || read -r _pg_now < /tmp/5gmodem/uplink.primary
					[ "$_pg_link" = "$_pg_now" ] && read -r _pg_reply < "$_pg_f.tmp" || exit 1
					read -r _pg_up _ < /proc/uptime
					_pg_up=${_pg_up%%.*}
					printf '%s,"sample":%s}\n' "${_pg_reply%?}" "$_pg_up" > "$_pg_f.tmp" &&
						mv -f "$_pg_f.tmp" "$_pg_f" || exit 1
					if [ -r /usr/share/5gmodem/check-history.sh ]; then
						. /usr/share/5gmodem/check-history.sh
						_check_record "$_pg_d" "$_pg_up" "$_pg_h" "$_pg_reply"
					fi
				) || rm -f "$_pg_f.tmp"
				rmdir "$_pg_l" 2>/dev/null
			) </dev/null >/dev/null 2>&1 &
		fi
		_pg_b=""; [ -d "$_pg_l" ] && _pg_b=',"busy":1'
		[ -z "$_pg_fresh" ] || _pg_b="$_pg_b,\"age\":$_pg_a"
		if [ -s "$_pg_f" ]; then
			sed -n "1s/}[[:space:]]*\$/$_pg_b}/p" "$_pg_f"
		else
			printf '{"ok":0,"pending":1%s}\n' "$_pg_b"
		fi
		exit 0
	fi
	_TG_CIDR_PKG=/usr/share/5gmodem/telegram-cidr.txt
	_TG_CIDR_NEW=/etc/5gmodem/telegram-cidr.txt
	_tg_cidr_file() {
		[ -s "$_TG_CIDR_NEW" ] && { printf '%s' "$_TG_CIDR_NEW"; return 0; }
		[ -s "$_TG_CIDR_PKG" ] && { printf '%s' "$_TG_CIDR_PKG"; return 0; }
		return 1
	}

	_tg_cidr_refresh() {
		command -v curl >/dev/null 2>&1 || return 0
		_tr_f=$(_tg_cidr_file) || _tr_f=""
		if [ -n "$_tr_f" ] && [ -z "$(find "$_tr_f" -mtime +30 2>/dev/null)" ]; then
			return 0
		fi
		( _tr_t="/tmp/5gmodem/.tgcidr.$$"
		  curl -fsSL -m 20 https://core.telegram.org/resources/cidr.txt -o "$_tr_t" 2>/dev/null || {
		  	rm -f "$_tr_t"; exit 0; }
		  if awk '
		  		/^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+\/[0-9]+$/ {
		  			split($0, c, "/"); if (c[2] + 0 < 8) bad = 1; n++; next }
		  		/^[0-9a-fA-F:]+\/[0-9]+$/ { n++; next }
		  		/^[[:space:]]*$/ { next }
		  		{ bad = 1 }
		  		END { exit((bad || n < 5) ? 1 : 0) }
		  	' "$_tr_t"; then
		  	mkdir -p /etc/5gmodem 2>/dev/null
		  	mv "$_tr_t" "$_TG_CIDR_NEW" 2>/dev/null \
		  		&& logger -t 5gmodem "Telegram network list updated ($(wc -l < "$_TG_CIDR_NEW" | tr -d " ") lines)"
		  else
		  	rm -f "$_tr_t"
		  fi ) >/dev/null 2>&1 </dev/null &
	}

	_tg_cidr_has() {
		_tc_f=$(_tg_cidr_file) || return 1
		awk -v ip="$1" '
			function toint(a,   p) { split(a, p, "."); return p[1]*16777216 + p[2]*65536 + p[3]*256 + p[4] }
			/:/ { next }
			/^[0-9]/ {
				split($1, c, "/")
				bits = c[2] + 0
				if (bits < 1 || bits > 32) next
				d = 2 ^ (32 - bits)
				if (int(toint(ip) / d) == int(toint(c[1]) / d)) { found = 1; exit }
			}
			END { exit(found ? 0 : 1) }
		' "$_tc_f"
	}
	_tg_probe() {
		_tp_cu=$(uci -q get 5gmodem.sms.tg_api_url)
		case "$_tp_cu" in
			http://?*|https://?*)
				_tp_k=""; [ "$(uci -q get 5gmodem.sms.tg_api_insecure)" = 1 ] && _tp_k="-k"
				_tp_w=$(_curl_rtt "${_tp_cu%/}/" -m 6 $_tp_k)
				_tp_c="${_tp_w%% *}"; _tp_t="${_tp_w##* }"
				if [ -n "$_tp_c" ] && [ "$_tp_c" != "000" ]; then
					printf '{"ok":1,"ms":%s,"via":"custom"}\n' "$(printf '%s' "$_tp_t" | awk '{printf "%d", $1 * 1000}')"
				else
					echo '{"ok":0,"via":"custom"}'
				fi
				return 0 ;;
		esac
		_tp_ip=$(nslookup api.telegram.org 2>/dev/null \
			| sed -n 's/^Address: *\([0-9.]*\)$/\1/p' | grep -v '^127\.' | head -1)
		_tp_fake=""
		case "$_tp_ip" in 198.18.*|198.19.*) _tp_fake=1 ;; esac
		if [ -n "$_tp_ip" ] && [ -z "$_tp_fake" ] && ! _tg_cidr_has "$_tp_ip"; then
			printf '{"ok":0,"why":"dns","ip":"%s"}\n' "$_tp_ip"
			return 0
		fi
		[ -n "$_tp_ip" ] || _tp_ip=149.154.167.220
		if command -v curl >/dev/null 2>&1; then
			if [ -z "$_tp_fake" ]; then
				_tp_w=$(_curl_rtt "https://api.telegram.org/" -m 5 \
					--resolve "api.telegram.org:443:$_tp_ip")
				_tp_c="${_tp_w%% *}"; _tp_t="${_tp_w##* }"
				if [ -n "$_tp_c" ] && [ "$_tp_c" != "000" ]; then
					_tg_cidr_refresh
					printf '{"ok":1,"ms":%s,"via":"tls"}\n' \
						"$(printf '%s' "$_tp_t" | awk '{printf "%d", $1 * 1000}')"
					return 0
				fi
			fi
			_tp_pp=$(sed -n 's/^\(mixed-port\|port\) *: *\([0-9]*\).*/\2/p' \
				/opt/clash/config.yaml /etc/clash/config.yaml 2>/dev/null | head -1)
			if [ -n "$_tp_pp" ] && [ "$_tp_pp" != "0" ]; then
				_tp_w=$(_curl_rtt "https://api.telegram.org/" -m 6 -x "http://127.0.0.1:$_tp_pp")
				_tp_c="${_tp_w%% *}"; _tp_t="${_tp_w##* }"
				if [ -n "$_tp_c" ] && [ "$_tp_c" != "000" ]; then
					printf '{"ok":1,"ms":%s,"via":"proxy"}\n' \
						"$(printf '%s' "$_tp_t" | awk '{printf "%d", $1 * 1000}')"
					return 0
				fi
			fi
			_tp_cp=$(_clash_ping api.telegram.org) && { echo "$_tp_cp"; return 0; }
		fi
		echo '{"ok":0,"via":"tls"}'
	}
	case "${2:-}" in
		api.telegram.org|telegram.org|telegram|web.telegram.org)
			_tg_probe; exit 0 ;;
	esac
	_h="${2:-youtube.com}"
	_po=$(ping -c 1 -W 2 "$_h" 2>/dev/null)
	case "$_po" in
		*"(198.18."*|*"(198.19."*)
			if command -v curl >/dev/null 2>&1; then
				_hw=$(_curl_rtt "https://$_h/" -m 4)
				_hc="${_hw%% *}"; _ht="${_hw##* }"
				if [ -n "$_hc" ] && [ "$_hc" != "000" ]; then
					printf '{"ok":1,"ms":%s,"via":"http"}\n' "$(printf '%s' "$_ht" | awk '{printf "%d", $1 * 1000}')"
				else
					_cp_out=$(_clash_ping "$_h") && echo "$_cp_out" || echo '{"ok":0,"via":"http"}'
				fi
			else
				_t0=$(awk '{printf "%.0f", $1 * 100}' /proc/uptime)
				if wget -q --spider -T 4 "https://$_h/" 2>/dev/null; then
					_t1=$(awk '{printf "%.0f", $1 * 100}' /proc/uptime)
					printf '{"ok":1,"ms":%s,"via":"http"}\n' "$(( (_t1 - _t0) * 10 ))"
				else
					echo '{"ok":0,"via":"http"}'
				fi
			fi
			;;
		*)
			_ms=$(printf '%s\n' "$_po" | sed -n 's/.*time=\([0-9]*\).*/\1/p' | head -1)
			if [ -n "$_ms" ]; then
				printf '{"ok":1,"ms":%s}\n' "$_ms"
			else
				if command -v curl >/dev/null 2>&1; then
					_hw=$(_curl_rtt "https://$_h/" -m 4)
					_hc="${_hw%% *}"; _ht="${_hw##* }"
					if [ -n "$_hc" ] && [ "$_hc" != "000" ]; then
						printf '{"ok":1,"ms":%s,"via":"http"}\n' "$(printf '%s' "$_ht" | awk '{printf "%d", $1 * 1000}')"
					else
						_cp_out=$(_clash_ping "$_h"); [ -n "$_cp_out" ] && echo "$_cp_out" || echo '{"ok":0}'
					fi
				elif wget -q --spider -T 4 "https://$_h/" 2>/dev/null; then
					echo '{"ok":1,"ms":0,"via":"http"}'
				else
					_cp_out=$(_clash_ping "$_h"); [ -n "$_cp_out" ] && echo "$_cp_out" || echo '{"ok":0}'
				fi
			fi
			;;
	esac
	;;
svcstatus)
	_svc_json "$2"
	echo
	;;
svcall)
	# '-' = empty list, see docs/subsystems/internet-priority.md#svcall-empty-list
	_sj=""
	for _s in $(printf '%s' "$2" | tr ',' ' '); do
		case "$_s" in ''|-) continue ;; esac
		_sj="$_sj,\"$(json_esc "$_s")\":$(_svc_json "$_s")"
	done
	_cj=""
	for _k in $(printf '%s' "$3" | tr ',' ' '); do
		case "$_k" in
			go|legacy) _kb=/usr/share/5gmodem/ssclash.sh ;;
			nikki)     _kb=/usr/share/5gmodem/nikki.sh ;;
			*)         continue ;;
		esac
		_ko=$("$_kb" status "$_k" 2>/dev/null)
		[ -n "$_ko" ] || _ko='{}'
		_cj="$_cj,\"$_k\":$_ko"
	done
	printf '{"svc":{%s},"ssc":{%s}}\n' "${_sj#,}" "${_cj#,}"
	;;
*)
	echo '{"error":"usage: netpri.sh list|set <iface>"}'
	exit 1
	;;
esac
