#!/bin/sh

RES=/usr/share/5gmodem
CFG=5gmodem
INTERVAL="${SESSIONWATCH_INTERVAL:-30}"
export SW_BG=1

. "$RES/atlock.sh" 2>/dev/null
. "$RES/lib.sh" 2>/dev/null
. "$RES/netonly.sh" 2>/dev/null

_log() { logger -t 5gmodem "sessionwatch: $*"; }

_sms_notify() (
	exec 1000>&- 7>&- 8>&- 9>&-
	exec 9>/tmp/5gmodem/sms-notify.lock || exit 0
	flock -n 9 || exit 0
	_sn_installed=0
	for _sn_hook in "$RES"/sms-notify.d/*; do
		[ -f "$_sn_hook" ] && [ -x "$_sn_hook" ] || continue
		_sn_installed=1
		"$_sn_hook" 9>&-
	done

	[ "$_sn_installed" = 0 ] || exit 0
	_sn_mcu=/usr/bin/mcu-switch
	[ -f "$_sn_mcu" ] && [ -x "$_sn_mcu" ] || exit 0
	# Keep the final newline so extra newlines in the old option are rejected too.
	[ "$(uci -q get 5gmodem.sms.newsms_hook && printf .)" = '/usr/bin/mcu-switch sms new
.' ] || exit 0
	"$_sn_mcu" sms new 9>&-
	exit 0
)

_sw_run() {
	_swr_t="$1"; shift
	"$@" 2>/dev/null &
	_swr_p=$!
	( exec >/dev/null 2>&1; sleep "$_swr_t" & _ws=$!; trap 'kill $_ws 2>/dev/null; exit' TERM; wait $_ws; kill "$_swr_p" 2>/dev/null ) </dev/null & _swr_w=$!
	wait "$_swr_p"; _swr_rc=$?
	kill "$_swr_w" 2>/dev/null; wait "$_swr_w" 2>/dev/null
	return $_swr_rc
}

_kill_stuck_uqmi() {
	[ -n "$1" ] || return 0
	_ku_up=$(_now)
	for _ku_p in /proc/[0-9]*; do
		read -r _ku_cm 2>/dev/null < "$_ku_p/comm" || continue
		[ "$_ku_cm" = uqmi ] || continue
		_ku_cl=$(tr '\0' ' ' 2>/dev/null < "$_ku_p/cmdline") || continue
		case "$_ku_cl" in
			*" $1 "*|*" $1") ;;
			*) continue ;;
		esac
		_ku_st=$(cut -d' ' -f22 "$_ku_p/stat" 2>/dev/null)
		case "$_ku_st" in ''|*[!0-9]*) continue ;; esac
		[ $((_ku_up - _ku_st / 100)) -ge 15 ] || continue
		standby_active && return 0
		_sw_iface_stopped "$2" || return 0
		[ "$(uci -q get "network.$2.device")" = "$1" ] || return 0
		_ku_pid="${_ku_p#/proc/}"
		_log "killing stuck uqmi $_ku_pid on $1 - it is holding the channel of a down interface"
		kill -9 "$_ku_pid" 2>/dev/null
		_ku_killed=1
	done
	[ -n "$_ku_killed" ] && { _ku_killed=""; sleep 2; }
	return 0
}

_watched_proto() {
	proto_in at "$1" || proto_in direct "$1"
}
_kernel_proto() {
	proto_in direct "$1"
}

_iface_ip() {
	ifstatus "$1" 2>/dev/null | jsonfilter -e "@['ipv4-address'][*].address" 2>/dev/null | head -1
}

_session_address() {
	local name status ip
	for name in "$1" "${1}_4" "${1}_6"; do
		if [ "$name" = "$1" ]; then status=$2; else status=$(ifstatus "$name" 2>/dev/null) || continue; fi
		ip=$(printf '%s' "$status" | jsonfilter -e "@['ipv4-address'][*].address" -e "@['ipv6-address'][*].address" 2>/dev/null |
			grep -ivE '^(0\.0\.0\.0|::|::1)$|^(fe[89ab]|ff)[0-9a-f]*:|^169\.254\.' | head -1)
		[ -n "$ip" ] || continue
		[ "$name" = "$1" ] || ! ucinet_has "$name" || continue
		printf '%s' "$ip"; return 0
	done
	return 1
}

_sw_still_noip() {
	local status
	[ "$(uci -q get "network.$1.auto")" != 0 ] || return 1
	[ ! -f "/tmp/5gmodem/simwait/$1" ] || return 1
	[ "$(uci -q get "network.$1.proto")" = "$2" ] || return 1
	[ "$(uci -q get "network.$1.disabled")" != 1 ] || return 1
	status=$(ifstatus "$1" 2>/dev/null) || return 1
	[ "$(printf '%s' "$status" | jsonfilter -e '@.up' -e '@.pending' 2>/dev/null)" = "true
false" ] || return 1
	! _session_address "$1" "$status" >/dev/null
}

_modem_ip() {
	_mi_out=$(at_query "$1" "AT+CGPADDR=$2" 8)
	printf '%s' "$_mi_out" | sed -n "s/.*+CGPADDR: *$2,//p" | tr ',' '\n' | tr -d '" ' | grep -E '^[0-9]{1,3}([.][0-9]{1,3}){3}$' | head -1
}

_ctx_active() {
	_ca=$(at_query "$1" "AT+CGACT?" 8 \
		| sed -n "s/.*+CGACT: *$2, *\([0-9]\).*/\1/p" | head -1)
	[ -z "$_ca" ] && return 0
	[ "$_ca" = "1" ]
}

COOLDOWN=180

_now() { IFS=' ' read -r _nw_u _ < /proc/uptime; printf '%s\n' "${_nw_u%%.*}"; }

