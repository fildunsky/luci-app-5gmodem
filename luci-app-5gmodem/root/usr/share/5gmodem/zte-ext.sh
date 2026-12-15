#!/bin/sh
# Extended ZTE WebUI helpers (bands, UCS2 USSD, network mode). Sourced on demand by hilink.sh.

_zte_get_auth() {
	local addr="$1" cmd="$2" path="$3" key="$4" r
	r=$(_zte_get "$addr" "$cmd" "$path")
	# A working mode query with no band fields is a mode-only WebUI.
	if [ -z "$(_zj "$r" "$key")" ] && { [ "$key" = net_select ] || [ -z "$(_zj "$r" net_select)" ]; }; then
		rm -f "$CACHE_DIR/ztestok_$(_sk "$addr" "$path")"
		_zte_login "$addr" "$path" >/dev/null 2>&1 && r=$(_zte_get "$addr" "$cmd" "$path")
	fi
	printf '%s' "$r"
}

_zte_sup_merge() {
	local key="$1" cur="$2" path="$3" sec old merged model
	sec="m_$(printf '%s' "$path" | sed 's/[^A-Za-z0-9]/_/g')"
	# The API reports enabled bands. Remember the masks seen before a lock
	# without offering a previous model's bands on the same USB port.
	model="$(uci -q get "$CFG.$sec.vidpid")/$(uci -q get "$CFG.$sec.model")"
	old=""
	[ "$(uci -q get "$CFG.$sec.${key}_model")" != "$model" ] || old=$(uci -q get "$CFG.$sec.$key")
	merged=$(printf '%s %s\n' "$old" "$cur" | tr -c '0-9' '\n' | grep -E '^[0-9]+$' | sort -nu | xargs)
	if [ -n "$merged" ] && [ "$merged" != "$old" ]; then
		uci -q set "$CFG.$sec.$key=$merged" && uci -q set "$CFG.$sec.${key}_model=$model" && uci -q commit "$CFG"
	fi
	printf '%s' "${merged:-$cur}"
}

_zte_band_read() {
	local path
	path=$(_hl_path "$1")
	_hl_ctx "$path" || return 1
	_ZBR_R=$(_zte_get_auth "$_HC_A" "lte_band_lock,wcdma_band_lock,net_select" "$path" lte_band_lock)
	_ZBR_L=$(_zj "$_ZBR_R" lte_band_lock)
	_ZBR_W=$(_zj "$_ZBR_R" wcdma_band_lock)
	_ZBR_P="$path"
	_hl_hexsplit "$_ZBR_L" || return 1
	[ -z "$_ZBR_W" ] || _hl_hexsplit "$_ZBR_W"
}

_zte_bands_rat() {
	local rat="$1" raw key cur sup
	_zte_band_read "$2" || return 1
	case "$rat" in
		3g) raw="$_ZBR_W"; key=zte_sup_3g ;;
		*)  raw="$_ZBR_L"; key=zte_sup_lte ;;
	esac
	[ -n "$raw" ] || return 1
	cur=$(_mask_to_bands "$raw")
	[ -n "$cur" ] || return 1
	sup=$(_zte_sup_merge "$key" "$cur" "$_ZBR_P")
	[ -n "$sup" ] || return 1
	printf '%s|%s\n' "$sup" "$cur"
}

zte_bands() { _zte_bands_rat lte "$1"; }
zte_bands_3g() { _zte_bands_rat 3g "$1"; }

_zte_setbands_rat() {
	local rat="$1" wanted="$2" path="$3" raw key cur sup mask b body res lte umts attempt
	_zte_band_read "$path" || { echo '{"success":false}'; return 1; }
	case "$rat" in
		3g) raw="$_ZBR_W"; key=zte_sup_3g ;;
		*)  raw="$_ZBR_L"; key=zte_sup_lte ;;
	esac
	cur=$(_mask_to_bands "$raw")
	[ -n "$cur" ] || { echo '{"success":false}'; return 1; }
	sup=$(_zte_sup_merge "$key" "$cur" "$_ZBR_P")
	[ "$wanted" != default ] && [ -n "$wanted" ] || wanted="$sup"
	case "$wanted" in *[!0-9\ ]*) echo '{"success":false,"error":"bad band"}'; return 1 ;; esac
	for b in $wanted; do
		case " $sup " in *" $b "*) ;; *) echo '{"success":false,"error":"unsupported band"}'; return 1 ;; esac
	done
	mask=$(_bands_to_mask "$wanted" | tr 'A-F' 'a-f')
	[ -n "$mask" ] && [ "$mask" != "0" ] || { echo '{"success":false}'; return 1; }
	lte=$_ZBR_L; umts=$_ZBR_W
	if [ "$rat" = 3g ]; then umts="0x$mask"; else lte="0x$mask"; fi
	body="goformId=SET_NETWORK_BAND_LOCK&lte_band_lock=$lte"
	[ -z "$umts" ] || body="$body&wcdma_band_lock=$umts"
	res=$(_zte_post_auth "$_HC_A" "$body" "$_ZBR_P")
	case "$res" in *'"success"'*) ;; *) echo '{"success":false}'; return 1 ;; esac
	# Check both selections after the modem has applied the combined lock.
	lte=$(_mask_to_bands "$lte")
	[ -z "$umts" ] || umts=$(_mask_to_bands "$umts")
	for attempt in 1 2 3; do
		[ "$attempt" = 1 ] || sleep 1
		_zte_band_read "$path" || continue
		[ "$(_mask_to_bands "$_ZBR_L")" = "$lte" ] || continue
		[ -z "$umts" ] || [ "$(_mask_to_bands "$_ZBR_W")" = "$umts" ] || continue
		echo '{"success":true}'; return 0
	done
	echo '{"success":false}'; return 1
}

