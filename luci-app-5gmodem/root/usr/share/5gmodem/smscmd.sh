#!/bin/sh

RES=/usr/share/5gmodem
CFG=5gmodem

. "$RES/lib.sh" 2>/dev/null

_cfg() { uci -q get "$CFG.sms.$1" 2>/dev/null; }
_log() { logger -t 5gmodem "sms-commands: $*"; }

CMD_EN=$(_cfg cmd_enabled)
[ "$1" = run ] && [ "$CMD_EN" != 1 ] && exit 0
CMD_WL=$(_cfg cmd_whitelist_only); [ -n "$CMD_WL" ] || CMD_WL=1
CMD_SECRET=$(_cfg cmd_secret)
CMD_MAXAGE=$(_cfg cmd_max_age); case "$CMD_MAXAGE" in ''|*[!0-9]*) CMD_MAXAGE=24 ;; esac

CMD_COOLDOWN=$(_cfg cmd_cooldown); case "$CMD_COOLDOWN" in ''|*[!0-9]*) CMD_COOLDOWN=300 ;; esac

_cool_key() { printf '%s' "$1" | tr 'A-Z' 'a-z' | md5sum | cut -c1-12; }

_cool_ok() {
	[ "$CMD_COOLDOWN" = 0 ] && return 0
	_ck_now=$(date +%s 2>/dev/null); case "$_ck_now" in ''|*[!0-9]*) return 0 ;; esac
	_ck_k=$(_cool_key "$1")
	_ck_f=$(sms_cmd_cool_file "$MPATH")
	[ -f "$_ck_f" ] || return 0
	while read -r _ck_w _ck_t; do
		[ "$_ck_w" = "$_ck_k" ] || continue
		case "$_ck_t" in ''|*[!0-9]*) return 0 ;; esac
		[ "$_ck_now" -lt "$_ck_t" ] && return 0
		[ $((_ck_now - _ck_t)) -lt "$CMD_COOLDOWN" ] && return 1
		return 0
	done < "$_ck_f"
	return 0
}

_cool_mark() {
	[ "$CMD_COOLDOWN" = 0 ] && return 0
	_cm_now=$(date +%s 2>/dev/null); case "$_cm_now" in ''|*[!0-9]*) return 0 ;; esac
	_cm_k=$(_cool_key "$1")
	_cm_f=$(sms_cmd_cool_file "$MPATH")
	mkdir -p "$(dirname "$_cm_f")" 2>/dev/null
	{
		if [ -f "$_cm_f" ]; then
			while read -r _cm_w _cm_t; do
				[ "$_cm_w" = "$_cm_k" ] && continue
				[ -n "$_cm_w" ] && printf '%s %s\n' "$_cm_w" "$_cm_t"
			done < "$_cm_f"
		fi
		printf '%s %s\n' "$_cm_k" "$_cm_now"
	} > "$_cm_f.tmp" 2>/dev/null && mv "$_cm_f.tmp" "$_cm_f" 2>/dev/null
	sync 2>/dev/null
}

_fresh_cmd() {
	[ "$CMD_MAXAGE" = 0 ] && return 0
	_fc_e=$(date -u -D '%Y-%m-%d %H:%M' -d "$1" +%s 2>/dev/null)
	case "$_fc_e" in ''|*[!0-9]*) return 1 ;; esac
	[ $(( $(date -u +%s) - _fc_e )) -lt $((CMD_MAXAGE * 3600)) ]
}
STORE=$(_cfg storage); [ -n "$STORE" ] || STORE=SM

DONE_MAX=300
_dm_al=$(_cfg archive_limit)
case "$_dm_al" in ''|*[!0-9]*) _dm_al=500 ;; esac
[ "${#_dm_al}" -le 4 ] && [ "$_dm_al" -le 2000 ] || _dm_al=2000
DONE_MAX=$((DONE_MAX + _dm_al))
ANS_MAX=600
CMD_WAIT=60

