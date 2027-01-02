#!/bin/sh

RES=/usr/share/5gmodem
CFG=5gmodem
ST=/tmp/5gmodem/ussd.json
LOCK=/tmp/5gmodem/ussd.lock

. "$RES/lib.sh" 2>/dev/null
. "$RES/atlock.sh" 2>/dev/null

REG_WAIT=25
USSD_WAIT=45

_st() {
	_s="$1"; _g="$2"; shift 2
	printf '{"status":"%s","stage":"%s"%s}\n' "$_s" "$_g" "$*" > "$ST"
}

_reg=""
_reg_for_port() {
	_reg=$("$RES/registry.sh" port "$1" 2>/dev/null)
	[ -n "$_reg" ] && [ "$_reg" != "{}" ]
}
_reg_field() {
	printf '%s' "$_reg" | jsonfilter -e "@.$1" 2>/dev/null
}

_port() {
	local path section selected
	path=${1-$(active_path)}
	section=$(secname "$path")
	selected=$(uci -q get "$CFG.$section.ussd_port")
	if [ -n "$path" ] && [ -n "$selected" ] && [ -c "$selected" ] && [ "$(tty_usbpath "$selected")" = "$path" ]; then
		printf '%s\n' "$selected"
		return
	fi
	_p=$(uci -q get "$CFG.sms.ussdport")
	[ -n "$_p" ] && [ -c "$_p" ] && { echo "$_p"; return; }
	_p=$("$RES/registry.sh" path "$path" 2>/dev/null | jsonfilter -e '@.at_port' 2>/dev/null)
	[ -n "$_p" ] && [ -c "$_p" ] && { echo "$_p"; return; }
	[ "$(active_path)" = "$path" ] && "$RES/detect.sh" 2>/dev/null
}

_ussd_present() {
	[ -n "$USSD_INSTANCE" ] && [ "$(at_attachment_id "$PORT")" = "$USSD_INSTANCE" ]
}

_ussd_bands() {
	[ -n "$USSD_PATH" ] && _ussd_present || return 1
	USSD_AT_PORT="$PORT" USSD_AT_INSTANCE="$USSD_INSTANCE" "$RES/bands.sh" "$@" "for=$USSD_PATH"
}

_ussd_iface_id() {
	local path
	case "$USSD_IF" in ''|*[!A-Za-z0-9_-]*) return 1 ;; esac
	[ "$(uci -q get "$CFG.$USSD_SECTION.network")" = "$USSD_IF" ] || return 1
	path=$(uci -q get "network.$USSD_IF.modem_path")
	[ -z "$path" ] || [ "$path" = "$USSD_PATH" ] || return 1
	iface_recovery_id "$USSD_IF"
}

# at_query: bounded, and it reuses the lock when the caller already holds it
_act() {
	at_query "$1" 'AT+COPS?' 10 2>/dev/null \
		| sed -n 's/^+COPS:[[:space:]]*[0-9]*,[0-9]*,"[^"]*",\([0-9]*\).*/\1/p' | head -1
}

_is_cs() {
	case "$1" in
		''|7|11|13) return 1 ;;
		*) return 0 ;;
	esac
}

_mode_by_label() {
	_ussd_bands getsupportedmodes 2>/dev/null | tr ' ' '\n' | while IFS=: read -r _id _lb; do
		[ "$_lb" = "$1" ] && { echo "$_id"; break; }
	done
}
_mode_3g()   { _mode_by_label 3G ; }
_mode_auto() { _mode_by_label Auto ; }

_wait_reg() {
	_w=0
	while [ "$_w" -lt "$REG_WAIT" ]; do
		if [ "$_w" -lt 6 ]; then _s=1; else _s=3; fi
		sleep "$_s"; _w=$((_w + _s))
		_ussd_present || return 1
		at_lock "$1" 10 2>/dev/null || continue
		_ussd_present || { at_unlock; return 1; }
		_a=$(_act "$1")
		at_unlock 2>/dev/null
		if [ "$2" = 1 ]; then
			_is_cs "$_a" && return 0
		else
			[ -n "$_a" ] && return 0
		fi
	done
	return 1
}