_sw_sim_ready() {
	_ssr_if="$1"
	proto_in uqmi "$(uci -q get "network.$_ssr_if.proto" 2>/dev/null)" || return 0
	_ssr_dev=$(uci -q get "network.$_ssr_if.device" 2>/dev/null)
	case "$_ssr_dev" in /dev/*) : ;; *) return 0 ;; esac
	_ssr_st=$(_sw_run 8 uqmi -s -d "$_ssr_dev" -t 2000 --uim-get-sim-state 2>/dev/null)
	_ssr_bad=""
	case "$_ssr_st" in
		*'"card_application_state"'*)
			case "$_ssr_st" in *'"illegal"'*) _ssr_bad=1 ;; esac ;;
		*) _ssr_bad=1 ;;
	esac
	_ssr_f="/tmp/5gmodem/sw_sim_$_ssr_if"
	if [ -z "$_ssr_bad" ]; then
		rm -f "$_ssr_f" 2>/dev/null
		return 0
	fi
	_ssr_n=$(cat "$_ssr_f" 2>/dev/null)
	case "$_ssr_n" in ''|*[!0-9]*) _ssr_n=0 ;; esac
	[ "$_ssr_n" -lt 6 ] || return 0
	printf '%s' "$((_ssr_n + 1))" > "$_ssr_f" 2>/dev/null
	_log "$_ssr_if: SIM not ready - bring-up postponed, waiting for the recovery ladder ($((_ssr_n + 1))/6)"
	return 1
}

_revive() {
	standby_active && return 0
	_rv_f="/tmp/5gmodem/sw_last_$1"
	_rv_now=$(_now)
	_rv_prev=$(cat "$_rv_f" 2>/dev/null)
	case "$_rv_prev" in
		''|*[!0-9]*) ;;
		*)
			if [ "$_rv_now" -ge "$_rv_prev" ] && [ $((_rv_now - _rv_prev)) -lt "$COOLDOWN" ]; then
				_log "$1: $2 - last bring-up was $((_rv_now - _rv_prev))s ago, waiting"
				return 0
			fi ;;
	esac
	case "$3" in
		start|stopped) _sw_iface_stopped "$1" || return 0 ;;
		active) _sw_same_session "$1" "$_proto" "$_sw_st" || return 0 ;;
	esac
	standby_active && return 0
	iface_dialing "$1" && return 0
	printf '%s' "$_rv_now" > "$_rv_f" 2>/dev/null
	_log "$1: $2 - restarting"
	if [ "$3" = start ]; then
		ubus call network.interface up "{\"interface\":\"$1\"}" >/dev/null 2>&1
	else
		iface_up "$1"
	fi
}

# An AT query may have waited behind a user action for several seconds.
# Do not cycle a link stopped or replaced while waiting for the port.
_sw_same_session() {
	local status before after start finish elapsed
	[ ! -f "/tmp/5gmodem/simwait/$1" ] || return 1
	[ "$(uci -q get "network.$1.proto")" = "$2" ] || return 1
	[ "$(uci -q get "network.$1.auto")" != 0 ] || return 1
	[ "$(uci -q get "network.$1.disabled")" != 1 ] || return 1
	status=$(ifstatus "$1" 2>/dev/null) || return 1
	[ "$(printf '%s' "$status" | jsonfilter -e '@.up' -e '@.pending' -e '@.autostart' 2>/dev/null)" = "true
false
true" ] || return 1
	before=$(printf '%s' "$3" | jsonfilter -e '@.l3_device' -e '@.data.pdp_cid' \
		-e '@.data.cid_4' -e '@.data.pdh_4' -e '@.data.cid_6' -e '@.data.pdh_6' \
		-e '@["ipv4-address"][*].address' -e '@["ipv6-address"][*].address' 2>/dev/null)
	after=$(printf '%s' "$status" | jsonfilter -e '@.l3_device' -e '@.data.pdp_cid' \
		-e '@.data.cid_4' -e '@.data.pdh_4' -e '@.data.cid_6' -e '@.data.pdh_6' \
		-e '@["ipv4-address"][*].address' -e '@["ipv6-address"][*].address' 2>/dev/null)
	[ -n "$before" ] && [ "$before" = "$after" ] || return 1
	start=$(printf '%s' "$3" | jsonfilter -e '@.uptime' 2>/dev/null)
	finish=$(printf '%s' "$status" | jsonfilter -e '@.uptime' 2>/dev/null)
	case "$start:$finish" in :) return 0 ;; :*|*:|*[!0-9:]*) return 1 ;; esac
	[ "$finish" -ge "$start" ] || return 1
	[ -n "$_sw_observed" ] || return 0
	elapsed=$(( $(_now) - _sw_observed ))
	# Both clocks are rounded to whole seconds.
	[ "$((finish - start + 1))" -ge "$elapsed" ]
}

_sw_iface_stopped() {
	local status
	[ ! -f "/tmp/5gmodem/simwait/$1" ] || return 1
	[ "$(uci -q get "network.$1.disabled")" != 1 ] || return 1
	[ "$(uci -q get "network.$1.auto")" != 0 ] || return 1
	[ -z "$_proto" ] || [ "$(uci -q get "network.$1.proto")" = "$_proto" ] || return 1
	status=$(ifstatus "$1" 2>/dev/null) || return 1
	# A user may have stopped the interface while a SIM or WDS query was
	# in flight. Only retry a stopped autostart link or a protocol error.
	case "$(printf '%s' "$status" | jsonfilter -e '@.up' -e '@.pending' -e '@.autostart' -e '@.errors[0].code' 2>/dev/null)" in
		"false
false
true"*) return 0 ;;
		"false
false
false
$_swerr") [ -n "$_swerr" ] ;;
		*) return 1 ;;
	esac
}

_stray_iface_down() {
	local status
	status=$(ubus call "network.interface.$1" status 2>/dev/null) || return 1
	[ "$(printf '%s' "$status" | jsonfilter -e '@.up' -e '@.pending' -e '@.autostart' 2>/dev/null)" = "false
false
true" ]
}

_stray_redial() {
	sleep 2
	if ! standby_active && [ ! -f "/tmp/5gmodem/simwait/$1" ] && _stray_iface_down "$1"; then
		ifup "$1"
	fi
}

_stray_ok() {
	local stamp=/tmp/5gmodem/straykill now last
	now=$(_now)
	last=$(cat "$stamp" 2>/dev/null)
	case "$last" in
		''|*[!0-9]*) ;;
		*) [ "$now" -lt "$last" ] || [ $((now - last)) -ge 120 ] || return 1 ;;
	esac
	printf '%s\n' "$now" > "$stamp"
}

_recover_stray_proxy() {
	local iface client
	standby_active && return 0
	pidof ModemManager >/dev/null 2>&1 && return 0
	pidof mbim-proxy qmi-proxy >/dev/null 2>&1 || return 0
	uci -q show network 2>/dev/null | grep -qE "\.proto='?($(proto_re proxy))'?\$" && return 0
	iface=$(uci -q get 5gmodem.@5gmodem[0].network)
	[ -n "$iface" ] && [ ! -f "/tmp/5gmodem/simwait/$iface" ] || return 0
	proto_in direct "$(uci -q get "network.$iface.proto" 2>/dev/null)" || return 0
	# A proxy can remain after an earlier client exit. Only recover a stopped dial.
	for client in lpac qmicli mbimcli umbim uqmi; do
		pgrep -x "$client" >/dev/null 2>&1 && return 0
	done
	pgrep -f '[m]bim\.sh' >/dev/null 2>&1 && return 0
	pgrep -f '[q]mi\.sh' >/dev/null 2>&1 && return 0
	_stray_iface_down "$iface" && ! standby_active && _stray_ok || return 0
	# A process name is not proof of ownership, especially with several
	# WDM devices. Only the protocol handler can retire its own proxy.
	if [ -s /tmp/5gmodem/mbimp-proxy/owner ] && [ -r /lib/netifd/proto/mbimp.sh ]; then
		(
			INCLUDE_ONLY=1
			. /lib/netifd/proto/mbimp.sh
			_mbimp_reap_idle "$iface" "$(uci -q get "network.$iface.device")"
		) >/dev/null 2>&1
	fi
	_log "$iface is down with a proxy present - retrying the direct dial"
	if [ ! -f "/tmp/5gmodem/simwait/$iface" ] && _sw_sim_ready "$iface"; then
		_stray_redial "$iface" >/dev/null 2>&1 </dev/null &
	fi
}

_restart_interface() {
	local intent
	intent=$(iface_recovery_id "$1") || return 0
	ifdown "$1"
	sleep 2
	standby_active || iface_up "$1" "$intent"
}

check_one() {
	standby_active && return 0
	local _path="$1" _if="$2" _proto="$3" _port="$4" _swwhy="" _swerr=""

	local _qf="/tmp/5gmodem/sw_qmistuck_$_if" _cid=1
	if [ -f "/tmp/5gmodem/simwait/$_if" ] || { [ -f "/tmp/5gmodem/simwait/$_if.resume" ] && "$RES/simwait.sh" recovering "$_if"; }; then
		rm -f "$_qf" "/tmp/5gmodem/sw_noip_$_if" "/tmp/5gmodem/sw_down_$_if"
		return 0
	fi
	[ "$_proto" = qmi ] || [ ! -f "$_qf" ] || rm -f "$_qf"
	local _sw_observed
	_sw_st=$(ifstatus "$_if" 2>/dev/null)
	_sw_observed=$(_now)
	case "$_sw_st" in
		*'"pending": true'*|*'"pending":true'*)
			rm -f "$_qf" "/tmp/5gmodem/sw_down_$_if" "/tmp/5gmodem/sw_noip_$_if"
			return 0 ;;
	esac
	case "$_sw_st" in
		*'"up": true'*|*'"up":true'*) : ;;
		*)
			rm -f "$_qf" "/tmp/5gmodem/sw_noip_$_if"
			_swwhy="down while autostart is on"
			case "$_sw_st" in
				*'"autostart": true'*|*'"autostart":true'*) : ;;
				*)
					_swerr=$(printf '%s' "$_sw_st" \
						| jsonfilter -e '@.errors[0].code' 2>/dev/null)
					[ -n "$_swerr" ] || return 0
					[ "$(uci -q get "network.$_if.auto")" = "0" ] && return 0
					[ "$(uci -q get "network.$_if.disabled")" = "1" ] && return 0
					_swwhy="down with protocol error ($_swerr)"
					;;
			esac
			usb_path_present "$_path" || return 0
			# USBRESET can move the data interface back to option without
			# a USB add event. Restore the driver before attempting to dial.
			case "$_proto" in
				qmi|qmiraw)
					if [ "$(readlink "/sys/bus/usb/devices/$_path:1.1/driver" 2>/dev/null | sed 's|.*/||')" = option ] \
					   && "$RES/usbports.sh" lt4220-qmi "$_path"; then
						_log "$_if: restored HP lt4220 QMI driver after USB reset"
					fi ;;
			esac
			if [ -n "$_proto" ] && [ ! -f "/lib/netifd/proto/$_proto.sh" ]; then
				if [ ! -f "/tmp/5gmodem/sw_noproto_$_if" ]; then
					: > "/tmp/5gmodem/sw_noproto_$_if"
					_log "$_if: protocol $_proto is not installed - not restarting the interface"
				fi
				return 0
			fi
			rm -f "/tmp/5gmodem/sw_noproto_$_if"
			standby_active && return 0
			if [ "$_proto" = modemmanager ] && case "$_sw_st" in *DISCONNECT_FAILED*) true ;; *) false ;; esac; then
				standby_active && return 0
				_sw_iface_stopped "$_if" || return 0
				mm_ghost_bearer "$_if" "$("$RES/modemswitch.sh" mmindex "$_path" 2>/dev/null)"
				[ $? = 1 ] || return 0
			fi
			_dflag="/tmp/5gmodem/sw_down_$_if"
			if [ -f "$_dflag" ]; then
				rm -f "$_dflag"
				_sw_iface_stopped "$_if" || return 0
				_sw_start=stopped
				if proto_in direct "$_proto"; then
					_sw_start=start
				fi
				if [ -n "$_port" ] && ! at_dialer_busy "$_port"; then
					if proto_in at "$_proto"; then
						_swcf="/tmp/5gmodem/sw_cops_$_if"
						_swnow=$(_now)
						_swlast=$(cat "$_swcf" 2>/dev/null)
						case "$_swlast" in ''|*[!0-9]*) _swlast=0 ;; esac
						if [ $((_swnow - _swlast)) -ge 300 ]; then
							_swc=$(at_query "$_port" "AT+COPS?" 6 4 2>/dev/null 									| tr -d '\r' \
								| sed -n 's/^+COPS: *\([0-9]*\).*/\1/p' | head -1)
							if [ "$_swc" = "2" ]; then
									standby_active && return 0
									_sw_iface_stopped "$_if" || return 0
								_log "modem on $_if was deregistered by command (+COPS: 2) - re-enabling network search"
								at_query "$_port" "AT+COPS=0" 20 4 >/dev/null 2>&1
								printf '%s' "$_swnow" > "$_swcf" 2>/dev/null
							fi
						fi
					fi
				fi
				if proto_in uqmi "$_proto"; then
					_swd=$(uci -q get "network.$_if.device")
					case "$_swd" in
						/dev/*)
							_kill_stuck_uqmi "$_swd" "$_if"
							_sw_iface_stopped "$_if" || return 0
							_sw_sim_ready "$_if" || return 0
							if [ "$(_sw_run 8 uqmi -d "$_swd" --get-data-status \
								| tr -d '"' | tr -d '[:space:]')" = "connected" ]; then
								standby_active && return 0
								_sw_iface_stopped "$_if" || return 0
								[ "$(uci -q get "network.$_if.device")" = "$_swd" ] || return 0
								_log "$_if: session stuck \"connected\" while the interface is down - stopping it before bring-up"
								_sw_run 10 uqmi -d "$_swd" --stop-network 0xffffffff --autoconnect >/dev/null 2>&1
								sleep 2
							fi ;;
					esac
				fi
				_revive "$_if" "$_swwhy" "$_sw_start"
			else
				: > "$_dflag"
			fi
			return 0 ;;
	esac
	rm -f "/tmp/5gmodem/sw_down_$_if" "/tmp/5gmodem/sw_sim_$_if" 2>/dev/null

	if _kernel_proto "$_proto"; then
		_iip=$(_session_address "$_if" "$_sw_st")
		if [ -z "$_iip" ] && [ "$_proto" = qmi ]; then
			_wdm=$(uci -q get "network.$_if.device")
			case "$_wdm" in
				/dev/*)
					_ds=$(_sw_run 10 uqmi -d "$_wdm" --get-data-status \
						| tr -d '"' | tr -d '[:space:]')
					[ "$_ds" = "connected" ] && _iip="connected" ;;
			esac
			if [ "$_iip" = "connected" ]; then
				_qn=$(cat "$_qf" 2>/dev/null); case "$_qn" in ''|*[!0-9]*) _qn=0 ;; esac
				_qn=$((_qn + 1)); printf '%s' "$_qn" > "$_qf" 2>/dev/null
				if [ "$_qn" -ge 3 ]; then
					rm -f "$_qf" 2>/dev/null
					_qdev=$(ifstatus "$_if" 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null)
					_qraw=$(cat "/sys/class/net/$_qdev/qmi/raw_ip" 2>/dev/null)
					_qfmt=""
					[ -c "$_wdm" ] && \
						_qfmt=$(qmicli_p "$_wdm" --wda-get-data-format 2>/dev/null \
							| sed -n "s/.*Link layer protocol: *'\([^']*\)'.*/\1/p" | head -1)
					_qrf="/tmp/5gmodem/sw_rawiptry_$_if"
					standby_active && return 0
					[ "$(uci -q get "network.$_if.device")" = "$_wdm" ] || return 0
					_sw_still_noip "$_if" "$_proto" || return 0
					if [ ! -f "$_qrf" ] && [ -f /lib/netifd/proto/qmiraw.sh ] \
					   && [ "$(uci -q get "network.$_if.proto")" = qmi ]; then
						: > "$_qrf"
						_log "$_if: QMI connected but no address in 802.3 mode - switching the interface to proto=qmiraw (raw-ip + static from QMI) and redialing"
						uci set "network.$_if.proto=qmiraw"
						uci set "network.$_if.dhcp=0"
						uci commit network
						if standby_active; then
							rm -f /tmp/5gmodem/protoguard
							return 0
						fi
						REGISTER_PROTO_FORCE=1 "$RES/register_proto.sh" >/dev/null 2>&1
						_restart_interface "$_if" >/dev/null 2>&1 </dev/null &
					else
						case "$_qraw:$_qfmt" in
							Y:802-3|N:raw-ip)
								_log "$_if: frame format mismatch (driver raw_ip=$_qraw, modem $_qfmt) - inbound traffic is being dropped" ;;
						esac
						_log "$_if: QMI says connected but no address for $_qn cycles - reinitializing the modem"
						standby_active || "$RES/qmi-recover.sh" reset "$_path" "channel did not come up ($_if)" >/dev/null 2>&1
					fi
				fi
			fi
		fi
		[ -n "$_iip" ] && [ "$_iip" != "connected" ] && rm -f "/tmp/5gmodem/sw_qmistuck_$_if" "/tmp/5gmodem/sw_rawiptry_$_if" 2>/dev/null
		if [ -z "$_iip" ]; then
			[ ! -f "$_qf" ] || rm -f "$_qf"
			_flag="/tmp/5gmodem/sw_noip_$_if"
			if [ -f "$_flag" ]; then
				rm -f "$_flag"
				_sw_still_noip "$_if" "$_proto" || return 0
				_revive "$_if" "up ($_proto) but without an address"
			else
				: > "$_flag"
			fi
		else
			rm -f "/tmp/5gmodem/sw_noip_$_if" 2>/dev/null
		fi
		return 0
	fi

	[ -n "$_port" ] && [ -c "$_port" ] || return 0

	# Unisoc-based Fibocom in ECM/NCM/RNDIS: the interface holds the module's own DHCP address, so
	# it never equals +CGPADDR. The data call state is in AT+GTRNDIS? instead.
	case "$(profile_get "$(cat "/sys/bus/usb/devices/$_path/idVendor" 2>/dev/null):$(cat "/sys/bus/usb/devices/$_path/idProduct" 2>/dev/null)" fibocom)" in
		r11e)
			# Only the dialer knows which non-IMS context matched the APN.
			_cid=$(printf '%s' "$_sw_st" | jsonfilter -e '@.data.pdp_cid' 2>/dev/null)
			case "$_cid" in ''|*[!0-9]*) return 0 ;; esac ;;
		unisoc)
			command -v at_lock >/dev/null 2>&1 && { at_lock "$_port" 10 || return 0; }
			_gs=$(at_query "$_port" "AT+GTRNDIS?" 8 | tr -d '\r' | sed -n 's/.*+GTRNDIS: *\([0-9]\).*/\1/p' | head -1)
			command -v at_unlock >/dev/null 2>&1 && at_unlock 2>/dev/null
			[ "$_gs" = 0 ] && _revive "$_if" "data call went down (GTRNDIS 0)" active
			return 0 ;;
	esac

	command -v at_lock >/dev/null 2>&1 && { at_lock "$_port" 10 || return 0; }
	_mip=$(_modem_ip "$_port" "$_cid")
	_act=0; _ctx_active "$_port" "$_cid" && _act=1
	command -v at_unlock >/dev/null 2>&1 && at_unlock 2>/dev/null

	_iip=$(_iface_ip "$_if")

	if [ "$_act" = "0" ]; then
		_revive "$_if" "data context went down (CGACT=0)" active
		return 0
	fi

	# Unassigned IPv4 on a dual-stack context is not a new address.
	if [ "$_mip" != 0.0.0.0 ] && [ -n "$_mip" ] && [ -n "$_iip" ] && [ "$_mip" != "$_iip" ]; then
		_revive "$_if" "address changed ($_iip -> $_mip)" active
		return 0
	fi
	return 0
}

