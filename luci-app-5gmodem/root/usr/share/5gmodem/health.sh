#!/bin/sh

RES="/usr/share/5gmodem"
. "$RES/lib.sh"

HDIR=/tmp/5gmodem/health
CFG=5gmodem

uci5g_sec_snapshot health

conf() { uci5g_sec_get "$1"; }

H_EN=$(conf enabled)
[ "$(uci -q get "$CFG.@5gmodem[0].widget_netpri")" = "0" ] && H_EN=0
H_INT=$(conf interval);  case "$H_INT" in ''|*[!0-9]*) H_INT=30 ;; esac
H_TGT=$(conf targets);   [ -n "$H_TGT" ] || H_TGT="77.88.8.8 1.1.1.1"
H_RTGT=$(conf restricted_targets)
[ -n "$H_RTGT" ] || H_RTGT="77.88.55.242 5.255.255.242 87.240.132.72 155.212.204.5"
[ "$(conf restricted)" = "0" ] && H_RTGT=""
H_FAILN=$(conf fail_n);  case "$H_FAILN" in ''|*[!0-9]*) H_FAILN=3 ;; esac
H_OKN=$(conf ok_n);      case "$H_OKN" in ''|*[!0-9]*) H_OKN=5 ;; esac
H_FO=$(conf failover)
H_PREFER_FULL=$(conf prefer_full); [ "$H_PREFER_FULL" = 0 ] || H_PREFER_FULL=1
H_FB=$(conf failback); [ "$H_FB" = "demote" ] || H_FB="restore"
H_PG=$(conf proxy_guard); [ "$H_PG" = "0" ] || H_PG=1
H_HEAL=$(conf healing); [ "$H_HEAL" = "0" ] || H_HEAL=1
H_HEALWIFI=$(conf heal_wifi); [ "$H_HEALWIFI" = "0" ] || H_HEALWIFI=1
H_STAPARK=$(conf sta_park); [ "$H_STAPARK" = "1" ] || H_STAPARK=0
H_LR=$(conf lock_release); [ "$H_LR" = "0" ] || H_LR=1
H_PSCRIPT=$(conf power_script)
case "$H_PSCRIPT" in /*[!A-Za-z0-9/._-]*|/) H_PSCRIPT="" ;; /*) ;; *) H_PSCRIPT="" ;; esac

_WANNETS=""; _WANNETS_DONE=""
fw_zone_check() {
	_fz_o=""
	read -r _fz_o 2>/dev/null < "$HDIR/.fwdev_$1"
	[ "$_fz_o" = "$2" ] && return 0
	_fz_z=$(uci show firewall 2>/dev/null | sed -n "s/^firewall\.\([^.]*\)\.name='wan'\$/\1/p" | head -1)
	case " $(uci -q get "firewall.$_fz_z.network") " in *" $1 "*) ;; *) return 0 ;; esac
	_fz_c=$(nft list chain inet fw4 input 2>/dev/null) || return 0
	[ -n "$_fz_c" ] || return 0
	echo "$2" > "$HDIR/.fwdev_$1"
	case "$_fz_c" in *"\"$2\""*) return 0 ;; esac
	_ev "firewall has no rules for $2 ($1) - reloading it so LAN clients get internet"
	( /etc/init.d/firewall reload ) >/dev/null 2>&1 </dev/null 9>&- &
}

wan_nets() {
	if [ -z "$_WANNETS_DONE" ]; then
		_WANNETS_DONE=1
		_WANNETS=$(uplink_nets "$_HDUMP")
	fi
	printf '%s\n' "$_WANNETS"
}

_ev() {
	logger -t 5gmodem "watchdog: $1"
	mkdir -p "$HDIR"
	printf '%s %s\n' "$(date '+%H:%M')" "$1" > "$HDIR/.last_event"
	return 0
}

sec_for_iface_h() {
	uci5g_snapshot
	uplink_modem_owner "$1" "$(uplink_modem_map)"
}

_WLDUMP=""; _WLDUMP_DONE=""
is_wifi_iface() {
	if [ -z "$_WLDUMP_DONE" ]; then
		_WLDUMP_DONE=1
		_WLDUMP=$(uci show wireless 2>/dev/null)
	fi
	case "$_WLDUMP" in
		*".network='$1'"*) return 0 ;;
		*) return 1 ;;
	esac
}

wifi_secs_for() {
	is_wifi_iface "$1" || return 1
	printf '%s\n' "$_WLDUMP" | sed -n "s/^wireless\.\([^.]*\)\.network='\?$1'\?\$/\1/p"
}

# Pick a usable STA and its own radio together. Return 1 for an administrative
# stop, 2 for a transition or an unavailable snapshot (defer without charging).
wifi_target() {
	local net="$1" dump auto dev status sec radio prefix name pending="" live=""
	_w_count=0 _w_radio="" _w_sta="" _w_section=""
	dump="$2"
	[ -n "$dump" ] || dump=$(ubus call network.interface dump 2>/dev/null) || return 2
	[ -n "$dump" ] || return 2
	prefix="@.interface[@.interface=\"$net\"]"
	auto=$(printf '%s' "$dump" | jsonfilter -e "$prefix.autostart" 2>/dev/null)
	[ "$auto" != false ] || return 1
	[ "$(uci -q get "network.$net.disabled")" != 1 ] || return 1
	# auto=0 also allows a deliberate runtime start.
	if [ -z "$auto" ] && [ "$(uci -q get "network.$net.auto")" = 0 ]; then
		[ "$(printf '%s' "$dump" | jsonfilter -e "$prefix.up" 2>/dev/null)" = true ] || return 1
	fi
	[ "$(printf '%s' "$dump" | jsonfilter -e "$prefix.pending" 2>/dev/null)" != true ] || return 2
	dev=$(printf '%s' "$dump" | jsonfilter -e "$prefix.device" 2>/dev/null | head -1)
	status=$(ubus call network.wireless status 2>/dev/null) || return 2
	[ -n "$status" ] || return 2
	_w_status="$status"
	for sec in $(wifi_secs_for "$net"); do
		[ "$(uci -q get "wireless.$sec.mode")" = sta ] || continue
		[ "$(uci -q get "wireless.$sec.disabled")" != 1 ] || continue
		radio=$(uci -q get "wireless.$sec.device")
		case "$radio" in ''|*[!A-Za-z0-9_-]*) continue ;; esac
		[ "$(uci -q get "wireless.$radio.disabled")" != 1 ] || continue
		prefix="@['$radio']"
		[ "$(printf '%s' "$status" | jsonfilter -e "$prefix.autostart" 2>/dev/null)" != false ] || continue
		[ "$(printf '%s' "$status" | jsonfilter -e "$prefix.disabled" 2>/dev/null)" != true ] || continue
		if [ "$(printf '%s' "$status" | jsonfilter -e "$prefix.pending" 2>/dev/null)" = true ]; then
			pending=1
			continue
		fi
		# Never send supplicant commands to a bridge, an AP or a stale device.
		name=$(printf '%s' "$status" | jsonfilter -e "$prefix.interfaces[@.section=\"$sec\"].ifname" 2>/dev/null | head -1)
		_w_count=$((_w_count + 1))
		if [ -n "$name" ] && [ "$name" = "$dev" ]; then live=1
		elif [ -n "$_w_radio" ]; then continue
		fi
		_w_radio=$radio _w_section=$sec _w_sta=$name
	done
	[ -z "$pending" ] || return 2
	[ "$_w_count" -gt 0 ] || return 1
	[ -n "$live" ] || [ "$_w_count" = 1 ] || _w_sta=""
	return 0
}

wifi_reload_allowed() {
	# A global reload can also revive another station's manually stopped radio.
	[ "$_w_count" = 1 ] || return 1
	local r
	for r in $(printf '%s\n' "$_WLDUMP" | sed -n 's/^wireless\.\([^.]*\)=wifi-device$/\1/p'); do
		[ "$(uci -q get "wireless.$r.disabled")" != 1 ] || return 1
	done
	printf '%s' "$_w_status" | jsonfilter -e '@.*.autostart' 2>/dev/null | grep -qx false && return 1
	printf '%s' "$_w_status" | jsonfilter -e '@.*.disabled' -e '@.*.pending' 2>/dev/null | grep -qx true && return 1
	return 0
}

wifi_recheck() {
	local radio="$_w_radio" sec="$_w_section" sta="$_w_sta" rc
	standby_active && return 1
	_WLDUMP_DONE=""
	is_wifi_iface "$1" || return 1
	wifi_target "$1" || {
		rc=$?
		[ "$rc" != 1 ] || rm -f "$HDIR/$1.heal"
		return 1
	}
	[ "$radio" = "$_w_radio" ] && [ "$sec" = "$_w_section" ] || return 1
	[ "$2" != station ] || [ "$sta" = "$_w_sta" ]
}

wifi_recover() {
	local net="$1" step="$2" next="$3" now="$4" count="$5" attempt="$6" device
	wifi_recheck "$net" "$step" || return 0
	if [ "$step" = reload ] && ! wifi_reload_allowed; then step=radio; next=3; fi
	# Charge only after the worker confirms eligibility using fresh snapshots.
	printf '%s %s %s\n' "$next" "$now" "$count" > "$HDIR/$net.heal"
	_ev "healing $net: Wi-Fi $step on $_w_radio ($attempt)"
	[ "$count" -lt "$HEAL_MAX" ] || _ev "healing $net: attempts exhausted - manual intervention needed"
	case "$step" in
		reconnect)
			# Queue up immediately while netifd tears down. A delayed iface_up
			# would do another down/up and could undo a later manual stop.
			ubus call "network.interface.$net" down && ubus call "network.interface.$net" up
			return ;;
		station)
			ubus call "wpa_supplicant.$_w_sta" control '{"command":"REASSOCIATE"}' || {
				wifi_recheck "$net" station || return 0
				iw dev "$_w_sta" disconnect
			}
			sleep 6 ;;
		radio)
			device="{\"device\":\"$_w_radio\"}"
			# Our own down sets autostart=false. Pair it with up without a
			# sleep or an intervening status probe. netifd queues the restart.
			ubus call network.wireless down "$device" && ubus call network.wireless up "$device"
			sleep 3 ;;
		reload)
			ubus call network reload
			sleep 3 ;;
	esac
	wifi_recheck "$net" && ubus call "network.interface.$net" up
}

iface_dev() {
	local key dev
	for key in "$1" "${1}_4" "${1}_6"; do
		[ "$key" = "$1" ] || ! ucinet_has "$key" || continue
		dev=$(printf '%s' "$_HDUMP" | jsonfilter -e "@.interface[@.interface=\"$key\"].l3_device" 2>/dev/null | head -1)
		[ -z "$dev" ] || { printf '%s' "$dev"; return 0; }
	done
	return 1
}

_global_ipv6() {
	ip -6 addr show dev "$1" scope global 2>/dev/null |
		awk '/inet6 .*scope global/ && !/tentative|dadfailed/ {print $2; exit}'
}

probe_dev() {
	_pd_dev="$1"; H_MS=""; H_RESTR=""
	local targets="$H_TGT" family="" host
	if ! ip -4 addr show dev "$1" 2>/dev/null | grep -q ' inet ' &&
	   [ -n "$(_global_ipv6 "$1")" ]; then
		family=-6
		targets=""
		for host in $H_TGT; do
			case "$host" in *[!0-9.]*) targets="$targets $host" ;; esac
		done
		[ -n "$targets" ] || targets="2a02:6b8::feed:0ff 2606:4700:4700::1111"
	fi
	for _pd_t in $targets; do
		_pd_o=$(ping $family -I "$_pd_dev" -c 1 -W 2 "$_pd_t" 2>/dev/null)
		case "$_pd_o" in
			*"(198.18."*|*"(198.19."*) continue ;;
		esac
		case "$_pd_o" in
			*" 0% packet loss"*|*"1 packets received"*)
				H_MS=$(printf '%s\n' "$_pd_o" | sed -n 's/.*time=\([0-9.]*\).*/\1/p' | head -1)
				H_MS="${H_MS%%.*}"
				return 0 ;;
		esac
	done
	command -v curl >/dev/null 2>&1 || return 1
	for _pd_t in $targets; do
		case "$_pd_t" in *:*) host="[$_pd_t]" ;; *[A-Za-z]*) continue ;; *) host=$_pd_t ;; esac
		# see docs/subsystems/health-and-recovery.md#curl-interface-if-prefix
		_pd_tc=$(curl -q $family -s -m 3 --noproxy '*' --interface "if!$_pd_dev" -o /dev/null -w '%{time_connect}' "https://$host/" 2>/dev/null)
		case "$_pd_tc" in
			''|0|0.000000) ;;
			*)
				H_MS=$(printf '%s' "$_pd_tc" | awk '{printf "%d", $1 * 1000}')
				return 0 ;;
		esac
	done
	[ -z "$family" ] || return 1
	probe_restricted "$_pd_dev"
}