_need3g() {
	_u3_p="${1:-$(uci -q get "$CFG.@5gmodem[0].active_modem")}"
	_u3_s="m_$(echo "$_u3_p" | sed 's/[^A-Za-z0-9]/_/g')"
	_u3_n=$(uci -q get "$CFG.$_u3_s.ussd_3g" 2>/dev/null)
	if [ -z "$_u3_n" ]; then
		. "$RES/quirks.sh" 2>/dev/null
		if command -v ussd_needs_3g_for >/dev/null 2>&1; then
			_u3_n=$(ussd_needs_3g_for \
				"$(uci -q get "$CFG.$_u3_s.model" 2>/dev/null)" \
				"$(uci -q get "$CFG.$_u3_s.vidpid" 2>/dev/null)")
		fi
	fi
	case "$_u3_n" in 1) echo 1 ;; *) echo 0 ;; esac
}

_mm_act() {
	mmcli -m "$1" -K 2>/dev/null | sed -n 's/^modem\.generic\.access-technologies\.value\[[0-9]*\] *: *//p' | tr '\n' ' '
}

_mm_is_cs() {
	case " $1" in *" gsm"*|*" gprs"*|*" edge"*|*" umts"*|*" hsdpa"*|*" hsupa"*|*" hspa"*) return 0 ;; esac
	return 1
}

_mm_restore() {
	local al pr
	al=$(printf '%s' "$MMCM" | sed -n 's/^allowed: *\([^;]*\);.*/\1/p' | sed 's/, */|/g')
	pr=$(printf '%s' "$MMCM" | sed -n 's/.*preferred: *//p')
	if [ -n "$MMSW" ] && [ -n "$al" ] && [ "$("$RES/modemswitch.sh" mmindex "$MMPATH" 2>/dev/null)" = "$MMID" ]; then
		case "$pr" in
			''|none) mmcli -m "$MMID" --set-allowed-modes="$al" ;;
			*) mmcli -m "$MMID" --set-allowed-modes="$al" --set-preferred-mode="$pr" ;;
		esac >/dev/null 2>&1 || logger -t 5gmodem "ussd: failed to restore modem mode"
	fi
	[ -z "$MMIF" ] || ifup "$MMIF" >/dev/null 2>&1
	MMSW=""; MMIF=""
}

_mm_switch_3g() {
	local snapshot iface
	[ -n "$MMPATH" ] && [ "$("$RES/modemswitch.sh" mmindex "$MMPATH" 2>/dev/null)" = "$MMID" ] || return 1
	snapshot=$(mmcli -m "$MMID" -K 2>/dev/null) || return 1
	printf '%s\n' "$snapshot" | grep -q 'supported-modes\.value\[[0-9]*\] *: *allowed: 3g; preferred: none' || return 1
	MMCM=$(printf '%s\n' "$snapshot" | sed -n 's/^modem\.generic\.current-modes *: *//p')
	# Never change modes without a way back.
	printf '%s\n' "$MMCM" | grep -Eq '^allowed: (any|[2-5]g(, *[2-5]g)*); preferred: (none|[2-5]g)$' || return 1
	_st running switching
	iface=$(uci -q get "$CFG.$(secname "$MMPATH").network" 2>/dev/null)
	# Guard the disconnect too. Only bring back an interface we actually stopped.
	trap '_mm_restore' EXIT
	trap 'exit 143' INT TERM HUP
	if mm_iface_up_for "$iface" "$MMPATH" "$snapshot"; then
		MMIF="$iface"
		ifdown "$iface" >/dev/null 2>&1 || return 1
		sleep 1
		[ "$("$RES/modemswitch.sh" mmindex "$MMPATH" 2>/dev/null)" = "$MMID" ] || return 1
	fi
	MMSW=1
	mmcli -m "$MMID" --set-allowed-modes=3g >/dev/null 2>&1
}

