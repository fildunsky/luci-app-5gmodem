#!/bin/sh
[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

RES="/usr/share/5gmodem"
[ ! -r "$RES/modem/catalog.sh" ] || . "$RES/modem/catalog.sh"

find /tmp/5gmodem -maxdepth 1 -name 'esim_*.[0-9]*' -mmin +30 -exec rm -f {} + 2>/dev/null

if [ -x /usr/lib/lpac/lpac ]; then
	LPAC="/usr/lib/lpac/lpac"
	export LPAC_DRIVER_HOME="/usr/lib/lpac"
elif [ -f /usr/lib/lpac ] && [ -x /usr/lib/lpac ]; then
	# The OpenWrt wrapper resets the requested APDU, device and HTTP driver.
	LPAC="/usr/lib/lpac"
elif [ -x /usr/bin/lpac ]; then
	LPAC="/usr/bin/lpac"
	[ -e /usr/lib/lpac/lpac ] || LPAC_BROKEN="/usr/bin/lpac wrapper exists but /usr/lib/lpac/lpac is missing: broken lpac install (usually a patched package over the official one). Fix: apk del lpac; rm -rf /usr/lib/lpac /usr/bin/lpac; reinstall"
else
	LPAC="$(command -v lpac 2>/dev/null)"
	[ -n "$LPAC" ] || LPAC="/usr/lib/lpac"
fi

. /usr/share/5gmodem/atlock.sh
BRIDGE="/usr/share/5gmodem/esim-apdu-bridge.sh"
. /usr/share/5gmodem/esimcaps.sh

_TARGET=$(uci -q get 5gmodem.@5gmodem[0].active_modem 2>/dev/null)
_TARGET_KEY=$(printf '%s' "$_TARGET" | tr -c 'A-Za-z0-9' '_')
_TARGET_SEC="m_$_TARGET_KEY"
# A detached download inherits the same attachment, even if the UI switches tabs.
_attachment() {
	local n e=0 f="/tmp/5gmodem/usb_event_${_TARGET_KEY}_"
	case "$_TARGET" in
		*[!0-9.-]*) return 0 ;;
		[0-9]*-[0-9]*)
			read -r n 2>/dev/null < "/sys/bus/usb/devices/$_TARGET/devnum" || return 1
			[ ! -f "$f" ] || read -r e < "$f" || return 1
			case "$n:$e" in :*|*:|*[!0-9:]*) return 1 ;; esac
			printf '%s-%s' "$n" "$e" ;;
	esac
}
_GENERATION=$(_attachment) || _GENERATION=missing
_current() {
	[ "$_GENERATION" != missing ] && [ "$_TARGET" = "$(uci -q get 5gmodem.@5gmodem[0].active_modem)" ] &&
		[ "$_GENERATION" = "$(_attachment)" ]
}
PORTCACHE="/tmp/5gmodem/esim_port_${_TARGET_KEY}_"
_SESSION="${_TARGET_KEY}_$_GENERATION"
LIVELOG="/tmp/5gmodem/esim_progress_$_SESSION.log"
_DLRES="/tmp/5gmodem/esim_dlresult_$_SESSION"
_DUMP="/tmp/5gmodem/esimdump_$_TARGET${_GENERATION:+_$_GENERATION}"
_target_iface() {
	if [ -n "$_TARGET" ]; then
		uci -q get "5gmodem.$_TARGET_SEC.network"
	else
		uci -q get 5gmodem.@5gmodem[0].network
	fi
}
_only_uplink() {
	local iface dev
	iface=$(_target_iface)
	[ -n "$iface" ] || return 1
	dev=$(ubus call "network.interface.$iface" status 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null)
	[ -n "$dev" ] || return 1
	{ ip -4 route show default; ip -6 route show default; } 2>/dev/null | awk -v dev="$dev" '
		$1 == "default" {
			for (i = 2; i < NF; i++) if ($i == "dev") {
				if ($(i+1) == dev) own=1; else other=1
			}
		}
		END { exit !(own && !other) }
	'
}
GSMACERT="/usr/share/5gmodem/certs/gsma-ci.pem"
CACACHE="/tmp/5gmodem/esim_ca.pem"

http_backend() {
	_hb=$(uci -q get 5gmodem.@5gmodem[0].esim_http)
	[ -n "$_hb" ] || _hb="auto"
	case "$_hb" in
		curl)   echo curl ;;
		bridge) echo bridge ;;
		*)      if command -v wget >/dev/null 2>&1 && [ -f "$GSMACERT" ]; then
				echo bridge
			else
				echo curl
			fi ;;
	esac
}

# Match the monolithic OpenWrt driver by its own ABI, not by a firmware version.
_lpac_legacy() {
	[ "$LPAC" = /usr/lib/lpac ] && [ -f "$LPAC" ] &&
		tr '\000' '\n' < "$LPAC" | grep -Fxq LPAC_QMI_DEV
}
_uqmi_needs_adapter() {
	local driver="$LPAC"
	[ ! -f /usr/lib/lpac/driver/driver_apdu_uqmi.so ] || driver=/usr/lib/lpac/driver/driver_apdu_uqmi.so
	[ -f "$driver" ] && tr '\000' '\n' < "$driver" | grep -Fq 'uqmi -s -d /dev/cdc-wdm0 --get-client-id uim'
}
_qmi_available() {
	if [ -d /usr/lib/lpac/driver ]; then
		[ -f "/usr/lib/lpac/driver/driver_apdu_$1.so" ]
	elif [ "$1" = qmi ] && _lpac_legacy; then
		return 1
	else
		return 0
	fi
}

apdu_backend() {
	[ -z "$_BOUND_BE" ] || { echo "$_BOUND_BE"; return; }
	_ab=$(uci -q get 5gmodem.@5gmodem[0].esim_apdu)
	case "$_ab" in
		at|bridge) echo "$_ab"; return ;;
		uqmi|qmi|mbim)
			_abdev=$(esim_wdm)
			[ -n "$_abdev" ] || { echo bridge; return; }
			case "$(_wdm_driver "$_abdev"):$_ab" in
				*cdc_mbim*:*) _mbim_or_at "$_abdev" ;;
				*qmi_wwan*:*|*:qmi|*:uqmi) _qmi_backend "$_abdev" "$_ab" ;;
				*)
					if _wdm_configured_for_direct_qmi "$_abdev"; then
						_qmi_backend "$_abdev"
					else
						_mbim_or_at "$_abdev"
					fi ;;
			esac
			return ;;
	esac
	[ -x /usr/lib/lpac/lpac ] || _lpac_legacy || { echo bridge; return; }
	_if=$(_target_iface)
	_abp=$(uci -q get "network.$_if.proto")
	case "$_abp" in
		mbim|modemmanager|qmi|qmiraw)
			_abdev=$(esim_wdm)
			[ -n "$_abdev" ] || { echo bridge; return; }
			case "$(_wdm_driver "$_abdev"):$_abp" in
				*cdc_mbim*:*) _mbim_or_at "$_abdev" ;;
				*qmi_wwan*:*|*:qmi|*:qmiraw) _qmi_backend "$_abdev" ;;
				*) _mbim_or_at "$_abdev" ;;
			esac ;;
		# see docs/subsystems/esim.md#apdu-backend-selection
		*) echo bridge ;;
	esac
}

mbim_backend() { [ "$(apdu_backend)" = "mbim" ]; }

wdm_backend() {
	case "$(apdu_backend)" in
		mbim|qmi|uqmi) return 0 ;;
	esac
	return 1
}

_mm_owns_channel() {
	local iface
	iface=$(_target_iface)
	if [ -n "$iface" ]; then
		[ "$(uci -q get "network.$iface.proto")" = modemmanager ] &&
			[ "$(uci -q get "5gmodem.$_TARGET_SEC.mm_exclude")" != 1 ]
		return
	fi
	[ -n "$_TARGET" ] && [ "$("$RES/registry.sh" path "$_TARGET" 2>/dev/null |
		jsonfilter -e '@.owner' 2>/dev/null)" = mm ]
}