probe_restricted() {
	[ -n "$H_RTGT" ] || return 1
	mkdir -p "$HDIR"
	_pr_pids=""; _pr_n=0
	for _pr_t in $H_RTGT; do
		case "$_pr_t" in *[!0-9.]*) continue ;; esac
		_pr_n=$((_pr_n + 1))
		(
			_pr_c=$(curl -q -4 -s -m 3 --noproxy '*' --interface "if!$1" -o /dev/null -w '%{time_connect}' "https://$_pr_t/" 2>/dev/null)
			case "$_pr_c" in ''|0|0.000000) ;; *) printf '%s\n' "$_pr_c" > "$HDIR/.rp.$$.$_pr_n" ;; esac
		) </dev/null >/dev/null 2>&1 9>&- &
		_pr_pids="$_pr_pids $!"
	done
	[ -n "$_pr_pids" ] || return 1
	wait $_pr_pids 2>/dev/null
	_pr_c=$(cat "$HDIR"/.rp.$$.* 2>/dev/null | head -n 1)
	rm -f "$HDIR"/.rp.$$.* 2>/dev/null
	[ -n "$_pr_c" ] || return 1
	H_MS=$(printf '%s' "$_pr_c" | awk '{printf "%d", $1 * 1000}')
	H_RESTR=1
	return 0
}

restricted_mark() {
	if [ -n "$H_RESTR" ]; then
		[ -f "$HDIR/.restricted_$1" ] && return 0
		if [ ! -f "$HDIR/.restricted_p_$1" ]; then
			: > "$HDIR/.restricted_p_$1"
			return 0
		fi
		rm -f "$HDIR/.restricted_p_$1"
		: > "$HDIR/.restricted_$1"
		_ev "link $1: only whitelisted services answer (restricted network) - kept as alive, no healing"
	else
		rm -f "$HDIR/.restricted_p_$1"
		if [ -f "$HDIR/.restricted_$1" ]; then
			rm -f "$HDIR/.restricted_$1"
			_ev "link $1: full internet is back"
		fi
	fi
}

probe_proxy() {
	command -v curl >/dev/null 2>&1 || return 1
	_pp_p=$(net_proxy_port) || return 1
	for _pp_t in $H_TGT; do
		case "$_pp_t" in *[A-Za-z]*) continue ;; esac
		curl -sk -m 5 -x "http://127.0.0.1:$_pp_p" -o /dev/null "https://$_pp_t/" 2>/dev/null && return 0
	done
	return 1
}

judge() {
	_j_if="$1"; _j_ok="$2"; _j_ms="$3"
	_j_st=unknown; _j_f=0; _j_o=0; _j_lms=""; _j_since=$(uptime_s)
	[ -f "$HDIR/$_j_if" ] && read -r _j_st _j_f _j_o _j_lms _j_since < "$HDIR/$_j_if"
	_j_new="$_j_st"
	if [ "$_j_ok" = 1 ]; then
		[ ! -f "$HDIR/.silent_$_j_if" ] || rm -f "$HDIR/.silent_$_j_if"
		[ ! -f "$HDIR/.recovery_$_j_if" ] || rm -f "$HDIR/.recovery_$_j_if"
		_j_f=0; _j_o=$((_j_o + 1)); _j_lms="$_j_ms"
		case "$_j_st" in unknown|gone) _j_new=up ;; esac
		[ "$_j_st" = down ] && [ "$_j_o" -ge "$H_OKN" ] && _j_new=up
	else
		_j_o=0; _j_f=$((_j_f + 1))
		[ "$_j_st" != down ] && [ "$_j_f" -ge "$H_FAILN" ] && _j_new=down
	fi
	if [ "$_j_new" != "$_j_st" ]; then
		_j_since=$(uptime_s)
		if [ "$_j_new" = up ]; then
			_j_wasdown=""
			[ "$_j_st" = down ] && _j_wasdown=1
			[ "$_j_st" = gone ] && [ -f "$HDIR/$_j_if.heal" ] && _j_wasdown=1
			_j_hl=0
			[ -f "$HDIR/$_j_if.heal" ] && read -r _ _j_hl _ < "$HDIR/$_j_if.heal"
			case "$_j_hl" in ''|*[!0-9]*) _j_hl=0 ;; esac
			[ $(( $(uptime_s) - _j_hl )) -ge 900 ] && rm -f "$HDIR/$_j_if.heal"
			rm -f "$HDIR/$_j_if.nosim" \
				"$HDIR/$_j_if.mmoff" "$HDIR/$_j_if.on2g" "$HDIR/$_j_if.srch" "$HDIR/$_j_if.radio" "$HDIR/$_j_if.mmbusy" "$HDIR/$_j_if.noproto"
			if [ "$H_FB" = "demote" ] && [ -n "$_j_wasdown" ]; then
				: > "$HDIR/$_j_if.demoted"
				_ev "link $_j_if is back - kept at the end (per settings)"
			else
				_ev "link $_j_if is back"
			fi
		else
			_ev "link $_j_if went down (missed $_j_f/$H_FAILN pings)"
		fi
	fi
	# A fresh route after our own reconnect is not sustained recovery.
	if [ "$_j_o" -ge "${H_OKN:-5}" ] && { [ -f "$HDIR/$_j_if.nodata" ] || [ -f "$HDIR/.hard_$_j_if" ]; }; then
		rm -f "$HDIR/$_j_if.nodata" "$HDIR/.hard_$_j_if"
	fi
	if [ "$_j_new" = up ] && [ "$_j_st" = up ] && [ -f "$HDIR/$_j_if.heal" ]; then
		_j_hl=0
		read -r _ _j_hl _ < "$HDIR/$_j_if.heal"
		case "$_j_hl" in ''|*[!0-9]*) _j_hl=0 ;; esac
		[ $(( $(uptime_s) - _j_hl )) -ge 900 ] && rm -f "$HDIR/$_j_if.heal"
	fi
	printf '%s %s %s %s %s\n' "$_j_new" "$_j_f" "$_j_o" "${_j_lms:-0}" "$_j_since" > "$HDIR/$_j_if.tmp" \
		&& mv "$HDIR/$_j_if.tmp" "$HDIR/$_j_if"
}

round() {
	mkdir -p "$HDIR"
	ucinet_snapshot
	# A failed netifd snapshot is not evidence that every link disappeared.
	_HDUMP=$(ubus call network.interface dump 2>/dev/null) || return 1
	[ -n "$(printf '%s' "$_HDUMP" | jsonfilter -e '@.interface[0].interface' 2>/dev/null)" ] || return 1
	uptime_s > "$HDIR/.t"
	# fill the cache in this shell: $(wan_nets) runs in a subshell and loses it,
	# so the probe loop and the ghost cleanup below each re-ran the route scan
	wan_nets >/dev/null
	for _r_n in $(wan_nets); do
		case "$_r_n" in
			*6) _r_p=$(ucinet_get "$_r_n" proto)
			    [ -n "$_r_p" ] || _r_p=$(printf '%s' "$_HDUMP" \
				| jsonfilter -e "@.interface[@.interface='$_r_n'].proto" 2>/dev/null | head -1)
			    case "$_r_p" in dhcpv6|6in4|6to4|6rd) rm -f "$HDIR/$_r_n"; continue ;; esac ;;
		esac
		_r_dev=$(iface_dev "$_r_n")
		if [ -z "$_r_dev" ]; then
			rm -f "$HDIR/.fwdev_$_r_n"
			if [ -f "$HDIR/$_r_n" ]; then
				read -r _r_ost _ _ _ _r_osince < "$HDIR/$_r_n"
				_r_gs=$(uptime_s)
				[ "$_r_ost" = gone ] && _r_gs="$_r_osince"
				printf 'gone 0 0 0 %s\n' "$_r_gs" > "$HDIR/$_r_n.tmp" \
					&& mv "$HDIR/$_r_n.tmp" "$HDIR/$_r_n"
			else
				_r_sec=$(sec_for_iface_h "$_r_n")
				if [ -n "$_r_sec" ]; then
					_r_pth=$(uci -q get "$CFG.$_r_sec.path")
					if usb_path_present "$_r_pth" \
					   && [ "$(uci -q get "network.$_r_n.auto")" != "0" ] \
					   && [ "$(uci -q get "network.$_r_n.disabled")" != "1" ]; then
						printf 'gone 0 0 0 %s\n' "$(uptime_s)" > "$HDIR/$_r_n.tmp" \
							&& mv "$HDIR/$_r_n.tmp" "$HDIR/$_r_n"
					fi
				fi
			fi
			continue
		fi
		if probe_dev "$_r_dev"; then judge "$_r_n" 1 "$H_MS"; restricted_mark "$_r_n"; fw_zone_check "$_r_n" "$_r_dev"; else judge "$_r_n" 0 ""; fi
	done
	_r_zone=" $(wan_nets | tr '\n' ' ') "
	for _r_f in "$HDIR"/*; do
		[ -f "$_r_f" ] || continue
		case "$_r_f" in */.t|*.heal|*.demoted|*.nosim|*.nodata|*.mmoff|*.on2g|*.srch|*.radio|*.mmbusy|*.noproto) continue ;; esac
		_r_bn="${_r_f##*/}"
		case "$_r_zone" in
			*" $_r_bn "*) ;;
			*) rm -f "$HDIR/.recovery_$_r_bn" "$HDIR/.hard_$_r_bn" "$HDIR/.dns_$_r_bn" "$_r_f" "$_r_f.heal" "$_r_f.demoted" "$_r_f.radio" "$_r_f.nosim" \
				"$_r_f.nodata" "$_r_f.mmoff" "$_r_f.on2g" "$_r_f.srch" "$_r_f.mmbusy" "$_r_f.noproto" ;;
		esac
	done
	return 0
}

# Separate from reachability: no result here can mark a link down or start healing.
_access_http() {
	local response rc=0
	response=$(curl -q -4 -s -I --noproxy '*' --interface "if!$1" -m 3 -o /dev/null \
		-w '%{http_code}:%{time_namelookup}' "$2" 2>/dev/null) || rc=$?
	case "$rc:${response%%:*}" in
		0:204) [ "$3" = google ] && { echo ok; return; } ;;
		0:200) [ "$3" != google ] && { echo ok; return; } ;;
		0:301|0:302) case "$3" in local|cloud) echo ok; return ;; esac ;;
		7:*|28:*|52:*|56:*)
			# A timeout before resolution is ambiguous. Never count DNS,
			# certificate, interface or unexpected HTTP errors as blocking.
			[ "$3" = cloud ] && { echo blocked; return; }
			case "${response#*:}" in ''|0|0.000000) ;; *) echo blocked; return ;; esac ;;
	esac
	echo unknown
}

_access_sample() {
	local prefix="$HDIR/.check_$1" cloud google github domestic pids
	# Normally one tiny request suffices. Only fan out on failure.
	cloud=$(_access_http "$2" https://1.1.1.1/ cloud)
	if [ "$cloud" = ok ]; then echo full; return; fi
	_access_http "$2" https://www.google.com/generate_204 google > "$prefix.g" & pids=$!
	_access_http "$2" https://github.com/robots.txt github > "$prefix.h" & pids="$pids $!"
	_access_http "$2" https://ya.ru/ local > "$prefix.y" & pids="$pids $!"
	wait $pids
	read -r google < "$prefix.g"
	read -r github < "$prefix.h"
	read -r domestic < "$prefix.y"
	rm -f "$prefix.g" "$prefix.h" "$prefix.y"
	if [ "$google" = ok ] || [ "$github" = ok ]; then
		echo full
	elif [ "$cloud:$google:$github:$domestic" = blocked:blocked:blocked:ok ]; then
		echo limited
	else
		echo unknown
	fi
}

_access_update() {
	local file="$HDIR/.access_$1" status=unknown pending=- last=0 device since sample
	if [ -f "$file" ]; then
		read -r status pending last device since _ < "$file"
		if [ "$device" != "$2" ] || [ "$since" != "$3" ]; then
			status=unknown; pending=-
		elif [ $(($4 - last)) -lt 60 ]; then
			return 0
		fi
	fi
	sample=$(_access_sample "$1" "$2")
	if [ "$sample" = unknown ] || [ "$sample" = "$status" ]; then
		pending=-
	elif [ "$sample" = "$pending" ]; then
		case "$status:$sample" in
			*:limited) echo limited > "$HDIR/.transition_$1" ;;
			limited:full) echo full > "$HDIR/.transition_$1" ;;
		esac
		status=$sample; pending=-
	else
		pending=$sample
	fi
	printf '%s %s %s %s %s %s\n' "$status" "$pending" "$4" "$2" "$3" "$sample" > "$file.tmp" &&
		mv "$file.tmp" "$file"
}