# `run` and `chat` are called synchronously from the sessionwatch loop: a command
# that never exits (ping without -c, logread -f) would stall health checks and
# recovery for good. After CMD_WAIT seconds we stop waiting and leave it running.
_exec_cmd() {
	_ec_o=$(mktemp /tmp/5gmodem-smscmd.XXXXXX 2>/dev/null) || {
		SMS_FROM="$2" SMS_ARGS="$3" SMS_TEXT="$4" sh -c "$1" 2>&1 </dev/null | head -c "$ANS_MAX"
		return 0
	}
	( SMS_FROM="$2" SMS_ARGS="$3" SMS_TEXT="$4" sh -c "$1" 2>&1 </dev/null \
		| head -c "$ANS_MAX" > "$_ec_o" ) >/dev/null 2>&1 7>&- 8>&- 9>&- &
	_ec_p=$!
	_ec_i=0
	while kill -0 "$_ec_p" 2>/dev/null && [ "$_ec_i" -lt "$CMD_WAIT" ]; do
		sleep 1; _ec_i=$((_ec_i + 1))
	done
	if kill -0 "$_ec_p" 2>/dev/null; then
		_log "command still running after ${CMD_WAIT} s, not waiting for it: $(printf '%s' "$1" | head -c 80)"
		cat "$_ec_o" 2>/dev/null
		( while kill -0 "$_ec_p" 2>/dev/null; do sleep 5; done; rm -f "$_ec_o" ) \
			>/dev/null 2>&1 </dev/null 7>&- 8>&- 9>&- &
		return 0
	fi
	wait "$_ec_p" 2>/dev/null
	cat "$_ec_o" 2>/dev/null
	rm -f "$_ec_o"
}

_num10() {
	_n=$(printf '%s' "$1" | tr -cd '0-9')
	_l=${#_n}
	[ "$_l" -gt 10 ] && _n=$(printf '%s' "$_n" | cut -c$((_l - 9))-)
	printf '%s' "$_n"
}

# Two numbers are the same subscriber when their tails match: the national part is 10 digits in
# some countries and 9 in others, and the sender may come with a country code or a trunk prefix
# while the list holds the short form. The compared tail is the shorter number, 10 digits at
# most; numbers under 7 digits (short codes) must match exactly.
_num_same() {
	[ -n "$1" ] && [ -n "$2" ] || return 1
	_ns_n=${#1}
	[ "${#2}" -lt "$_ns_n" ] && _ns_n=${#2}
	[ "$_ns_n" -gt 10 ] && _ns_n=10
	[ "$_ns_n" -ge 7 ] || { [ "$1" = "$2" ]; return; }
	[ "$(printf '%s' "$1" | cut -c$(( ${#1} - _ns_n + 1 ))-)" = "$(printf '%s' "$2" | cut -c$(( ${#2} - _ns_n + 1 ))-)" ]
}

_allowed() {
	[ "$CMD_WL" = "1" ] || return 0
	_a=$(printf '%s' "$1" | tr -cd '0-9')
	[ -n "$_a" ] || return 1
	for _w in $(uci -q get "$CFG.sms.cmd_phone" 2>/dev/null); do
		_num_same "$_a" "$(printf '%s' "$_w" | tr -cd '0-9')" && return 0
	done
	return 1
}

_find_cmd() {
	_fk=$(printf '%s' "$1" | tr 'A-Z' 'a-z')
	[ -n "$_fk" ] || return 1
	for _sec in $(uci -q show "$CFG" 2>/dev/null \
			| sed -n "s/^\($CFG\.[^.]*\)=smscmd\$/\1/p"); do
		_kw=$(uci -q get "$_sec.keyword" | tr 'A-Z' 'a-z')
		[ -n "$_kw" ] && [ "$_kw" = "$_fk" ] && { printf '%s' "$_sec"; return 0; }
	done
	return 1
}

_run_cmd() {
	_rc_ex=$(uci -q get "$1.exec")
	[ -n "$_rc_ex" ] || return 1
	cmd_allowed "$_rc_ex" || return 1
	_rc_ans=$(uci -q get "$1.answer")
	_rc_txt=$(uci -q get "$1.answer_text")
	_rc_dly=$(uci -q get "$1.delay")
	case "$_rc_dly" in ''|*[!0-9]*) _rc_dly=0 ;; esac
	[ "$_rc_dly" -gt 300 ] 2>/dev/null && _rc_dly=300

	_log "from $2: $(uci -q get "$1.keyword") -> $_rc_ex"
	[ "$(printf '%s' "$CMD_SECRET" | tr 'A-Z' 'a-z')" = secret ] && \
		_log "warning: the security code is still the old default \"secret\", the same on every router - change it in the SMS command settings"

	if [ "$_rc_dly" -gt 0 ]; then
		[ "$_rc_ans" = "1" ] && _answer "$2" "${_rc_txt:-OK}"
		(
			exec >/dev/null 2>&1 </dev/null
			sleep "$_rc_dly"
			SMS_FROM="$2" SMS_ARGS="$3" SMS_TEXT="$4" sh -c "$_rc_ex"
		) &
		return 0
	fi

	_rc_out=$(_exec_cmd "$_rc_ex" "$2" "$3" "$4")
	if [ "$_rc_ans" = "1" ]; then
		_rc_body="$_rc_txt"
		[ -n "$_rc_out" ] && _rc_body="${_rc_body:+$_rc_body
}$_rc_out"
		_answer "$2" "${_rc_body:-OK}"
	fi
	return 0
}

_answer() {
	[ -n "$1" ] || return 0
	case "$(_num10 "$1")" in '') return 0 ;; esac
	SMS_MODEM="$MPATH" "$RES/smsbridge.sh" send "$1" "$2" "$MPORT" >/dev/null 2>&1
}