_REG_FLAT=""
_reg_refresh() { _REG_FLAT=$("$RES/registry.sh" flat 2>/dev/null); }

check_once() {
	[ -n "$_REG_FLAT" ] || return 0

	_turnf=/tmp/5gmodem/sw_turn
	_turn=$(cat "$_turnf" 2>/dev/null)
	case "$_turn" in ''|*[!0-9]*) _turn=0 ;; esac

	_atlist=""
	while read -r _p _sec _i _pr _at _o; do
		[ -n "$_p" ] || continue
		[ "$_o" = "mm" ] && continue
		[ "$_i" = "-" ] && continue
		_watched_proto "$_pr" || continue
		_kernel_proto "$_pr" && continue
		_atlist="$_atlist $_p"
	done <<EOF
$_REG_FLAT
EOF
	_atn=0
	for _x in $_atlist; do _atn=$((_atn + 1)); done
	_atpick=""
	if [ "$_atn" -gt 0 ]; then
		_k=$((_turn % _atn)); _j=0
		for _x in $_atlist; do
			[ "$_j" = "$_k" ] && { _atpick="$_x"; break; }
			_j=$((_j + 1))
		done
		printf '%s' "$(( (_turn + 1) % 1000 ))" > "$_turnf" 2>/dev/null
	fi

	while read -r _p _sec _if _proto _at _own; do
		[ -n "$_p" ] || continue
		if [ -f "/tmp/5gmodem/trial-$_p/guard" ]; then
			read -r _guard_pid < "/tmp/5gmodem/trial-$_p/pid" && case "$_guard_pid" in
				''|*[!0-9]*) ;;
				*) tr '\000' '\n' 2>/dev/null < "/proc/$_guard_pid/cmdline" | grep -Fxq "$RES/cell-trial.sh" && continue ;;
			esac
		fi
		[ "$_own" = "mm" ] && continue
		[ "$_if" = "-" ] && continue
		_watched_proto "$_proto" || continue
		if ! _kernel_proto "$_proto" && [ "$_p" != "$_atpick" ]; then
			continue
		fi
		# Keep link checks and redial, but don't poll the tty when disabled.
		if [ "$_at" = "-" ] || [ "$(uci5g_get "$_sec" no_at)" = 1 ]; then
			_at=""
		fi
		check_one "$_p" "$_if" "$_proto" "$_at"
	done <<EOF