access_round() {
	local names="" name state fails since dev now pids="" file manual selected
	if [ "$H_FO" = 1 ] && [ "$H_PREFER_FULL" = 1 ] && [ -n "$H_RTGT" ] && command -v curl >/dev/null 2>&1; then
		manual=$(conf manual); selected=$(conf manual_selected)
		for name in $(wan_nets); do
			[ -f "$HDIR/$name" ] || continue
			read -r state _ _ _ _ < "$HDIR/$name" || continue
			[ "$state" = up ] || continue
			uplink_manual_blocked "$name" "$selected" "$manual" && continue
			names="$names $name"
		done
	fi
	set -- $names
	[ "$#" -ge 2 ] || names=""
	for file in "$HDIR"/.access_*; do
		[ -f "$file" ] || continue
		case "$names " in *" ${file##*/.access_} "*) ;; *) rm -f "$file" ;; esac
	done
	[ -n "$names" ] || return 0
	now=$(uptime_s)
	for name in $names; do
		read -r state fails _ _ since < "$HDIR/$name" || continue
		[ "$fails" = 0 ] || continue
		dev=$(iface_dev "$name")
		[ -n "$dev" ] || continue
		( exec 9>&-; _access_update "$name" "$dev" "$since" "$now" ) </dev/null >/dev/null 2>&1 &
		pids="$pids $!"
	done
	[ -z "$pids" ] || wait $pids
	# Serialize the journal after the parallel checks have finished.
	for name in $names; do
		file="$HDIR/.transition_$name"
		[ -s "$file" ] || continue
		read -r state < "$file"
		rm -f "$file"
		case "$state" in
			limited) _ev "link $name: only whitelisted services answer" ;;
			full) _ev "link $name: full internet is back" ;;
		esac
	done
}

PEN=1000

base_metric() {
	_bm=$(ucinet_get "$1" metric); case "$_bm" in ''|*[!0-9]*) _bm=0 ;; esac
	printf '%s' "$_bm"
}

_rt4_args() {
	_r4=$(ucinet_get "$1" ip4table)
	[ -n "$_r4" ] && printf 'table %s' "$_r4"
}

_move_defaults() {
	local _mt_routes _mt_failed=0 _fam _mt_l _mt_seen _mt _mt_a _ln _cm _gw
	for _fam in -4 -6; do
		if [ "$_fam" = "-4" ]; then
			_mt_l="$(ucinet_get "$3" ip4table)"
		else
			_mt_l="$(ucinet_get "$3" ip6table) $(ucinet_get "${3}6" ip6table)"
		fi
		_mt_seen=""
		for _mt in "" $_mt_l; do
			case " $_mt_seen " in *" ${_mt:-main} "*) continue ;; esac
			_mt_seen="$_mt_seen ${_mt:-main}"
			_mt_a=""; [ -n "$_mt" ] && _mt_a="table $_mt"
			_mt_routes=$(ip "$_fam" route show default $_mt_a 2>/dev/null) || {
				_mt_failed=1; continue
			}
			while read -r _ln; do
				case "$_ln" in "default from "*) continue ;; "default "*) ;; *) continue ;; esac
				case "$_ln " in *" dev $1 "*) ;; *) continue ;; esac
				_cm=0
				case "$_ln" in *" metric "*) _cm=${_ln##* metric }; _cm=${_cm%% *} ;; esac
				[ "$_cm" = "$2" ] && continue
				_gw=$(printf '%s' "$_ln" | sed -n 's/.*via \([^ ]*\).*/\1/p')
				route_add_default "$_fam" "$1" "$2" "$_gw" "$_mt_a" || { _mt_failed=1; continue; }
				[ "$RAD_METRIC" = "$_cm" ] && continue
				ip "$_fam" route del default dev "$1" metric "$_cm" $_mt_a 2>/dev/null || _mt_failed=1
			done <<EOF
$_mt_routes
EOF
		done
	done
	return "$_mt_failed"
}

_nd_gw() {
	for _ng_n in "$1" "${1}$3"; do
		[ "$_ng_n" = "$1" ] || ! ucinet_has "$_ng_n" || continue
		_ng_v=$(printf '%s' "$_HDUMP" | jsonfilter \
			-e "@.interface[@.interface=\"$_ng_n\"].route[@.target=\"$2\"].nexthop" 2>/dev/null | head -1)
		[ -n "$_ng_v" ] && { printf '%s' "$_ng_v"; return 0; }
	done
	return 1
}

_rt6_args() {
	for _r6 in "$(ucinet_get "$1" ip6table)" "$(ucinet_get "${1}6" ip6table)"; do
		[ -n "$_r6" ] && { printf 'table %s' "$_r6"; return 0; }
	done
}

_ensure_defaults() {
	_ed_a=$(_rt4_args "$3")
	if ! ip -4 route show default $_ed_a 2>/dev/null | awk -v d="$1" 'index($0 " ", " dev " d " ") {ok=1} END {exit !ok}' \
	   && ip -4 addr show dev "$1" 2>/dev/null | grep -q ' inet '; then
		if _ed_gw=$(_nd_gw "$3" "0.0.0.0" _4); then
			[ "$_ed_gw" = "0.0.0.0" ] && _ed_gw=""
			route_add_default -4 "$1" "$2" "$_ed_gw" "$_ed_a" && \
				_ev "$3 had no default route - restored (metric $2)"
		fi
	fi
	_ed_a6=$(_rt6_args "$3")
	if ! ip -6 route show default $_ed_a6 2>/dev/null | awk -v d="$1" 'index($0 " ", " dev " d " ") {ok=1} END {exit !ok}' \
	   && ip -6 addr show dev "$1" scope global 2>/dev/null | grep -q ' inet6 '; then
		if _ed_gw6=$(_nd_gw "$3" "::" _6); then
			[ "$_ed_gw6" = "::" ] && _ed_gw6=""
			[ -n "$_ed_gw6" ] && route_add_default -6 "$1" "$2" "$_ed_gw6" "$_ed_a6" && \
				_ev "$3 had no IPv6 default route - restored (metric $2)"
		fi
	fi
}

_dns_demote() {
	_dd_f=/tmp/resolv.conf.d/resolv.conf.auto
	[ -n "$1" ] || return 0
	[ -f "$_dd_f" ] || return 0
	_dd_out="$_dd_f.5gmodem"
	# Only netifd-created children share the parent policy. A configured
	# network named e.g. wan_4 owns its resolvers independently.
	local owners="$1" owner child removed
	for owner in $1; do
		for child in "${owner}_4" "${owner}_6"; do
			ucinet_has "$child" || owners="$owners $child"
		done
	done
	awk -v dead=" $owners " '
		/^# Interface / {
			ifc = $3
			skip = (index(dead, " " ifc " ") > 0)
			if (skip) next
		}
		skip && /^nameserver /  { next }
		{ print }
	' "$_dd_f" > "$_dd_out" 2>/dev/null || { rm -f "$_dd_out"; return 0; }
	if ! grep -q '^nameserver ' "$_dd_out" 2>/dev/null; then
		rm -f "$_dd_out"; return 0
	fi
	if cmp -s "$_dd_out" "$_dd_f"; then rm -f "$_dd_out"; return 0; fi
	removed=" $(awk -v dead=" $owners " '/^# Interface / && index(dead," " $3 " ") {printf "%s ",$3}' "$_dd_f")"
	if ! cat "$_dd_out" > "$_dd_f" 2>/dev/null; then rm -f "$_dd_out"; return 1; fi
	for owner in $1; do
		for child in "$owner" "${owner}_4" "${owner}_6"; do
			case "$removed" in *" $child "*) ;; *) continue ;; esac
			[ "$child" = "$owner" ] || ! ucinet_has "$child" || continue
			grep -qxF "$child" "$HDIR/.dns_$owner" 2>/dev/null ||
				printf '%s\n' "$child" >> "$HDIR/.dns_$owner"
		done
	done
	rm -f "$_dd_out"
	killall -HUP dnsmasq 2>/dev/null
	_ev "dropped DNS servers of the dead link(s):$1 - the resolver list follows the traffic now"
}

_dns_restore() {
	_dr_f=/tmp/resolv.conf.d/resolv.conf.auto
	[ -f "$_dr_f" ] || return 0
	local name servers changed="" waiting="" marker="$HDIR/.dns_$1"
	[ -n "$_HDUMP" ] || return 0
	for name in "$1" "${1}_4" "${1}_6"; do
		[ "$name" = "$1" ] || ! ucinet_has "$name" || continue
		# Older watchdogs left an empty marker. New markers record each
		# removed section so late DHCPv6 replies can be retried separately.
		[ ! -s "$marker" ] || grep -qxF "$name" "$marker" || continue
		grep -qxF "# Interface $name" "$_dr_f" && continue
		servers=$(printf '%s' "$_HDUMP" | jsonfilter -e "@.interface[@.interface=\"$name\"]['dns-server'][*]" 2>/dev/null)
		if [ -z "$servers" ]; then
			[ ! -s "$marker" ] || waiting=1
			continue
		fi
		{ printf '# Interface %s\n' "$name"; printf 'nameserver %s\n' $servers; } >> "$_dr_f" || return 1
		changed=1
	done
	[ -n "$waiting" ] || rm -f "$marker"
	[ -n "$changed" ] || return 0
	killall -HUP dnsmasq 2>/dev/null
	_ev "returned DNS servers of $1"
}