_fg_ussd() {
	local raw
	if [ "$1" = cancel ]; then
		LD_LIBRARY_PATH=/opt/telstra/lib "$RES/fg360-mipc" cancel | grep -q '^OK' || return 1
		echo '{"reply":"","actionRequired":false}'
		return
	fi
	case "$2" in ''|*[!0-9*#]*) return 1 ;; esac
	if [ "$1" = send ] && [ "$(_need3g ccci)" = 1 ]; then
		_st running switching
		raw=$(printf '%s\n' "$2" | sh "$RES/fg360-telstra-bands.sh" ussd3g) || {
			case $? in
				31) echo '{"error":"No 3G registration. USSD was not sent."}' ;;
				32) echo '{"error":"Could not restore the previous network mode. Check the modem before retrying."}' ;;
				30) echo '{"error":"Cannot switch to 3G. USSD was not sent."}' ;;
			esac
			return 1
		}
	else
		raw=$(printf '%s\n' "$2" | LD_LIBRARY_PATH=/opt/telstra/lib "$RES/fg360-mipc" ussd) || return 1
	fi
	printf '%s' "$raw" | ucode -e '
		import * as fs from "fs";
		let raw = fs.stdin.read("all");
		let m = match(raw, /(^|[\r\n])[ \t]*\+CUSD:[ \t]*([012])[ \t]*,[ \t]*"([^"]+)"([ \t]*,[ \t]*([0-9]+))?[ \t]*([\r\n]|$)/s);
		if (m) {
			print({reply: "+CUSD: " + m[2] + ", \"" + m[3] + "\"" + (m[5] ? "," + m[5] : ""), actionRequired:m[2]=="1"});
			exit(0);
		}
		let code = match(raw, /(^|[\r\n])[ \t]*\+CUSD:[ \t]*([2345])[ \t]*(,|[\r\n]|$)/);
		if (code) print({error:({
			"2":"USSD session ended by the network.",
			"3":"Another local client responded to the USSD request.",
			"4":"USSD is not supported by the network.",
			"5":"USSD network timeout."
		})[code[2]]});
		exit(1);'
}

_native_ussd() {
	local tag="$1" err_def="$2"
	shift 2
	mkdir -p /tmp/5gmodem
	exec 6>"$LOCK.$tag"
	flock -n 6 || { echo '{"error":"busy"}'; exit 2; }
	_st running sending
	(
		if _ussd_json=$("$@"); then
			_ussd_more=false
			[ "$(jsonfilter -s "$_ussd_json" -e '@.actionRequired')" != true ] || _ussd_more=true
			_ussd_reply=$(jsonfilter -s "$_ussd_json" -e '@.reply')
			_st done "" ',"native":"'"$tag"'","out":"'"$(_b64 "$_ussd_reply")"'","err":"","continue":'"$_ussd_more"
		else
			_ussd_err=$(jsonfilter -s "$_ussd_json" -e '@.error')
			[ -n "$_ussd_err" ] || _ussd_err="$err_def"
			_st done "" ',"native":"'"$tag"'","out":"","err":"'"$(_b64 "$_ussd_err")"'","continue":false'
		fi
	) </dev/null >/dev/null 2>&1 &
	echo '{"status":"running","stage":"sending"}'
	exit 0
}

case "$1" in
send|reply|cancel)
	_ussd_path=$(active_path)
	if [ "$_ussd_path" = ccci ] && fg360_telstra && [ -x "$RES/fg360-mipc" ]; then
		_native_ussd fg360 "No USSD reply from FG360. Check incoming SMS." _fg_ussd "$1" "$2"
	fi
	if [ -n "$_ussd_path" ] && openstick_netdev "/sys/bus/usb/devices/$_ussd_path" >/dev/null; then
		case "$1" in send) _ussd_action=initiate ;; reply) _ussd_action=respond ;; cancel) _ussd_action=cancel ;; esac
		_native_ussd openstick "Modem rejected or did not answer the USSD request" \
			"$RES/openstick.sh" "$_ussd_path" ussd "$_ussd_action" "$2"
	fi
	if [ -r "$RES/mt60-web.sh" ] && [ -r "$RES/mt60-ussd.sh" ] && [ "$_ussd_path" = mt60 ]; then
		. "$RES/mt60-web.sh"
		if mt60_native; then
			. "$RES/mt60-ussd.sh"
			mkdir -p /tmp/5gmodem
			mt60_ussd_dispatch "$@"
			exit $?
		fi
	fi
	if command -v secname >/dev/null 2>&1 && command -v uci >/dev/null 2>&1; then
		_u_sec=$(secname "$_ussd_path")
		_u_at=$(uci -q get "$CFG.$_u_sec.at_port")
		if [ -n "$_ussd_path" ] && [ "$(uci -q get "$CFG.$_u_sec.kind")" = hilink ] && { [ ! -c "$_u_at" ] || hl_web_metrics "$_u_sec"; }; then
			_u_hl=$(uci -q get "$CFG.$_u_sec.hl_api")
			[ -n "$_u_hl" ] || _u_hl=$("$RES/hilink.sh" probe "$_ussd_path" 2>/dev/null | jsonfilter -e '@.classify' 2>/dev/null)
			if [ "$_u_hl" = mm200 ]; then
				[ "$1" = send ] || { echo '{"error":"unsupported"}'; exit 1; }
				_native_ussd mm200 "Modem rejected or did not answer the USSD request" "$RES/hilink.sh" ussd "$2" "$_ussd_path"
			fi
			if [ "$_u_hl" = zte ]; then
				case "$1" in send) _ussd_action=initiate ;; reply) _ussd_action=respond ;; cancel) _ussd_action=cancel ;; esac
				_native_ussd zte "Modem rejected or did not answer the USSD request" \
					"$RES/hilink.sh" zteussd "$_ussd_action" "$2" "$_ussd_path"
			fi
		fi
	fi ;;