_ESIM_INH_PID="/tmp/5gmodem/esim_mminh_$_SESSION.pid"
_ESIM_INH_T="/tmp/5gmodem/esim_mminh_$_SESSION.t"
_mm_inh_held() {
	local p
	read -r p 2>/dev/null < "$_ESIM_INH_PID" || return 1
	case "$p" in ''|*[!0-9]*) return 1 ;; esac
	[ "$(cat "/proc/$p/comm" 2>/dev/null)" = mmcli ] && kill -0 "$p" 2>/dev/null
}
_mm_inh_touch() { cut -d. -f1 /proc/uptime > "$_ESIM_INH_T" 2>/dev/null; }
_mm_busy_on_dev() {
	local pid fd node ports
	pid=$(pidof ModemManager 2>/dev/null | awk '{print $1}')
	[ -n "$pid" ] || return 1
	ports=$("$RES/registry.sh" path "$_TARGET" 2>/dev/null | jsonfilter -e '@.tty[*]' 2>/dev/null | tr '\n' ' ')
	for fd in /proc/"$pid"/fd/*; do
		node=$(readlink "$fd" 2>/dev/null) || continue
		case "$node" in
			/dev/*) case " $_BOUND_WDM $ports " in *" $node "*) return 0 ;; esac ;;
		esac
	done
	return 1
}
_mm_esim_take() {
	_mm_inh_held && { _mm_inh_touch; return 0; }
	_ti_ap=$_TARGET
	[ -n "$_ti_ap" ] || return 1
	_ti_idx=""; _ti_i=0
	while [ "$_ti_i" -lt 20 ]; do
		_ti_idx=$("$RES/modemswitch.sh" mmindex "$_ti_ap" 2>/dev/null)
		[ -n "$_ti_idx" ] && break
		_current || return 1
		if ! _mm_busy_on_dev && ! _link_busy "$(_target_iface)"; then return 0; fi
		sleep 3; _ti_i=$((_ti_i + 1))
	done
	case "$_ti_idx" in ''|*[!0-9]*) return 1 ;; esac
	_bound_device || return 1
	mmcli -m "$_ti_idx" --inhibit-device >/dev/null 2>&1 </dev/null &
	_ti_pid=$!
	echo "$_ti_pid" > "$_ESIM_INH_PID"
	_mm_inh_touch
	_ti_i=0
	while [ "$_ti_i" -lt 15 ]; do
		mmcli -m "$_ti_idx" >/dev/null 2>&1 || break
		sleep 1; _ti_i=$((_ti_i + 1))
	done
	if [ "$_ti_i" -ge 15 ] || ! _mm_inh_held || ! _bound_device; then
		kill "$_ti_pid" 2>/dev/null
		rm -f "$_ESIM_INH_PID" "$_ESIM_INH_T"
		return 1
	fi
	logger -t 5gmodem "esim: channel borrowed from MM (inhibit $_ti_ap) - will return after 90s of eSIM idle"
	(
		while :; do
			sleep 15
			_wd_p=$(cat "$_ESIM_INH_PID" 2>/dev/null)
			[ "$_wd_p" = "$_ti_pid" ] && _mm_inh_held || exit 0
			# A download can last longer than the idle timeout.
			if [ "$(cat "$LOCK/session" 2>/dev/null)" = "$_SESSION" ]; then
				_wd_owner=$(cat "$LOCK/pid" 2>/dev/null)
				[ -n "$_wd_owner" ] && kill -0 "$_wd_owner" 2>/dev/null && continue
			fi
			_wd_now=$(cut -d. -f1 /proc/uptime)
			_wd_t=$(cat "$_ESIM_INH_T" 2>/dev/null || echo 0)
			[ $((_wd_now - _wd_t)) -ge 90 ] || continue
			kill "$_wd_p" 2>/dev/null
			rm -f "$_ESIM_INH_PID" "$_ESIM_INH_T"
			logger -t 5gmodem "esim: inhibit released (idle) - MM is reassembling the modem, the interface will come up on its own"
			exit 0
		done
	) >/dev/null 2>&1 </dev/null &
}

_is_wdm_node() {
	[ -c "$1" ] || return 1
	[ -e "/sys/class/usbmisc/${1##*/}" ] || [ -e "/sys/class/wwan/${1##*/}" ]
}

esim_wdm() {
	local list w node
	if [ -n "$_TARGET" ]; then
		_current || return 1
		list=$("$RES/listmodems.sh" 2>/dev/null)
		w=$(printf '%s' "$list" | jsonfilter -e "@[@.path=\"$_TARGET\"].wdm[0]" 2>/dev/null)
		# A missing entry is never permission to borrow the global network.device.
		_is_wdm_node "$w" || return 1
		case "$_TARGET" in
			*[!0-9.-]*) ;;
			[0-9]*-[0-9]*)
				node="/sys/class/usbmisc/${w##*/}"
				[ -e "$node" ] || node="/sys/class/wwan/${w##*/}"
				case "$(readlink -f "$node/device" 2>/dev/null)" in
					*/"$_TARGET"/"$_TARGET":*) ;;
					*) return 1 ;;
				esac ;;
		esac
		echo "$w"
		return
	fi
	# Old single-device setups can lack active_modem. Never guess when
	# the registry already assigns control nodes to identifiable modems.
	list=$("$RES/listmodems.sh" 2>/dev/null)
	[ -z "$(printf '%s' "$list" | jsonfilter -e '@[*].wdm[*]' 2>/dev/null)" ] || return 1
	w=$(uci -q get "network.$(uci -q get 5gmodem.@5gmodem[0].network).device")
	_is_wdm_node "$w" && { echo "$w"; return; }
	set -- /dev/cdc-wdm*
	[ "$#" = 1 ] && _is_wdm_node "$1" && echo "$1"
}

_wdm_ifaces() {
	[ -n "$1" ] || return 0
	uci -q show network 2>/dev/null | awk -F= -v device="'$1'" '
		$1 ~ /^network\.[^.]+\.device$/ && $2 == device { split($1, key, "."); print key[2] }
	'
}

_link_busy() {
	ubus call "network.interface.$1" status 2>/dev/null |
		grep -Eq '"(up|pending)"[[:space:]]*:[[:space:]]*true'
}

_wdm_configured_for_direct_qmi() {
	local iface
	for iface in $(_wdm_ifaces "$1"); do
		case "$(uci -q get "network.$iface.proto")" in
			qmi|qmiraw) ;;
			*) continue ;;
		esac
		# A disabled, dormant profile does not own the channel. An enabled
		# dialer still needs protection between attempts, even with auto=0.
		case "$(uci -q get "network.$iface.disabled")" in
			1|true|yes|on) _link_busy "$iface" || continue ;;
		esac
		return 0
	done
	return 1
}

_qmi_backend() {
	# Never launch libqmi's proxy on a direct netifd node.
	if [ "$2" != uqmi ] && ! _wdm_configured_for_direct_qmi "$1" && _qmi_available qmi; then
		echo qmi
	elif command -v uqmi >/dev/null 2>&1 && _qmi_available uqmi; then
		echo uqmi
	else
		echo bridge
	fi
}

_wdm_owned_by_netifd() {
	[ -n "$1" ] || return 1
	for _wn in $(_wdm_ifaces "$1"); do
		case "$(uci -q get "network.$_wn.proto")" in
			mbim|qmi|qmiraw) : ;;
			*) continue ;;
		esac
		_link_busy "$_wn" && return 0
	done
	return 1
}

_wdm_owned_by_umbim() {
	[ -n "$1" ] || return 1
	for _wo in $(_wdm_ifaces "$1"); do
		[ "$(uci -q get "network.$_wo.proto")" = "mbim" ] || continue
		_link_busy "$_wo" && return 0
	done
	return 1
}

_mbim_or_at() {
	if _lpac_legacy; then
		echo bridge
	elif _wdm_owned_by_umbim "$1"; then
		logger -t 5gmodem "esim: node $1 is owned by umbim (proto=mbim) - mbim probe forbidden, going over AT via the bridge"
		echo bridge
	else
		echo mbim
	fi
}

_wdm_driver() {
	_wd="${1-$(esim_wdm)}"
	[ -n "$_wd" ] || return 0
	readlink -f "/sys/class/usbmisc/${_wd##*/}/device/driver" 2>/dev/null | sed 's#.*/##'
}