zte_setbands() { _zte_setbands_rat lte "$1" "$2"; }
zte_setbands_3g() { _zte_setbands_rat 3g "$1" "$2"; }

_zte_ucs2_decode() {
	printf '%s' "$1" | LC_ALL=C awk '
		function hv(s,   i, d, v) {
			v = 0
			for (i = 1; i <= length(s); i++) {
				d = index("0123456789abcdef", tolower(substr(s, i, 1))) - 1
				if (d < 0) return -1
				v = v * 16 + d
			}
			return v
		}
		{
			for (i = 1; i + 3 <= length($0); i += 4) {
				c = hv(substr($0, i, 4))
				if (c < 0) { printf "%s", $0; exit }
				if (c == 0) continue
				if (c < 128) printf "%c", c
				else if (c < 2048) printf "%c%c", 192 + int(c / 64), 128 + (c % 64)
				else printf "%c%c%c", 224 + int(c / 4096), 128 + (int(c / 64) % 64), 128 + (c % 64)
			}
		}'
}

zte_ussd() {
	local act="$1" code="$2" path a r op field res n f info data dcs uact more settled=0
	path=$(_hl_path "$3")
	a=$(_addr_for "$path") || { echo '{"error":"no address"}'; return 1; }
	case "$act" in
		cancel)
			_zte_post_auth "$a" "goformId=USSD_PROCESS&USSD_operator=ussd_cancel" "$path" >/dev/null 2>&1
			echo '{"actionRequired":false,"reply":""}'; return 0 ;;
		initiate|send) op=ussd_send; field=USSD_send_number ;;
		respond|reply) op=ussd_reply; field=USSD_reply_number ;;
		*) echo '{"error":"bad action"}'; return 1 ;;
	esac
	[ -n "$code" ] || { echo '{"error":"empty code"}'; return 1; }
	if [ "$op" = ussd_send ]; then
		r=$(_zte_get_auth "$a" net_select "$path" net_select)
		# Only the tested firmware is known to require a mode change.
		case "$(_zj "$r" net_select):$(uci -q get "$CFG.$(secname "$path").model")" in
			Only_LTE:*MF79RU*)
				echo '{"error":"USSD is blocked in 4G Only mode; switch Network Mode to Auto or 3G first"}'
				return 1 ;;
		esac
	fi
	case "$(_zte_setpath "$a" "$path")" in reqproc/*) _zte_login "$a" "$path" >/dev/null 2>&1 ;; esac
	res=$(_zte_post_auth "$a" "goformId=USSD_PROCESS&USSD_operator=$op&$field=$(_zte_urlenc "$code")&notCallback=true" "$path")
	[ "$?" = 0 ] && [ "$(_zj "$res" result)" = success ] || { echo '{"error":"Modem rejected USSD request"}'; return 1; }
	n=0
	while [ "$n" -lt 30 ]; do
		sleep 1
		f=$(_zj "$(_zte_get "$a" "ussd_write_flag&nomd" "$path")" ussd_write_flag)
		case "$f" in
			15|"") n=$((n + 1)); continue ;;
			16)
				info=$(_zte_get "$a" "ussd_data_info&nomd" "$path")
				data=$(_zj "$info" ussd_data)
				dcs=$(_zj "$info" ussd_dcs)
				uact=$(_zj "$info" ussd_action)
				if [ "$dcs" != 15 ] && [ -n "$data" ]; then
					case "$data" in *[!0-9A-Fa-f]*) ;; *) [ $(( ${#data} % 4 )) -eq 0 ] && data=$(_zte_ucs2_decode "$data") ;; esac
				fi
				more=false; [ "$uact" = 1 ] && more=true
				printf '{"actionRequired":%s,"reply":"%s"}\n' "$more" "$(jsafe "$data")"
				return 0 ;;
			1) echo '{"error":"No service"}'; return 1 ;;
			2) echo '{"error":"Network terminated USSD session"}'; return 1 ;;
			3|4|unknown) echo '{"error":"USSD request timed out"}'; return 1 ;;
			10) echo '{"error":"Modem asked to retry USSD"}'; return 1 ;;
			41|99)
				# A late status update is safe to read. Replaying a code can charge the SIM twice.
				if [ "$op:$f:$settled" = ussd_send:99:0 ] && [ "$n" -lt 27 ]; then
					settled=1; sleep 2; n=$((n + 3)); continue
				fi
				echo '{"error":"USSD is not supported by network or tariff"}'; return 1 ;;
			*) echo '{"error":"USSD failed"}'; return 1 ;;
		esac
	done
	echo '{"error":"USSD request timed out"}'
	return 1
}

zte_getmode() {
	_a=$(_addr_for "$1") || return 1
	_zg_r=$(_zte_get_auth "$_a" net_select "$1" net_select)
	case "$(_zj "$_zg_r" net_select)" in
		'') return 1 ;;
		Only_LTE) echo 4 ;;
		Only_WCDMA) echo 2 ;;
		Only_GSM) echo 8 ;;
		*) echo 1 ;;
	esac
}

_zte_apply_mode() {
	local reply
	reply=$(_zte_post_auth "$1" "$2" "$3") && return 0
	[ "$(_zj "$reply" result)" = failure ] || return 1
	if [ "$4" = WCDMA_AND_LTE ]; then
		reply=$(_zte_post_auth "$1" "goformId=SET_BEARER_PREFERENCE&BearerPreference=NETWORK_auto" "$3") && return 0
		[ "$(_zj "$reply" result)" = failure ] || return 1
	fi
	# Only an explicit rejection is eligible for an offline retry.
	return 2
}

zte_setmode() {
	local _a _zsr _zsp _zpps _zsm _zsb _zfw _zwi _zsm_ok=0
	_a=$(_addr_for "$2") || { echo '{"error":"no address"}'; return 1; }
	_zsr=$(_zte_get_auth "$_a" "net_select,net_priority,ppp_status,wa_inner_version,cr_version" "$2" net_select)
	_zsp=$(_zj "$_zsr" net_priority)
	_zpps=$(_zj "$_zsr" ppp_status)
	if [ -n "$_zsp" ]; then
		case "$1" in
			1) _zsm=NETWORK_auto ;;
			8) _zsm=Only_GSM ;;
			2) _zsm=Only_WCDMA ;;
			4) _zsm=Only_LTE ;;
			*) echo '{"error":"bad mode"}'; return 1 ;;
		esac
		_zsb="goformId=SET_BEARER_PREFERENCE&BearerPreference=$_zsm%0A$_zsp"
	else
		case "$1" in
			1) _zsm=WCDMA_AND_LTE ;;
			8) _zsm=Only_GSM ;;
			2) _zsm=Only_WCDMA ;;
			4) _zsm=Only_LTE ;;
			*) echo '{"error":"bad mode"}'; return 1 ;;
		esac
		_zsb="goformId=SET_BEARER_PREFERENCE&BearerPreference=$_zsm"
	fi
	_zfw=$(_zj "$_zsr" wa_inner_version)
	[ -n "$_zfw" ] || _zfw=$(_zj "$_zsr" cr_version)
	if _zte_apply_mode "$_a" "$_zsb" "$2" "$_zsm"; then
		_zsm_ok=1
	elif [ "$?" = 2 ] && [ "$_zpps" = ppp_connected ]; then
		case "$_zfw" in
			OLAX_F90_*)
				if _zte_post_auth "$_a" "goformId=DISCONNECT_NETWORK&notCallback=true" "$2" >/dev/null; then
					for _zwi in 1 2 3 4 5; do
						if [ "$(_zj "$(_zte_get_auth "$_a" ppp_status "$2" ppp_status)" ppp_status)" = ppp_disconnected ]; then
							_zte_apply_mode "$_a" "$_zsb" "$2" "$_zsm" && _zsm_ok=1
							break
						fi
						sleep 1
					done
					# Restore the original session even on timeout or a failed second write.
					_zte_post_auth "$_a" "goformId=CONNECT_NETWORK&notCallback=true" "$2" >/dev/null || {
						echo '{"success":false,"code":"reconnect"}'; return 1
					}
				fi ;;
		esac
	fi
	if [ "$_zsm_ok" = 1 ]; then
		echo '{"success":true}'
	else
		echo '{"success":false}'; return 1
	fi
}