esac

case "$1" in
status)
	[ -f "$ST" ] && cat "$ST" || echo '{"status":"idle","stage":""}'
	exit 0 ;;
cancel)
	_p=$(_port)
	if [ -n "$_p" ]; then
		at_lock "$_p" 10 2>/dev/null || { echo '{"error":"port busy"}'; exit 2; }
		at_query "$_p" 'AT+CUSD=2' 8 >/dev/null 2>&1
		at_unlock 2>/dev/null
	fi
	_st idle ""
	exit 0 ;;
send) : ;;
mm)
	case "$2" in ''|*[!0-9]*) echo '{"error":"bad modem"}'; exit 2 ;; esac
	case "$3" in initiate|respond) : ;; *) echo '{"error":"bad mode"}'; exit 2 ;; esac
	case "$4" in ''|*[!0-9*#+]*) echo '{"error":"bad code"}'; exit 2 ;; esac
	command -v mmcli >/dev/null 2>&1 || { echo '{"error":"no mmcli"}'; exit 2; }
	if command -v flock >/dev/null 2>&1; then
		exec 9>"$LOCK" 2>/dev/null || true
		flock -n 9 2>/dev/null || { echo '{"error":"busy"}'; exit 2; }
	fi
	_st running sending
	(
		MMSW=""; MMIF=""; MMCM=""; MMID="$2"; MMPATH=$(active_path)
		if [ "$3" = initiate ] && [ "$(_need3g "$MMPATH")" = 1 ] && ! _mm_is_cs "$(_mm_act "$2")"; then
			if _mm_switch_3g; then
				logger -t 5gmodem "ussd: modem $2 switched to 3G for the request (was: $MMCM)"
				_w=0
				while [ "$_w" -lt "$REG_WAIT" ]; do
					_mm_is_cs "$(_mm_act "$2")" && break
					sleep 2; _w=$((_w + 2))
				done
				_mm_is_cs "$(_mm_act "$2")" || logger -t 5gmodem "ussd: no 3G registration within ${REG_WAIT}s - sending the request as is"
			else
				_mm_restore
				trap - EXIT INT TERM HUP
			fi
			_st running sending
		fi
		_try=0
		while :; do
			OUT=$(mmcli -m "$2" --timeout=40 "--3gpp-ussd-$3=$4" 2>/tmp/5gmodem/ussd.err.$$)
			ERR=$(cat /tmp/5gmodem/ussd.err.$$ 2>/dev/null)
			rm -f /tmp/5gmodem/ussd.err.$$
			[ "$3" = initiate ] && [ "$_try" -lt 2 ] || break
			case "$ERR" in
				*"a session is already active"*|*"Aborted"*|*"terminated by network"*) : ;;
				*) break ;;
			esac
			_try=$((_try + 1))
			logger -t 5gmodem "ussd: retrying request after session error (try $_try)"
			_st running retrying
			mmcli -m "$2" --timeout=8 --3gpp-ussd-cancel >/dev/null 2>&1
			[ "$_try" = 2 ] && mmcli -m "$2" -e >/dev/null 2>&1
			sleep 2
		done
		if [ -n "$MMSW" ]; then
			mmcli -m "$2" --timeout=8 --3gpp-ussd-cancel >/dev/null 2>&1
			_st running restoring
			_mm_restore
			trap - EXIT INT TERM HUP
		fi
		_st done "" ',"out":"'"$(_b64 "$OUT")"'","err":"'"$(_b64 "$ERR")"'"'
	) >/dev/null 2>&1 </dev/null &
	cat "$ST"
	exit 0 ;;