_mbim_direct_idle() {
	local iface status found=""
	for iface in $(_wdm_ifaces "$1"); do
		[ "$(uci -q get "network.$iface.proto")" = mbim ] || return 1
		status=$(ubus call "network.interface.$iface" status 2>/dev/null) || return 1
		[ "$(printf '%s' "$status" | jsonfilter -e '@.up' -e '@.pending')" = "false
false" ] || return 1
		found=1
	done
	[ -n "$found" ]
}

# Both probe and profile operations set the device explicitly. Only the
# legacy uqmi child gets a private PATH. Other netifd clients are unaffected.
_qmi_env() {
	local slot
	[ -n "$2" ] && [ -c "$2" ] || return 1
	slot=$(uci -q get "lpac.$1.uim_slot")
	case "$slot" in 1|2) ;; *) slot="" ;; esac
	export LPAC_APDU="$1" LPAC_APDU_QMI_DEVICE="$2" LPAC_QMI_DEV="$2" QMI_DEVICE="$2"
	[ -z "$slot" ] || export LPAC_APDU_QMI_UIM_SLOT="$slot" UIM_SLOT="$slot"
	if [ "$1" = uqmi ] && _uqmi_needs_adapter; then
		LPAC_UQMI_BIN=$(command -v uqmi)
		case "$LPAC_UQMI_BIN" in /*) ;; *) return 1 ;; esac
		[ -x "$RES/lpac-compat/uqmi" ] || return 1
		export LPAC_UQMI_BIN LPAC_APDU_QMI_UIM_SLOT="${slot:-1}"
		if [ -n "$_GENERATION" ]; then
			export LPAC_USB_PATH="$_TARGET" LPAC_USB_GEN="$_GENERATION" LPAC_USB_KEY="$_TARGET_KEY"
		fi
		_LPAC_PATH="$RES/lpac-compat:$PATH"
	fi
}

euicc_probe_wdm() (
	_pwdev=$(esim_wdm)
	[ -c "$_pwdev" ] || return 1
	if [ "$1" = mbim ] && _wdm_owned_by_umbim "$_pwdev"; then
		logger -t 5gmodem "esim: mbim probe on the umbim node is forbidden (it kills the data session)"
		return 1
	fi
	_pwsave=""
	_pwskip=1
	case "$1" in
		qmi|uqmi) _qmi_env "$1" "$_pwdev" || return 1; _pw="" ;;
		mbim)
		      # Hold a reader lock through slot inspection, lpac and restoration.
		      exec 5>/tmp/5gmodem/mbimp-clients.lock || exit 75
		      flock -s -n 5 || exit 75
		      _pwproxy=$(_mbim_use_proxy "$_pwdev")
		      _pwskip=$(_mbim_skipmap "$_pwdev")
		      _pw="LPAC_APDU=mbim LPAC_APDU_MBIM_DEVICE=$_pwdev LPAC_APDU_MBIM_USE_PROXY=$_pwproxy LPAC_APDU_MBIM_UIM_SLOT=$(_mbim_uim_slot) LPAC_APDU_MBIM_SKIP_SLOT_MAPPING=$_pwskip"
		      _pwsave=$(_mbim_slot_get "$_pwdev") ;;
		*)    return 1 ;;
	esac
	_pwr=1
	_pwtry=0
	while [ "$_pwtry" -lt 2 ]; do
		_pwtry=$((_pwtry + 1))
		_current && [ "$_pwdev" = "$(esim_wdm)" ] || exit 75
		[ "$1" != qmi ] || ! _wdm_configured_for_direct_qmi "$_pwdev" || exit 75
		_pwo="/tmp/5gmodem/esim_wdmprobe.$$"
		rm -f "$_pwo"
		if [ "$1" = mbim ]; then
			if [ "$_pwproxy" = 1 ]; then
				awk '$4 == "00010000" && $8 == "@mbim-proxy" { ok=1 } END { exit !ok }' /proc/net/unix || exit 75
			else
				[ "$(_mbim_use_proxy "$_pwdev")" = 0 ] || exit 75
			fi
		fi
		env PATH="${_LPAC_PATH:-$PATH}" $_pw LPAC_HTTP="$(http_local_drv)" "$LPAC" chip info >"$_pwo" 2>/dev/null &
		_pwp=$!
		_pwn=0
		while kill -0 "$_pwp" 2>/dev/null && [ "$_pwn" -lt 15 ]; do sleep 1; _pwn=$((_pwn + 1)); done
		kill "$_pwp" 2>/dev/null
		grep -qi '"eidValue"\|"eid"' "$_pwo" 2>/dev/null && _pwr=0
		rm -f "$_pwo"
		[ "$_pwr" = 0 ] && break
		# A failed probe does not establish ownership of the system proxy.
		[ "$1" = mbim ] && [ "$_pwtry" = 1 ] && ! _mm_owns_channel || break
		sleep 2
	done
	_current && [ "$_pwdev" = "$(esim_wdm)" ] || exit 75
	[ "$1" = mbim ] && _mbim_slot_restore "$_pwdev" "$_pwsave"
	return $_pwr
)

ca_bundle() {
	_sys="/etc/ssl/certs/ca-certificates.crt"
	[ -f "$GSMACERT" ] || { echo ""; return; }
	if [ ! -f "$CACACHE" ] || [ "$GSMACERT" -nt "$CACACHE" ] || \
	   { [ -f "$_sys" ] && [ "$_sys" -nt "$CACACHE" ]; }; then
		{ [ -f "$_sys" ] && cat "$_sys"; cat "$GSMACERT"; } > "$CACACHE" 2>/dev/null
	fi
	echo "$CACACHE"
}

err() { echo "{\"type\":\"lpa\",\"payload\":{\"code\":-1,\"message\":\"$1\",\"data\":\"\"}}"; }

_mbim_slot_get() {
	command -v mbimcli >/dev/null 2>&1 || return 0
	sh "$RES/mbim-client.sh" -p -d "$1" --ms-query-device-slot-mappings 2>/dev/null \
		| sed -n "s/.*Executor '0': slot '\([0-9][0-9]*\)'.*/\1/p" | head -1
}
_mbim_slot_restore() {
	[ -n "$2" ] || return 0
	command -v mbimcli >/dev/null 2>&1 || return 0
	_msr=$(_mbim_slot_get "$1")
	[ -n "$_msr" ] && [ "$_msr" != "$2" ] \
		&& sh "$RES/mbim-client.sh" -p -d "$1" --ms-set-device-slot-mappings="$2" >/dev/null 2>&1
}
http_local_drv() {
	[ -d /usr/lib/lpac/driver ] || { echo curl; return; }
	[ -f /usr/lib/lpac/driver/driver_http_curl.so ] && { echo curl; return; }
	[ -f /usr/lib/lpac/driver/driver_http_stdio.so ] && { echo stdio; return; }
	echo curl
}

_mbim_uim_slot() {
	_v=$(uci -q get lpac.mbim.slot)
	[ -n "$_v" ] || _v=$(uci -q get lpac.mbim.uim_slot)
	[ -n "$_v" ] && { echo "$_v"; return; }
	_v=$("$RES/simslot.sh" status "for=$_TARGET" 2>/dev/null \
		| jsonfilter -e '@.active' 2>/dev/null)
	case "$_v" in
		''|*[!0-9]*)
			_c=""
			[ -z "$(find /tmp/5gmodem/esim_actslot -mmin +60 2>/dev/null)" ] \
				&& _c=$(awk -v key="$_SESSION" '$1 == key {print $2}' /tmp/5gmodem/esim_actslot 2>/dev/null)
			case "$_c" in ''|*[!0-9]*) echo 2 ;; *) echo "$_c" ;; esac ;;
		*)
			printf '%s %s\n' "$_SESSION" "$_v" > /tmp/5gmodem/esim_actslot 2>/dev/null
			echo "$_v" ;;
	esac
}
_mbim_target_index() {
	_mti=$(_mbim_uim_slot)
	case "$_mti" in ''|*[!0-9]*) return 1 ;; esac
	[ "$_mti" -gt 0 ] || return 1
	echo $((_mti - 1))
}

_esim_qmi_proxy() {
	if [ -n "$2" ]; then
		sh "$RES/mbim-client.sh" --qmi -p -d "$1" "$2" "$3"
	else
		qmicli -d "$1" -p "$3"
	fi
}

_mbim_target_is_active_esim() {
	if command -v mbimcli >/dev/null 2>&1; then
		_tie=$(_mbim_target_index) || return 1
		_tie_st=$(sh "$RES/mbim-client.sh" -p -d "$1" --ms-query-slot-info-status="$_tie" 2>/dev/null \
			| sed -n 's/.*[Ss]lot state:[^a-zA-Z]*\([a-zA-Z-]*\).*/\1/p' | head -1)
		[ "$_tie_st" = "active-esim" ] && return 0
		return 1
	fi
	command -v qmicli >/dev/null 2>&1 || return 1
	_tie_mb=""
	case "$(readlink -f "/sys/class/usbmisc/${1##*/}/device/driver" 2>/dev/null)" in
		*/cdc_mbim) _tie_mb="--device-open-mbim" ;;
	esac
	_esim_qmi_proxy "$1" "$_tie_mb" --uim-get-slot-status 2>/dev/null | tr -d '\r' | awk '
		/^ *Physical slot [0-9]+:/          { act = 0; euicc = 0; next }
		/Slot status:[ \t]*active[ \t]*$/   { act = 1 }
		/Is eUICC:[ \t]*yes/                { euicc = 1 }
		act && euicc { found = 1; exit }
		END { exit(found ? 0 : 1) }
	'
}

_wdm_free_channels() {
	command -v qmicli >/dev/null 2>&1 || return 0
	[ -n "$1" ] && [ -e "$1" ] || return 0
	[ "$_BOUND_BE" != uqmi ] && ! _mm_owns_channel || return 0
	_wdm_configured_for_direct_qmi "$1" && return 0
	_fcslot=$(_mbim_uim_slot)
	case "$_fcslot" in ''|*[!0-9]*) return 0 ;; esac
	_fcmb=""
	case "$(readlink -f "/sys/class/usbmisc/${1##*/}/device/driver" 2>/dev/null)" in
		*/cdc_mbim) _fcmb="--device-open-mbim" ;;
	esac
	for _fc in 1 2 3 4; do
		_esim_qmi_proxy "$1" "$_fcmb" --uim-close-logical-channel="$_fcslot,$_fc" >/dev/null 2>&1
	done
}

_mbim_use_proxy() {
	# Never reuse a decision made for another modem. Only an explicitly
	# idle direct interface can use the port without a proxy.
	if _mbim_direct_idle "$1" && ! _mm_owns_channel &&
	   ! pidof mbim-proxy >/dev/null 2>&1; then
		echo 0
	else
		echo 1
	fi
}

_mbim_skipmap() {
	_v=$(uci -q get lpac.mbim.skip_slot_mapping)
	[ -n "$_v" ] && { echo "$_v"; return; }
	_mbim_target_is_active_esim "$1" && echo 0 || echo 1
}

_bound_device() {
	_current || return 1
	[ -z "$_BOUND_WDM" ] || [ "$_BOUND_WDM" = "$(esim_wdm)" ] || return 1
	[ -z "$_BOUND_INHIBIT" ] || _mm_inh_held || return 1
	[ "$_BOUND_BE" != qmi ] || ! _wdm_configured_for_direct_qmi "$_BOUND_WDM"
}