_o_nltrim() {
	eval "_ont_v=\$$1"
	while :; do
		case "$_ont_v" in
			*"
") _ont_v=${_ont_v%?} ;;
			*) break ;;
		esac
	done
	eval "$1=\$_ont_v"
}

# This is only a shortcut. The persistent, per-SIM done list is authoritative.
_cmd_signature() {
	local done
	[ -f "$_o_df" ] || return 1
	done=$(sha256sum "$_o_df" 2>/dev/null) || return 1
	printf '%s\0' v1 "$MPATH" "$STORE" "$MPORT" "$done" "$_o_msgs" | sha256sum | cut -d ' ' -f1
}

_one() {
	local _o_sf _o_sig _o_saved _o_tmp
	MPATH="$1"
	_o_sec="m_$(printf '%s' "$MPATH" | sed 's/[^A-Za-z0-9]/_/g')"
	_o_act=$(uci -q get "$CFG.@5gmodem[0].active_modem")
	if [ "$MPATH" = "$_o_act" ]; then
		MPORT=$(_cfg readport)
	else
		MPORT=$(uci -q get "$CFG.$_o_sec.at_port")
	fi

	_o_df=$(sms_cmd_done_file "$MPATH")
	# SMS_BG: skip the round instead of reading past a held port lock
	_o_msgs=$(SMS_BG=1 SMS_MODEM="$MPATH" "$RES/smsbridge.sh" recv "$STORE" "$MPORT" 2>/dev/null)
	[ -n "$_o_msgs" ] || return 0
	[ "$_o_df" = "$(sms_cmd_done_file "$MPATH")" ] || return 0
	_o_sf="/tmp/5gmodem/smscmd_$_o_sec"
	_o_sig=$(_cmd_signature)
	if [ "${#_o_sig}" = 64 ] && [ -f "$_o_sf" ] && IFS= read -r _o_saved < "$_o_sf" &&
	   [ "$_o_saved" = "$_o_sig" ]; then return 0; fi
	_o_idx=$(printf '%s' "$_o_msgs" | jsonfilter -e '@.msg[*].index' 2>/dev/null)
	[ -n "$_o_idx" ] || return 0

	_o_first=0
	[ -f "$_o_df" ] || _o_first=1
	mkdir -p "$(dirname "$_o_df")" 2>/dev/null

	_o_ids=""
	for _o_i in $_o_idx; do
		case "$_o_i" in ''|*[!0-9]*) continue ;; esac
		_o_s=""; _o_t=""; _o_c=""; _o_p=""; _o_n=""; _o_r=""; _o_k=""
		eval "$(printf '%s' "$_o_msgs" | jsonfilter -e "_o_s=@.msg[@.index=$_o_i].sender" \
			-e "_o_t=@.msg[@.index=$_o_i].timestamp" -e "_o_c=@.msg[@.index=$_o_i].content" \
			-e "_o_p=@.msg[@.index=$_o_i].part" -e "_o_n=@.msg[@.index=$_o_i].total" \
			-e "_o_r=@.msg[@.index=$_o_i].reference" \
			-e "_o_k=@.keys[@.index=$_o_i].key" 2>/dev/null)"
		[ -n "$_o_s$_o_t$_o_c" ] || return 0
		_o_nltrim _o_s; _o_nltrim _o_t; _o_nltrim _o_c
		# Group parts by UDH reference, like the bridge: two separate SMS from one
		# sender in the same minute used to be glued into one text, so neither
		# "reboot" matched a keyword and both were marked done unexecuted.
		# The bridge's group key (keys[]) also splits a reused 8-bit reference
		# (time window, taken part number), see _kb_build in smsbridge.sh.
		_o_g="i$_o_i"
		case "$_o_p" in ''|*[!0-9]*) ;; *)
			case "$_o_n" in ''|*[!0-9]*) ;; *)
				if [ "$_o_n" -gt 1 ] && [ "$_o_n" -le 255 ]; then
					if [ -n "$_o_k" ]; then _o_g="k|$_o_k"; else _o_g="$_o_s|$_o_r|$_o_n"; fi
				fi ;;
			esac ;;
		esac
		eval "_o_S$_o_i=\$_o_s; _o_T$_o_i=\$_o_t; _o_C$_o_i=\$_o_c; _o_P$_o_i=\$_o_p; _o_N$_o_i=\$_o_n; _o_G$_o_i=\$_o_g"
		_o_key=$(sms_cmd_key "$_o_s" "$_o_t" "$_o_c")
		[ -n "$_o_key" ] || return 1
		eval "_o_K$_o_i=\$_o_key"
		_o_ids="$_o_ids $_o_i"
	done
	_o_idx="$_o_ids"

	_o_seen_keys=""
	for _o_i in $_o_idx; do
		eval "_o_s=\$_o_S$_o_i; _o_t=\$_o_T$_o_i; _o_grp=\$_o_G$_o_i"
		case "