enforce() {
	# re-read metrics: netpri set/order may have committed new ones while the
	# probes ran, and the round's snapshot would move the routes back
	ucinet_snapshot
	local highest=0 selected devices="" name dev best_full="" limited="" access metric
	local last_full="" candidate="" chosen="" sample failures
	[ ! -f "$HDIR/.chosen_full" ] || read -r last_full < "$HDIR/.chosen_full"
	selected=$(uci -q get "$CFG.health.manual_selected")
	H_MAN=$(uci -q get "$CFG.health.manual")
	# Pass the same route policy to Wi-Fi recovery, including manual exclusions
	# and persistent failback penalties. Ignore temporary penalties on dead links.
	_e_best_up=""; _e_selected="$selected"
	_e_anyup=""; _e_cnt=0; _e_dead=""
	_history_devices=""
	for _e_f in "$HDIR"/*; do
		[ -f "$_e_f" ] || continue; case "$_e_f" in */.t|*.heal|*.demoted|*.nosim|*.nodata|*.mmoff|*.on2g|*.srch|*.radio|*.mmbusy|*.noproto) continue ;; esac
		read -r _e_st failures _ _ _ < "$_e_f" || continue
		name=${_e_f##*/}
		uplink_manual_blocked "$name" "$selected" "$H_MAN" && continue
		_e_cnt=$((_e_cnt + 1))
		if [ "$H_FB" = restore ] && [ -f "$_e_f.demoted" ]; then rm -f "$_e_f.demoted"; fi
		if [ "$_e_st" = up ]; then
			_e_anyup=1
			metric=$(base_metric "$name")
			if [ -f "$_e_f.demoted" ] && [ "$name" != "$selected" ]; then metric=$((metric + PEN)); fi
			[ "$metric" -le "$highest" ] || highest=$metric
		fi
		if [ -n "$H_MAN" ]; then
			dev=$(iface_dev "$name")
			[ -z "$dev" ] || devices="$devices $dev"
		fi
		[ "$H_FO" = 1 ] && [ "$H_PREFER_FULL" = 1 ] && [ "$_e_st" = up ] || continue
		[ -f "$HDIR/.access_$name" ] && read -r access _ _ _ _ sample < "$HDIR/.access_$name" || continue
		case "$access" in
			limited) limited="$limited $name"; continue ;;
			full)
				# Keep an existing preference during inconclusive checks, but
				# never start a switch on an old successful probe.
				[ "$name" = "$last_full" ] || [ "$sample:$failures" = full:0 ] || continue ;;
			*) continue ;;
		esac
		[ ! -f "$_e_f.demoted" ] || [ "$name" = "$selected" ] || continue
		if [ -z "$best_full" ] || [ "$metric" -lt "$best_full" ]; then best_full=$metric; candidate=$name; fi
	done
	for _e_f in "$HDIR"/*; do
		[ -f "$_e_f" ] || continue; case "$_e_f" in */.t|*.heal|*.demoted|*.nosim|*.nodata|*.mmoff|*.on2g|*.srch|*.radio|*.mmbusy|*.noproto) continue ;; esac
		_e_if="${_e_f##*/}"
		read -r _e_st _ _ _ _ < "$_e_f" || continue
		mbim_dns_fix "$_e_if"
		_e_dev=$(iface_dev "$_e_if")
		_history_devices="$_history_devices $_e_if:$_e_dev"
		[ -n "$_e_dev" ] || continue
		if uplink_manual_blocked "$_e_if" "$selected" "$H_MAN"; then
			case "$devices " in *" $_e_dev "*) ;; *) uplink_drop_main_defaults "$_e_dev" ;; esac
			_e_dead="$_e_dead $_e_if"
			continue
		fi
		_e_base=$(base_metric "$_e_if")
		if [ "$_e_st" = down ] && [ -n "$_e_anyup" ] && [ "$H_FO" = "1" ]; then
			_e_want=$((_e_base + PEN))
			# Even a permanently demoted live route must beat a dead one.
			# Leave room for route_add_default's eight collision retries
			# and the limited-access adjustment. Preserve order among failures.
			[ "$PEN" -gt $((highest + 9)) ] || _e_want=$((highest + 10 + _e_base))
			_e_ta=$(_rt4_args "$_e_if")
			_e_cur=$(ip -4 route show default $_e_ta 2>/dev/null | awk -v d="$_e_dev" '
				index($0 " ", " dev " d " ") {
					m = 0
					for (i = 1; i <= NF; i++) if ($i == "metric") m = $(i + 1)
					print m; exit
				}')
			[ -n "$_e_cur" ] || _e_cur=0
			if [ "$_e_cur" != "$_e_want" ]; then
				_ev "$_e_if has no internet - steering traffic away (metric $_e_base -> $_e_want)"
			fi
			_e_dead="$_e_dead $_e_if"
			_e_target=$_e_want
		elif [ "$_e_st" = up ] && [ "$H_FO" = "1" ] && [ "$_e_cnt" -gt 1 ] \
		     && [ -f "$_e_f.demoted" ] && [ "$_e_if" != "$selected" ]; then
			_e_target=$((_e_base + PEN))
		else
			if ip -4 route show default $(_rt4_args "$_e_if") 2>/dev/null | awk -v d="$_e_dev" 'index($0 " ", " dev " d " ")' | grep -qE "metric $((_e_base + PEN))( |$)"; then
				_ev "$_e_if - restoring priority (metric $_e_base)"
				[ "$_e_st" != up ] || [ -f "$HDIR/.dns_$_e_if" ] || : > "$HDIR/.dns_$_e_if"
			fi
			_e_target=$_e_base
		fi
		if [ "$_e_st" = up ] && [ -f "$HDIR/.dns_$_e_if" ]; then _dns_restore "$_e_if"; fi
		if [ "$_e_st" = up ] && { [ -z "$_e_best_up" ] || [ "$_e_target" -lt "$_e_best_up" ]; }; then
			_e_best_up=$_e_target
		fi
		# Temporary routing preference only. Keep the link up, its DNS, the
		# configured order and the Wi-Fi recovery priorities unchanged.
		if [ -n "$best_full" ] && [ "$_e_if" != "$selected" ] && [ "$_e_target" -le "$best_full" ]; then
			case "$limited " in *" $_e_if "*) _e_target=$((best_full + 1)); chosen=$candidate ;; esac
		fi
		_ensure_defaults "$_e_dev" "$_e_target" "$_e_if"
		_move_defaults "$_e_dev" "$_e_target" "$_e_if"
	done
	if [ "$chosen" != "$last_full" ]; then
		if [ -n "$chosen" ]; then
			_ev "$chosen selected for full access"
			printf '%s\n' "$chosen" > "$HDIR/.chosen_full"
		else
			_ev "$last_full full access preference ended"
			rm -f "$HDIR/.chosen_full"
		fi
	fi
	[ -n "$_e_anyup" ] && _dns_demote "$_e_dead"
	uplink_notify health
}

HEAL_COOLDOWN=$(conf heal_cooldown); case "$HEAL_COOLDOWN" in ''|*[!0-9]*) HEAL_COOLDOWN=300 ;; esac
HEAL_MAX=6

GONE_HEAL_MIN=180

STUCK_DOWN_MIN=900

# Only defer recovery during an actual change or measurement. A hold or
# fallback can last hours and must not disable ordinary link recovery.
cell_trial_active() {
	local dir="/tmp/5gmodem/trial-$1" pid phase
	[ -s "$dir/pid" ] && read -r pid < "$dir/pid" || return 1
	case "$pid" in ''|*[!0-9]*) return 1 ;; esac
	if [ "$2" = changing ]; then
		read -r phase < "$dir/state" || return 1
		case "$phase" in preparing|applying|waiting|measuring|restoring) ;; *) return 1 ;; esac
	fi
	tr '\000' '\n' 2>/dev/null < "/proc/$pid/cmdline" | grep -qxF '/usr/share/5gmodem/cell-trial.sh'
}

heal_cap() { case "$1" in none) echo 0 ;; ifup) echo 1 ;; power) echo 3 ;; *) echo 2 ;; esac }

RADIO_GAP=900

heal_radio_off() {
	[ -n "$2" ] && [ -e "$2" ] || return 1
	[ "$(uci -q get "$CFG.@5gmodem[0].airplane")" = 1 ] && return 1
	[ "$(uci -q get "network.$1.proto")" = ccmni ] && return 1
	command -v tty_no_at >/dev/null 2>&1 || . "$RES/noatports.sh"
	tty_no_at "$2" && return 1
	_hr_t=$(cat "$HDIR/$1.radio" 2>/dev/null)
	case "$_hr_t" in ''|*[!0-9]*) ;; *) [ $(( $(uptime_s) - _hr_t )) -ge "$RADIO_GAP" ] || return 1 ;; esac
	case "$(at_query "$2" "AT+CFUN?" 6 3 2>/dev/null | tr -d '\r' | sed -n 's/.*+CFUN: *\([0-9]*\).*/\1/p' | head -1)" in
		0|4) return 0 ;;
	esac
	return 1
}

mm_registered_now() {
	[ "$(printf '%s' "$_HDUMP" | jsonfilter \
		-e "@.interface[@.interface=\"$1\"].errors[0].code" 2>/dev/null)" = MM_3GPP_OPERATOR_REGISTRATION_FAILED ] || return 1
	[ "$(printf '%s' "$_HDUMP" | jsonfilter \
		-e "@.interface[@.interface=\"$1\"].pending" 2>/dev/null)" = true ] && return 1
	command -v mmcli >/dev/null 2>&1 || return 1
	_mrn_s=$(sec_for_iface_h "$1") || return 1
	_mrn_i=$("$RES/modemswitch.sh" mmindex "$(uci -q get "$CFG.$_mrn_s.path")" 2>/dev/null)
	[ -n "$_mrn_i" ] || return 1
	[ "$(mmcli -m "$_mrn_i" -K 2>/dev/null \
		| sed -n 's/^modem\.generic\.state *: *//p' | head -1)" = registered ]
}


_heal_cmd() {
	standby_active || "$@"
}

_heal_start() {
	( exec 9>&-; _heal_cmd "$@" ) >/dev/null 2>&1 </dev/null &
}

_heal_reconnect() {
	local intent
	intent=$(iface_recovery_id "$1") || return 0
	iface_dialing "$1" && return 0
	ifdown "$1"
	sleep 3
	iface_dialing "$1" && return 0
	_heal_cmd iface_up "$1" "$intent"
}

# The native protocol owns the modem, registration and PDP lifecycle.
# Only recover a stable but silent data session. Never enter the USB ladder.
_telstra_session() {
	local status minimum="${2:-$GONE_HEAL_MIN}"
	status=$(ubus call "network.interface.$1" status 2>/dev/null) || return 1
	set -- $(printf '%s' "$status" | jsonfilter -e '@.proto' -e '@.up' -e '@.pending' \
		-e '@.autostart' -e '@.l3_device' -e '@.uptime' 2>/dev/null)
	[ "$#" = 6 ] && [ "$1 $2 $3 $4" = "telstra true false true" ] || return 1
	case "$5" in ccmni[0-9]*) ;; *) return 1 ;; esac
	case "${5#ccmni}$6" in *[!0-9]*) return 1 ;; esac
	[ "$6" -ge "$minimum" ] || return 1
	[ "$(cat "/sys/class/net/$5/carrier" 2>/dev/null)" = 1 ] || return 1
	printf '%s\n' "$5"
}

_heal_telstra() {
	local iface="$1" file="$HDIR/$1" sec dev rx now since prev last count reg
	local min_age="$GONE_HEAL_MIN" quiet=60 window="$5" swap age snapshot="/tmp/5gmodem/metrics_ccci_.json"
	[ "$H_HEAL" = 1 ] && [ "$3" -gt 0 ] || return 0
	fg360_telstra || return 0
	uplink_manual_blocked "$iface" "$4" "$H_MAN" && return 0
	[ "$(uci -q get "network.$iface.auto")" != 0 ] || return 0
	[ "$(uci -q get "network.$iface.disabled")" != 1 ] || return 0
	[ "$(uci -q get "$CFG.@5gmodem[0].airplane")" != 1 ] || return 0
	sec=$(sec_for_iface_h "$iface") || return 0
	[ "$(uci -q get "$CFG.$sec.path")" = ccci ] || return 0
	[ "$(uci -q get "$CFG.$sec.heal")" != none ] || return 0
	cell_trial_active ccci changing && return 0
	# Without the configured HTTPS fallback a ping-only failure is ambiguous.
	[ -z "$H_RTGT" ] || command -v curl >/dev/null 2>&1 || return 0
	now=$(uptime_s)
	# Start observing RX on the first failure after a confirmed SIM change.
	# Only accelerate a PDP that predates the new SIM by a safe margin.
	if [ -s "$snapshot" ]; then
		swap=$(jsonfilter -i "$snapshot" -e '@.sim_since' 2>/dev/null)
		case "$swap" in
			''|*[!0-9]*) ;;
			*)
				age=$((now - swap))
				if [ "$age" -ge 0 ] && [ "$age" -le 180 ]; then
					min_age=$((age + 10))
					window=$swap
					quiet=10
				fi ;;
		esac
	fi
	[ "$quiet" = 10 ] || { [ "$2" = down ] && [ "$3" -ge "$H_FAILN" ]; } || return 0
	dev=$(_telstra_session "$iface" "$min_age") || return 0
	[ "$dev" = "$(iface_dev "$iface")" ] || return 0
	rx=$(cat "/sys/class/net/$dev/statistics/rx_packets") || return 0
	case "$rx" in ''|*[!0-9]*) return 0 ;; esac
	if ! [ -s "$HDIR/.silent_$iface" ] || ! read -r since prev < "$HDIR/.silent_$iface" ||
	   [ "$prev" != "$dev:$rx" ] || [ "$since" -lt "$window" ]; then
		printf '%s %s\n' "$now" "$dev:$rx" > "$HDIR/.silent_$iface"
		return 0
	fi
	[ "$2" = down ] && [ "$3" -ge "$H_FAILN" ] || return 0
	[ $((now - since)) -ge "$quiet" ] || return 0
	last=0; count=0
	if [ -f "$file.heal" ]; then
		read -r _ last count < "$file.heal" || return 0
		case "$last:$count" in *[!0-9:]*|:*|*:) return 0 ;; esac
	fi
	[ "$count" -lt "$HEAL_MAX" ] && [ $((now - last)) -ge "$HEAL_COOLDOWN" ] || return 0
	# A proxy on a different live uplink says nothing about this session.
	# The common guard covers the last uplink. RX covers an active tunnel.
	reg=$(TELSTRA_WAIT=1 telstra-cli --check_nw_status 2>/dev/null) || return 0
	case "$reg" in *MIPC_NW_REGISTER_STATE_HOME*|*MIPC_NW_REGISTER_STATE_ROAMING*) ;; *) return 0 ;; esac
	[ "$dev" = "$(_telstra_session "$iface" "$min_age")" ] || return 0
	[ "$rx" = "$(cat "/sys/class/net/$dev/statistics/rx_packets")" ] || return 0
	standby_active && return 0
	# netifd stops its own monitor before teardown. ifup would reload all networks.
	ubus call "network.interface.$iface" down >/dev/null || return 0
	if ! ubus call "network.interface.$iface" up >/dev/null; then
		# Retry only a rejected request, never a successful or pending setup.
		iface_up_or_dialing "$iface" || ubus call "network.interface.$iface" up >/dev/null ||
			_ev "failed to start $iface after Telstra teardown"
	fi
	count=$((count + 1))
	printf '1 %s %s\n' "$now" "$count" > "$file.heal"
	rm -f "$HDIR/.silent_$iface"
	_ev "healing $iface: reconnecting silent Telstra session ($count/$HEAL_MAX)"
}