$_REG_FLAT
EOF
}

WARM_MAXAGE="${SESSIONWATCH_WARM_MAXAGE:-45}"
warm_snapshots() {
	[ "$WARM_MAXAGE" = "0" ] && return 0
	_wa=$_SW_ACTIVE
	_wnow=$(uptime_s)
	_wall=""
	while read -r _wp _wrest; do
		[ -n "$_wp" ] && _wall="$_wall $_wp"
	done <<EOF
$_REG_FLAT
EOF
	_wlist=""
	for _wp in $_wall; do
		[ "$_wp" = "$_wa" ] && continue
		_wsec="m_$(printf '%s' "$_wp" | sed 's/[^A-Za-z0-9]/_/g')"
		_wif=$(uci5g_get "$_wsec" network)
		[ -n "$_wif" ] && [ "$(uci -q get "network.$_wif.proto")" = "modemmanager" ] && continue
		_wk=$(snap_key "$_wp")
		[ -s "/tmp/5gmodem/metrics_$_wk.json" ] || { _wlist="$_wlist $_wp"; continue; }
		_wt=$(cat "/tmp/5gmodem/metrics_$_wk.stamp" 2>/dev/null)
		case "$_wt" in
			''|*[!0-9]*) _wlist="$_wlist $_wp"; continue ;;
		esac
		[ "$(( _wnow - _wt ))" -ge "$WARM_MAXAGE" ] && _wlist="$_wlist $_wp"
	done
	_wn=0
	for _x in $_wlist; do _wn=$((_wn + 1)); done
	[ "$_wn" -gt 0 ] || return 0
	_wtf=/tmp/5gmodem/sw_warm
	_wt=$(cat "$_wtf" 2>/dev/null)
	case "$_wt" in ''|*[!0-9]*) _wt=0 ;; esac
	_wk=$(( _wt % _wn )); _wj=0; _wpick=""
	for _x in $_wlist; do
		[ "$_wj" = "$_wk" ] && { _wpick="$_x"; break; }
		_wj=$((_wj + 1))
	done
	printf '%s' "$(( (_wt + 1) % 1000 ))" > "$_wtf" 2>/dev/null
	[ -n "$_wpick" ] || return 0
	logger -t 5gmodem "snapshot warm-up: polling inactive modem $_wpick"
	POLL_MODEM="$_wpick" "$RES/5gmodem.sh" json >/dev/null 2>&1
}