$_o_seen_keys
" in *"
$_o_grp
"*) continue ;; esac
		_o_seen_keys="$_o_seen_keys
$_o_grp"

		eval "_o_c1=\$_o_C$_o_i; _o_key=\$_o_K$_o_i"
		grep -qxF "$_o_key" "$_o_df" 2>/dev/null && continue

		_o_text=""; _o_keys=""
		case "$_o_grp" in
			i*)
				_o_text="$_o_c1"
				_o_keys=" $_o_key" ;;
			*)
				eval "_o_tot=\$_o_N$_o_i"
				_o_q=1
				while [ "$_o_q" -le "$_o_tot" ]; do
					_o_pick=""
					for _o_j in $_o_idx; do
						eval "_o_jg=\$_o_G$_o_j; _o_jp=\$_o_P$_o_j"
						[ "$_o_jg" = "$_o_grp" ] && [ "$_o_jp" = "$_o_q" ] && _o_pick="$_o_j"
					done
					[ -n "$_o_pick" ] && eval "_o_text=\$_o_text\$_o_C$_o_pick"
					_o_q=$((_o_q + 1))
				done
				for _o_j in $_o_idx; do
					eval "_o_jg=\$_o_G$_o_j"
					[ "$_o_jg" = "$_o_grp" ] || continue
					eval "_o_keys=\"\$_o_keys \$_o_K$_o_j\""
				done ;;
		esac

		_o_k1=${_o_keys# }; _o_k1=${_o_k1%% *}
		[ -n "$_o_k1" ] && grep -qxF "$_o_k1" "$_o_df" 2>/dev/null && continue

		# see docs/subsystems/notifications.md#mark-before-execute
		for _o_k in $_o_keys; do
			[ -n "$_o_k" ] || continue
			[ "$_o_k" = "$_o_k1" ] && continue
			grep -qxF "$_o_k" "$_o_df" 2>/dev/null || echo "$_o_k" >> "$_o_df" || return 1
		done
		[ -n "$_o_k1" ] && echo "$_o_k1" >> "$_o_df" || return 1
		sync 2>/dev/null

		if [ "$_o_first" = 0 ] && ! _fresh_cmd "$_o_t"; then
			_log "skipped: message from $_o_s is older than ${CMD_MAXAGE} h (${_o_t}), old commands are not run"
		elif [ "$_o_first" = 0 ]; then
			_o_body="$_o_text"
			if [ -n "$CMD_SECRET" ]; then
				_o_w1=$(printf '%s' "$_o_body" | awk '{print $1; exit}')
				if [ "$(printf '%s' "$_o_w1" | tr 'A-Z' 'a-z')" \
				   = "$(printf '%s' "$CMD_SECRET" | tr 'A-Z' 'a-z')" ]; then
					_o_body=$(printf '%s' "$_o_body" | awk '{ $1=""; sub(/^[ \t]+/,""); print; exit }')
				else
					_o_body=""
				fi
			fi
			_o_word=$(printf '%s' "$_o_body" | awk '{print $1; exit}')
			_o_rest=$(printf '%s' "$_o_body" | awk '{ $1=""; sub(/^[ \t]+/,""); print; exit }')
			if _o_cs=$(_find_cmd "$_o_word"); then
				if ! _allowed "$_o_s"; then
					_log "rejected: number $_o_s is not whitelisted"
				elif ! _cool_ok "$_o_word"; then
					_log "skipped: \"$_o_word\" ran less than ${CMD_COOLDOWN} s ago (duplicate message)"
				else
					_cool_mark "$_o_word"
					_run_cmd "$_o_cs" "$_o_s" "$_o_rest" "$_o_text" 7>&-
				fi
			fi
		fi
	done

	if [ "$(wc -l 2>/dev/null < "$_o_df" || echo 0)" -gt "$DONE_MAX" ]; then
		# A long-lived message may still be in the inbox after many newer
		# messages were deleted. Never evict its mark while it is visible.
		for _o_i in $_o_idx; do eval "echo \$_o_K$_o_i"; done |
			awk -v limit="$DONE_MAX" 'NR==FNR { live[$0]=1; next }
				{ keys[++n]=$0 }
				END {
					drop=n-limit
					for (i=1; i<=n; i++) {
						if (drop>0 && !(keys[i] in live)) { drop--; continue }
						print keys[i]
					}
				}' - "$_o_df" > "$_o_df.tmp" && mv "$_o_df.tmp" "$_o_df"
	fi
	[ "$_o_first" = 1 ] && _log "first time seeing this SIM (modem $MPATH): its messages marked as handled, no commands run"
	_o_sig=$(_cmd_signature)
	if [ "${#_o_sig}" = 64 ] && _o_tmp=$(mktemp "$_o_sf.XXXXXX" 2>/dev/null); then
		printf '%s\n' "$_o_sig" > "$_o_tmp" && mv -f "$_o_tmp" "$_o_sf" || rm -f "$_o_tmp"
	fi
	return 0
}