# A failed public probe is not evidence that the radio needs a reset.
_recovery_note() {
	printf '%s %s\n' "$2" "${3:-0}" >"$HDIR/.recovery_$1"
}

_wds_state() {
	local iface=$1 path=$2 dev=$3 wdm st cid ids answer
	wdm=$(uci -q get "network.$iface.device")
	case "$wdm" in /dev/cdc-wdm[0-9]*) ;; *) return 1 ;; esac
	case "${wdm#/dev/cdc-wdm}" in *[!0-9]*) return 1 ;; esac
	[ -c "$wdm" ] && [ -d "/sys/class/net/$dev/device/usbmisc/${wdm##*/}" ] || return 1
	case "$(readlink -f "/sys/class/net/$dev/device")" in *"/$path:"*) ;; *) return 1 ;; esac
	command -v uqmi >/dev/null && command -v fuser >/dev/null || return 1
	# Called in command substitution. Never open a port held by another client.
	exec 7>"/var/lock/5gmodem_qmi_${wdm##*/}.lock"
	flock -n 7 || return 1
	st=$(ifstatus "$iface" 2>/dev/null) || return 1
	set -- $(printf '%s' "$st" | jsonfilter -e '@.proto' -e '@.up' -e '@.pending' -e '@.autostart' -e '@.l3_device')
	case "$1" in qmi|qmiraw) ;; *) return 1 ;; esac
	[ "$2:$3:$4:$5" = "true:false:true:$dev" ] || return 1
	ids=$(printf '%s' "$st" | jsonfilter -e '@.data.cid_4' -e '@.data.cid_6')
	[ -n "$ids" ] || return 1
	for cid in $ids; do
		case "$cid" in ''|*[!0-9]*) return 1 ;; esac
		[ "$cid" -lt 255 ] && [ "$cid" -gt 0 ] || return 1
		fuser "$wdm" >/dev/null 2>&1 && return 1
		answer=$(uqmi -s -d "$wdm" -t 2000 --set-client-id "wds,$cid" --get-data-status 2>/dev/null) || return 1
		case "$answer" in
			'"disconnected"'|disconnected) ;;
			'"connected"'|connected) echo connected; return ;;
			*) return 1 ;;
		esac
	done
	echo lost
}

_silent_recovery() {
	local iface=$1 path=$2 proto=$3 now=$4 dev rx lastdev prev since count=0 due=0 reason=silent delay status
	local file="$HDIR/$1.nodata" over baseline
	dev=$(iface_dev "$iface")
	case "$dev" in ''|*[!a-zA-Z0-9_.:-]*) return 0 ;; esac
	rx=$(cat "/sys/class/net/$dev/statistics/rx_packets" 2>/dev/null)
	case "$rx" in ''|*[!0-9]*) _recovery_note "$iface" unknown; return ;; esac
	read -r over 2>/dev/null < "/sys/class/net/$dev/statistics/rx_over_errors" || over=-
	case "$over" in ''|*[!0-9]*) over=- ;; esac
	if [ -s "$file" ]; then
		read -r count due lastdev prev since baseline < "$file"
		case "$count:$due:$since" in *[!0-9:]*|:*|*::*|*:) count=0; due=0; lastdev= ;; esac
	fi
	if [ "$dev" != "$lastdev" ] || [ "$rx" != "$prev" ]; then
		printf '%s %s %s %s %s %s\n' "$count" "$due" "$dev" "$rx" "$now" "$over" > "$file"
		[ "$due" -gt $((now+90)) ] || due=$((now+90))
		if [ "$dev" = "$lastdev" ]; then reason=traffic; else reason=wait; fi
		_recovery_note "$iface" "$reason" "$due"
		return
	fi
	[ "$count" -lt 4 ] || { _recovery_note "$iface" exhausted; return; }
	[ "$now" -ge "$due" ] && [ $((now-since)) -ge 90 ] || return 0
	# Positive evidence of restricted service vetoes even a soft reconnect.
	if [ -n "$H_RTGT" ]; then
		command -v curl >/dev/null || { _recovery_note "$iface" unknown; return; }
		if probe_restricted "$dev"; then
			printf '%s %s %s %s %s %s\n' "$count" "$due" "$dev" "$rx" "$now" "$over" > "$file"
			_recovery_note "$iface" limited
			return
		fi
	fi
	# A rising USB overrun count is evidence of a receive problem, not
	# permission to change the MTU or reset hardware. Ignore stale totals.
	case "$baseline" in
		''|*[!0-9]*) ;;
		*) if [ "$over" != - ] && [ "$over" -gt "$baseline" ]; then reason=overflow; fi ;;
	esac
	case "$proto" in
		qmi|qmiraw)
			status=$(_wds_state "$iface" "$path" "$dev") || status=unknown
			[ "$status" != lost ] || reason=lost ;;
	esac
	[ "$(iface_dev "$iface")" = "$dev" ] && [ "$(cat "/sys/class/net/$dev/statistics/rx_packets")" = "$rx" ] || return 0
	iface_dialing "$iface" && return 0
	cell_trial_active "$path" changing && return 0
	count=$((count+1))
	case "$count" in 1) delay=300 ;; 2) delay=900 ;; *) delay=1800 ;; esac
	[ -z "$_h_anyup" ] || delay=$((delay*2))
	[ "$delay" -ge "$HEAL_COOLDOWN" ] || delay=$HEAL_COOLDOWN
	due=$((now+delay))
	printf '%s %s %s %s %s %s\n' "$count" "$due" "$dev" "$rx" "$now" "$over" > "$file" || return 0
	if [ "$count" = 4 ]; then _recovery_note "$iface" exhausted; else _recovery_note "$iface" "$reason" "$due"; fi
	_ev "healing $iface: $reason, reconnecting data only ($count/4)"
	_heal_start _heal_reconnect "$iface"
}