run_lpac() {
	_T="$1"; shift
	_BE=$(apdu_backend)
	if [ -n "$_BOUND_BE" ] && ! _bound_device; then err "modem changed"; return 1; fi
	if [ "$_BE" = "mbim" ]; then
		_MDEV=$_BOUND_WDM
		_MOLD=$(_mbim_slot_get "$_MDEV")
		_MSKIP=$(_mbim_skipmap "$_MDEV")
		_MHTTP=$(http_local_drv)
		_MR="/tmp/5gmodem/esim_res.$$"; rm -f "$_MR"
		if [ "$_MHTTP" = "stdio" ]; then
			_MLOOP="/tmp/5gmodem/esim_mloop.$$"
			rm -f "$_MLOOP"; mkfifo "$_MLOOP" 2>/dev/null
			sh "$BRIDGE" /dev/null "$_MR" "$(ca_bundle)" "$LIVELOG" < "$_MLOOP" \
				| env LPAC_APDU=mbim LPAC_APDU_MBIM_DEVICE="$_MDEV" \
					LPAC_APDU_MBIM_UIM_SLOT="$(_mbim_uim_slot)" LPAC_APDU_MBIM_USE_PROXY="$(_mbim_use_proxy "$_MDEV")" \
					LPAC_APDU_MBIM_SKIP_SLOT_MAPPING="$_MSKIP" LPAC_HTTP=stdio \
					"$LPAC" "$@" > "$_MLOOP" 2>/dev/null &
		else
			env LPAC_APDU=mbim LPAC_APDU_MBIM_DEVICE="$_MDEV" \
				LPAC_APDU_MBIM_UIM_SLOT="$(_mbim_uim_slot)" LPAC_APDU_MBIM_USE_PROXY="$(_mbim_use_proxy "$_MDEV")" \
				LPAC_APDU_MBIM_SKIP_SLOT_MAPPING="$_MSKIP" LPAC_HTTP="$_MHTTP" \
				"$LPAC" "$@" > "$_MR" 2>/dev/null &
		fi
		_PID=$!; _n=0
		while kill -0 "$_PID" 2>/dev/null && [ "$_n" -lt "$_T" ]; do sleep 1; _n=$((_n + 1)); done
		_MKILLED=""
		if kill -0 "$_PID" 2>/dev/null; then
			_MKILLED=1
			kill "$_PID" 2>/dev/null
			_n=0
			while kill -0 "$_PID" 2>/dev/null && [ "$_n" -lt 5 ]; do sleep 1; _n=$((_n + 1)); done
			kill -9 "$_PID" 2>/dev/null
		fi
		rm -f "$_MLOOP"
		if _bound_device; then
			[ -n "$_MKILLED" ] && _wdm_free_channels "$_MDEV"
			[ "$_MSKIP" = 1 ] && _mbim_slot_restore "$_MDEV" "$_MOLD"
		fi
		if [ -s "$_MR" ]; then cat "$_MR"; else err "timeout"; fi
		rm -f "$_MR"
		return
	fi

	_prelock="$_AT_LOCK_HELD"
	_locked=0
	case "$_BE" in
	at|bridge)
		at_lock "$PORT" 20 || { err "port busy"; return 1; }
		_current || { at_unlock; err "modem changed"; return 1; }
		_locked=1
		for _c in 1 2 3 4 5 6 7 8; do at_bounded "$PORT" "AT+CCHC=$_c" 2 >/dev/null; done
		;;
	esac
	_RES="/tmp/5gmodem/esim_res.$$"
	_LOOP="/tmp/5gmodem/esim_loop.$$"
	rm -f "$_RES" "$_LOOP"; mkfifo "$_LOOP" 2>/dev/null
	if [ "$(http_backend)" = "bridge" ]; then
		_CA=$(ca_bundle); _HTTPDRV="stdio"
	else
		_CA=""; _HTTPDRV="curl"
	fi
	if [ "$_HTTPDRV" = curl ] && [ "$(http_local_drv)" != curl ]; then
		_HTTPDRV="stdio"; _CA=$(ca_bundle)
	fi
	case "$_BE" in
		at)   _APDU_ENV="LPAC_APDU=at LPAC_APDU_AT_DEVICE=$PORT AT_DEVICE=$PORT" ;;
		qmi|uqmi)
			_qmi_env "$_BE" "$_BOUND_WDM" || { rm -f "$_LOOP"; err "unsupported QMI driver"; return 1; }
			_APDU_ENV="" ;;
		*)    _APDU_ENV="LPAC_APDU=stdio" ;;
	esac
	sh "$BRIDGE" "$PORT" "$_RES" "$_CA" "$LIVELOG" < "$_LOOP" \
		| env PATH="${_LPAC_PATH:-$PATH}" $_APDU_ENV LPAC_HTTP="$_HTTPDRV" "$LPAC" "$@" > "$_LOOP" 2>/dev/null &
	_PID=$!
	_n=0
	while kill -0 "$_PID" 2>/dev/null && [ "$_n" -lt "$_T" ]; do sleep 1; _n=$((_n + 1)); done
	kill "$_PID" 2>/dev/null
	[ "$_locked" = 1 ] && [ -z "$_prelock" ] && at_unlock
	rm -f "$_LOOP"
	if [ -s "$_RES" ]; then cat "$_RES"; else err "timeout"; fi
	rm -f "$_RES"
}

at_bounded() {
	_ao="/tmp/5gmodem/esim_at.$$"
	sms_tool -d "$1" at "$2" > "$_ao" 2>/dev/null &
	_ap=$!
	( sleep "${3:-6}" & _ws=$!; trap 'kill $_ws 2>/dev/null; exit' TERM; wait $_ws; kill "$_ap" 2>/dev/null ) >/dev/null 2>&1 </dev/null & _aw=$!
	wait "$_ap" 2>/dev/null; kill "$_aw" 2>/dev/null; wait "$_aw" 2>/dev/null
	tr -d '\r' < "$_ao"; rm -f "$_ao"
}

port_ok() (
	at_lock "$1" 2 || return 2
	_current || return 2
	case "$3" in
		liveness) "$RES/atprobe.sh" "$1" >/dev/null 2>&1 || return 3 ;;
		cleanup) free_channels "$1" ;;
	esac
	_AID=$(uci -q get lpac.global.custom_isd_r_aid 2>/dev/null)
	[ -n "$_AID" ] || _AID="A0000005591010FFFFFFFF8900000100"
	_R=$(at_bounded "$1" "AT+CCHO=\"$_AID\"" "${2:-2}")
	_CH=$(echo "$_R" | sed -n 's/^+CCHO: *\([0-9][0-9]*\).*/\1/p' | head -1)
	[ -n "$_CH" ] || _CH=$(echo "$_R" | grep -E '^[0-9]+$' | head -1)
	[ -n "$_CH" ] || return 1
	at_bounded "$1" "AT+CCHC=$_CH" 4 >/dev/null
	return 0
)

live_port() {
	_current || return 1
	_LPR=$("$RES/registry.sh" path "$_TARGET" 2>/dev/null)
	_LPT=$(printf '%s' "$_LPR" | jsonfilter -e '@.tty[*]' 2>/dev/null | tr '\n' ' ')
	[ -n "$_LPT" ] || return 1
	if command -v profile_at_candidates >/dev/null 2>&1; then
		_LPT=$(profile_at_candidates "$(printf '%s' "$_LPR" | jsonfilter -e '@.path')" $_LPT)
	fi
	_D=$(printf '%s' "$_LPR" | jsonfilter -e '@.at_port' 2>/dev/null)
	case " $_LPT " in
		*" $_D "*) [ -z "$_D" ] || _LPT="$_D $_LPT" ;;
	esac
	for _t in $_LPT; do
		[ -e "$_t" ] || continue
		_current || return 1
		"$RES/atprobe.sh" "$_t" >/dev/null 2>&1 && { echo "$_t"; return 0; }
	done
	return 1
}

free_channels() {
	for _fc in 1 2 3 4 5 6 7 8 9 10; do at_bounded "$1" "AT+CCHC=$_fc" 2 >/dev/null; done
}

find_port() {
	_current || return 1
	_fp_vp=$(uci -q get "5gmodem.$_TARGET_SEC.vidpid" 2>/dev/null)
	case "$_fp_vp" in
		1199:*)
			logger -t 5gmodem "esim: CCHO port scan skipped on Sierra ($_fp_vp) - it wedges the SIM subsystem; use the QMI/MBIM transport"
			return 1 ;;
	esac
	P=$_TARGET
	_fp_skip=""
	_fp_if=$(_target_iface)
	if [ -n "$_fp_if" ]; then
		case "$(uci -q get "network.$_fp_if.proto" 2>/dev/null)" in
			xmm|atc) _fp_skip=$(uci -q get "network.$_fp_if.device" 2>/dev/null) ;;
		esac
	fi
	if [ -n "$P" ]; then
		CANDS=$("$RES/listmodems.sh" 2>/dev/null \
			| jsonfilter -e "@[@.path=\"$P\"].tty[*]" 2>/dev/null)
		if command -v profile_at_candidates >/dev/null 2>&1; then
			CANDS=$(profile_at_candidates "$P" $CANDS)
		fi
	else
		CANDS=$("$RES/detect.sh" 2>/dev/null)
	fi
	if [ -n "$_fp_skip" ]; then
		_fp_n=0
		for _fp_t in $CANDS; do _fp_n=$((_fp_n + 1)); done
		[ "$_fp_n" -gt 1 ] && CANDS=$(printf '%s\n' $CANDS | grep -vxF "$_fp_skip")
	fi
	C=$(cat "$PORTCACHE" 2>/dev/null)
	for t in $CANDS; do
		if [ "$t" = "$C" ] && [ -e "$C" ] && port_ok "$C"; then
			echo "$C"; return 0
		fi
	done
	rm -f "$PORTCACHE"
	SEEN=""; ALIVE=""; _fp_busy=0
	for t in $CANDS; do
		case " $SEEN " in *" $t "*) continue;; esac
		SEEN="$SEEN $t"
		[ -e "$t" ] || continue
		port_ok "$t" 2 liveness
		case "$?" in
			0) echo "$t" > "$PORTCACHE"; echo "$t"; return 0 ;;
			1) ALIVE="$ALIVE $t" ;;
			2) _fp_busy=1 ;;
		esac
	done
	if [ "$1" != no-cleanup ]; then
		for t in $ALIVE; do
			port_ok "$t" 6 cleanup
			case "$?" in
				0) echo "$t" > "$PORTCACHE"; echo "$t"; return 0 ;;
				2) _fp_busy=1 ;;
			esac
		done
	fi
	[ "$_fp_busy" = 1 ] && return 2
	return 1
}