_HS_LIST=""
_has_sms() {
	[ "$(uci -q get "$CFG.m_$(printf '%s' "$1" | sed 's/[^A-Za-z0-9]/_/g').kind")" = "hilink" ] && return 0
	[ -n "$_HS_LIST" ] || _HS_LIST=$("$RES/listmodems.sh" 2>/dev/null)
	printf '%s' "$_HS_LIST" \
		| jsonfilter -e "@[@.path=\"$1\"].tty[0]" -e "@[@.path=\"$1\"].wdm[0]" 2>/dev/null \
		| grep -q .
}

case "$1" in
run)
	[ "$CMD_EN" = "1" ] || exit 0
	# Never overlap the read/check/mark cycle, even during a service restart.
	umask 077
	mkdir -p /tmp/5gmodem || exit 1
	if command -v flock >/dev/null 2>&1; then
		exec 7>/tmp/5gmodem/smscmd.lock
		flock -n 7 || exit 0
	else
		mkdir /tmp/5gmodem/smscmd.busy 2>/dev/null || exit 0
		trap 'rmdir /tmp/5gmodem/smscmd.busy' EXIT
	fi
	_paths=$("$RES/registry.sh" paths 2>/dev/null)
	[ -n "$_paths" ] || _paths=$(uci -q get "$CFG.@5gmodem[0].active_modem")
	for _p in $_paths; do
		_has_sms "$_p" || continue
		if [ "$(uci -q get "$CFG.m_$(printf '%s' "$_p" | sed 's/[^A-Za-z0-9]/_/g').kind")" != "hilink" ] \
		   && bg_at_off "$_p"; then
			continue
		fi
		_one "$_p"
	done
	;;