warm_active() {
	_wb=$_SW_BGPOLL
	# unset = the default, every 5 minutes; "0" = switched off
	case "$_wb" in 60|300) : ;; '') _wb=300 ;; *) return 0 ;; esac
	[ "$_SW_STATS" = 1 ] || return 0
	_wba=$_SW_ACTIVE
	[ -n "$_wba" ] || return 0
	usb_path_present "$_wba" || return 0
	bg_at_off "$_wba" && return 0
	_wbt=$(cat "/tmp/5gmodem/metrics_$(snap_key "$_wba").stamp" 2>/dev/null)
	case "$_wbt" in ''|*[!0-9]*) _wbt=0 ;; esac
	[ "$(( $(uptime_s) - _wbt ))" -ge "$(( _wb - 10 ))" ] || return 0
	POLL_MODEM="$_wba" "$RES/5gmodem.sh" json >/dev/null 2>&1
}

_page_refresh() {
	standby_active && return 0
	_pr_t=""
	read -r _pr_t 2>/dev/null < /tmp/5gmodem/page_active
	case "$_pr_t" in ''|*[!0-9]*) return 0 ;; esac
	[ $(( $(_now) - _pr_t )) -lt 15 ] || return 0
	# A tab can switch modems between background cycles.
	_pr_ap=$(_UCI5G_SNAP= active_path)
	[ -n "$_pr_ap" ] || return 0
	_pr_k=$(echo "$_pr_ap" | tr -c 'A-Za-z0-9' '_')
	_pr_sm=$(cat "/tmp/5gmodem/metrics_${_pr_k}.stamp" 2>/dev/null)
	case "$_pr_sm" in
		''|*[!0-9]*) ;;
		*) [ $(( $(_now) - _pr_sm )) -lt 7 ] && return 0 ;;
	esac
	_sw_run 25 "$RES/5gmodem.sh" cached 7 "for=$_pr_ap" >/dev/null 2>&1
	return 0
}