do_lpac() {
	_T="$1"; shift
	_dl_be=$(apdu_backend)
	_dl_max=2
	case " $* " in
		*" download "*)
			case "$_dl_be" in qmi|mbim|uqmi) _dl_max=5 ;; esac ;;
	esac
	_dl_n=1
	while :; do
		R=$(run_lpac "$_T" "$@")
		printf '%s\n' "$R" | grep '"type":"lpa"' | tail -1 | grep -q '"code":0' && break
		case "$(printf '%s\n' "$R" | grep '"type":"lpa"' | tail -1)" in
			*'"data":"Not JSON"'*|*'"data":"Not Object"'*|*'"data":"HTTP status code error"'*|*'"data":"HTTP transport failed"'*)
				if [ "$(grep '"type":"httpx"' "$LIVELOG" 2>/dev/null | tail -1 \
					| grep -c '"truncated":1')" = 1 ]; then
					logger -t 5gmodem "esim: server response was cut short - retrying"
				else
					logger -t 5gmodem "esim: server response violates the protocol - retries are pointless, stopping"
					break
				fi ;;
		esac
		case "$(printf '%s\n' "$R" | grep '"type":"lpa"' | tail -1)" in
			*'"message":"es9p_'*'"data":""'*) : ;;
			*'"message":"es9p_'*)
				logger -t 5gmodem "esim: the operator server refused the request - retries are pointless, stopping"
				break ;;
		esac
		if printf '%s\n' "$R" | grep -q 'iccid_already_exists_on_euicc'; then
			logger -t 5gmodem "esim: a profile with this ICCID is already on the chip - treating the install as successful"
			R='{"type":"lpa","payload":{"code":0,"message":"success","data":"already_installed"}}'
			break
		fi
		[ "$_dl_n" -ge "$_dl_max" ] && break
		_bound_device || break
		case "$_dl_be" in
			at|bridge)
				rm -f "$PORTCACHE"
				PORT=$(find_port)
				[ -n "$PORT" ] || break ;;
			*)
				_wdm_free_channels "$_BOUND_WDM"
				if [ "$_dl_max" -gt 2 ] && [ "$_dl_be" != uqmi ] && ! _mm_owns_channel; then
					_dl_p=$(live_port)
					_dl_s=$(_mbim_uim_slot); case "$_dl_s" in ''|*[!0-9]*) _dl_s=2 ;; esac
					_dl_cur=$((_dl_s - 1))
					_dl_alt=0; [ "$_dl_cur" = 0 ] && _dl_alt=1
					if [ -n "$_dl_p" ] && at_bounded "$_dl_p" "AT^switch_slot?" 6 \
						| grep -qi "SIM"; then
						logger -t 5gmodem "esim: chip not responding - reinitializing the card by cycling the slot $_dl_cur -> $_dl_alt -> $_dl_cur"
						at_bounded "$_dl_p" "AT^switch_slot=$_dl_alt" 10 >/dev/null
						sleep 5
						at_bounded "$_dl_p" "AT^switch_slot=$_dl_cur" 10 >/dev/null
						sleep 8
					else
						sleep 3
					fi
				elif [ "$_dl_max" -gt 2 ]; then
					sleep 3
				fi ;;
		esac
		_dl_n=$((_dl_n + 1))
		[ "$_dl_max" -gt 2 ] && logger -t 5gmodem "esim: profile download failed - attempt $_dl_n of $_dl_max"
		printf '{"type":"progress","payload":{"code":0,"message":"retry","data":"%s/%s"}}\n' \
			"$_dl_n" "$_dl_max" >> "$LIVELOG" 2>/dev/null
	done
	echo "$R"
}

_SCACHE_NEG_TTL=600
_scache_get() {
	[ -s "$1" ] || return 1
	case "$(cat "$1" 2>/dev/null)" in
		*'"available":1'*) cat "$1"; return 0 ;;
	esac
	_sg_t=$(cat "$1.t" 2>/dev/null)
	case "$_sg_t" in ''|*[!0-9]*) return 1 ;; esac
	[ $(( $(cut -d. -f1 /proc/uptime) - _sg_t )) -lt "$_SCACHE_NEG_TTL" ] || return 1
	cat "$1"
	return 0
}

# LuCI pins the modem selected when the page loaded. Other callers may
# omit the prefix. Never reinterpret an activation code or nickname as a path.
case "$1" in
	for=*)
		[ "${1#for=}" = "$_TARGET" ] || { err "modem changed"; exit 0; }
		shift ;;
esac
[ -z "$ESIM_EXPECT" ] || [ "$ESIM_EXPECT" = "$_SESSION" ] || { err "modem changed"; exit 0; }

case "$1" in
reapply)
	(
		_IF=$(_target_iface)
		[ -n "$_IF" ] || exit 0
		_mm_owns_channel && exit 0
		_n=0
		while [ "$_n" -lt 60 ]; do
			sleep 2; _n=$((_n + 1))
			_current || exit 0
			live_port >/dev/null 2>&1 && break
		done
		[ "$_IF" = "$(_target_iface)" ] && _current || exit 0
		[ "$(uci -q get "network.$_IF.disabled")" != 1 ] || exit 0
		[ "$(uci -q get "network.$_IF.auto")" != 0 ] || exit 0
		ifdown "$_IF" 2>/dev/null
		sleep 3
		[ "$_IF" = "$(_target_iface)" ] && [ "$_GENERATION" = "$(_attachment)" ] || exit 0
		[ "$(uci -q get "network.$_IF.disabled")" != 1 ] || exit 0
		ifup "$_IF" 2>/dev/null
	) >/dev/null 2>&1 </dev/null &
	echo '{"type":"lpa","payload":{"code":0,"message":"reapply","data":""}}'
	exit 0
	;;
progress)
	if [ "$2" = "reset" ]; then : > "$LIVELOG"; echo "{}"; exit 0; fi
	[ -f "$LIVELOG" ] && cat "$LIVELOG"
	exit 0
	;;
download-bg)
	[ -n "$2" ] || { echo '{"started":0,"error":"no code"}'; exit 0; }
	if [ -f "$_DLRES.running" ]; then
		_wp=$(cat "$_DLRES.running" 2>/dev/null)
		[ -n "$_wp" ] && [ -d "/proc/$_wp" ] && { echo '{"started":0,"busy":1}'; exit 0; }
	fi
	rm -f "$_DLRES" "$_DLRES.tmp" "$_DLRES.running"
	(
		ESIM_EXPECT="$_SESSION" "$0" download "$2" > "$_DLRES.tmp" 2>/dev/null
		mv "$_DLRES.tmp" "$_DLRES"
		rm -f "$_DLRES.running"
	) >/dev/null 2>&1 </dev/null &
	echo "$!" > "$_DLRES.running"
	echo '{"started":1}'
	exit 0
	;;
download-status)
	[ -f "$_DLRES" ] && { cat "$_DLRES"; exit 0; }
	if [ -f "$_DLRES.running" ]; then
		_wp=$(cat "$_DLRES.running" 2>/dev/null)
		[ -n "$_wp" ] && [ -d "/proc/$_wp" ] && { echo '{"dlstate":"running"}'; exit 0; }
		rm -f "$_DLRES.running"
		echo '{"type":"lpa","payload":{"code":-1,"message":"download worker exited without result","data":""}}'
		exit 0
	fi
	echo '{"dlstate":"idle"}'
	exit 0
	;;
setshow)
	_AP=$_TARGET
	[ -n "$_AP" ] || exit 0
	_sec="m_$(echo "$_AP" | sed 's/[^A-Za-z0-9]/_/g')"
	uci -q get "5gmodem.$_sec" >/dev/null 2>&1 || {
		uci -q set "5gmodem.$_sec=modem"
		uci -q set "5gmodem.$_sec.path=$_AP"
	}
	case "$2" in
		0|1) uci -q set "5gmodem.$_sec.esim_show=$2" ;;
		*)   uci -q delete "5gmodem.$_sec.esim_show" 2>/dev/null ;;
	esac
	uci -q commit 5gmodem
	echo '{"result":"ok"}'
	exit 0
	;;
sethttp)
	case "$2" in
		auto|curl|bridge) uci -q set "5gmodem.@5gmodem[0].esim_http=$2" ;;
		*)                uci -q delete "5gmodem.@5gmodem[0].esim_http" 2>/dev/null ;;
	esac
	uci -q commit 5gmodem
	echo '{"result":"ok"}'
	exit 0
	;;