heal() {
	[ "$H_HEAL" = "1" ] || [ "$H_HEALWIFI" = "1" ] || return 0
	local failures native_iface best_up="$1" selected="$2" priority
	fg360_native && native_iface=$(fg360_native_iface)
	# Reuse one eligible set for proxy protection, common outages and
	# recovery. A connected manual-only link may have no default route.
	set --
	_h_cnt=0; _h_anyup=""
	for _h_f in "$HDIR"/*; do
		[ -f "$_h_f" ] || continue; case "$_h_f" in */.t|*.heal|*.demoted|*.nosim|*.nodata|*.mmoff|*.on2g|*.srch|*.radio|*.mmbusy|*.noproto) continue ;; esac
		read -r _h_st _ _ _ _ < "$_h_f" || continue
		[ -n "$H_MAN" ] && uplink_manual_blocked "${_h_f##*/}" "$selected" "$H_MAN" && continue
		set -- "$@" "$_h_f"
		_h_cnt=$((_h_cnt + 1))
		[ "$_h_st" = up ] && _h_anyup=1
	done
	if [ -z "$_h_anyup" ] && [ "$_h_cnt" -ge 1 ] && [ "$H_PG" = "1" ] && probe_proxy; then
		_pg_last=$(cat /tmp/5gmodem/health.fwguard 2>/dev/null)
		case "$_pg_last" in ''|*[!0-9]*) _pg_last=0 ;; esac
		_pg_now=$(uptime_s)
		if [ $((_pg_now - _pg_last)) -ge 1800 ] || [ "$_pg_now" -lt "$_pg_last" ]; then
			uptime_s > /tmp/5gmodem/health.fwguard
			_ev "all links fail direct probes, but the internet works via the local proxy - probes look firewall-blocked, healing suspended"
		fi
		return 0
	fi
	_h_dmax=0
	for _h_f in "$@"; do
		read -r _h_st _ _ _ _h_since < "$_h_f" || continue
		[ "$_h_st" = down ] || continue
		case "$_h_since" in ''|*[!0-9]*) continue ;; esac
		[ "$_h_since" -gt "$_h_dmax" ] && _h_dmax="$_h_since"
	done
	_h_dcnt=0
	for _h_f in "$@"; do
		read -r _h_st _ _ _ _h_since < "$_h_f" || continue
		[ "$_h_st" = down ] || continue
		case "$_h_since" in ''|*[!0-9]*) continue ;; esac
		[ $((_h_dmax - _h_since)) -le 300 ] && _h_dcnt=$((_h_dcnt + 1))
	done
	if [ "$_h_dcnt" -gt 1 ] && [ -z "$_h_anyup" ]; then
		_ad_last=$(cat /tmp/5gmodem/health.alldown 2>/dev/null)
		case "$_ad_last" in ''|*[!0-9]*) _ad_last=0 ;; esac
		_ad_now=$(uptime_s)
		if [ $((_ad_now - _ad_last)) -ge 1800 ] || [ "$_ad_now" -lt "$_ad_last" ]; then
			uptime_s > /tmp/5gmodem/health.alldown
			_ev "all $_h_dcnt watched links went down together - looks like a common cause, not a modem fault: healing suspended"
		fi
		return 0
	fi
	for _h_f in "$@"; do
		_h_if="${_h_f##*/}"
		read -r _h_st failures _ _ _h_since < "$_h_f" || continue
		if [ "$_h_if" = "$native_iface" ]; then
			_heal_telstra "$_h_if" "$_h_st" "$failures" "$selected" "$_h_since"
			continue
		fi
		if [ "$H_HEALWIFI" = "1" ] && is_wifi_iface "$_h_if"; then
			case "$_h_st" in down|gone) ;; *) continue ;; esac
			if [ -n "$best_up" ]; then
				priority=$(base_metric "$_h_if")
				if [ "$H_FO" = 1 ] && [ -f "$_h_f.demoted" ] && [ "$_h_if" != "$selected" ]; then
					priority=$((priority + PEN))
				fi
				# Leave lower/equal priority stations to wpa_supplicant. Clear
				# old escalation so a later outage starts with a soft reconnect.
				if [ "$priority" -ge "$best_up" ]; then
					[ ! -f "$_h_f.heal" ] || rm -f "$_h_f.heal"
					continue
				fi
			fi
			wifi_target "$_h_if" "$_HDUMP" || {
				[ "$?" != 1 ] || rm -f "$_h_f.heal"
				continue
			}
			if [ "$_h_st" = down ]; then
				_h_wip=$(printf '%s' "$_HDUMP" | jsonfilter \
					-e "@.interface[@.interface=\"$_h_if\"]['ipv4-address'][0].address" 2>/dev/null)
				if [ -z "$_h_wip" ]; then
					_h_wdev=$(iface_dev "$_h_if")
					[ -z "$_h_wdev" ] || _h_wip=$(_global_ipv6 "$_h_wdev")
				fi
				if [ -n "$_h_wip" ]; then
					_h_wdev=$(printf '%s' "$_HDUMP" | jsonfilter \
						-e "@.interface[@.interface=\"$_h_if\"].device" 2>/dev/null | head -1)
					if [ -n "$_h_wdev" ] && iw dev "$_h_wdev" link 2>/dev/null | grep -q "^Connected"; then
						continue
					fi
				fi
			fi
			_h_multi=""
			if [ "$_w_count" -gt 1 ]; then
				_h_multi=1
				_h_mw="/tmp/5gmodem/health.multi.$_h_if"
				_h_mwt=$(cat "$_h_mw" 2>/dev/null)
				case "$_h_mwt" in ''|*[!0-9]*) _h_mwt=0 ;; esac
				_h_mnow=$(uptime_s)
				if [ $((_h_mnow - _h_mwt)) -ge 3600 ] || [ "$_h_mnow" -lt "$_h_mwt" ]; then
					printf '%s\n' "$_h_mnow" > "$_h_mw"
					_ev "$_h_if is shared by several enabled Wi-Fi stations - netifd keeps re-attaching the interface and DHCP cannot finish; leave one station per network"
				fi
			fi
			_h_step=0; _h_last=0; _h_n=0
			[ -f "$HDIR/$_h_if.heal" ] && read -r _h_step _h_last _h_n < "$HDIR/$_h_if.heal"
			case "$_h_step" in ''|*[!0-9]*) _h_step=0 ;; esac
			case "$_h_last" in ''|*[!0-9]*) _h_last=0 ;; esac
			case "$_h_n" in ''|*[!0-9]*) _h_n=0 ;; esac
			_h_now=$(uptime_s)
			# As long as any uplink works, retry only this station. Count zero
			# marks a soft retry, with its own cooldown and no outage budget used.
			if [ -n "$_h_anyup" ]; then
				if [ "$_h_n" -gt 0 ]; then
					# Discard escalation left by an earlier outage or older watchdog.
					_h_step=1; _h_n=0
					printf '1 %s 0\n' "$_h_last" > "$HDIR/$_h_if.heal"
				fi
				[ $((_h_now - _h_last)) -ge "$HEAL_COOLDOWN" ] || continue
				_h_attempt="station only"
			else
				[ "$_h_n" -lt "$HEAL_MAX" ] || continue
				if [ "$_h_n" -eq 0 ] && [ "$_h_step" -gt 0 ]; then
					# The last working path just failed. Start with a soft step now.
					_h_step=0
				else
					[ $((_h_now - _h_last)) -ge "$HEAL_COOLDOWN" ] || continue
				fi
				_h_n=$((_h_n + 1))
				_h_attempt="$_h_n/$HEAL_MAX"
			fi
			if [ "$_h_step" -lt 1 ] && [ "$_h_st" = down ]; then
				_h_next=1; _h_action=reconnect
			elif [ -n "$_h_anyup" ] || [ "$_h_step" -lt 2 ]; then
				_h_next=2; _h_action=reconnect
				[ -z "$_w_sta" ] || _h_action=station
			elif [ "$_h_step" -lt 3 ] || [ -n "$_h_multi" ]; then
				_h_next=3; _h_action=radio
			else
				_h_next=4; _h_action=reload
			fi
			_heal_start wifi_recover "$_h_if" "$_h_action" "$_h_next" "$_h_now" "$_h_n" "$_h_attempt"
			continue
		fi
		case "$_h_st" in
			down) [ "$failures" -ge "${H_FAILN:-3}" ] || continue
				_h_regnow="" ;;
			gone)
				case "$_h_since" in ''|*[!0-9]*) continue ;; esac
				_h_regnow=""
				mm_registered_now "$_h_if" && _h_regnow=1
				[ -n "$_h_regnow" ] || [ $(( $(uptime_s) - _h_since )) -ge "$GONE_HEAL_MIN" ] || continue ;;
			*) continue ;;
		esac
		[ "$H_HEAL" = "1" ] || continue
		_h_auto=$(printf '%s' "$_HDUMP" | jsonfilter \
			-e "@.interface[@.interface=\"$_h_if\"].autostart" 2>/dev/null)
		if [ -z "$_h_auto" ]; then
			# not in the netifd dump at all (a disabled interface is not listed): the user
			# switched it off, healing must not bring it back
			[ "$(uci -q get "network.$_h_if.auto")" = "0" ] && continue
			[ "$(uci -q get "network.$_h_if.disabled")" = "1" ] && continue
		fi
		if [ "$_h_auto" = "false" ]; then
			[ "$(uci -q get "network.$_h_if.auto")" = "0" ] && continue
			[ "$(uci -q get "network.$_h_if.disabled")" = "1" ] && continue
			if [ -z "$(printf '%s' "$_HDUMP" | jsonfilter \
				-e "@.interface[@.interface=\"$_h_if\"].errors[0].code" 2>/dev/null)" ]; then
				case "$_h_since" in ''|*[!0-9]*) continue ;; esac
				[ $(( $(uptime_s) - _h_since )) -ge "$STUCK_DOWN_MIN" ] || continue
			fi
		fi
		_h_sec=$(sec_for_iface_h "$_h_if") || continue
		_h_cap=$(heal_cap "$(uci -q get "$CFG.$_h_sec.heal")")
		[ "$_h_cap" -ge 1 ] || continue
		_h_illegal=""
		case "$(printf '%s' "$_HDUMP" | jsonfilter \
			-e "@.interface[@.interface=\"$_h_if\"].errors[0].code" 2>/dev/null)" in
			SIM_ILLEGAL_STATE) _h_illegal=1; [ "$_h_cap" -lt 2 ] && _h_cap=2 ;;
		esac
		_h_path=$(uci -q get "$CFG.$_h_sec.path")
		[ -n "$_h_path" ] || continue
		cell_trial_active "$_h_path" changing && continue
		_h_absent=""
		if ! usb_path_present "$_h_path"; then
			[ "$_h_cap" -ge 3 ] && [ "$_h_st" = gone ] || continue
			_h_absent=1
		fi
		if [ -z "$_h_absent" ] && [ -x "$RES/simwait.sh" ]; then
			if [ -f "/tmp/5gmodem/simwait/$_h_if.resume" ] && "$RES/simwait.sh" recovering "$_h_if"; then continue; fi
			_h_simowner=""
			[ "$(uci -q get "network.$_h_if.proto")" = modemmanager ] && _h_simowner=mm
			"$RES/simwait.sh" check "$_h_if" "$_h_sec" "$_h_path" "$(uci -q get "5gmodem.$_h_sec.at_port")" "$_h_simowner" || continue
		fi
		_h_step=0; _h_last=0; _h_n=0
		[ -f "$HDIR/$_h_if.heal" ] && read -r _h_step _h_last _h_n < "$HDIR/$_h_if.heal"
		case "$_h_step" in ''|*[!0-9]*) _h_step=0 ;; esac
		case "$_h_last" in ''|*[!0-9]*) _h_last=0 ;; esac
		case "$_h_n" in ''|*[!0-9]*) _h_n=0 ;; esac
		[ "$_h_n" -lt "$HEAL_MAX" ] || { _recovery_note "$_h_if" exhausted; continue; }
		_h_now=$(uptime_s)
		if [ "$_h_st" != gone ] || [ "$_h_last" != 0 ]; then
			[ $((_h_now - _h_last)) -ge "$HEAL_COOLDOWN" ] || continue
		fi
		_h_pr=$(uci -q get "network.$_h_if.proto")
		# A failed probe may be older than a dial that netifd has just started.
		iface_dialing "$_h_if" && continue
		case "$_h_pr" in
			''|static|none) ;;
			*)
				if [ ! -f "/lib/netifd/proto/$_h_pr.sh" ]; then
					if [ ! -f "$HDIR/$_h_if.noproto" ]; then
						: > "$HDIR/$_h_if.noproto"
						_ev "healing $_h_if: protocol $_h_pr is not installed - healing postponed"
					fi
					continue
				fi
				rm -f "$HDIR/$_h_if.noproto"
				;;
		esac
		_h_lip=$(printf '%s' "$_HDUMP" | jsonfilter \
			-e "@.interface[@.interface=\"$_h_if\"]['ipv4-address'][0].address" 2>/dev/null)
		[ -n "$_h_lip" ] || ucinet_has "${_h_if}_4" || _h_lip=$(printf '%s' "$_HDUMP" | jsonfilter \
			-e "@.interface[@.interface=\"${_h_if}_4\"]['ipv4-address'][0].address" 2>/dev/null)
		if [ -n "$_h_lip" ]; then
			_h_l3=$(printf '%s' "$_HDUMP" | jsonfilter \
				-e "@.interface[@.interface=\"$_h_if\"].l3_device" 2>/dev/null)
			if [ -n "$_h_l3" ] && ! ip -4 addr show dev "$_h_l3" 2>/dev/null \
				| grep -q "inet $_h_lip"; then
				_h_lip=""
			fi
		fi
		# Dynamic children can outlive a stale netifd snapshot.
		if [ -z "$_h_lip" ]; then
			_h_l3=$(iface_dev "$_h_if")
			[ -z "$_h_l3" ] || _h_lip=$(_global_ipv6 "$_h_l3")
			if [ -z "$_h_lip" ] && [ -n "$_h_l3" ] && ip -4 addr show dev "$_h_l3" scope global 2>/dev/null | grep -q ' inet '; then
				_h_lip=present
			fi
		fi
		if [ -n "$_h_lip" ]; then
			_silent_recovery "$_h_if" "$_h_path" "$_h_pr" "$_h_now"
			continue
		fi
		# Preserve the retry budget while netifd temporarily removes the IP.
		if [ -s "$HDIR/$_h_if.nodata" ]; then
			read -r _ _h_due _ < "$HDIR/$_h_if.nodata"
			case "$_h_due" in ''|*[!0-9]*) ;; *) [ "$_h_now" -ge "$_h_due" ] || continue ;; esac
		fi
		_h_mmi=""
		if command -v mmcli >/dev/null 2>&1; then
			_h_mmi=$("$RES/modemswitch.sh" mmindex "$_h_path" 2>/dev/null)
			if [ -n "$_h_mmi" ]; then
				_h_mms=$(mmcli -m "$_h_mmi" -K 2>/dev/null \
					| sed -n 's/^modem\.generic\.state *: *//p' | head -1)
				case "$_h_mms" in
					initializing|enabling|connecting|disconnecting) ;;
					*) rm -f "$HDIR/$_h_if.mmbusy" ;;
				esac
				case "$_h_mms" in
					initializing|enabling|connecting|disconnecting)
						_h_mb=$(cat "$HDIR/$_h_if.mmbusy" 2>/dev/null)
						case "$_h_mb" in
							''|*[!0-9]*)
								_h_mb=$(uptime_s); printf '%s' "$_h_mb" > "$HDIR/$_h_if.mmbusy"
								_ev "healing $_h_if: ModemManager is busy with the modem ($_h_mms) - postponing healing for up to 3 minutes" ;;
						esac
						[ $(( $(uptime_s) - _h_mb )) -lt 180 ] && continue ;;
					disabled|locked)
						if [ ! -f "$HDIR/$_h_if.mmoff" ]; then
							: > "$HDIR/$_h_if.mmoff"
							_ev "healing $_h_if: modem disabled in ModemManager ($_h_mms) - enabling"
						fi
						if ! pgrep -f "mmcli -m $_h_mmi --enable" >/dev/null 2>&1; then
						( exec 9>&-
						  standby_active && exit 0
						  mmcli -m "$_h_mmi" --enable >/dev/null 2>&1 & _h_mep=$!
							  ( sleep 30 & _ws=$!; trap 'kill $_ws 2>/dev/null; exit' TERM; wait $_ws; kill "$_h_mep" 2>/dev/null ) >/dev/null 2>&1 & _h_mew=$!
							  wait "$_h_mep" 2>/dev/null
						  kill "$_h_mew" 2>/dev/null ) >/dev/null 2>&1 </dev/null &
						fi
						continue ;;
					connected)
						if [ -n "$_h_anyup" ] || [ -f "$HDIR/.hard_$_h_if" ]; then
							_h_cap=1
						else
							standby_active && return 0
							mm_ghost_bearer "$_h_if" "$_h_mmi"
							case $? in
								0) _ev "healing $_h_if: ModemManager stuck in 'connected' after a failed disconnect - modem reset"; continue ;;
								2) continue ;;
							esac
						fi ;;
				esac
			fi
		fi
		rm -f "$HDIR/$_h_if.mmoff"
		_h_next=$((_h_step + 1))
		[ "$_h_next" -gt "$_h_cap" ] && _h_next="$_h_cap"
		[ -n "$_h_illegal" ] && [ "$_h_next" -lt 2 ] && _h_next=2
		[ -n "$_h_absent" ] && _h_next=3
		_h_hilink=""
		[ "$(uci -q get "$CFG.$_h_sec.kind")" = "hilink" ] && _h_hilink=1
		_h_at=$(uci -q get "$CFG.$_h_sec.at_port")
		if [ -n "$_h_at" ] && [ -n "$_h_path" ]; then
			case "$(readlink -f "/sys/class/tty/${_h_at##*/}/device" 2>/dev/null)" in
				*"/$_h_path:"*) ;;
				*) _h_at="" ;;
			esac
		fi
		if [ "$_h_next" = 2 ] && [ -z "$_h_hilink" ]; then
			if [ -z "$_h_at" ] || [ ! -e "$_h_at" ]; then
				if [ "$_h_cap" -ge 3 ]; then _h_next=3; else _h_next=1; fi
			fi
		fi
		if [ "$_h_next" = 3 ] && { [ -z "$H_PSCRIPT" ] || [ ! -x "$H_PSCRIPT" ]; } \
		   && ! "$RES/reboot_modem.sh" hasusbpower "$_h_path" 2>/dev/null | grep -q '"method":"[a-z]'; then
			_h_next=1
		fi
		if [ "$_h_next" -ge 2 ] && { [ -n "$_h_anyup" ] || [ -f "$HDIR/.hard_$_h_if" ]; }; then
			if [ -n "$_h_anyup" ]; then _recovery_note "$_h_if" backup "$((_h_now+HEAL_COOLDOWN))"; fi
			[ -z "$_h_absent" ] || continue
			_h_next=1
		fi
		if [ "$_h_next" -ge 2 ] && [ -z "$_h_hilink" ] && [ -n "$_h_at" ] && [ -e "$_h_at" ]; then
			_h_reg=$(at_query "$_h_at" "AT+CEREG?" 5 3 2>/dev/null | tr -d '\r' \
				| sed -n 's/.*+CEREG: *[0-9]*, *\([0-9]*\).*/\1/p' | head -1)
			[ -n "$_h_reg" ] || _h_reg=$(at_query "$_h_at" "AT+CREG?" 5 3 2>/dev/null | tr -d '\r' \
				| sed -n 's/.*+CREG: *[0-9]*, *\([0-9]*\).*/\1/p' | head -1)
			if [ "$_h_reg" = "2" ]; then
				_h_ss=$(cat "$HDIR/$_h_if.srch" 2>/dev/null)
				_h_snew=""
				case "$_h_ss" in ''|*[!0-9]*) _h_ss=$(uptime_s); printf '%s' "$_h_ss" > "$HDIR/$_h_if.srch"; _h_snew=1 ;; esac
				if [ $(( $(uptime_s) - _h_ss )) -lt 720 ]; then
					[ -n "$_h_snew" ] && _ev "healing $_h_if: modem is searching for a network - postponing healing for up to 12 minutes"
					continue
				fi
			else
				rm -f "$HDIR/$_h_if.srch"
			fi
		fi
		iface_dialing "$_h_if" && continue
		_h_n=$((_h_n + 1))
		if [ -z "$_h_absent" ] && [ -z "$_h_hilink" ] && [ -z "$_h_mmi" ] && heal_radio_off "$_h_if" "$_h_at"; then
			iface_dialing "$_h_if" && continue
			_ev "healing $_h_if: radio is off - restarting it, AT+CFUN=4 then 1 ($_h_n/$HEAL_MAX)"
			uptime_s > "$HDIR/$_h_if.radio"
			_heal_start "$RES/reboot_modem.sh" soft "$_h_at"
			printf '%s %s %s\n' "$_h_step" "$_h_now" "$_h_n" > "$HDIR/$_h_if.heal"
			[ "$_h_n" -ge "$HEAL_MAX" ] && _ev "healing $_h_if: attempts exhausted - manual intervention needed"
			continue
		fi
		if [ "$_h_next" -ge 2 ]; then
			# Final live recheck after slow AT queries, before any reset.
			iface_up_or_dialing "$_h_if" && continue
			( set -C; : > "$HDIR/.hard_$_h_if" ) 2>/dev/null || continue
			rm -f "$HDIR/$_h_if.radio"
		fi
		case "$_h_next" in
			1)
				_ev "healing $_h_if: reconnecting the interface ($_h_n/$HEAL_MAX)"
				_heal_start _heal_reconnect "$_h_if"
				;;
			2)
				if [ -n "$_h_hilink" ]; then
					_ev "healing $_h_if: rebooting the module via API ($_h_n/$HEAL_MAX)"
					_heal_start "$RES/hilink.sh" reboot "$_h_path"
				else
					_ev "healing $_h_if: rebooting the module, AT+CFUN=1,1 ($_h_n/$HEAL_MAX)"
					_heal_start "$RES/reboot_modem.sh" hard "$_h_at"
				fi
				;;
			3)
				if [ -n "$H_PSCRIPT" ] && [ -x "$H_PSCRIPT" ]; then
					_ev "healing $_h_if: running the power script $H_PSCRIPT ($_h_n/$HEAL_MAX)"
					( exec 9>&-
					  _heal_cmd "$H_PSCRIPT" "$_h_if" "$_h_path" "$_h_at" 2>&1 \
					  | head -c 400 | logger -t 5gmodem-power ) >/dev/null 2>&1 </dev/null &
				else
					_ev "healing $_h_if: power-cycling the USB port ($_h_n/$HEAL_MAX)"
					_heal_start "$RES/reboot_modem.sh" usbpower "$_h_path"
				fi
				;;
		esac
		printf '%s %s %s\n' "$_h_next" "$_h_now" "$_h_n" > "$HDIR/$_h_if.heal"
		[ "$_h_n" -ge "$HEAL_MAX" ] && _ev "healing $_h_if: attempts exhausted - manual intervention needed"
	done
}