_sweep_tmp() {
	find /tmp/5gmodem -maxdepth 1 \( \
		-name 'st.[0-9]*' -o -name 'atq.*' \
		-o -name 'qmicli.*' -o -name 'providers.[0-9]*' \
		-o -name 'bounded.*' \
		-o -name '.atprobe.[0-9]*' -o -name 'listmodems.cache.tmp.[0-9]*' \
		-o -name 'uim.[0-9]*' -o -name 'ttl.[0-9]*.nft' \
		-o -name 'metrics_*.p[0-9]*' \
		-o -name '.tgcidr.*' \
		-o -name 'mbimp.[0-9]*.out' -o -name 'mbimp-keeper.[0-9]*.out' \
		-o -name 'fcc.[0-9]*' -o -name 'qmipool.[0-9]*' \
	\) -mmin +10 -exec rm -f {} + 2>/dev/null
	find /tmp/5gmodem -maxdepth 1 \( \
		-name 'esim_hreq.[0-9]*' -o -name 'esim_hbody.[0-9]*' \
		-o -name 'esim_hhdr.[0-9]*' -o -name 'esim_res.[0-9]*' \
		-o -name 'esim_wdmprobe.[0-9]*' -o -name 'esim_mloop.[0-9]*' \
		-o -name 'esim_loop.[0-9]*' -o -name 'esim_at.[0-9]*' \
	\) -mmin +30 -exec rm -f {} + 2>/dev/null
}

_start_protoguard() {
	local marker=/tmp/5gmodem/protoguard handler proto
	if [ -f "$marker" ] || standby_active; then return 0; fi
	: > "$marker" || return 0
	( sleep 45
	  if standby_active; then rm -f "$marker"; exit 0; fi
	  handler=$(ubus call network get_proto_handlers 2>/dev/null)
	  for proto in fibocom qmiraw; do
		uci -q show network 2>/dev/null | grep -q "\.proto='$proto'" || continue
		echo "$handler" | grep -q "\"$proto\"" && continue
		if standby_active; then rm -f "$marker"; exit 0; fi
		logger -t 5gmodem "protoguard: an interface uses $proto but netifd does not know the proto - forcing registration"
		REGISTER_PROTO_FORCE=1 "$RES/register_proto.sh" >/dev/null 2>&1
		break
	  done
	) >/dev/null 2>&1 </dev/null &
}

_sw_load_config() {
	local line main="" gps_hidden=0
	uci5g_snapshot
	_SW_NETONLY="" _SW_ACTIVE=""
	_SW_HEALTH=0 _SW_NETPRI=1 _SW_LOCK_RELEASE=1 _SW_CELL_LOCK=0
	_SW_STATS=1 _SW_BGPOLL="" _SW_LEDS=0 _SW_FORWARD=0 _SW_COMMANDS=0
	_SW_PING_WIDGET=1
	_SW_SMS_ARCHIVE=0 _SW_SMS_MIRROR=60 _SW_TELEMETRY=1
	_SW_GPS=0 _SW_STAPARK=0 _SW_AIRPLANE=0
	while IFS= read -r line; do
		case "$line" in
			5gmodem.*=5gmodem) [ -n "$main" ] || main=${line%=5gmodem} ;;
		esac
		case "$line" in
			"$main".*) line="5gmodem.@5gmodem[0].${line#"$main".}" ;;
		esac
		case "$line" in
			"5gmodem.@5gmodem[0].active_modem="*) _SW_ACTIVE=${line#*"='"}; _SW_ACTIVE=${_SW_ACTIVE%"'"} ;;
			"5gmodem.@5gmodem[0].netonly='1'") _SW_NETONLY=1 ;;
			"5gmodem.health.enabled='1'") _SW_HEALTH=1 ;;
			"5gmodem.@5gmodem[0].widget_netpri='0'") _SW_NETPRI=0 ;;
			"5gmodem.@5gmodem[0].widget_status='0'") _SW_PING_WIDGET=0 ;;
			"5gmodem.health.lock_release='0'") _SW_LOCK_RELEASE=0 ;;
			5gmodem.m_*.celllock="'arfcn "*|5gmodem.m_*.celllock="'cell "*) _SW_CELL_LOCK=1 ;;
			"5gmodem.@5gmodem[0].show_stats='0'") _SW_STATS=0 ;;
			"5gmodem.stats.bgpoll="*) _SW_BGPOLL=${line#*"='"}; _SW_BGPOLL=${_SW_BGPOLL%"'"} ;;
			5gmodem.*.ct_[a-z]*="'conditional'") _SW_LEDS=1 ;;
			"5gmodem.sms.tg_enabled='1'"|"5gmodem.sms.ntfy_enabled='1'"|"5gmodem.sms.hook_enabled='1'") _SW_FORWARD=1 ;;
			"5gmodem.sms.cmd_enabled='1'") _SW_COMMANDS=1 ;;
			"5gmodem.sms.archive='1'"|"5gmodem.sms.fwd_delete='1'") _SW_SMS_ARCHIVE=1 ;;
			"5gmodem.sms.mirror_interval="*) _SW_SMS_MIRROR=${line#*"='"}; _SW_SMS_MIRROR=${_SW_SMS_MIRROR%"'"} ;;
			"5gmodem.tele.enabled='0'") _SW_TELEMETRY=0 ;;
			"5gmodem.@5gmodem[0].show_gps='0'") gps_hidden=1 ;;
			"5gmodem.@5gmodem[0].gps_nmea_port='0'") ;;
			"5gmodem.@5gmodem[0].gps_time='1'"|"5gmodem.@5gmodem[0].gps_traccar_url='"?*"'"|"5gmodem.@5gmodem[0].gps_nmea_port='"?*"'") _SW_GPS=1 ;;
			"5gmodem.health.sta_park='1'") _SW_STAPARK=1 ;;
			"5gmodem.@5gmodem[0].airplane='1'") _SW_AIRPLANE=1 ;;
		esac
	done <<EOF