setapdu)
	case "$2" in
		at|qmi|uqmi|mbim|bridge) uci -q set "5gmodem.@5gmodem[0].esim_apdu=$2" ;;
		*)                       uci -q delete "5gmodem.@5gmodem[0].esim_apdu" 2>/dev/null ;;
	esac
	uci -q commit 5gmodem
	rm -f /tmp/5gmodem/esimstat_* 2>/dev/null
	echo '{"result":"ok"}'
	exit 0
	;;
setslot)
	[ -f /etc/config/lpac ] || : > /etc/config/lpac
	case "$2" in
		1|2)
			uci -q set "lpac.mbim=mbim";  uci -q set "lpac.mbim.uim_slot=$2"
			uci -q set "lpac.qmi=qmi";    uci -q set "lpac.qmi.uim_slot=$2"
			uci -q set "lpac.uqmi=uqmi";  uci -q set "lpac.uqmi.uim_slot=$2"
			;;
		*)
			uci -q delete "lpac.mbim.slot" 2>/dev/null
			uci -q delete "lpac.mbim.uim_slot" 2>/dev/null
			uci -q delete "lpac.qmi.uim_slot" 2>/dev/null
			uci -q delete "lpac.uqmi.uim_slot" 2>/dev/null
			;;
	esac
	uci -q commit lpac
	rm -f /tmp/5gmodem/esimstat_* /tmp/5gmodem/esim_actslot 2>/dev/null
	echo '{"result":"ok"}'
	exit 0
	;;
getslot)
	_gs=$(uci -q get lpac.mbim.uim_slot)
	[ -n "$_gs" ] || _gs=$(uci -q get lpac.mbim.slot)
	case "$_gs" in 1|2) ;; *) _gs="auto" ;; esac
	printf '{"slot":"%s"}\n' "$_gs"
	exit 0
	;;
httpinfo)
	_hi=$(http_local_drv)
	printf 'Local lpac HTTP driver: %s\n' "$_hi"
	printf 'Requested download transport: %s\n' "$(http_backend)"
	if [ "$_hi" = stdio ]; then
		echo 'the router itself talks to the profile server (stdio) - curl inside lpac is NOT needed'
		exit 0
	fi
	if [ -f /usr/lib/lpac/driver/driver_http_curl.so ]; then
		if ldd /usr/lib/lpac/driver/driver_http_curl.so 2>/dev/null | grep -q "not found"; then
			echo 'PROBLEM: the curl plugin is missing libraries:'
			ldd /usr/lib/lpac/driver/driver_http_curl.so 2>/dev/null | grep "not found" | sed 's/^/  /'
		else
			echo 'the curl plugin is in place, its libraries resolve'
		fi
	elif [ -f "$LPAC" ] && tr '\000' '\n' < "$LPAC" | grep -Fq curl_easy_perform; then
		echo 'curl is built into the binary (2.1.x layout, no plugins)'
	else
		echo 'PROBLEM: the curl driver is selected, but neither the plugin nor curl in the binary is visible'
	fi
	exit 0
	;;
apduinfo)
	printf 'selected APDU backend: %s\n' "$(apdu_backend)"
	printf 'set by hand (esim_apdu): %s\n' "$(uci -q get 5gmodem.@5gmodem[0].esim_apdu || echo '(no, autodetected)')"
	_ai_wdm=$(esim_wdm)
	_ai_drv=$(_wdm_driver "$_ai_wdm")
	printf 'cdc-wdm node: %s\n' "${_ai_wdm:-(none - this modem has no control channel)}"
	printf 'node driver: %s\n' "${_ai_drv:-(undetermined)}"
	printf 'interface protocol: %s\n' "$(uci -q get "network.$(_target_iface).proto")"
	printf 'lpac HTTP driver: %s\n' "$(http_local_drv 2>/dev/null || echo '(undetermined)')"
	if _wdm_configured_for_direct_qmi "$_ai_wdm"; then
		echo 'Direct QMI dialer owns or reserves this node. Avoid libqmi proxy.'
	elif _lpac_legacy; then
		echo 'Legacy OpenWrt lpac uses uqmi on QMI devices. Installing libqmi alone does not add a driver to lpac.'
	fi
	if _mm_owns_channel && _only_uplink; then
		echo 'Only default uplink uses this modem. Connect another uplink before taking it from ModemManager for a profile download.'
	fi
	exit 0
	;;
recheck)
	rm -f "/tmp/5gmodem/esimstat_$_TARGET" \
	      "$_DUMP" \
	      "$PORTCACHE" 2>/dev/null
	ESIM_EXPECT="$_SESSION" exec "$0" status-probe
	;;
dump-cached)
	_AP=$_TARGET
	[ -n "$_AP" ] && [ -s "$_DUMP" ] && { cat "$_DUMP"; exit 0; }
	echo '{}'
	exit 0
	;;
status)
	_AP=$_TARGET
	[ -n "$_AP" ] || { echo '{"available":0,"active":0}'; exit 0; }
	_es_sec="m_$(echo "$_AP" | sed 's/[^A-Za-z0-9]/_/g')"

	_ES_FORCE=$(uci -q get "5gmodem.$_es_sec.esim_show")
	[ "$_ES_FORCE" = "0" ] && { echo '{"available":0,"active":0,"forced":1}'; exit 0; }
	[ "$_ES_FORCE" = "1" ] && { echo '{"available":1,"active":0,"forced":1}'; exit 0; }

	[ -n "$LPAC_BROKEN" ] && { echo '{"available":0,"active":0,"broken":1}'; exit 0; }
	[ -x "$LPAC" ] || { echo '{"available":0,"active":0}'; exit 0; }
	if grep -q '"available":1' "/tmp/5gmodem/esimstat_$_AP" 2>/dev/null; then
		echo '{"available":1,"active":0}'
		exit 0
	fi

	_vp=$(uci -q get "5gmodem.$_es_sec.vidpid")
	[ -n "$_vp" ] || _vp=$("$RES/listmodems.sh" 2>/dev/null | jsonfilter -e "@[@.path=\"$_AP\"].vidpid" 2>/dev/null | head -1)
	_prod=$("$RES/listmodems.sh" 2>/dev/null \
		| jsonfilter -e "@[@.path=\"$_AP\"].product" 2>/dev/null | head -1)
	# This module can access a removable eUICC. Its USB ID is shared with other models.
	case "$_vp:$_prod" in
		2c7c:030b:*EM060K-GL*) echo '{"available":1,"active":0}'; exit 0 ;;
	esac
	esim_capable "$_vp" "$_prod" && { echo '{"available":1,"active":0}'; exit 0; }
	echo '{"available":0,"active":0}'
	exit 0
	;;
status-cached)
	_AP=$_TARGET
	_es_sec="m_$(echo "$_AP" | sed 's/[^A-Za-z0-9]/_/g')"
	_ES_FORCE=$(uci -q get "5gmodem.$_es_sec.esim_show")
	[ "$_ES_FORCE" = "0" ] && { echo '{"available":0,"active":0,"forced":1}'; exit 0; }
	[ -x "$LPAC" ] || { echo '{"available":0,"active":0,"reason":"nolpac"}'; exit 0; }
	# A cached positive probe cannot grant permission to inhibit ModemManager.
	if _mm_owns_channel && ! _mm_inh_held; then echo '{"unknown":1}'; exit 0; fi
	_SCACHE="/tmp/5gmodem/esimstat_$_AP"
	_scache_get "$_SCACHE" && exit 0
	echo '{"unknown":1}'
	exit 0
	;;