chat)
	[ "$CMD_EN" = "1" ] || { echo '{"error":"disabled"}'; exit 1; }
	_ct=$(printf '%s' "$2" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')
	[ -n "$_ct" ] || { echo '{"error":"empty"}'; exit 2; }
	if [ -n "$CMD_SECRET" ]; then
		_cw1=$(printf '%s' "$_ct" | awk '{print $1; exit}')
		if [ "$(printf '%s' "$_cw1" | tr 'A-Z' 'a-z')" \
		   = "$(printf '%s' "$CMD_SECRET" | tr 'A-Z' 'a-z')" ]; then
			_ct=$(printf '%s' "$_ct" | awk '{ $1=""; sub(/^[ \t]+/,""); print; exit }')
		else
			echo '{"error":"secret"}'; exit 1
		fi
	fi
	_cword=$(printf '%s' "$_ct" | awk '{print $1; exit}')
	_crest=$(printf '%s' "$_ct" | awk '{ $1=""; sub(/^[ \t]+/,""); print; exit }')
	_ccs=$(_find_cmd "$_cword") || { echo '{"error":"no such command"}'; exit 1; }
	_cex=$(uci -q get "$_ccs.exec")
	[ -n "$_cex" ] || { echo '{"error":"no such command"}'; exit 1; }
	cmd_allowed "$_cex" || { echo '{"error":"command refused by policy"}'; exit 1; }
	_ctxt=$(uci -q get "$_ccs.answer_text")
	_cdly=$(uci -q get "$_ccs.delay")
	case "$_cdly" in ''|*[!0-9]*) _cdly=0 ;; esac
	[ "$_cdly" -gt 300 ] 2>/dev/null && _cdly=300
	_log "from chat: $_cword -> $_cex"
	_cjson() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr '\000-\037' ' '; }
	if [ "$_cdly" -gt 0 ]; then
		(
			exec >/dev/null 2>&1 </dev/null
			sleep "$_cdly"
			SMS_FROM="telegram" SMS_ARGS="$_crest" SMS_TEXT="$_ct" sh -c "$_cex"
		) &
		printf '{"result":"ok","output":"%s"}\n' \
			"$(_cjson "${_ctxt:-OK} (через ${_cdly} c)")"
	else
		_cout=$(_exec_cmd "$_cex" telegram "$_crest" "$_ct")
		printf '{"result":"ok","output":"%s"}\n' \
			"$(_cjson "${_ctxt:+$_ctxt }${_cout}")"
	fi
	;;
list)
	uci -q show "$CFG" 2>/dev/null | sed -n "s/^$CFG\.[^.]*\.keyword='\(.*\)'\$/\1/p"
	;;
test)
	[ -n "$2" ] || { echo '{"error":"no keyword"}'; exit 2; }
	MPATH=$(uci -q get "$CFG.@5gmodem[0].active_modem")
	MPORT=$(_cfg readport)
	if _cs=$(_find_cmd "$2"); then
		_tex=$(uci -q get "$_cs.exec")
		cmd_allowed "$_tex" || { echo '{"error":"command refused by policy"}'; exit 1; }
		_out=$(SMS_FROM="test" SMS_ARGS="$3" SMS_TEXT="$2 $3" \
			sh -c "$_tex" 2>&1 | head -c "$ANS_MAX")
		printf '{"result":"ok","output":"%s"}\n' \
			"$(printf '%s' "$_out" | sed 's/\\/\\\\/g; s/"/\\"/g' | tr '\000-\037' ' ')"
	else
		echo '{"error":"no such command"}'
		exit 1
	fi
	;;
*)
	echo "usage: $0 run | chat <text> | list | test <keyword> [args]" >&2
	exit 2 ;;
esac
exit 0