$_UCI5G_SNAP
EOF
	if [ -n "$_SW_NETONLY" ] || [ "$gps_hidden" = 1 ]; then _SW_GPS=0; fi
	case "$_SW_SMS_MIRROR" in ''|*[!0-9]*) _SW_SMS_MIRROR=60 ;; esac
}

_sw_checks() {
	local row
	[ "$_SW_PING_WIDGET" = 1 ] && [ -s /etc/5gmodem/widget-layouts ] || return 0
	case "$_UCI5G_SNAP" in *'=pingwidget'*) ;; *) return 0 ;; esac
	case "$_UCI5G_SNAP" in *".mode='10'"*|*".mode='30'"*|*".mode='60'"*|*".mode='300'"*) ;; *) return 0 ;; esac
	# Only saved, active layouts count. Drafts and named presets never opt in.
	while IFS= read -r row; do
		case ",${row#*:}" in
			*,checks=[1-9]*|*,timeline=[1-9]*)
				standby_active && return 0
				( . "$RES/check-history.sh"; _check_background ) </dev/null >/dev/null 2>&1 &
				return 0 ;;
		esac
	done < /etc/5gmodem/widget-layouts
}

_sw_health_needed() {
	local marker
	[ -d /tmp/5gmodem/health ] && return 0
	[ "$_SW_HEALTH:$_SW_NETPRI" = 1:1 ] && return 0
	# Cell-lock recovery is independent of the internet watchdog.
	[ "$_SW_LOCK_RELEASE" = 1 ] || return 1
	[ "$_SW_CELL_LOCK" = 1 ] && return 0
	for marker in /tmp/5gmodem/lockguard.*; do
		[ ! -f "$marker" ] || return 0
	done
	return 1
}

_sw_sms_archive() {
	local now="$1" previous modems path stamp
	[ "$_SW_SMS_ARCHIVE" = 1 ] || return 0
	if [ -z "$_sw_bgo" ]; then
		stamp=/tmp/5gmodem/arch_active.stamp
		previous=""
		[ ! -r "$stamp" ] || read -r previous < "$stamp"
		case "$previous" in ''|*[!0-9]*) previous=$((now - 120)) ;; esac
		if [ "$now" -lt "$previous" ] || [ "$((now - previous))" -ge 120 ]; then
			printf '%s\n' "$now" > "$stamp" 2>/dev/null
			"$RES/smsbridge.sh" archive-run >/dev/null 2>&1
		fi
	fi

	stamp=/tmp/5gmodem/arch_all.stamp
	previous=""
	[ ! -r "$stamp" ] || read -r previous < "$stamp"
	case "$previous" in ''|*[!0-9]*) previous=0 ;; esac
	[ "$((now - previous))" -ge 300 ] || return 0
	printf '%s\n' "$now" > "$stamp" 2>/dev/null
	modems=$("$RES/listmodems.sh" 2>/dev/null)
	for path in $("$RES/registry.sh" paths 2>/dev/null); do
		[ "$path" = "$_SW_ACTIVE" ] && continue
		bg_at_off "$path" && continue
		printf '%s' "$modems" \
			| jsonfilter -e "@[@.path=\"$path\"].tty[0]" \
			             -e "@[@.path=\"$path\"].wdm[0]" 2>/dev/null \
			| grep -q . || continue
		( export SMS_MODEM="$path"
		  _sw_run 45 "$RES/smsbridge.sh" archive-run ) >/dev/null 2>&1
	done
}