status-probe)
	AVAIL=0; ACTIVE=0
	_AP=$_TARGET
	_es_sec="m_$(echo "$_AP" | sed 's/[^A-Za-z0-9]/_/g')"
	_SCACHE="/tmp/5gmodem/esimstat_$_AP"
	_pb_w=$(esim_wdm)
	if [ -n "$_pb_w" ] && _wdm_owned_by_umbim "$_pb_w"; then
		_scache_get "$_SCACHE" && exit 0
		echo '{"available":0,"active":0,"reason":"uplink"}'
		exit 0
	fi
	if [ -x "$LPAC" ]; then
		_BE=$(apdu_backend)
		case "$_BE" in
		qmi|uqmi|mbim)
			if _mm_owns_channel && ! _mm_inh_held; then
				_sole=0; _only_uplink && _sole=1
				printf '{"available":1,"active":1,"takeover":1,"sole":%s}\n' "$_sole"
				exit 0
			fi
			if euicc_probe_wdm "$_BE"; then
				AVAIL=1; ACTIVE=1
				printf '{"available":1,"active":1}\n' > "$_SCACHE"
				cut -d. -f1 /proc/uptime > "$_SCACHE.t"
			elif [ "$?" = 75 ] || _wdm_owned_by_umbim "$(esim_wdm)"; then
				_scache_get "$_SCACHE" && exit 0
				echo '{"available":0,"active":0,"reason":"uplink"}'
				exit 0
			else
				printf '{"available":0,"active":0,"reason":"noeuicc"}\n' > "$_SCACHE"
				cut -d. -f1 /proc/uptime > "$_SCACHE.t"
			fi
			;;
		*)
		if ! _mm_owns_channel; then
			_es_sl=$("$RES/simslot.sh" status "for=$_TARGET" 2>/dev/null)
			_es_scan=""
			case "$_es_sl" in
				*'"label":"eSIM"'*)
					_es_act=$(printf '%s' "$_es_sl" | jsonfilter -e '@.active' 2>/dev/null)
					_es_eid=$(printf '%s' "$_es_sl" \
						| jsonfilter -e '@.slots[@.label="eSIM"].id' 2>/dev/null | head -1)
					if [ -n "$_es_act" ] && [ -n "$_es_eid" ] && [ "$_es_act" != "$_es_eid" ]; then
						_es_scan=no-cleanup
					fi ;;
			esac
			# A removable eUICC can answer on a slot labelled SIM1. Keep the
			# slot hint as a fallback and avoid clearing channels on a physical SIM.
			D=$(find_port "$_es_scan"); _es_found=$?
			if [ -n "$D" ]; then
				AVAIL=1; ACTIVE=1
				printf '{"available":%s,"active":%s}\n' "$AVAIL" "$ACTIVE" > "$_SCACHE"
				cut -d. -f1 /proc/uptime > "$_SCACHE.t"
			elif [ "$_es_scan" = no-cleanup ]; then
				echo '{"available":0,"active":0,"reason":"slot"}'
				exit 0
			elif [ "$_es_found" = 1 ] && live_port >/dev/null 2>&1; then
				printf '{"available":0,"active":0,"reason":"noeuicc"}\n' > "$_SCACHE"
				cut -d. -f1 /proc/uptime > "$_SCACHE.t"
			elif _scache_get "$_SCACHE" >/dev/null 2>&1; then
				cat "$_SCACHE"; exit 0
			fi
		fi
			;;
		esac
	fi
	if [ "$AVAIL" = 0 ]; then
		if [ ! -x "$LPAC" ]; then REASON=nolpac
		elif _mm_owns_channel; then REASON=modemmanager
		else REASON=noeuicc; fi
		echo "{\"available\":0,\"active\":$ACTIVE,\"reason\":\"$REASON\"}"
	else
		echo "{\"available\":$AVAIL,\"active\":$ACTIVE}"
	fi
	exit 0
	;;
esac

[ -n "$LPAC_BROKEN" ] && { err "$LPAC_BROKEN"; exit 0; }
[ -x "$LPAC" ] || { err "lpac not installed"; exit 0; }

case "$1" in
netcheck)
	_host=$(echo "$2" | awk -F'[$]' '{print $2}')
	_nc_sole=0
	_only_uplink && _nc_sole=1
	_nc_ca=""
	[ "$(http_backend)" != bridge ] || _nc_ca=$(ca_bundle)
	if [ -n "$_host" ] && curl -sS -m 15 -o /dev/null ${_nc_ca:+--cacert "$_nc_ca"} "https://$_host/" 2>/dev/null; then
		echo '{"net":1,"smdp":1,"sole":'"$_nc_sole"'}'
	elif curl -sS -m 10 -o /dev/null https://www.gstatic.com/generate_204 2>/dev/null; then
		if [ -n "$_host" ]; then
			echo '{"net":1,"smdp":0,"sole":'"$_nc_sole"'}'
		else
			echo '{"net":1,"smdp":1,"sole":'"$_nc_sole"'}'
		fi
	else
		printf '{"net":0,"sole":%s}\n' "$_nc_sole"
	fi
	exit 0
	;;
esac

_esim_may_disrupt=1
case "$1" in
	download|enable|disable|delete|nickname|flush|notif|notifications|dump-free) ;;
	*) _esim_may_disrupt="" ;;
esac
[ "$ESIM_READONLY" = "1" ] && _esim_may_disrupt=""
if [ -z "$_esim_may_disrupt" ]; then
	_ub_w=$(esim_wdm)
	if [ -n "$_ub_w" ] && _wdm_owned_by_umbim "$_ub_w"; then
		err "uplink busy"; exit 0
	fi
fi

LOCK="/tmp/5gmodem/esim.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
	_lp=$(cat "$LOCK/pid" 2>/dev/null)
	if [ -n "$_lp" ] && [ -d "/proc/$_lp" ]; then
		err "busy"; exit 0
	fi
	if [ -z "$_lp" ] && [ -z "$(find "$LOCK" -mmin +6 2>/dev/null)" ]; then
		err "busy"; exit 0
	fi
	rm -rf "$LOCK" 2>/dev/null
	mkdir "$LOCK" 2>/dev/null || { err "busy"; exit 0; }
fi
echo "$$" > "$LOCK/pid" 2>/dev/null
echo "$_SESSION" > "$LOCK/session"

_UPLINK_IF=""
_uplink_release() {
	if [ "$ESIM_READONLY" = "1" ]; then
		logger -t 5gmodem "esim: read-only mode - leaving the data connection alone"
		return 0
	fi
	[ -n "$_TARGET" ] || return 0
	_ur_if=$(_target_iface)
	[ -n "$_ur_if" ] || return 0
	_mm_owns_channel && return 0
	case "$(uci -q get "network.$_ur_if.disabled")" in 1|true|yes|on) return 0 ;; esac
	# A missing lpac plugin may select the AT bridge on a QMI modem.
	# Its data dialer does not own the serial port.
	case "$(uci -q get "network.$_ur_if.proto")" in qmi|qmiraw) return 0 ;; esac
	_ur_at=""
	_ur_w=$(esim_wdm)
	if [ -n "$_ur_w" ] && _wdm_owned_by_umbim "$_ur_w"; then
		[ "$(uci -q get "network.$_ur_if.device")" = "$_ur_w" ] || return 0
		[ "$(uci -q get "network.$_ur_if.proto")" = mbim ] || return 0
		_link_busy "$_ur_if" || return 0
	else
		case "$(apdu_backend)" in
			at|bridge) _ur_at=1 ;;
			*) return 0 ;;
		esac
	fi
	if [ -n "$_ur_at" ]; then
		[ "$(uci -q get "network.$_ur_if.auto")" != 0 ] || return 0
		_link_busy "$_ur_if" && return 0
		logger -t 5gmodem "esim: dialing holds the AT port - taking $_ur_if down for the operation"
	else
		logger -t 5gmodem "esim: the data connection owns the channel - taking $_ur_if down for the operation"
	fi
	[ -n "$LIVELOG" ] && printf '%s {"type":"progress","payload":{"code":0,"message":"uplink_down","data":"%s"}}\n' \
		"$(date '+%H:%M:%S' 2>/dev/null)" "$_ur_if" >> "$LIVELOG" 2>/dev/null
	_current && ifdown "$_ur_if" >/dev/null 2>&1 || return 1
	_UPLINK_IF="$_ur_if"
	_ur_i=0
	while [ "$_ur_i" -lt 10 ]; do
		_link_busy "$_ur_if" || break
		sleep 1
		_ur_i=$((_ur_i + 1))
	done
	sleep 1
}
_uplink_restore() {
	[ -n "$_UPLINK_IF" ] || return 0
	[ "$_UPLINK_IF" = "$(_target_iface)" ] && [ "$_GENERATION" = "$(_attachment)" ] || return 0
	[ "$(uci -q get "network.$_UPLINK_IF.disabled")" != 1 ] || return 0
	logger -t 5gmodem "esim: operation finished - bringing $_UPLINK_IF back up"
	ifup "$_UPLINK_IF" >/dev/null 2>&1
	_UPLINK_IF=""
}
trap '[ -z "$_BOUND_INHIBIT" ] || _mm_inh_touch; _uplink_restore; rm -rf "$LOCK" 2>/dev/null; rm -f /tmp/5gmodem/esim_*.$$ 2>/dev/null' EXIT INT TERM HUP

_current || { err "modem changed"; exit 0; }
case "$1" in
	download|enable|disable|delete|nickname|flush|notif|notifications|dump-free)
		_uplink_release || { err "uplink busy"; exit 0; } ;;
esac

_current || { err "modem changed"; exit 0; }
_BOUND_BE=$(apdu_backend)
if wdm_backend; then
	_BOUND_WDM=$(esim_wdm)
	[ -n "$_BOUND_WDM" ] || { err "no control port"; exit 0; }
fi
if _mm_owns_channel; then
	wdm_backend && [ "$ESIM_READONLY" != 1 ] || { err "mm_owns"; exit 0; }
	if ! _mm_esim_take; then
		err "mm_owns"
		exit 0
	fi
fi
if _mm_inh_held; then _BOUND_INHIBIT=1; _mm_inh_touch; fi

if ! wdm_backend; then
	PORT=$(find_port); _port_result=$?
	if [ -z "$PORT" ]; then
		if _wdm_owned_by_umbim "$(esim_wdm)"; then
			err "uplink busy"
		elif [ "$_port_result" = 2 ]; then
			err "port busy"
		elif ! live_port >/dev/null 2>&1; then
			err "no AT port"
		else
			err "no eUICC-capable AT port"
		fi
		exit 0
	fi
fi

flush_notifications() {
	R=$(run_lpac 60 notification process -a -r)
	_FLUSH_OUT="$R"
	echo "$R" | grep -q '"code":0' || { rm -f "$PORTCACHE"; }
}

_ERS_STARTED=""
_ers_echo() {
	if [ "$_ERS_STARTED" = 1 ]; then
		printf '%s\n' "$1" | sed 's/"payload":{/"payload":{"reset":1,/'
	else
		printf '%s\n' "$1"
	fi
}