LOCK_RELEASE_MIN=600
LOCK_CHECK_EVERY=60
LOCK_GAP=300
LOCK_RETRY=300

_lg_reg() {
	_lr_k=$(snap_key "$1")
	_lr_t=$(cat "/tmp/5gmodem/metrics_$_lr_k.stamp" 2>/dev/null)
	case "$_lr_t" in
		''|*[!0-9]*) ;;
		*)
			_lr_age=$(( $(uptime_s) - _lr_t ))
			if [ "$_lr_age" -ge 0 ] && [ "$_lr_age" -le 90 ]; then
				case "$(jsonfilter -i "/tmp/5gmodem/metrics_$_lr_k.json" -e '@.registration' 2>/dev/null)" in
					1|5) echo yes; return 0 ;;
					0|2|3|4) echo no; return 0 ;;
				esac
			fi ;;
	esac
	if command -v mmcli >/dev/null 2>&1 && pidof ModemManager >/dev/null 2>&1; then
		_lr_mi=$("$RES/modemswitch.sh" mmindex "$1" 2>/dev/null)
		if [ -n "$_lr_mi" ]; then
			case "$(mmcli -m "$_lr_mi" -K 2>/dev/null \
				| sed -n 's/^modem\.3gpp\.registration-state *: *//p' | head -1)" in
				home|roaming) echo yes ;;
				idle|searching|denied) echo no ;;
			esac
			return 0
		fi
	fi
	[ "$(uci -q get "$CFG.$2.kind")" = "hilink" ] && return 0
	[ "$(uci -q get "$CFG.$2.no_at")" = "1" ] && return 0
	_lr_at=$(uci -q get "$CFG.$2.at_port")
	[ -n "$_lr_at" ] && [ -c "$_lr_at" ] || return 0
	case "$(readlink -f "/sys/class/tty/${_lr_at##*/}/device" 2>/dev/null)" in
		*"/$1:"*|*"/$1/"*) ;;
		*) return 0 ;;
	esac
	at_dialer_busy "$_lr_at" && return 0
	_lr_any=""
	for _lr_c in CEREG C5GREG CREG; do
		_lr_s=$(at_query "$_lr_at" "AT+$_lr_c?" 5 3 2>/dev/null | tr -d '\r' \
			| sed -n "s/.*+$_lr_c: *[0-9]*, *\([0-9]*\).*/\1/p" | head -1)
		case "$_lr_s" in
			1|5) echo yes; return 0 ;;
			0|2|3|4) _lr_any=1 ;;
		esac
	done
	[ -n "$_lr_any" ] && echo no
	return 0
}

_lg_save() {
	printf '%s %s %s %s %s %s\n' "$_lg_chk" "$_lg_since" "$_lg_seen" "$_lg_try" "$_lg_done" "$_lg_vk" > "$_lg_f"
}

lock_guard() {
	[ "$H_LR" = "1" ] || return 0
	_lg_p=$(uci -q get "$CFG.@5gmodem[0].active_modem")
	[ -n "$_lg_p" ] || return 0
	cell_trial_active "$_lg_p" && return 0
	_lg_sec="m_$(printf '%s' "$_lg_p" | sed 's/[^A-Za-z0-9]/_/g')"
	_lg_f="/tmp/5gmodem/lockguard.$_lg_sec"
	_lg_v=$(uci -q get "$CFG.$_lg_sec.celllock")
	case "$_lg_v" in
		arfcn\ *|cell\ *) ;;
		*) rm -f "$_lg_f"; return 0 ;;
	esac
	_lg_vk=$(printf '%s' "$_lg_v" | tr -s ' ' '_')
	_lg_chk=0; _lg_since=0; _lg_seen=0; _lg_try=0; _lg_done=0; _lg_was=""
	[ -f "$_lg_f" ] && read -r _lg_chk _lg_since _lg_seen _lg_try _lg_done _lg_was < "$_lg_f"
	case "$_lg_chk" in ''|*[!0-9]*) _lg_chk=0 ;; esac
	case "$_lg_since" in ''|*[!0-9]*) _lg_since=0 ;; esac
	case "$_lg_seen" in ''|*[!0-9]*) _lg_seen=0 ;; esac
	case "$_lg_try" in ''|*[!0-9]*) _lg_try=0 ;; esac
	if [ "$_lg_was" != "$_lg_vk" ]; then
		_lg_chk=0; _lg_since=0; _lg_seen=0; _lg_try=0; _lg_done=0
	fi
	[ "$_lg_done" = "1" ] && return 0
	_lg_now=$(uptime_s)
	[ "$_lg_now" -lt "$_lg_chk" ] && _lg_chk=0
	[ $((_lg_now - _lg_chk)) -ge "$LOCK_CHECK_EVERY" ] || return 0
	_lg_chk="$_lg_now"
	case "$(_lg_reg "$_lg_p" "$_lg_sec")" in
		yes) _lg_since=0 ;;
		no)
			if [ "$_lg_since" = 0 ] || [ $((_lg_now - _lg_seen)) -gt "$LOCK_GAP" ]; then
				_lg_since="$_lg_now"
			fi
			_lg_seen="$_lg_now" ;;
	esac
	_lg_save
	[ "$_lg_since" -gt 0 ] && [ "$_lg_seen" = "$_lg_now" ] || return 0
	[ $((_lg_now - _lg_since)) -ge "$LOCK_RELEASE_MIN" ] || return 0
	[ "$_lg_try" -gt 0 ] && [ $((_lg_now - _lg_try)) -lt "$LOCK_RETRY" ] && return 0
	standby_active && return 0
	_lg_try="$_lg_now"
	_lg_o=$(BANDS_ACTIVE_MODEM="$_lg_p" "$RES/bands.sh" celllockrelease 2>/dev/null </dev/null 9>&-)
	case "$_lg_o" in
		*writeonly*|*Unsupported*|*"not remembered"*) _lg_done=1 ;;
	esac
	if [ -z "$(uci -q get "$CFG.$_lg_sec.celllock")" ]; then
		rm -f "$_lg_f"
		logger -t 5gmodem "lock guard: $_lg_p had no network registration for $(( (_lg_now - _lg_since) / 60 )) min with our lock ($(printf '%s' "$_lg_v" | sed 's/ *$//')) applied - lock released, it will not be re-applied automatically"
		return 0
	fi
	_lg_save
}

_teardown() {
	local _td_f _td_if _td_dev state pending=0 seen=""
	_HDUMP=$(ubus call network.interface dump 2>/dev/null) || return 1
	[ -n "$(printf '%s' "$_HDUMP" | jsonfilter -e '@.interface[0].interface' 2>/dev/null)" ] || return 1
	# A DHCP child can outlive its main health file. Revisit outstanding DNS
	# markers too, until netifd has supplied all the previously removed DNS.
	for _td_f in "$HDIR"/* "$HDIR"/.dns_*; do
		[ -f "$_td_f" ] || continue
		_td_if=${_td_f##*/}
		case "$_td_if" in
			.dns_*) _td_if=${_td_if#.dns_} ;;
			*.demoted) _td_if=${_td_if%.demoted} ;;
			*.heal|*.nosim|*.nodata|*.mmoff|*.on2g|*.srch|*.radio|*.mmbusy|*.noproto|*.last_event) continue ;;
		esac
		case " $seen " in *" $_td_if "*) continue ;; esac
		seen="$seen $_td_if"
		_td_dev=$(iface_dev "$_td_if")
		if [ -z "$_td_dev" ]; then
			state=$(printf '%s' "$_HDUMP" | jsonfilter \
				-e "@.interface[@.interface=\"$_td_if\"].up" \
				-e "@.interface[@.interface=\"$_td_if\"].pending" 2>/dev/null)
			# A stopped interface has no live routes or DNS to restore.
			[ "$state" = "false
false" ] && continue
			if [ -z "$state" ] && ! ucinet_has "$_td_if" && uci -q show network >/dev/null; then continue; fi
			pending=1
			continue
		fi
		if [ -f "$HDIR/.dns_$_td_if" ]; then
			_dns_restore "$_td_if" || pending=1
			[ ! -f "$HDIR/.dns_$_td_if" ] || pending=1
		fi
		_move_defaults "$_td_dev" "$(base_metric "$_td_if")" "$_td_if" || pending=1
	done
	[ "$pending" = 0 ] || return 1
	rm -rf "$HDIR" || return 1
	logger -t 5gmodem "watchdog disabled: penalties lifted, metrics restored from uci, state cleared"
}