_sw_sms_queue() {
	local entry
	for entry in /etc/5gmodem/smsq/*.sms; do
		[ -f "$entry" ] || continue
		"$RES/smsbridge.sh" queue-run >/dev/null 2>&1
		break
	done
}

# Reconcile package changes on the existing tick. A stopped ModemManager
# is still installed, and may be started on demand by the dialer.
_sw_mm_package() {
	local present=0 svc=/etc/init.d/5gmodem-mm-inhibit
	[ -x /usr/sbin/ModemManager ] && present=1
	[ "$present" != "$_sw_mm_installed" ] || return 0
	_sw_mm_installed=$present
	[ -x "$svc" ] || return 0
	if [ "$present" = 0 ]; then
		"$svc" stop >/dev/null 2>&1
	elif "$svc" enabled && ! "$svc" running; then
		"$svc" start >/dev/null 2>&1
	fi
}

case "$1" in
	*)
		_sweep_n=0
		_sw_mm_installed=0
		while :; do
			_sw_mm_package
			_start_protoguard
			_recover_stray_proxy
			_sl=0
			while [ "$_sl" -lt "$INTERVAL" ]; do
				sleep 5
				_sl=$((_sl + 5))
				_page_refresh
			done
			_sweep_n=$((_sweep_n + 1))
			if [ "$_sweep_n" -ge 10 ]; then _sweep_n=0; _sweep_tmp; fi
			_sw_load_config
			if [ -n "$_SW_NETONLY" ]; then _REG_FLAT=""; else _reg_refresh; fi
			if [ -n "$_REG_FLAT" ] && ! standby_active; then
				_sh_noreg=""
				for _sh_p in $(printf '%s\n' "$_REG_FLAT" | awk 'NF{print $1}'); do
					_uci_snap_line "$_UCI5G_SNAP" "5gmodem.$(secname "$_sh_p")=" \
						|| { _sh_noreg=1; break; }
				done
				if [ -n "$_sh_noreg" ]; then
					_sh_f=/tmp/5gmodem/sw_autoreg
					_sh_now=$(cut -d. -f1 /proc/uptime 2>/dev/null)
					_sh_last=$(cat "$_sh_f" 2>/dev/null)
					case "$_sh_last" in ''|*[!0-9]*) _sh_last=0 ;; esac
					if [ "$((_sh_now - _sh_last))" -ge 120 ] && ! standby_active; then
						printf '%s' "$_sh_now" > "$_sh_f" 2>/dev/null
						"$RES/modemswitch.sh" autosetup >/dev/null 2>&1
					fi
				elif [ -z "$_SW_ACTIVE" ] && ! standby_active; then
					"$RES/modemswitch.sh" resolve >/dev/null 2>&1
				fi
			fi
			[ -n "$_SW_NETONLY" ] || standby_active || "$RES/simwait.sh" tick
			[ -n "$_SW_NETONLY" ] || standby_active || check_once
			_page_refresh
			[ -n "$_SW_NETONLY" ] || standby_active || warm_snapshots
			[ -n "$_SW_NETONLY" ] || standby_active || warm_active
			_page_refresh
			_sw_health_needed && "$RES/health.sh" tick >/dev/null 2>&1
			_sw_checks
			_page_refresh
			[ "$_SW_STATS" = 1 ] && "$RES/stats.sh" tick >/dev/null 2>&1
			if [ "$_SW_LEDS" = 1 ]; then
				_sw_run 10 "$RES/buttons.sh" syncleds >/dev/null 2>&1
			fi
			_ucd_l=$(uci -q changes 5gmodem 2>/dev/null)
			if [ -n "$_ucd_l" ]; then
				_ucd=$(printf '%s' "$_ucd_l" | md5sum | cut -d' ' -f1)
				if [ "$(cat /tmp/5gmodem/ucidelta 2>/dev/null)" = "$_ucd" ]; then
					uci -q commit 5gmodem 2>/dev/null && \
						_log "committed a stale staged 5gmodem delta (the settings page could not finish its own commit)"
					rm -f /tmp/5gmodem/ucidelta
				else
					printf '%s' "$_ucd" > /tmp/5gmodem/ucidelta
				fi
			else
				rm -f /tmp/5gmodem/ucidelta
			fi
			[ "$_SW_FORWARD" = 1 ] && ! standby_active && "$RES/tgnotify.sh" tick >/dev/null 2>&1
			_sw_bgo=""
			[ -n "$_REG_FLAT" ] && bg_at_off && _sw_bgo=1
			_smw_now=$(_now)
			_smw_prev=""
			[ ! -r /tmp/5gmodem/sms_new.stamp ] || read -r _smw_prev < /tmp/5gmodem/sms_new.stamp
			case "$_smw_prev" in ''|*[!0-9]*) _smw_prev=0 ;; esac
			if [ -n "$_REG_FLAT" ] && [ "$_SW_SMS_MIRROR" -gt 0 ] && [ -z "$_sw_bgo" ] \
			   && [ "$((_smw_now - _smw_prev))" -ge "$_SW_SMS_MIRROR" ]; then
				printf '%s' "$_smw_now" > /tmp/5gmodem/sms_new.stamp 2>/dev/null
				if "$RES/smsbridge.sh" newdump > /tmp/5gmodem/sms_new.json.tmp 2>/dev/null \
					&& mv /tmp/5gmodem/sms_new.json.tmp /tmp/5gmodem/sms_new.json 2>/dev/null; then
					if [ -d "$RES/sms-notify.d" ] || [ -x /usr/bin/mcu-switch ]; then
						_sms_notify >/dev/null 2>&1 </dev/null &
					fi
				fi
			fi
			if [ -n "$_REG_FLAT" ]; then
				[ -z "$_sw_bgo" ] && [ "$_SW_COMMANDS" = 1 ] && "$RES/smscmd.sh" run >/dev/null 2>&1
				_sw_sms_archive "$_smw_now"
				_sw_sms_queue
			fi
			for _ipw in /sys/bus/usb/devices/*-*; do
				case "$_ipw" in *:*) continue ;; esac
				is_iphone "${_ipw##*/}" && { usbmuxd_ensure >/dev/null 2>&1; break; }
			done
			[ "$_SW_TELEMETRY" = 1 ] && ! standby_active && "$RES/telemetry.sh" tick >/dev/null 2>&1
			if [ "$_SW_GPS" = 1 ] || [ -f "${GPSFEED_TMP:-/tmp/5gmodem}/gpsfeed_nmea" ]; then
				"$RES/gpsfeed.sh" tick >/dev/null 2>&1
			fi
			if ! standby_active && { [ "$_SW_STAPARK" = 1 ] ||
				uci -q show wireless 2>/dev/null | grep -q "\.parked_by_5gmodem="; }; then
				"$RES/stapark.sh" tick >/dev/null 2>&1
			fi
			[ "$_SW_AIRPLANE" = 1 ] && [ ! -f /tmp/5gmodem/airplane.applied ] &&
				"$RES/mobile.sh" tick >/dev/null 2>&1
			_UCI5G_SNAP=""
		done
		;;
esac