esim_reset_after_switch_maybe() {
	printf '%s\n' "$1" | grep '"type":"lpa"' | tail -1 | jsonfilter -e '@.payload.code' 2>/dev/null | grep -qx 0 || return 0
	_current || return 0
	_ers_ap=$_TARGET
	[ -n "$_ers_ap" ] || return 0
	_ers_sec="m_$(echo "$_ers_ap" | sed 's/[^A-Za-z0-9]/_/g')"
	. /usr/share/5gmodem/quirks.sh
	[ "$(esim_reset_after_switch "$(uci -q get "5gmodem.$_ers_sec.model")" \
		"$(uci -q get "5gmodem.$_ers_sec.vidpid")")" = 1 ] || return 0
	_ers_at=$(uci -q get "5gmodem.$_ers_sec.at_port")
	[ -n "$_ers_at" ] && [ -e "$_ers_at" ] || return 0
	logger -t 5gmodem "esim: profile switched - resetting the modem (AT+CFUN=1,1 on $_ers_at)"
	( /usr/share/5gmodem/reboot_modem.sh hard "$_ers_at" "for=$_TARGET" ) >/dev/null 2>&1 </dev/null &
	_ERS_STARTED=1
}

case "$1" in
dump-free|dump)
	CHIP=$(do_lpac 45 chip info)
	LIST=$(do_lpac 45 profile list)
	_OUT="{\"chip\":$CHIP,\"profiles\":$LIST}"
	_AP=$_TARGET
	_current || { err "modem changed"; exit 0; }
	if [ -n "$_AP" ] && printf '%s' "$_OUT" \
	   | jsonfilter -e '@.profiles.payload.code' 2>/dev/null | grep -qx 0; then
		printf '{"available":1,"active":1}\n' > "/tmp/5gmodem/esimstat_$_AP"
		cut -d. -f1 /proc/uptime > "/tmp/5gmodem/esimstat_$_AP.t"
		printf '%s\n' "$_OUT" > "$_DUMP.tmp" \
			&& mv "$_DUMP.tmp" "$_DUMP"
	fi
	echo "$_OUT"
	;;
enable)
	[ -n "$2" ] || { err "no iccid"; exit 0; }
	rm -f "$_DUMP" 2>/dev/null
	O=$(do_lpac 60 profile enable "$2"); flush_notifications
	esim_reset_after_switch_maybe "$O"
	_ers_echo "$O"
	;;
disable)
	[ -n "$2" ] || { err "no iccid"; exit 0; }
	rm -f "$_DUMP" 2>/dev/null
	O=$(do_lpac 60 profile disable "$2"); flush_notifications
	esim_reset_after_switch_maybe "$O"
	_ers_echo "$O"
	;;
delete)
	[ -n "$2" ] || { err "no iccid"; exit 0; }
	rm -f "$_DUMP" 2>/dev/null
	O=$(do_lpac 60 profile delete "$2"); flush_notifications; echo "$O"
	;;
nickname)
	[ -n "$2" ] || { err "no iccid"; exit 0; }
	do_lpac 45 profile nickname "$2" "$3"
	;;
download)
	[ -n "$2" ] || { err "no activation code"; exit 0; }
	rm -f "$_DUMP" 2>/dev/null
	: > "$LIVELOG"
	_ERRFILE="/tmp/5gmodem/esim_res.$$.es9err"
	rm -f "$_ERRFILE"
	O=$(do_lpac 600 profile download -a "$2")
	_LPALINE=$(printf '%s\n' "$O" | grep '"type":"lpa"' | tail -1)
	if ! printf '%s' "$_LPALINE" | grep -q '"code":0' && [ -s "$_ERRFILE" ]; then
		_SC=$(jsonfilter -i "$_ERRFILE" -e '@.header.functionExecutionStatus.statusCodeData' 2>/dev/null)
		_SUBJ=""; _RC=""; _MSG=""; _EC=""; _SUBJID=""
		if [ -n "$_SC" ]; then
			_SUBJ=$(printf '%s' "$_SC" | jsonfilter -e '@.subjectCode' 2>/dev/null)
			_RC=$(printf '%s' "$_SC" | jsonfilter -e '@.reasonCode' 2>/dev/null)
			_MSG=$(printf '%s' "$_SC" | jsonfilter -e '@.message' 2>/dev/null)
			_EC=$(printf '%s' "$_SC" | jsonfilter -e '@.errorCode' 2>/dev/null)
			_SUBJID=$(printf '%s' "$_SC" | jsonfilter -e '@.subjectIdentifier' 2>/dev/null)
		else
			_EC=$(jsonfilter -i "$_ERRFILE" -e '@.errorCode' 2>/dev/null)
			_MSG=$(jsonfilter -i "$_ERRFILE" -e '@.errorDescription' 2>/dev/null)
		fi
		if [ -n "$_SUBJ" ] || [ -n "$_RC" ]; then
			_CODE="${_SUBJ:-?}/${_RC:-?}"
		else
			_CODE="$_EC"
		fi
		_TAIL="$_CODE"
		[ -n "$_SUBJID" ] && _TAIL="${_TAIL:+$_TAIL }$_SUBJID"
		[ -n "$_MSG" ] && _TAIL="${_TAIL:+$_TAIL: }$_MSG"
		if [ -n "$_TAIL" ]; then
			_LP=$(printf '%s' "$_LPALINE" | jsonfilter -e '@.payload.data' 2>/dev/null)
			_NEW="$_TAIL"
			case "$_LP" in
				""|Refused) : ;;
				*) case "$_TAIL" in *"$_LP") : ;; *) _NEW="$_TAIL — $_LP" ;; esac ;;
			esac
			_NEW=$(printf '%s' "$_NEW" | tr -d '\\"|&\r\n' | cut -c1-200)
			O=$(printf '%s' "$O" | sed '/"type":"lpa"/ s|"data":"[^"]*"|"data":"'"$_NEW"'"|')
		fi
	fi
	rm -f "$_ERRFILE"
	if [ "$_BOUND_BE" != uqmi ] && _bound_device && ! _mm_owns_channel &&
	   ! _wdm_configured_for_direct_qmi "$(esim_wdm)" &&
	   ! printf '%s\n' "$O" | grep '"type":"lpa"' | tail -1 | grep -q '"code":0'; then
		_rc_p=$(live_port)
		_rc_s=$(_mbim_uim_slot); case "$_rc_s" in ''|*[!0-9]*) _rc_s=2 ;; esac
		_rc_cur=$((_rc_s - 1)); _rc_alt=0; [ "$_rc_cur" = 0 ] && _rc_alt=1
		if [ -n "$_rc_p" ] && at_bounded "$_rc_p" "AT^switch_slot?" 6 \
			| grep -qi "SIM"; then
			logger -t 5gmodem "esim: download failed - reinitializing the card so the chip responds again"
			at_bounded "$_rc_p" "AT^switch_slot=$_rc_alt" 10 >/dev/null
			sleep 5
			at_bounded "$_rc_p" "AT^switch_slot=$_rc_cur" 10 >/dev/null
			sleep 8
			rm -f "$_DUMP" 2>/dev/null
		fi
	fi
	flush_notifications
	if printf '%s\n' "$O" | grep '"type":"lpa"' | tail -1 | grep -q '"code":0'; then
		_PL=$(do_lpac 45 profile list)
		_PN=$(printf '%s' "$_PL" | jsonfilter -e '@.payload.data[*].iccid' 2>/dev/null | grep -c .)
		_PE=$(printf '%s' "$_PL" | jsonfilter -e '@.payload.data[*].profileState' 2>/dev/null \
			| grep -ci enabled)
		if [ "$_PN" = 1 ] && [ "$_PE" = 0 ]; then
			_PI=$(printf '%s' "$_PL" | jsonfilter -e '@.payload.data[0].isdpAid' 2>/dev/null)
			case "$_PI" in *[!0-9A-Fa-f]*) _PI="" ;; esac
			[ "${#_PI}" -eq 32 ] || _PI=$(printf '%s' "$_PL" | jsonfilter -e '@.payload.data[0].iccid' 2>/dev/null)
			if [ -n "$_PI" ]; then
				logger -t 5gmodem "esim: enabling the only profile automatically"
				_PR=$(do_lpac 60 profile enable "$_PI")
				flush_notifications
				esim_reset_after_switch_maybe "$_PR"
				rm -f "$_DUMP" 2>/dev/null
			fi
		fi
	fi
	_current || { err "modem changed"; exit 0; }
	_ers_echo "$O"
	;;
notifications)
	do_lpac 45 notification list
	;;
notif)
	case "$2" in
		process) [ -n "$3" ] || { err "no seq"; exit 0; }
			do_lpac 60 notification process -r "$3" ;;
		remove)  [ -n "$3" ] || { err "no seq"; exit 0; }
			do_lpac 30 notification remove "$3" ;;
		*) err "usage: notif process|remove <seq>" ;;
	esac
	;;
flush)
	flush_notifications
	case "$_FLUSH_OUT" in
		*'"payload"'*) printf '%s\n' "$_FLUSH_OUT" ;;
		*) echo '{"type":"lpa","payload":{"code":-1,"message":"no answer from lpac","data":""}}' ;;
	esac
	;;
*)
	err "usage: esim.sh status|dump|dump-free|enable|disable|delete|nickname|download|notifications|flush|progress"
	;;
esac
exit 0