_off_cleanup() {
	[ -d "$HDIR" ] || exit 0
	exec 9>"/tmp/5gmodem/health.lock"
	if [ "$1" = standby ]; then
		# The session watcher must continue running SMS jobs during standby.
		flock -n 9 && standby_active || exit 0
	else
		flock 9 || exit 0
	fi
	[ -d "$HDIR" ] || exit 0
	_teardown || exit 1
	uplink_notify health
	exit 0
}

# Sample the result of enforcement under health.lock. No AT, probe, route
# change, flash write or independent timer. Store only transitions in RAM.
_link_history() {
	local dir=/tmp/5gmodem/stats now wall last prev primary device pair name dev state access role
	local hidden snapshot="" auto chosen="" metric best="" manual="" gap=0
	[ "$(uci -q get "$CFG.@5gmodem[0].show_stats")" != 0 ] || return 0
	[ -d "$dir" ] || mkdir -p "$dir" || return 0
	hidden=$(conf hidden_uplinks)
	primary=""; device=""
	[ ! -f /tmp/5gmodem/uplink.primary ] || read -r primary device < /tmp/5gmodem/uplink.primary
	case "$primary" in *_4|*_6) ucinet_has "$primary" || primary=${primary%_[46]} ;; esac
	if [ -z "$device" ]; then
		device=$(ip -6 route show default 2>/dev/null | awk '
			$1=="default" && !/(linkdown|dead|unreachable)/ {
				d=""; m=0
				for (i=2;i<NF;i++) { if ($i=="dev") d=$(i+1); if ($i=="metric") m=$(i+1)+0 }
				if (d!="" && (best=="" || m<metric)) {best=d; metric=m}
			} END {print best}')
	fi
	[ ! -f "$HDIR/.chosen_full" ] || read -r chosen < "$HDIR/.chosen_full"
	[ ! -f /tmp/5gmodem/uplink.manual ] || read -r manual < /tmp/5gmodem/uplink.manual
	for pair in $_history_devices; do
		name=${pair%%:*}
		uplink_manual_blocked "$name" "$_e_selected" "$H_MAN" && continue
		metric=$(base_metric "$name")
		if [ -z "$best" ] || [ "$metric" -lt "$best" ]; then best=$metric; fi
	done
	for pair in $_history_devices; do
		name=${pair%%:*}; dev=${pair#*:}
		case "$name" in ''|*[!A-Za-z0-9._-]*) continue ;; esac
		uplink_is_hidden "$name" "$hidden" && continue
		read -r state _ < "$HDIR/$name" || continue
		case "$state" in up|down|gone|unknown) ;; *) continue ;; esac
		if uplink_manual_blocked "$name" "$_e_selected" "$H_MAN"; then
			state=manual
		elif [ "$state" = up ]; then
			access=""
			[ ! -s "$HDIR/.access_$name" ] || read -r access _ < "$HDIR/.access_$name"
			case "$access" in limited|full) state=$access ;; esac
			[ "$state" != up ] || [ ! -f "$HDIR/.restricted_$name" ] || state=limited
		elif [ "$state" = gone ] || [ "$state" = down ]; then
			auto=$(printf '%s' "$_HDUMP" | jsonfilter -e "@.interface[@.interface=\"$name\"].autostart" 2>/dev/null)
			if [ "$auto" = false ] || [ "$(ucinet_get "$name" disabled)" = 1 ] ||
			   [ "$(ucinet_get "$name" auto)" = 0 ]; then state=manual; fi
		fi
		role=idle
		if [ -n "$dev" ] && [ "$dev" = "$device" ] &&
		   { [ -z "$primary" ] || [ "$primary" = "$name" ] || [ "$primary" = "$dev" ]; }; then
			role=active
			[ "$(base_metric "$name")" -le "${best:-0}" ] || role=backup
			[ "$chosen" != "$name" ] || role=preferred
			[ "$_e_selected" != "$name" ] && [ "$manual" != "$device" ] || role=selected
		fi
		snapshot="${snapshot:+$snapshot }$name:$state:$role"
	done
	now=$(uptime_s)
	prev=""; last=0
	[ ! -s "$dir/links.last" ] || read -r last prev < "$dir/links.last"
	case "$last" in ''|*[!0-9]*) last=0 ;; esac
	[ "$((now - last))" -le "$((H_INT * 3 + 30))" ] || gap=$last
	if [ "$snapshot" != "$prev" ] || [ "$gap" != 0 ]; then
		wall=$(date +%s)
		{
			[ ! -s "$dir/links" ] || tail -n 62 "$dir/links"
			[ "$gap" = 0 ] || printf '%s 0 -\n' "$gap"
			printf '%s %s %s\n' "$now" "$wall" "${snapshot:--}"
		} > "$dir/links.$$" && mv "$dir/links.$$" "$dir/links" || return 0
	fi
	printf '%s %s\n' "$now" "$snapshot" > "$dir/links.last.$$" && mv "$dir/links.last.$$" "$dir/links.last"
}

_watchdog_round() {
	standby_active && return 0
	round || return 0
	standby_active && return 0
	access_round
	standby_active && return 0
	enforce
	( _link_history ) >/dev/null 2>&1 || :
	[ "$1" != heal ] || _heal_cmd heal "$_e_best_up" "$_e_selected"
}

case "$1" in
tick)
	standby_active && _off_cleanup standby
	lock_guard
	[ "$H_EN" = "1" ] || _off_cleanup
	mkdir -p "$HDIR"
	_t_last=$(cat "$HDIR/.t" 2>/dev/null); case "$_t_last" in ''|*[!0-9]*) _t_last=0 ;; esac
	_t_now=$(uptime_s)
	[ $((_t_now - _t_last)) -ge $((H_INT - 2)) ] || exit 0
	exec 9>"/tmp/5gmodem/health.lock"
	flock -n 9 || exit 0
	_watchdog_round heal
	;;
once)
	standby_active && _off_cleanup standby
	[ "$H_EN" = "1" ] || _off_cleanup
	mkdir -p "$HDIR"
	( exec >/dev/null 2>&1 </dev/null
	  exec 9>"/tmp/5gmodem/health.lock"
	  flock 9 || exit 0
	  _watchdog_round heal ) &
	echo '{"result":"ok"}'
	sleep 1
	;;
event)
	[ "$H_EN" = "1" ] && ! standby_active || exit 0
	case " $(wan_nets) " in *" $2 "*) ;; *) exit 0 ;; esac
	mkdir -p "$HDIR"
	# A round scans all WANs. Keep just one waiter for a burst across
	# interfaces, then let events arriving during that round queue a follow-up.
	exec 8>"/tmp/5gmodem/health-event.lock"
	flock -n 8 || exit 0
	_ev_t0=$(uptime_s)
	exec 9>"/tmp/5gmodem/health.lock"
	flock 9 || exit 0
	exec 8>&-
	# a hotplug burst queues one event per interface; a round that started
	# after this event already saw it, and every extra round counts one more
	# probe toward fail_n
	_ev_t=$(cat "$HDIR/.t" 2>/dev/null)
	case "$_ev_t" in ''|*[!0-9]*) _ev_t=0 ;; esac
	[ "$_ev_t" -gt "$_ev_t0" ] && exit 0
	_watchdog_round
	;;
dnsfix)
	# works with the watchdog off too: without it nobody else gives an MBIM link its DNS back
	_df_if="${2%_[46]}"
	if [ "$_df_if" != "$2" ] && [ -n "$(uci -q get "network.$2.proto")" ]; then
		_df_if=$2
	fi
	[ -n "$_df_if" ] && mbim_dns_fix "$_df_if"
	exit 0
	;;
getconf)
	_gc_heal=""
	for _gc_s in $(uci show "$CFG" 2>/dev/null | sed -n "s/^5gmodem\.\([^.]*\)=modem\$/\1/p"); do
		_gc_n=$(uci -q get "$CFG.$_gc_s.network"); [ -n "$_gc_n" ] || continue
		[ -n "$(uci -q get "$CFG.$_gc_s.path")" ] || continue
		_gc_heal="$_gc_heal,\"$_gc_n\":\"$(uci -q get "$CFG.$_gc_s.heal")\""
	done
	# the stored value, not H_EN: with the "Internet priority" tile hidden H_EN is forced to 0,
	# and the settings form (which saves everything it shows) used to write that 0 back for good
	_gc_en=$(conf enabled); [ "$_gc_en" = 1 ] || _gc_en=0
	_gc_sup=0; [ "$(uci -q get "$CFG.@5gmodem[0].widget_netpri")" = "0" ] && _gc_sup=1
	printf '{"enabled":%s,"suppressed":%s,"interval":%s,"targets":"%s","fail_n":%s,"ok_n":%s,"failover":%s,"prefer_full":%s,"failback":"%s","healing":%s,"heal_wifi":%s,"sta_park":%s,"manual":"%s","proxy_guard":%s,"lock_release":%s,"power_script":"%s","heal":{%s}}\n' \
		"$_gc_en" "$_gc_sup" "$H_INT" "$H_TGT" "$H_FAILN" "$H_OKN" "${H_FO:-0}" "$H_PREFER_FULL" "$H_FB" "${H_HEAL:-0}" "${H_HEALWIFI:-0}" "$H_STAPARK" "$H_MAN" "$H_PG" "$H_LR" "$H_PSCRIPT" "${_gc_heal#,}"
	;;
setheal)
	case "$3" in ''|none|ifup|reboot|power) ;; *) echo '{"error":"bad level"}'; exit 1 ;; esac
	_sh_sec=$(sec_for_iface_h "$2") || { echo '{"error":"no modem for iface"}'; exit 1; }
	if [ -n "$3" ]; then
		uci -q set "$CFG.$_sh_sec.heal=$3"
	else
		uci -q delete "$CFG.$_sh_sec.heal"
	fi
	uci -q commit "$CFG"
	echo '{"result":"ok"}'
	;;
setconf)
	shift
	uci -q get "$CFG.health" >/dev/null 2>&1 || uci -q set "$CFG.health=health"
	for _sc in "$@"; do
		_sc_k="${_sc%%=*}"; _sc_v="${_sc#*=}"
		case "$_sc_k" in
			# each value is checked: getconf prints them as raw JSON, and targets end up as ping arguments
			enabled|failover|prefer_full|healing|heal_wifi|sta_park|proxy_guard|lock_release)
				case "$_sc_v" in 0|1) uci -q set "$CFG.health.$_sc_k=$_sc_v" ;; *) echo '{"error":"bad value"}'; exit 1 ;; esac ;;
			interval|fail_n|ok_n|heal_cooldown)
				case "$_sc_v" in ''|*[!0-9]*) echo '{"error":"bad value"}'; exit 1 ;; esac
				uci -q set "$CFG.health.$_sc_k=$_sc_v" ;;
			failback)
				case "$_sc_v" in demote|restore|'') uci -q set "$CFG.health.$_sc_k=$_sc_v" ;; *) echo '{"error":"bad value"}'; exit 1 ;; esac ;;
			targets)
				# hosts and addresses separated by spaces; none may start with "-" (a ping option)
				case " $_sc_v" in *[!A-Za-z0-9.:\ _-]*|*" -"*) echo '{"error":"bad targets"}'; exit 1 ;; esac
				uci -q set "$CFG.health.$_sc_k=$_sc_v" ;;
			manual)
				# interface names separated by spaces
				case "$_sc_v" in *[!A-Za-z0-9.\ _-]*) echo '{"error":"bad value"}'; exit 1 ;; esac
				uci -q set "$CFG.health.$_sc_k=$_sc_v"
				_sc_selected=$(uci -q get "$CFG.health.manual_selected")
				case " $_sc_v " in *" $_sc_selected "*) ;; *) uci -q delete "$CFG.health.manual_selected" ;; esac ;;
			power_script)
				case "$_sc_v" in
					'') uci -q delete "$CFG.health.power_script" ;;
					/*[!A-Za-z0-9/._-]*|/) echo '{"error":"bad script path"}'; exit 1 ;;
					/*) uci -q set "$CFG.health.power_script=$_sc_v" ;;
					*) echo '{"error":"bad script path"}'; exit 1 ;;
				esac ;;
		esac
	done
	uci -q commit "$CFG"
	echo '{"result":"ok"}'
	;;
*)
	echo "usage: $0 tick|once|status|dnsfix <iface>|getconf|setconf k=v...|setheal <iface> <none|ifup|reboot|power|>" >&2
	exit 1
	;;
esac