*) echo '{"error":"usage: send <code> | mm <modem> initiate|respond <code> | status | cancel"}'; exit 2 ;;
esac

CODE="$2"
case "$CODE" in
	''|*[!0-9*#+]*) _st idle ""; echo '{"error":"bad code"}'; exit 2 ;;
esac

PORT="${3:-$(_port "$_ussd_path")}"
[ -n "$PORT" ] && [ -c "$PORT" ] || { _st idle ""; echo '{"error":"no port"}'; exit 2; }
USSD_INSTANCE=$(at_attachment_id "$PORT") || { echo '{"error":"no port"}'; exit 2; }
USSD_PATH=${USSD_INSTANCE%%/*}
if [ -z "$3" ] && [ "$(active_path)" != "$_ussd_path" ]; then
	echo '{"error":"modem changed"}'; exit 2
fi

_ussd_busy() { echo '{"error":"busy"}'; exit 2; }
if command -v flock >/dev/null 2>&1; then
	exec 9>"$LOCK" 2>/dev/null || true
	flock -n 9 2>/dev/null || _ussd_busy
else
	if [ -f "$ST" ] && grep -q '"status":"running"' "$ST" 2>/dev/null; then
		_age=$(( $(date +%s) - $(date -r "$ST" +%s 2>/dev/null || echo 0) ))
		[ "$_age" -lt 120 ] && _ussd_busy
	fi
fi

_st running starting
(
	AT_REQUIRE_LOCK=1
	at_lock "$PORT" 15 2>/dev/null || {
		_st done "" ',"out":"","err":"'"$(_b64 'port busy')"'"'
		exit 0
	}
	_ussd_present || { at_unlock; _st done "" ',"out":"","err":"'"$(_b64 'modem changed')"'","continue":false'; exit 0; }
	ACT=$(_act "$PORT")
	at_unlock 2>/dev/null

	SWITCHED=0
	_restore() {
		[ "$SWITCHED" = 1 ] || return 0
		SWITCHED=0
		_ussd_present || return 0
		_tgt="$CUR"
		[ -n "$_tgt" ] || _tgt=$(_mode_auto)
		[ -n "$_tgt" ] || return 0
		_ussd_bands setmodelive "$_tgt" >/dev/null 2>&1
		_wait_reg "$PORT" 0
		if [ "$(_ussd_bands getmode 2>/dev/null)" = "$MODE3G" ]; then
			logger -t 5gmodem "ussd: network mode did not return from 3G, retrying ($_tgt)"
			_ussd_bands setmodelive "$_tgt" >/dev/null 2>&1
			_wait_reg "$PORT" 0
		fi
		if [ -n "$USSD_IF_ID" ] && [ "$(_ussd_iface_id)" = "$USSD_IF_ID" ] && _ussd_present; then
			ifup "$USSD_IF" >/dev/null 2>&1
		fi
	}
	trap '_restore' EXIT
	trap 'exit 143' INT TERM HUP

	NOTE="" MODE3G="" CUR=""
	_reg_for_port "$PORT" || _reg=""
	_MODEL=$(_reg_field model)
	_VIDPID=$(_reg_field vidpid)
	# A deliberately selected secondary port can still send USSD. Only
	# change modes on the confirmed original owner of the active port.
	if [ -n "$USSD_PATH" ] && [ "$USSD_PATH" = "$_ussd_path" ] &&
	   [ "$(_reg_field path)" = "$USSD_PATH" ] && [ "$(_reg_field active)" = true ]; then
		MODE3G=$(_mode_3g)
	else
		NOTE=',"noswitch":"not_active"'
	fi

	if [ -n "$_VIDPID" ] && [ -r "$RES/quirks.sh" ]; then
		. "$RES/quirks.sh" 2>/dev/null
		if command -v ussd_supported_for >/dev/null 2>&1 \
		   && [ "$(ussd_supported_for "$_MODEL" "$_VIDPID")" = "0" ]; then
			MODE3G=""
			NOTE=',"unsupported":1'
			logger -t 5gmodem "ussd: $_MODEL is listed as \"USSD does not work\" - not dropping to 3G"
		fi
	fi

	_try() {
		set -- -d "$PORT"
		# Older builds lack -t. Detect it before sending, never retry a USSD write.
		if sms_tool -h 2>&1 | grep -qE '^[[:space:]]*-t[[:space:]]+<seconds>'; then
			set -- "$@" -t "$((USSD_WAIT - 2))"
		fi
		[ "$(uci -q get "$CFG.sms.ussd")" = "0" ] || set -- "$@" -R
		set -- "$@" -r
		_cd=$(uci -q get "$CFG.sms.coding")
		case "$_cd" in ''|auto) : ;; *) set -- "$@" -c "$_cd" ;; esac

		at_lock "$PORT" 20 2>/dev/null || { OUT=""; ERR="port busy"; return 1; }
		_ussd_present || { at_unlock; OUT=""; ERR="modem changed"; return 1; }
		# Keep the hard deadline even when the tool supports a reply timeout.
		_tr_o=$(mktemp /tmp/5gmodem/ussd.out.XXXXXX 2>/dev/null) || _tr_o=/tmp/5gmodem/ussd.out.$$
		sms_tool "$@" ussd "$CODE" > "$_tr_o" 2>/tmp/5gmodem/ussd.err.$$ </dev/null 7>&- 8>&- 9>&- &
		_tr_p=$!
		_tr_i=0
		while kill -0 "$_tr_p" 2>/dev/null && [ "$_tr_i" -lt "$USSD_WAIT" ]; do
			sleep 1; _tr_i=$((_tr_i + 1))
		done
		if kill -0 "$_tr_p" 2>/dev/null; then
			kill -9 "$_tr_p" 2>/dev/null
			logger -t 5gmodem "ussd: no answer from $PORT within ${USSD_WAIT}s - request abandoned"
		else
			wait "$_tr_p" 2>/dev/null
		fi
		at_unlock 2>/dev/null
		OUT=$(cat "$_tr_o" 2>/dev/null)
		rm -f "$_tr_o"
		ERR=$(cat /tmp/5gmodem/ussd.err.$$ 2>/dev/null)
		rm -f /tmp/5gmodem/ussd.err.$$
		[ -n "$OUT" ]
	}

	NEED3G=0
	if [ -n "$MODE3G" ] && ! _is_cs "$ACT" && [ "$(_need3g "$USSD_PATH")" = 1 ]; then
		NEED3G=1
		CUR=$(_ussd_bands getmode 2>/dev/null)
		[ -n "$CUR" ] || { sleep 3; CUR=$(_ussd_bands getmode 2>/dev/null); }
		# A diagnostic instead of a mode id must never become a write.
		case "$CUR" in *[!A-Za-z0-9_.\|:-]*) CUR="" ;; esac
	fi

	if [ "$NEED3G" = 1 ] && [ "$CUR" != "$MODE3G" ] && _ussd_present; then
		USSD_SECTION=$(secname "$USSD_PATH")
		USSD_IF=$(uci -q get "$CFG.$USSD_SECTION.network")
		USSD_IF_ID=$(_ussd_iface_id)
		_st running switching ',"from":"'"$ACT"'","mode_was":"'"$CUR"'","mode_3g":"'"$MODE3G"'"'
		SWITCHED=1
		_ussd_bands setmodelive "$MODE3G" >/dev/null 2>&1
		if ! _wait_reg "$PORT" 1; then
			NOTE=',"reason":"no_3g"'
			logger -t 5gmodem "ussd: CS registration did not appear within ${REG_WAIT}s - sending the request as is"
		fi
	fi

	_st running sending
	_try || :

	[ "$SWITCHED" = 1 ] && _st running restoring
	_restore
	trap - EXIT INT TERM HUP

	_st done "" ',"out":"'"$(_b64 "$OUT")"'","err":"'"$(_b64 "$ERR")"'"'"$NOTE"
) >/dev/null 2>&1 </dev/null &

cat "$ST"
sleep 1
exit 0
