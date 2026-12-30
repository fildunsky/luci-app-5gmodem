#!/bin/sh
RES=/usr/share/5gmodem
CFG=5gmodem
CACHE_DIR=/tmp/5gmodem
WEB_AUTH_DIR=/etc/5gmodem-private/panel
UA="5gmodem"
. "$RES/lib.sh"

_hl_path() { [ -n "$1" ] && echo "$1" || uci -q get "$CFG.@5gmodem[0].active_modem"; }

_netdev_for() {
	_p=$(_hl_path "$1")
	[ -n "$_p" ] || return 1
	_s="m_$(echo "$_p" | sed 's/[^A-Za-z0-9]/_/g')"
	_d=$(uci -q get "$CFG.$_s.netdev")
	[ -n "$_d" ] && { echo "$_d"; return 0; }
	"$RES/listmodems.sh" 2>/dev/null | jsonfilter -e "@[@.path=\"$_p\"].net[0]" 2>/dev/null
}

_srcip_for() {
	_dev=$(_netdev_for "$1") || return 1
	_net="${2%.*}."
	ip -4 addr show dev "$_dev" 2>/dev/null \
		| sed -n 's|.*inet \([0-9.]*\)/.*|\1|p' \
		| grep "^$_net" | head -1
}

_addr_for() {
	[ "$1" = ccci ] && { echo local; return 0; }
	_dev=$(_netdev_for "$1") || return 1
	[ -n "$_dev" ] || return 1
	_gw=$(ip route show dev "$_dev" 2>/dev/null \
		| sed -n 's/^default via \([0-9.]*\).*/\1/p' | head -1)
	if [ -z "$_gw" ]; then
		_ip=$(ip -4 addr show dev "$_dev" 2>/dev/null \
			| sed -n 's|.*inet \([0-9.]*\)/.*|\1|p' | head -1)
		[ -n "$_ip" ] && _gw="${_ip%.*}.1"
	fi
	[ -n "$_gw" ] || return 1
	echo "$_gw"
}

_sess_file() { echo "$CACHE_DIR/hilink_$(printf '%s_%s' "$1" "$2" | tr -c 'A-Za-z0-9' '_')"; }

# Session files of ZTE/Tenda/ASR sticks: address plus modem path, like _sess_file. Two sticks on the same
# default address (192.168.0.1) behind different interfaces no longer share one login. An empty path is the
# active modem's, as everywhere here, so callers with and without a path share the same file.
_sk() { _skp=$(_hl_path "$2"); printf '%s%s' "$1" "${_skp:+_$_skp}" | tr -c 'A-Za-z0-9' '_'; }

# Address, netdev and source address of one modem. metrics_json and hl_ussd resolve them once in their own shell
# (_HC_K marks for which path); api_get then skips three uci reads and two ip calls per request.
_hl_ctx() {
	[ "$_HC_K" = "p:$1" ] && return 0
	_HC_K=""
	_HC_A=$(_addr_for "$1") || return 1
	_HC_D=$(_netdev_for "$1") || return 1
	_HC_S=$(_srcip_for "$1" "$_HC_A"); [ -n "$_HC_S" ] || _HC_S="$_HC_D"
	_HC_K="p:$1"
}

# Source address for a request to $1 (modem address) on behalf of modem $2. Without $2 it is the active modem's,
# as before; with $2 a second web-API modem is no longer queried through the active one's interface.
_hl_src() {
	if [ -n "$2" ] && [ "$_HC_K" = "p:$2" ] && [ "$_HC_A" = "$1" ]; then
		[ "$_HC_S" = "$_HC_D" ] || printf '%s' "$_HC_S"
		return 0
	fi
	_srcip_for "$2" "$1"
}

# Bind Huawei requests to the USB device. A source IP alone can still
# route to another interface with the same gateway (e.g. Wi-Fi STA).
_sess_new() {
	_a="$1"; _d="$2"
	_old_sid=$(cut -f1 "$(_sess_file "$_a" "$3")" 2>/dev/null)
	_r=$(curl -s --noproxy '*' --max-time 6 --interface "if!$_d" -A "$UA" \
		-H "Cookie: $_old_sid" "http://$_a/api/webserver/SesTokInfo" 2>/dev/null)
	_sid=$(echo "$_r" | sed -n 's|.*<SesInfo>\(.*\)</SesInfo>.*|\1|p')
	_tok=$(echo "$_r" | sed -n 's|.*<TokInfo>\(.*\)</TokInfo>.*|\1|p')
	[ -n "$_sid" ] && [ -n "$_tok" ] || return 1
	(umask 077; printf '%s\t%s\n' "$_sid" "$_tok" > "$(_sess_file "$_a" "$3")")
	chmod 600 "$(_sess_file "$_a" "$3")"
	printf '%s\t%s\n' "$_sid" "$_tok"
}

_sess_get() {
	_f=$(_sess_file "$1" "$3")
	if [ -s "$_f" ] && [ -z "$(find "$_f" -mmin +1 2>/dev/null)" ]; then
		cat "$_f"
		return 0
	fi
	_sess_new "$1" "$2" "$3" "$4"
}

api_get() {
	_ep="$1"
	_hl_ctx "$2" || return 1
	_a="$_HC_A"; _d="$_HC_D"; _src="$_HC_S"
	_s=$(_sess_get "$_a" "$_d" "$2" "$_src") || return 1
	_sid=$(printf '%s' "$_s" | cut -f1); _tok=$(printf '%s' "$_s" | cut -f2)
	_out=$(curl -s --noproxy '*' --max-time 6 --interface "if!$_d" -A "$UA" \
		-H "Cookie: $_sid" -H "__RequestVerificationToken: $_tok" \
		"http://$_a$_ep" 2>/dev/null)
	_rc=$?
	# An empty body is a stale session on some firmwares, but not when nothing answered at all (7: no connection,
	# 28: timeout): a second session request and retry would only add up to 12 s on a hung or rebooting stick.
	case "$_rc:$_out" in 7:|28:) return 1 ;; esac
	case "$_out" in
		''|*'<code>125002</code>'*|*'<code>125003</code>'*|*'<code>125001</code>'*)
			_s=$(_sess_new "$_a" "$_d" "$2" "$_src") || return 1
			_sid=$(printf '%s' "$_s" | cut -f1); _tok=$(printf '%s' "$_s" | cut -f2)
			_out=$(curl -s --noproxy '*' --max-time 6 --interface "if!$_d" -A "$UA" \
				-H "Cookie: $_sid" -H "__RequestVerificationToken: $_tok" \
				"http://$_a$_ep" 2>/dev/null)
			;;
	esac
	printf '%s' "$_out"
}

_hl_post_once() (
	umask 077
	_a="$1"; _d="$2"; _p="$3"; _ep="$4"; _body="$5"
	_s=$(cat "$(_sess_file "$_a" "$_p")") || return 1
	_sid=$(printf '%s' "$_s" | cut -f1); _tok=$(printf '%s' "$_s" | cut -f2)
	_hdr=$(mktemp "$CACHE_DIR/hlheaders.XXXXXX") || return 1
	trap 'rm -f "$_hdr"' EXIT
	_out=$(curl -s --noproxy '*' --max-time 10 --interface "if!$_d" -A "$UA" \
		-D "$_hdr" -H "Cookie: $_sid" -H "__RequestVerificationToken: $_tok" \
		-H "X-Requested-With: XMLHttpRequest" -H "Referer: http://$_a/html/smsinbox.html" \
		-H "Content-Type: text/xml; charset=UTF-8" \
		--data "<?xml version=\"1.0\" encoding=\"UTF-8\"?><request>$_body</request>" \
		"http://$_a$_ep" 2>/dev/null)
	_rc=$?
	_new_sid=$(tr -d '\r' < "$_hdr" | sed -n 's/^[Ss]et-[Cc]ookie: *\(SessionID=[^; ]*\).*/\1/p' | tail -1)
	_new_tok=$(tr -d '\r' < "$_hdr" | awk -F ': *' 'tolower($1) ~ /^__requestverificationtoken(two|one)?$/ {v=$2} END {print v}')
	[ -n "$_new_sid" ] && _sid="$_new_sid"
	[ -n "$_new_tok" ] && _tok="$_new_tok"
	printf '%s\t%s\n' "$_sid" "$_tok" > "$(_sess_file "$_a" "$_p")"
	printf '%s' "$_out"
	return "$_rc"
)

_hl_login() (
	if [ -n "${WEB_AUTH_DIR:-}" ] && [ -z "${_WEB_HELD:-}" ]; then
		_web_login_once "$3" _hl_login "$@"; return $?
	fi
	_a="$1"; _d="$2"; _p="$3"
	_fail="$(_sess_file "$_a" "$_p").fail"
	if [ -s "$_fail" ] && [ -z "$(find "$_fail" -mmin +15 2>/dev/null)" ]; then
		cat "$_fail"; return 1
	fi
	_s=$(cat "$(_sess_file "$_a" "$_p")") || return 1
	_sid=$(printf '%s' "$_s" | cut -f1); _tok=$(printf '%s' "$_s" | cut -f2)
	_state=$(curl -s --noproxy '*' --max-time 6 --interface "if!$_d" -A "$UA" \
		-H "Cookie: $_sid" -H "__RequestVerificationToken: $_tok" \
		"http://$_a/api/user/state-login" 2>/dev/null)
	_type=$(printf '%s' "$_state" | xval password_type)
	_user=$(_web_user "$_p"); _pass=$(_web_pass "$_p")
	case "$_type" in
		4)
			command -v sha256sum >/dev/null 2>&1 || { echo '<error><code>sha256_missing</code></error>'; return 1; }
			_hash=$(_b64 "$(printf '%s' "$_pass" | sha256sum | cut -d ' ' -f1 | tr -d '\n')")
			_enc=$(_b64 "$(printf '%s' "$_user$_hash$_tok" | sha256sum | cut -d ' ' -f1 | tr -d '\n')") ;;
		''|0|3) _type=3; _enc=$(_b64 "$_pass") ;;
		*) echo '<error><code>unsupported_login_type</code></error>'; return 1 ;;
	esac
	_r=$(_hl_post_once "$_a" "$_d" "$_p" /api/user/login \
		"<Username>$(_xesc "$_user")</Username><Password>$_enc</Password><password_type>$_type</password_type>")
	if [ "$(printf '%s' "$_r" | xval response)" = OK ]; then
		rm -f "$_fail"
		return 0
	fi
	[ -n "$_r" ] || _r='<error><code>login_no_response</code></error>'
	(umask 077; printf '%s' "$_r" > "$_fail")
	case "$(printf '%s' "$_r" | xval code)" in 108*) _web_rejected ;; esac
	logger -t 5gmodem "hilink(huawei): login failed; check the modem web password"
	printf '%s' "$_r"
	return 1
)

api_post() (
	_ep="$1"; _body="$2"; _p="$3"
	_a=$(_addr_for "$_p") || return 1
	_d=$(_netdev_for "$_p") || return 1
	_lock="$(_sess_file "$_a" "$_p").post.lock"
	exec 7>"$_lock" || return 1
	# Only this path returns 75, before sending any HTTP request.
	# Short contention on an inbox read need not discard previous pages.
	_wait=0
	until flock -n 7; do
		if [ "$_ep" = /api/sms/sms-list ] && [ "$_wait" -lt 2 ]; then
			_wait=$((_wait + 1))
			sleep 1
			continue
		fi
		echo '<error><code>busy</code></error>'
		return 75
	done
	_s=$(_sess_new "$_a" "$_d" "$_p") || return 1
	_out=$(_hl_post_once "$_a" "$_d" "$_p" "$_ep" "$_body")
	case "$(printf '%s' "$_out" | xval code)" in
		125001|125002|125003)
			_s=$(_sess_new "$_a" "$_d" "$_p") || return 1
			_out=$(_hl_post_once "$_a" "$_d" "$_p" "$_ep" "$_body") ;;
	esac
	if [ "$(printf '%s' "$_out" | xval code)" = 100003 ]; then
		if _login=$(_hl_login "$_a" "$_d" "$_p"); then
			_out=$(_hl_post_once "$_a" "$_d" "$_p" "$_ep" "$_body")
		else
			_out="$_login"
		fi
	fi
	printf '%s' "$_out"
)

xval() {
	tr -d '\r' | sed 's|<|\
<|g' | sed -n "s|^<$1>\(.*\)\$|\1|p" | head -1
}

jsafe() { printf '%s' "$1" | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g'; }

_xesc() { printf '%s' "$1" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g'; }

hl_getroaming() {
	_gr=$(api_get /api/dialup/connection "$1" 2>/dev/null | xval RoamAutoConnectEnable)
	case "$_gr" in 1) echo 1 ;; *) echo 0 ;; esac
}

hl_setroaming() {
	case "$2" in 0|1) : ;; *) echo '{"error":"value must be 0 or 1"}'; return 0 ;; esac
	_sr_cur=$(api_get /api/dialup/connection "$1" 2>/dev/null)
	_sr_idle=$(printf '%s' "$_sr_cur" | xval MaxIdelTime);   [ -n "$_sr_idle" ] || _sr_idle=0
	_sr_cm=$(printf '%s' "$_sr_cur"   | xval ConnectMode);   [ -n "$_sr_cm" ]   || _sr_cm=0
	_sr_mtu=$(printf '%s' "$_sr_cur"  | xval MTU);           [ -n "$_sr_mtu" ]  || _sr_mtu=1500
	_sr_ads=$(printf '%s' "$_sr_cur"  | xval auto_dial_switch); [ -n "$_sr_ads" ] || _sr_ads=1
	_sr_pao=$(printf '%s' "$_sr_cur"  | xval pdp_always_on);    [ -n "$_sr_pao" ] || _sr_pao=1
	_sr_r=$(api_post /api/dialup/connection \
		"<RoamAutoConnectEnable>$2</RoamAutoConnectEnable><MaxIdelTime>$_sr_idle</MaxIdelTime><ConnectMode>$_sr_cm</ConnectMode><MTU>$_sr_mtu</MTU><auto_dial_switch>$_sr_ads</auto_dial_switch><pdp_always_on>$_sr_pao</pdp_always_on>" \
		"$1")
	case "$_sr_r" in
		*'<response>OK</response>'*) printf '{"success":true,"allow_roaming":"%s"}\n' "$2" ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_sr_r" | xval code)" ;;
	esac
}

nettype_name() {
	case "$1" in
		0)  echo "-" ;;
		1)  echo "GSM" ;;
		2)  echo "GPRS" ;;
		3)  echo "EDGE" ;;
		4)  echo "WCDMA" ;;
		5)  echo "HSDPA" ;;
		6)  echo "HSUPA" ;;
		7)  echo "HSPA" ;;
		9)  echo "HSPA+" ;;
		19) echo "LTE" ;;
		41) echo "UMTS" ;;
		44) echo "HSPA" ;;
		45) echo "HSPA+" ;;
		46) echo "LTE-A" ;;
		101) echo "5G NSA" ;;
		102) echo "5G SA" ;;
		*)  echo "$1" ;;
	esac
}

_human() {
	_b="$1"
	case "$_b" in ''|*[!0-9]*) echo "-"; return ;; esac
	if   [ "$_b" -ge 1073741824 ]; then
		printf '%d.%d GiB\n' $(( _b / 1073741824 )) $(( _b % 1073741824 * 10 / 1073741824 ))
	elif [ "$_b" -ge 1048576 ]; then
		printf '%d.%d MiB\n' $(( _b / 1048576 )) $(( _b % 1048576 * 10 / 1048576 ))
	elif [ "$_b" -ge 1024 ]; then
		printf '%d.%d KiB\n' $(( _b / 1024 )) $(( _b % 1024 * 10 / 1024 ))
	else
		printf '%d B\n' "$_b"
	fi
}

conn_up() { [ "$1" = "901" ]; }

_web_opt() {
	local section="$CFG.m_$(_hl_path "$1" | sed 's/[^A-Za-z0-9]/_/g')" value
	if [ "$2" = web_pass ] && [ "$(uci -q get "$section.web_pass_empty")" = 1 ]; then
		return 0
	fi
	value=$(uci -q get "$section.$2") || value=''
	printf '%s' "${value:-admin}"
}

_web_user() { _web_opt "$1" web_user; }
_web_pass() { _web_opt "$1" web_pass; }

_web_set() {
	local section="$CFG.m_$(_hl_path "$1" | sed 's/[^A-Za-z0-9]/_/g')"
	[ "$(uci -q get "$section.web_pass_empty")" = 1 ] || uci -q get "$section.web_pass" >/dev/null
}

# OpenWrt background polling and the inbox may request login concurrently.
# Remember only an explicit refusal of the default, never a password or a
# transport failure. Manual Linux sign-in is serialized by the USB adapter.
_web_login_once() (
	umask 077
	_WEB_HELD="m_$(printf '%s' "$(_hl_path "$1")" | tr -c 'a-zA-Z0-9' '_')"
	[ "$_WEB_HELD" != m_ ] || return 1
	shift
	_web_lock="$CACHE_DIR/panel_$_WEB_HELD.busy"
	if ! mkdir "$_web_lock" 2>/dev/null; then
		[ -n "$(find "$_web_lock" -mmin +2 2>/dev/null)" ] || return 1
		rmdir "$_web_lock" 2>/dev/null && mkdir "$_web_lock" 2>/dev/null || return 1
	fi
	trap 'rmdir "$_web_lock" 2>/dev/null' EXIT
	[ ! -f "$WEB_AUTH_DIR/$_WEB_HELD.rejected" ] || return 1
	# A model with an individual password must wait for the user even if
	# an SMS request reaches the panel before the Modem page is opened.
	_web_id=$(uci -q get "$CFG.$_WEB_HELD.vidpid") || _web_id=''
	if [ -n "$_web_id" ] && command -v profile_get >/dev/null 2>&1; then
		_web_model=$(uci -q get "$CFG.$_WEB_HELD.model") || _web_model=''
		if [ "$(profile_get "$_web_id" web_login "$_web_model")" = manual ]; then
			[ "$(uci -q get "$CFG.$_WEB_HELD.web_pass_empty")" = 1 ] ||
				[ -n "$(uci -q get "$CFG.$_WEB_HELD.web_pass")" ] || return 1
		fi
	fi
	"$@"
)

_web_rejected() {
	[ -n "${_WEB_HELD:-}" ] && [ -n "${WEB_AUTH_DIR:-}" ] || return 0
	[ "$(uci -q get "$CFG.$_WEB_HELD.web_pass_empty")" != 1 ] || return 0
	[ -z "$(uci -q get "$CFG.$_WEB_HELD.web_pass")" ] || return 0
	(umask 077; mkdir -p "$WEB_AUTH_DIR" && : > "$WEB_AUTH_DIR/$_WEB_HELD.rejected")
}

_zte_pass() { _web_pass "$1"; }

_zte_b64() {
	if command -v base64 >/dev/null 2>&1; then
		printf '%s' "$1" | base64 | tr -d '\n'
		return
	fi
	if command -v openssl >/dev/null 2>&1; then
		printf '%s' "$1" | openssl base64 | tr -d '\n'
		return
	fi
	printf '%s' "$1" | hexdump -v -e '/1 "%u\n"' | awk '
		BEGIN { t = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/" }
		{ b[n++] = $1 }
		END {
			for (i = 0; i < n; i += 3) {
				x = b[i] * 65536 + (i + 1 < n ? b[i + 1] : 0) * 256 + (i + 2 < n ? b[i + 2] : 0)
				o = o substr(t, int(x / 262144) % 64 + 1, 1) substr(t, int(x / 4096) % 64 + 1, 1)
				o = o (i + 1 < n ? substr(t, int(x / 64) % 64 + 1, 1) : "=") (i + 2 < n ? substr(t, x % 64 + 1, 1) : "=")
			}
			printf "%s", o
		}'
}

_zte_login_secret() {
	local reply nonce first secret
	reply=$(_zte_get "$1" 'LD&nomd' "$2")
	nonce=$(_zj "$reply" LD)
	[ -n "$nonce" ] || [ ! -f "$CACHE_DIR/ztestok_$(_sk "$1" "$2").sha256" ] || return 1
	if [ -n "$nonce" ]; then
		case "$nonce" in *[!A-Za-z0-9]*) return 1 ;; esac
		command -v sha256sum >/dev/null 2>&1 || return 1
		first=$(printf '%s' "$(_zte_pass "$2")" | sha256sum | awk '{print toupper($1)}')
		case "$first" in ''|*[!0-9A-F]*) return 1 ;; esac
		[ "${#first}" = 64 ] || return 1
		secret=$(printf '%s' "$first$nonce" | sha256sum | awk '{print toupper($1)}')
		case "$secret" in ''|*[!0-9A-F]*) return 1 ;; esac
		[ "${#secret}" = 64 ] || return 1
		printf 'sha256:%s' "$secret"
	else
		printf 'base64:%s' "$(_zte_b64 "$(_zte_pass "$2")" | sed 's/+/%2B/g; s/\//%2F/g; s/=/%3D/g')"
	fi
}

# $2: modem path, so that the web password is the one of this modem and not of the active one.
_zte_login() {
	if [ -n "${WEB_AUTH_DIR:-}" ] && [ -z "${_WEB_HELD:-}" ]; then
		_web_login_once "$2" _zte_login "$@"; return $?
	fi
	_zl_f="$CACHE_DIR/ztestok_$(_sk "$1" "$2")"
	# "-" = the firmware keeps the session per client IP and sets no stok cookie
	# (ZX297520 clones, "Demo-Webs"); it can expire sooner, so it is re-checked every minute.
	_zl_age=5; [ "$(cat "$_zl_f" 2>/dev/null)" = "-" ] && _zl_age=1
	if [ -s "$_zl_f" ] && [ -z "$(find "$_zl_f" -mmin +$_zl_age 2>/dev/null)" ]; then
		cat "$_zl_f"; return 0
	fi
	_zl_bad="$_zl_f.fail"
	if [ -f "$_zl_bad" ] && [ -z "$(find "$_zl_bad" -mmin +15 2>/dev/null)" ]; then
		return 1
	fi
	_zl_src=$(_hl_src "$1" "$2")
	_zl_jar="$CACHE_DIR/ztejar_$(_sk "$1" "$2")"
	if [ -f "$_zl_f.b64" ]; then
		_zl_secret="base64:$(_zte_b64 "$(_zte_pass "$2")" | sed 's/+/%2B/g; s/\//%2F/g; s/=/%3D/g')"
	else
		_zl_secret=$(_zte_login_secret "$1" "$2") || return 1
	fi
	_zl_h=$(curl -s -i --max-time 8 ${_zl_src:+--interface "$_zl_src"} -A "$UA" \
		-b "$_zl_jar" -c "$_zl_jar" \
		-H "Referer: http://$1/index.html" \
		-H "X-Requested-With: XMLHttpRequest" \
		-H "Content-Type: application/x-www-form-urlencoded" \
		-d "isTest=false&goformId=LOGIN&password=${_zl_secret#*:}" \
		"http://$1/$(_zte_setpath "$1" "$2")" 2>/dev/null)
	_zl_t=$(printf '%s' "$_zl_h" | sed -n 's/.*[Ss]et-[Cc]ookie: *stok=\([^;[:space:]]*\).*/\1/p' | head -1)
	_zl_res=$(printf '%s' "$_zl_h" | sed -n 's/.*"result"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | tail -1)
	if [ -z "$_zl_t" ]; then
		case "$_zl_res" in 0|4) _zl_t="-" ;; esac
	fi
	case "$_zl_res" in ''|0|4) : ;; *) _zl_t="" ;; esac
	# no HTTP answer at all (stick rebooting, web server stuck) is not a wrong password:
	# no 15-minute back-off, or the levels would stay hidden long after the stick is back
	[ -n "$_zl_t" ] || [ -n "$_zl_h" ] || return 1
	if [ -n "$_zl_t" ]; then
		rm -f "$_zl_bad"
		case "$_zl_secret" in
			sha256:*) rm -f "$_zl_f.b64"; : > "$_zl_f.sha256" ;;
			*) rm -f "$_zl_f.sha256"; : > "$_zl_f.b64" ;;
		esac
		printf '%s' "$_zl_t" > "$_zl_f"
		printf '%s' "$_zl_t"
		return 0
	fi
	[ -z "$_zl_res" ] || _web_rejected
	[ -f "$_zl_bad" ] || logger -t 5gmodem "hilink(zte): login failed; check the modem web password"
	: > "$_zl_bad"
	return 1
}

# $2 (optional, also for the helpers below): modem path, picks the interface the request goes out of.
_zte_paths() {
	_zp_f="$CACHE_DIR/ztepath_$(_sk "$1" "$2")"
	if [ -s "$_zp_f" ] && [ -z "$(find "$_zp_f" -mmin +30 2>/dev/null)" ]; then
		cat "$_zp_f"; return 0
	fi
	_zp_src=$(_hl_src "$1" "$2")
	for _zp_b in "goform/goform_get_cmd_process goform/goform_set_cmd_process" "reqproc/proc_get reqproc/proc_post"; do
		_zp_r=$(curl -s --max-time 5 ${_zp_src:+--interface "$_zp_src"} -A "$UA" \
			-H "Referer: http://$1/index.html" \
			-H "X-Requested-With: XMLHttpRequest" \
			"http://$1/${_zp_b%% *}?isTest=false&multi_data=1&cmd=modem_main_state" 2>/dev/null)
		case "$_zp_r" in
			*'"modem_main_state"'*) printf '%s' "$_zp_b" > "$_zp_f"; printf '%s' "$_zp_b"; return 0 ;;
		esac
	done
	printf 'goform/goform_get_cmd_process goform/goform_set_cmd_process'
}

_zte_getpath() { _zgp=$(_zte_paths "$1" "$2"); printf '%s' "${_zgp%% *}"; }
_zte_setpath() { _zsp=$(_zte_paths "$1" "$2"); printf '%s' "${_zsp##* }"; }

_zte_get() {
	_zg_src=$(_hl_src "$1" "$3")
	_zg_tok=$(cat "$CACHE_DIR/ztestok_$(_sk "$1" "$3")" 2>/dev/null)
	_zg_jar="$CACHE_DIR/ztejar_$(_sk "$1" "$3")"
	if [ -s "$_zg_jar" ]; then
		_zg_cookie="$_zg_jar"
	else
		_zg_cookie=""; [ -z "$_zg_tok" ] || [ "$_zg_tok" = - ] || _zg_cookie="stok=$_zg_tok"
	fi
	[ "$_zg_tok" = "-" ] && _zg_tok=""
	_zg_md='multi_data=1&'
	case "${2%%&*}" in sms_data_total) _zg_md= ;; esac
	case "$2" in *'&nomd') _zg_md=; set -- "$1" "${2%&nomd}" "$3" ;; esac
	curl -s --max-time 6 ${_zg_src:+--interface "$_zg_src"} -A "$UA" \
		-H "Referer: http://$1/index.html" \
		-H "X-Requested-With: XMLHttpRequest" \
		${_zg_cookie:+-b "$_zg_cookie"} \
		"http://$1/$(_zte_getpath "$1" "$3")?isTest=false&${_zg_md}cmd=$2" 2>/dev/null
}

_zte_ad() {
	local reply nonce version release token signature
	reply=$(_zte_get "$1" 'wa_inner_version,cr_version,RD' "$2")
	nonce=$(_zj "$reply" RD)
	version=$(_zj "$reply" wa_inner_version)
	release=$(_zj "$reply" cr_version)
	[ -n "$nonce" ] && [ -n "$version$release" ] || return 1
	case "$nonce" in *[!A-Za-z0-9]*) return 1 ;; esac
	command -v md5sum >/dev/null 2>&1 || return 1
	token=$(printf '%s' "$version$release" | md5sum | cut -d' ' -f1)
	case "$token" in ''|*[!0-9a-f]*) return 1 ;; esac
	[ "${#token}" = 32 ] || return 1
	signature=$(printf '%s' "$token$nonce" | md5sum | cut -d' ' -f1)
	case "$signature" in ''|*[!0-9a-f]*) return 1 ;; esac
	[ "${#signature}" = 32 ] || return 1
	printf '%s' "$signature"
}

_zte_set() {
	_zs_src=$(_hl_src "$1" "$4")
	_zs_body="$2"; _zs_jar="$3"
	[ -n "$_zs_jar" ] || { [ ! -s "$CACHE_DIR/ztejar_$(_sk "$1" "$4")" ] || _zs_jar="$CACHE_DIR/ztejar_$(_sk "$1" "$4")"; }
	case "$_zs_body" in
		goformId=LOGIN\&*) : ;;
		*)
			if [ -f "$CACHE_DIR/ztestok_$(_sk "$1" "$4").sha256" ]; then
				# Distinguish an expired session before POST from a lost reply.
				_zs_ad=$(_zte_ad "$1" "$4") || return 125
				_zs_body="$_zs_body&AD=$_zs_ad"
			elif [ -f "$CACHE_DIR/ztestok_$(_sk "$1" "$4").b64" ] && _zs_ad=$(_zte_ad "$1" "$4" 2>/dev/null); then
				_zs_body="$_zs_body&AD=$_zs_ad"
			fi ;;
	esac
	curl -s --max-time 8 ${_zs_src:+--interface "$_zs_src"} -A "$UA" \
		${_zs_jar:+-b "$_zs_jar" -c "$_zs_jar"} \
		-H "Referer: http://$1/index.html" \
		-H "X-Requested-With: XMLHttpRequest" \
		-H "Content-Type: application/x-www-form-urlencoded" \
		-d "isTest=false&$_zs_body" \
		"http://$1/$(_zte_setpath "$1" "$4")" 2>/dev/null
}

_zj() { printf '%s' "$1" | jsonfilter -e "@.$2" 2>/dev/null; }

_vidpid_for() {
	_vf_p="$1"
	[ -n "$_vf_p" ] || _vf_p=$(uci -q get "$CFG.@5gmodem[0].active_modem")
	uci -q get "$CFG.m_$(echo "$_vf_p" | sed 's/[^A-Za-z0-9]/_/g').vidpid"
}

_web_identity() {
	local id state
	id=$(_vidpid_for "$1")
	if [ -n "$id" ] && command -v profile_get >/dev/null 2>&1; then
		state=$(profile_get "$id" web_debug)
	fi
	printf '"protocol":"HiLink (web API)","vidpid":"%s","web_debug":"%s",' "$id" "$state"
}

# An API learned by probing can override the USB default on OEM firmware.
_web_api() {
	local path section product
	path=$(_hl_path "$1")
	section="$CFG.m_$(echo "$path" | sed 's/[^A-Za-z0-9]/_/g')"
	if [ "$(uci -q get "$section.hl_api")" = zte ]; then
		echo zte
	else
		product=$(uci -q get "$section.product")
		[ -n "$product" ] || product=$(cat "/sys/bus/usb/devices/$path/product" 2>/dev/null)
		usb_web_profile "$(uci -q get "$section.vidpid")" "$product"
		echo "${USB_WEB_API:-hilink}"
	fi
}

_tk() { echo "$1" | tr -c 'A-Za-z0-9' '_'; }

# $3 / $2 / $4: modem path, as in the ZTE helpers.
_tenda_raw() {
	_tr_src=$(_hl_src "$1" "$3")
	_tr_c=$(cat "$CACHE_DIR/tendaauth_$(_sk "$1" "$3")" 2>/dev/null)
	curl -s --max-time 6 ${_tr_src:+--interface "$_tr_src"} -A "$UA" \
		${_tr_c:+-b "password=$_tr_c"} \
		"http://$1/goform/getModules?modules=$2" 2>/dev/null
}

_tenda_on() {
	_to_f="$CACHE_DIR/tendaapi_$(_sk "$1" "$2")"
	if [ -f "$_to_f" ] && [ -z "$(find "$_to_f" -mmin +10 2>/dev/null)" ]; then
		[ "$(cat "$_to_f")" = 1 ] && return 0
		return 1
	fi
	_to_r=$(_tenda_raw "$1" deviceInfo "$2")
	case "$_to_r" in
		'') return 2 ;;
		*'"deviceInfo"'*|*'"errCode":1000'*|*'"errCode":"1000"'*) printf '1' > "$_to_f"; return 0 ;;
	esac
	printf '0' > "$_to_f"
	return 1
}

_tenda_login() {
	if [ -n "${WEB_AUTH_DIR:-}" ] && [ -z "${_WEB_HELD:-}" ]; then
		_web_login_once "$2" _tenda_login "$@"; return $?
	fi
	_tl_f="$CACHE_DIR/tendaauth_$(_sk "$1" "$2")"
	_tl_bad="$_tl_f.fail"
	if [ -f "$_tl_bad" ] && [ -z "$(find "$_tl_bad" -mmin +15 2>/dev/null)" ]; then
		return 1
	fi
	_tl_p=$(_web_pass "$2")
	_tl_src=$(_hl_src "$1" "$2")
	_tl_r=$(curl -s -i --max-time 8 ${_tl_src:+--interface "$_tl_src"} -A "$UA" \
		-H "Content-Type: application/json; charset=UTF-8" \
		-d "{\"userName\":\"$(_web_user "$2")\",\"password\":\"$(printf '%s' "$_tl_p" | md5sum | cut -d' ' -f1)\"}" \
		"http://$1/login/Auth" 2>/dev/null | tr -d '\r')
	case "$_tl_r" in *'"errCode"'*) ;; *) return 2 ;; esac
	case "$_tl_r" in
		*'"errCode":0'*|*'"errCode":"0"'*)
			_tl_c=$(printf '%s\n' "$_tl_r" | sed -n 's/^[Ss]et-[Cc]ookie: *password=\([^;[:space:]]*\).*/\1/p' | head -1)
			if [ -n "$_tl_c" ]; then
				rm -f "$_tl_bad"
				printf '%s' "$_tl_c" > "$_tl_f"
				printf '%s' "$_tl_c"
				return 0
			fi ;;
	esac
	_web_rejected
	[ -f "$_tl_bad" ] || logger -t 5gmodem "hilink(tenda): login failed; check the modem web password"
	: > "$_tl_bad"
	return 1
}

_tenda_denied() {
	case "$1" in *'"errCode":1000'*|*'"errCode":"1000"'*) return 0 ;; esac
	return 1
}

_tenda_get() {
	_tg_r=$(_tenda_raw "$1" "$2" "$3")
	if _tenda_denied "$_tg_r"; then
		rm -f "$CACHE_DIR/tendaauth_$(_sk "$1" "$3")"
		_tenda_login "$1" "$3" >/dev/null && _tg_r=$(_tenda_raw "$1" "$2" "$3")
	fi
	printf '%s' "$_tg_r"
}

_tenda_post() {
	_tp_src=$(_hl_src "$1" "$4")
	_tp_c=$(cat "$CACHE_DIR/tendaauth_$(_sk "$1" "$4")" 2>/dev/null)
	curl -s --max-time 8 ${_tp_src:+--interface "$_tp_src"} -A "$UA" \
		${_tp_c:+-b "password=$_tp_c"} \
		-H "Content-Type: application/json; charset=UTF-8" \
		-d "$3" "http://$1/goform/setModules?modules=$2" 2>/dev/null
}

_tenda_set() {
	_ts_r=$(_tenda_post "$1" "$2" "$3" "$4")
	case "$_ts_r" in *'"errCode"'*) ;; *) _ts_r="" ;; esac
	if [ -z "$_ts_r" ] || _tenda_denied "$_ts_r"; then
		rm -f "$CACHE_DIR/tendaauth_$(_sk "$1" "$4")"
		_tenda_login "$1" "$4" >/dev/null && _ts_r=$(_tenda_post "$1" "$2" "$3" "$4")
	fi
	printf '%s' "$_ts_r"
}

_tenda_ok() {
	case "$1" in *'"errCode":0'*|*'"errCode":"0"'*) return 0 ;; esac
	return 1
}

_is_tenda() {
	_it_p=$(_hl_path "$1")
	_it_a=$(_addr_for "$_it_p") || return 1
	_tenda_on "$_it_a" "$_it_p"
}

_asr_ck() { echo "$CACHE_DIR/asrsid_$(_sk "$1" "$2")"; }

_asr_md5() { printf '%s' "$1" | md5sum | cut -d' ' -f1; }

_asr_cnonce() {
	_acn=$(head -c 8 /dev/urandom 2>/dev/null | hexdump -v -e '/1 "%02x"' 2>/dev/null)
	[ -n "$_acn" ] || _acn=$(_asr_md5 "$$$(date +%s)$RANDOM" | cut -c1-16)
	printf '%s' "$_acn"
}

_asr_hdr() {
	read -r _ah_n _ah_nc < "$(_asr_ck "$1" "$3")" 2>/dev/null
	case "$_ah_nc" in ''|*[!0-9]*) _ah_nc=1 ;; esac
	printf '%s %s\n' "$_ah_n" $((_ah_nc + 1)) > "$(_asr_ck "$1" "$3")"
	_ah_nc=$(printf '%08x' "$_ah_nc")
	_ah_cn=$(_asr_cnonce)
	read -r _ah_u _ah_p < "$(_asr_ck "$1" "$3").who" 2>/dev/null
	[ -n "$_ah_u" ] || { _ah_u=$(_web_user "$3"); _ah_p=$(_web_pass "$3"); }
	_ah_h1=$(_asr_md5 "$_ah_u:Highwmg:$_ah_p")
	_ah_r=$(_asr_md5 "$_ah_h1:$_ah_n:$_ah_nc:$_ah_cn:auth:$(_asr_md5 "$2:/cgi/xml_action.cgi")")
	printf 'Digest username="%s", realm="Highwmg", nonce="%s", uri="/cgi/xml_action.cgi", response="%s", qop=auth, nc=%s, cnonce="%s"' \
		"$_ah_u" "$_ah_n" "$_ah_r" "$_ah_nc" "$_ah_cn"
}

_asr_nonce() {
	_an=$(curl -s -o /dev/null -D - --max-time 6 ${2:+--interface "$2"} -A "$UA" "http://$1/login.cgi" 2>/dev/null \
		| tr -d '\r' | sed -n 's/^[Ww][Ww][Ww]-[Aa]uthenticate:.*nonce="\([^"]*\)".*/\1/p' | head -1)
	printf '%s' "${_an:-1000}"
}

_asr_login() {
	_al_bad="$(_asr_ck "$1" "$2").fail"
	if [ -f "$_al_bad" ] && [ -z "$(find "$_al_bad" -mmin +15 2>/dev/null)" ]; then
		return 1
	fi
	_al_src=$(_srcip_for "$2" "$1")
	if _web_set "$2"; then
		_al_who="$(_web_user "$2") $(_web_pass "$2")"
	else
		_al_who="sysadmin sysadmin
admin admin
admin zimifi"
	fi
	# Per address: a shared header file let a concurrent login (poll and SMS) read the other one's CGISID.
	_al_hf="$(_asr_ck "$1" "$2").hdr"
	printf '%s\n' "$_al_who" | while read -r _al_u _al_p; do
		_al_h1=$(_asr_md5 "$_al_u:Highwmg:$_al_p")
		for _al_v in "protected.cgi asr" "xml_action.cgi marvell"; do
			_al_n=$(_asr_nonce "$1" "$_al_src")
			_al_cn=$(_asr_cnonce)
			_al_r=$(_asr_md5 "$_al_h1:$_al_n:00000001:$_al_cn:auth:$(_asr_md5 "GET:/cgi/${_al_v% *}")")
			_al_cx=$(_asr_cnonce)
			_al_rx=$(_asr_md5 "$_al_h1:$_al_n:00000001:$_al_cx:auth:$(_asr_md5 "GET:/cgi/xml_action.cgi")")
			_al_b=$(curl -s -D "$_al_hf" --max-time 8 ${_al_src:+--interface "$_al_src"} -A "$UA" \
				-H "Authorization: Digest username=\"$_al_u\", realm=\"Highwmg\", nonce=\"$_al_n\", uri=\"/cgi/xml_action.cgi\", response=\"$_al_rx\", qop=auth, nc=00000001, cnonce=\"$_al_cx\"" \
				-H "Cookie: CGISID=; projectConfig=0" -H "X-Requested-With: XMLHttpRequest" \
				"http://$1/login.cgi?Action=Digest&username=$_al_u&realm=Highwmg&nonce=$_al_n&response=$_al_r&qop=auth&cnonce=$_al_cn&nc=00000001&temp=${_al_v#* }" 2>/dev/null)
			_al_s=$(tr -d '\r' < "$_al_hf" 2>/dev/null | sed -n 's/^[Ss]et-[Cc]ookie: *CGISID=\([^;[:space:]]*\).*/\1/p' | head -1)
			rm -f "$_al_hf"
			case "$_al_b" in *'200 OK'*|*'first login'*) ;; *) [ -n "$_al_s" ] || continue ;; esac
			rm -f "$_al_bad"
			printf '%s 2\n' "$_al_n" > "$(_asr_ck "$1" "$2")"
			printf '%s' "$_al_s" > "$(_asr_ck "$1" "$2").sid"
			( umask 077; printf '%s %s\n' "$_al_u" "$_al_p" > "$(_asr_ck "$1" "$2").who" )
			exit 0
		done
	done && [ -s "$(_asr_ck "$1" "$2")" ] && return 0
	[ -f "$_al_bad" ] || logger -t 5gmodem "hilink(asr): login to $1 failed - wrong web password? Not retrying for 15 minutes"
	: > "$_al_bad"
	return 1
}

_asr_raw() {
	_ar_src=$(_srcip_for "$5" "$1")
	_ar_s=$(cat "$(_asr_ck "$1" "$5").sid" 2>/dev/null)
	if [ "$2" = POST ]; then
		curl -s --max-time 8 ${_ar_src:+--interface "$_ar_src"} -A "$UA" \
			-H "Authorization: $(_asr_hdr "$1" POST "$5")" \
			-H "Cookie: CGISID=$_ar_s; projectConfig=0" -H "csrftoken: ${_ar_s:-0}" \
			-H "X-Requested-With: XMLHttpRequest" \
			-H "Content-Type: application/x-www-form-urlencoded; charset=UTF-8" \
			--data "$4" "http://$1/xml_action.cgi?method=set&module=duster&file=$3" 2>/dev/null
	else
		curl -s --max-time 8 ${_ar_src:+--interface "$_ar_src"} -A "$UA" \
			-H "Authorization: $(_asr_hdr "$1" GET "$5")" \
			-H "Cookie: CGISID=$_ar_s; projectConfig=0" -H "X-Requested-With: XMLHttpRequest" \
			"http://$1/xml_action.cgi?method=get&module=duster&file=$3" 2>/dev/null
	fi
}

_asr_api() {
	[ -s "$(_asr_ck "$1" "$5")" ] || _asr_login "$1" "$5" || return 1
	_ap_src=$(_srcip_for "$5" "$1")
	if [ "$2" = POST ]; then
		curl -s --max-time 30 ${_ap_src:+--interface "$_ap_src"} -A "$UA" \
			-H "Authorization: $(_asr_hdr "$1" POST "$5")" -H "X-Requested-With: XMLHttpRequest" \
			-H "Content-Type: application/json" --data "$4" "http://$1/api/$3" 2>/dev/null
	else
		curl -s --max-time 10 ${_ap_src:+--interface "$_ap_src"} -A "$UA" \
			-H "Authorization: $(_asr_hdr "$1" GET "$5")" -H "X-Requested-With: XMLHttpRequest" \
			"http://$1/api/$3" 2>/dev/null
	fi
}

_asr_call() {
	[ -s "$(_asr_ck "$1" "$5")" ] || _asr_login "$1" "$5" || return 1
	_ac_r=$(_asr_raw "$@")
	case "$2:$_ac_r" in
		GET:|*UNAUTHORIZED*|*KICKOFF*|*'<title>'*)
			rm -f "$(_asr_ck "$1" "$5")" "$(_asr_ck "$1" "$5").who"
			_asr_login "$1" "$5" || return 1
			_ac_r=$(_asr_raw "$@") ;;
	esac
	[ -n "$_ac_r" ] || [ "$2" = POST ] || return 1
	printf '%s' "$_ac_r" > "$CACHE_DIR/asrraw_$(_tk "$1")_$3" 2>/dev/null
	printf '%s' "$_ac_r"
}

_asr_x() { printf '%s' "$1" | tr '\n' ' ' | sed -n "s|.*<$2>\\([^<]*\\)</$2>.*|\\1|p" | head -1; }

_asr_smsx() {
	printf '<?xml version="1.0" encoding="US-ASCII"?><RGW><message>%s</message></RGW>' "$1"
}

_asr_sms_map() { echo "$CACHE_DIR/asrsms_$(_sk "$1" "$2")"; }

asr_sms_list() {
	_al_p=$(_hl_path "$2")
	_al_a=$(_addr_for "$_al_p") || { echo '{"msg":[]}'; return 1; }
	case "${1:-in}" in
		out) _al_fl=GET_SENT_SMS_LOCAL; _al_tag=2; _al_off=100000 ;;
		*)   _al_fl=GET_RCV_SMS_LOCAL;  _al_tag=1; _al_off=0 ;;
	esac
	_al_map=$(_asr_sms_map "$_al_a" "$_al_p")
	touch "$_al_map"
	grep -v " ${1:-in}\$" "$_al_map" > "$_al_map.n" 2>/dev/null
	_al_pg=1; _al_tot=1; _al_all=""
	while [ "$_al_pg" -le "$_al_tot" ] && [ "$_al_pg" -le 10 ]; do
		_al_r=$(_asr_call "$_al_a" POST message \
			"$(_asr_smsx "<flag><message_flag>$_al_fl</message_flag></flag><get_message><page_number>$_al_pg</page_number></get_message>")" "$_al_p")
		case "$_al_r" in *'<message_list'*) ;; *) _al_r=$(_asr_call "$_al_a" GET message "" "$_al_p") ;; esac
		_al_t=$(_asr_x "$_al_r" total_number | tr -cd '0-9')
		[ -n "$_al_t" ] && _al_tot="$_al_t"
		_al_all="$_al_all$(printf '%s' "$_al_r" | tr -d '\r\n' | sed 's|<Item |\n<Item |g' | grep '^<Item ')
"
		_al_pg=$((_al_pg + 1))
	done
	printf '%s' "$_al_all" | awk -v tag="$_al_tag" -v off="$_al_off" -v box="${1:-in}" -v map="$_al_map.n" '
		function hv(c) { return index("0123456789abcdef", tolower(c)) - 1 }
		function alnum(h,   i, n, nb, k, j, bit, sk, v, out, ok, cnt, hit, res) {
			if (length(h) % 4 != 0 || h !~ /^(003[0-9A-Fa-f])+$/ || h !~ /003[A-Fa-f]/) return h
			n = 0
			for (i = 1; i <= length(h); i += 4) nb[n++] = hv(substr(h, i + 3, 1))
			k = 0
			for (i = 0; i < n; i++) for (j = 0; j < 4; j++) bit[k++] = int(nb[i] / (2 ^ j)) % 2
			hit = 0
			for (sk = 0; sk < 7; sk++) {
				out = ""; ok = 1; cnt = 0
				for (i = sk; i + 7 <= k; i += 7) {
					v = 0
					for (j = 0; j < 7; j++) v += bit[i + j] * (2 ^ j)
					if (!(v >= 65 && v <= 90 || v >= 97 && v <= 122 || v >= 48 && v <= 57 || v == 32)) { ok = 0; break }
					out = out sprintf("%04X", v); cnt++
				}
				if (ok && cnt >= 3) { hit++; res = out }
			}
			return hit == 1 ? res : h
		}
		function x(r, k,   v) {
			if (!match(r, "<" k ">[^<]*</" k ">")) return ""
			v = substr(r, RSTART, RLENGTH); sub("^<" k ">", "", v); sub("</" k ">$", "", v)
			return v
		}
		BEGIN { printf "\"messages\":["; f = 1 }
		/^<Item / {
			raw = x($0, "index"); n = raw; gsub(/[^0-9]/, "", n)
			if (n == "") next
			id = n + off
			print id, raw, box >> map
			d = x($0, "received"); sub(/,[^,]*$/, "", d)
			if (!f) printf ","; f = 0
			printf "{\"id\":\"%s\",\"number\":\"%s\",\"date\":\"%s\",\"content\":\"%s\",\"tag\":\"%s\"}", id, alnum(x($0, "from")), d, x($0, "subject"), (box == "in" && x($0, "status") == "0") ? 1 : tag
		}
		END { print "]" }' | _zte_sms_parse "${1:-in}"
	mv -f "$_al_map.n" "$_al_map" 2>/dev/null
}

# Only counts, never request the inbox to measure capacity. Some Huawei
# versions share LocalMax across all folders, others expose a separate
# inbox limit. Unread messages are already included in LocalInbox.
_huawei_sms_usage() {
	tr -d '\r' | awk -F '>' 'BEGIN { RS="<" }
		$1 ~ /^Local(Inbox|Outbox|Draft|Deleted|MaxInbox|Max|Used)$/ {
			v=$2; gsub(/^[[:space:]]+|[[:space:]]+$/, "", v)
			if (v ~ /^[0-9]+$/ && length(v)<=8) a[$1]=v+0
		}
		END {
			if (!("LocalInbox" in a)) exit 1
			used=a["LocalInbox"]; cap=a["LocalMaxInbox"]
			if (cap+0<=0 && a["LocalMax"]+0>0) {
				cap=a["LocalMax"]
				used=("LocalUsed" in a && a["LocalUsed"]>=used) ? a["LocalUsed"] : used+a["LocalOutbox"]+a["LocalDraft"]+a["LocalDeleted"]
			}
			if (cap+0<=0 || used>cap) cap=""
			printf "<LocalInbox>%d</LocalInbox><LocalMaxInbox>%s</LocalMaxInbox>\n",used,cap
		}'
}

asr_sms_count() {
	_ac_n=$(asr_sms_list in "$1" | jsonfilter -e '@.msg[*].index' 2>/dev/null | wc -l)
	printf '<LocalInbox>%s</LocalInbox>\n' "${_ac_n:-0}"
}

_asr_sms_raw() {
	sed -n "s/^$2 \([^ ]*\) .*/\1/p" "$(_asr_sms_map "$1" "$3")" 2>/dev/null | head -1
}

_asr_sms_box() {
	case "$(sed -n "s/^$2 [^ ]* \(.*\)/\1/p" "$(_asr_sms_map "$1" "$3")" 2>/dev/null | head -1)" in
		out) echo "2" ;;
		*) echo "12" ;;
	esac
}

asr_sms_delete() {
	_ad_p=$(_hl_path "$2")
	_ad_a=$(_addr_for "$_ad_p") || { echo '{"success":false}'; return 1; }
	_ad_ids=""; _ad_tags=12
	for _ad_i in $(printf '%s' "$1" | tr -c '0-9' ' '); do
		_ad_r=$(_asr_sms_raw "$_ad_a" "$_ad_i" "$_ad_p")
		[ -n "$_ad_r" ] || { asr_sms_list in "$_ad_p" >/dev/null; asr_sms_list out "$_ad_p" >/dev/null; _ad_r=$(_asr_sms_raw "$_ad_a" "$_ad_i" "$_ad_p"); }
		[ -n "$_ad_r" ] || continue
		_ad_tags=$(_asr_sms_box "$_ad_a" "$_ad_i" "$_ad_p")
		_ad_ids="$_ad_ids$_ad_r,"
	done
	[ -n "$_ad_ids" ] || { echo '{"success":false,"error":"not found"}'; return 1; }
	_asr_call "$_ad_a" POST message "$(_asr_smsx "<flag><message_flag>DELETE_SMS</message_flag><sms_cmd>6</sms_cmd></flag><get_message><tags>$_ad_tags</tags><mem_store>1</mem_store></get_message><set_message><delete_message_id>$_ad_ids</delete_message_id></set_message>")" "$_ad_p" >/dev/null
	_asr_sms_wait "$_ad_a" "$_ad_p"
}

asr_sms_markread() {
	_am_p=$(_hl_path "$2")
	_am_a=$(_addr_for "$_am_p") || { echo '{"success":false}'; return 1; }
	for _am_i in $(printf '%s' "$1" | tr -c '0-9' ' '); do
		_am_r=$(_asr_sms_raw "$_am_a" "$_am_i" "$_am_p")
		[ -n "$_am_r" ] || continue
		_asr_call "$_am_a" POST message "$(_asr_smsx "<flag><message_flag>SET_MSG_READ</message_flag><sms_cmd>7</sms_cmd></flag><get_message><tags>12</tags><mem_store>1</mem_store></get_message><set_message><read_message_id>$_am_r</read_message_id></set_message>")" "$_am_p" >/dev/null
	done
	echo '{"success":true}'
}

_asr_sms_wait() {
	_aw_n=0
	while [ "$_aw_n" -lt 10 ]; do
		sleep 1
		_aw_r=$(_asr_x "$(_asr_call "$1" GET message "" "$2")" sms_cmd_status_result)
		case "$_aw_r" in
			3) echo '{"success":true}'; return 0 ;;
			1|'') ;;
			*) printf '{"success":false,"code":"%s"}\n' "$_aw_r"; return 1 ;;
		esac
		_aw_n=$((_aw_n + 1))
	done
	echo '{"success":false,"error":"timeout"}'
	return 1
}

asr_sms_send() {
	[ -n "$1" ] && [ -n "$2" ] || { echo '{"error":"no number or text"}'; return 1; }
	_as_p=$(_hl_path "$3")
	_as_a=$(_addr_for "$_as_p") || { echo '{"success":false}'; return 1; }
	_as_n=$(printf '%s' "$1" | tr -cd '0-9+')
	_as_e=UNICODE
	printf '%s' "$2" | grep -q '[^ -~]' || _as_e=GSM7_default
	_as_tz=$(date +%z | awk '{ h = substr($0, 2, 2) + 0; printf "%s%d", (substr($0, 1, 1) == "-" ? "-" : "%2B"), h }')
	_as_t="$(date '+%y %m %d %H %M %S' | awk '{ printf "%s,%d,%d,%d,%d,%d", $1, $2, $3, $4, $5, $6 }'),$_as_tz"
	_asr_call "$_as_a" POST message "$(_asr_smsx "<flag><message_flag>SEND_SMS</message_flag><sms_cmd>4</sms_cmd></flag><send_save_message><contacts>$_as_n</contacts><content>$(_zte_ucs2hex "$2")</content><encode_type>$_as_e</encode_type><sms_time>$_as_t</sms_time></send_save_message>")" "$_as_p" >/dev/null
	_asr_sms_wait "$_as_a" "$_as_p"
}

asr_json_metrics() {
	_aj() { printf '%s' "$3" | jsonfilter -e "@.$1" 2>/dev/null; }
	_r="$3"
	_rsrp=$(_aj rsrp "" "$_r" | tr -cd '0-9-')
	case "$_rsrp" in -*|'') ;; *) [ "$_rsrp" -le 97 ] && _rsrp=$((_rsrp - 140)) || _rsrp="" ;; esac
	_sinr=$(_aj sinr "" "$_r" | tr -cd '0-9.-')
	_reg=0; case "$(_aj status "" "$_r")" in [Cc]onnected) _reg=1 ;; esac
	_ctime=$(_aj con_duration "" "$_r" | tr -cd '0-9'); [ "$_reg" = 1 ] || _ctime=""
	_cid=$(_aj cell_id "" "$_r" | tr -cd '0-9')
	_op=$(_aj reg_network_name "" "$_r"); [ -n "$_op" ] || _op=$(_aj sim_network_name "" "$_r")
	_model=$(_aj device_name "" "$_r"); [ -n "$_model" ] || _model="ASR MiFi"
	printf '{"backend":"hilink","cport":"%s",' "$2"
	_web_identity "$1"
	printf '"modem":"%s","web_auth":"ok",' "$(jsafe "$_model")"
	printf '"imei":"%s","imsi":"%s","iccid":"%s",' "$(_aj IMEI "" "$_r" | tr -cd '0-9')" "$(_aj IMSI "" "$_r" | tr -cd '0-9')" "$(_aj iccid "" "$_r" | tr -cd '0-9')"
	printf '"firmware":"%s","operator_name":"%s",' "$(jsafe "$(_aj fw_version "" "$_r")")" "$(jsafe "$_op")"
	printf '"registration":"%s","mode":"LTE",' "$_reg"
	printf '"signal":"%s","rsrp":"%s","sinr":"%s",' "$(sig_percent LTE "$_rsrp" "" "$_sinr" "" "" "")" "$_rsrp" "$_sinr"
	printf '"cid_dec":"%s","cid_hex":"%s","enbid":"%s",' "$_cid" "$([ -n "$_cid" ] && printf '%X' "$_cid")" "$([ -n "$_cid" ] && echo $((_cid / 256)))"
	printf '"ipaddr":"%s","hl_modes":"1",' "$(_aj ip_addr "" "$_r")"
	[ -n "$_ctime" ] && printf '"conn_time_sec":"%s",' "$_ctime"
	printf '"conn_status":"%s"}\n' "$([ "$_reg" = 1 ] && echo connected || echo disconnected)"
}

asr_metrics_json() {
	_HLP=$(_hl_path "$1")
	_a=$(_addr_for "$_HLP") || return 1
	_r=$(_asr_call "$_a" GET status1 "" "$_HLP")
	case "$_r" in
		*'<sysinfo>'*) ;;
		*)
			_r=$(_asr_call "$_a" GET json_status "" "$_HLP")
			case "$_r" in '{'*) asr_json_metrics "$_HLP" "$_a" "$_r"; return $? ;; esac
			_r="" ;;
	esac
	if [ -z "$_r" ]; then
		[ -f "$(_asr_ck "$_a" "$_HLP").fail" ] || return 1
		printf '{"backend":"hilink","cport":"%s","protocol":"HiLink (web API)",' "$_a"
		printf '"web_auth":"fail","registration":"","signal":"","conn_status":""}\n'
		return 0
	fi
	_sm=$(_asr_x "$_r" sys_mode)
	_raw=$(_asr_x "$_r" rssi | tr -cd '0-9')
	_rsrp=""; _rssi=""; _csq=""; _ntype=""; _band=""
	case "$_sm" in
		17)
			_ntype=LTE
			[ -n "$_raw" ] && _rsrp=$((_raw - 140))
			_band=$(_asr_x "$_r" Battery_charging | tr -cd '0-9')
			;;
		5)
			_ntype=UMTS
			[ -n "$_raw" ] && { _csq="$_raw"; _rssi=$((_raw * 2 - 113)); }
			;;
		3)
			_ntype=GSM
			[ -n "$_raw" ] && { _csq="$_raw"; _rssi=$((_raw * 2 - 113)); }
			;;
	esac
	_reg=0
	[ "$(_asr_x "$_r" wan_conn_status)" = connected ] && _reg=1
	_ctime=$(_asr_x "$_r" curconntime | tr -cd '0-9')
	[ "$_reg" = 1 ] || _ctime=""
	_ct_str="-"
	if [ -n "$_ctime" ]; then
		_ct_str=$(printf "%dd, %02d:%02d:%02d" \
			$(( _ctime / 86400 )) $(( _ctime / 3600 % 24 )) \
			$(( _ctime / 60 % 60 )) $(( _ctime % 60 )))
	fi
	_op=$(_asr_x "$_r" network_name)
	_pct=$(sig_percent "$_ntype" "$_rsrp" "" "" "" "" "$_rssi")
	_hw=$(_asr_x "$_r" hardware_version)
	_md=$(_asr_x "$_r" model_name)
	_model="${_hw:-ASR MiFi}${_md:+ ($_md)}"
	_bat=""; _chg=0
	[ "$(_asr_x "$_r" Battery_connect)" = 1 ] && _bat=$(_asr_x "$_r" Battery_voltage | tr -cd '0-9')
	[ "$(_asr_x "$_r" Battery_charge)" = 1 ] && _chg=1
	_pband=""; [ -n "$_band" ] && [ "$_band" != 0 ] && _pband="B$_band"
	_mode="$_ntype"; [ -n "$_pband" ] && _mode="$_ntype $_pband"
	printf '{'
	printf '"backend":"hilink",'
	printf '"cport":"%s",' "$_a"
	_web_identity "$_HLP"
	printf '"modem":"%s",' "$(jsafe "$_model")"
	printf '"web_auth":"ok",'
	printf '"imei":"%s","imsi":"","iccid":"%s",' "$(_asr_x "$_r" IMEI | tr -cd '0-9')" "$(_asr_x "$_r" ICCID | tr -cd '0-9')"
	printf '"firmware":"%s",' "$(jsafe "$(_asr_x "$_r" version_num)")"
	printf '"phone":"%s",' "$(_asr_x "$_r" MSISDN | tr -cd '0-9+')"
	printf '"operator_name":"%s",' "$(jsafe "$_op")"
	printf '"operator_mcc":"","operator_mnc":"",'
	printf '"registration":"%s",' "$_reg"
	printf '"roaming":"%s",' "$([ "$(_asr_x "$_r" roaming)" = 1 ] && echo 1 || echo 0)"
	printf '"mode":"%s",' "$(jsafe "$_mode")"
	printf '"signal":"%s",' "$_pct"
	printf '"rsrp":"%s","rsrq":"","sinr":"","rssi":"%s",' "$_rsrp" "$_rssi"
	printf '"cid_dec":"","cid_hex":"","lac_hex":"",'
	printf '"pci":"","pband":"%s","enbid":"",' "$_pband"
	printf '"ipaddr":"%s",' "$(_asr_x "$_r" ipv4)"
	printf '"battery":"%s","battery_charging":"%s","hl_modes":"1",' "$_bat" "$_chg"
	[ -n "$_ctime" ] && printf '"conn_time":"%s","conn_time_sec":"%s",' "$_ct_str" "$_ctime"
	printf '"csq":"%s",' "$_csq"
	printf '"conn_status":"%s"' "$([ "$_reg" = 1 ] && echo connected || echo disconnected)"
	printf '}\n'
}

tenda_metrics_json() {
	_HLP=$(_hl_path "$1")
	_hl_ctx "$_HLP" || return 2
	_a="$_HC_A"
	_tenda_on "$_a" "$_HLP"
	case $? in 1) return 1 ;; 2) return 2 ;; esac
	_r=$(_tenda_get "$_a" "deviceInfo,connectStatus,batteryInfo,networkConfig" "$_HLP")
	[ -n "$_r" ] || return 2
	if _tenda_denied "$_r"; then
		[ -f "$CACHE_DIR/tendaauth_$(_sk "$_a" "$_HLP").fail" ] || return 2
		printf '{"backend":"hilink","cport":"%s","protocol":"HiLink (web API)",' "$_a"
		printf '"modem":"Tenda","web_auth":"fail","registration":"","signal":"","conn_status":""}\n'
		return 0
	fi
	case "$_r" in *'"deviceInfo"'*) ;; *) return 2 ;; esac
	_tj() { printf '%s' "$_r" | jsonfilter -e "@.deviceInfo.$1" 2>/dev/null; }
	_net=$(_tj mobileNetwork)
	case "$_net" in
		4G*|LTE*) _ntype="LTE" ;;
		5G*) _ntype="5G" ;;
		3G*) _ntype="UMTS" ;;
		2G*) _ntype="GSM" ;;
		*) _ntype="$_net" ;;
	esac
	_rsrp=$(_tj RSRP | tr -cd '0-9-')
	_sinr=$(_tj SINR | tr -cd '0-9.-')
	_rssi=$(_tj RSSI | tr -cd '0-9-')
	_bars=$(_tj signalStrength | tr -cd '0-9')
	_pct=""; [ -n "$_bars" ] && _pct=$(( _bars * 20 )) && [ "$_pct" -gt 100 ] && _pct=100
	_sp=$(sig_percent "$_ntype" "$_rsrp" "" "$_sinr" "" "" "$_rssi")
	[ -n "$_sp" ] && _pct="$_sp"
	_tb=$(_tj networkFrequencyBand | sed -n 's/.*[Bb]and *\([0-9][0-9]*\).*/\1/p')
	_tpband=""; [ -n "$_tb" ] && _tpband="B$_tb"
	_reg=0
	[ "$(printf '%s' "$_r" | jsonfilter -e '@.connectStatus.status' 2>/dev/null)" = "1" ] && _reg=1
	_csq=""
	if [ -n "$_rssi" ]; then
		_csq=$(( ( _rssi + 113 ) / 2 ))
		[ "$_csq" -lt 0 ] && _csq=0; [ "$_csq" -gt 31 ] && _csq=31
	fi
	_bat=$(printf '%s' "$_r" | jsonfilter -e '@.batteryInfo.battery' 2>/dev/null | tr -cd '0-9')
	_chg=$(printf '%s' "$_r" | jsonfilter -e '@.batteryInfo.isCharge' 2>/dev/null)
	[ "$_chg" = true ] && _chg=1 || _chg=0
	_ctime=$(printf '%s' "$_r" | jsonfilter -e '@.networkConfig.networkInfo.connectTime' 2>/dev/null | tr -cd '0-9')
	[ "$_reg" = 1 ] || _ctime=""
	_ct_str="-"
	if [ -n "$_ctime" ]; then
		_ct_str=$(printf "%dd, %02d:%02d:%02d" \
			$(( _ctime / 86400 )) $(( _ctime / 3600 % 24 )) \
			$(( _ctime / 60 % 60 )) $(( _ctime % 60 )))
	fi
	_model="Tenda $(_tj productName)"
	printf '{'
	printf '"backend":"hilink",'
	printf '"cport":"%s",' "$_a"
	_web_identity "$_HLP"
	printf '"modem":"%s",' "$(jsafe "$_model")"
	printf '"web_auth":"%s",' "$([ -s "$CACHE_DIR/tendaauth_$(_sk "$_a" "$_HLP")" ] && echo ok || echo open)"
	printf '"imei":"%s","imsi":"%s","iccid":"%s",' "$(_tj IMEI)" "$(_tj IMSI)" "$(_tj ICCID)"
	printf '"firmware":"%s","phone":"",' "$(jsafe "$(_tj softwareVersion)")"
	printf '"operator_name":"%s",' "$(jsafe "$(_tj profileName)")"
	printf '"operator_mcc":"","operator_mnc":"",'
	printf '"registration":"%s",' "$_reg"
	_tmode="$_ntype"
	[ "$_ntype" = LTE ] && [ -n "$_tpband" ] && _tmode="LTE $_tpband"
	printf '"mode":"%s",' "$(jsafe "$_tmode")"
	printf '"signal":"%s",' "$_pct"
	printf '"rsrp":"%s","rsrq":"","sinr":"%s","rssi":"%s",' "$_rsrp" "$_sinr" "$_rssi"
	printf '"cid_dec":"","cid_hex":"","lac_hex":"",'
	printf '"pci":"","pband":"%s","enbid":"",' "$_tpband"
	printf '"ipaddr":"%s",' "$(_tj wanIp)"
	printf '"battery":"%s","battery_charging":"%s","hl_modes":"1",' "$_bat" "$_chg"
	[ -n "$_ctime" ] && printf '"conn_time":"%s","conn_time_sec":"%s",' "$_ct_str" "$_ctime"
	printf '"csq":"%s",' "$_csq"
	printf '"conn_status":"%s"' "$([ "$_reg" = 1 ] && echo connected || echo disconnected)"
	printf '}\n'
}

zte_metrics_json() {
	_HLP=$(_hl_path "$1")
	_hl_ctx "$_HLP" || return 1
	_a="$_HC_A"
	_zm_cmd="modem_main_state,ppp_status,network_type,network_provider,network_provider_fullname,signalbar,lte_rsrp,lte_rsrq,lte_rssi,lte_snr,rssi,rscp,ecio,cell_id,lac_code,rmcc,rmnc,hmcc,hmnc,wan_ipaddr,ipv6_wan_ipaddr,imei,msisdn,sim_imsi,iccid,ziccid,wa_inner_version,cr_version,wan_apn,lte_pci,lte_band,wan_active_band,hardware_version,battery_vol_percent,battery_charging,realtime_time,realtime_rx_bytes,realtime_tx_bytes,nv_rsrp,nv_rsrq,nv_sinr,nv_pci,nv_arfcn,mcc,mnc,tac_code,rsrq,Z_SINR"
	_z_mt60=""
	if olax_mt60_usb "$_HLP"; then
		_z_mt60=1
		_zm_cmd="$_zm_cmd,rsrp,rsrq,sinr"
	fi
	_r=$(_zte_get "$_a" "$_zm_cmd" "$_HLP")
	case "$_r" in
		*'"modem_main_state"'*|*'"ppp_status"'*) ;;
		*)
		    _zm_m="/tmp/5gmodem/zteapi_$(echo "$_a" | tr -c 'A-Za-z0-9' '_')"
		    if [ ! -f "$_zm_m" ]; then
			: > "$_zm_m"
			logger -t 5gmodem "hilink(zte): $_a did not answer $(_zte_getpath "$_a" "$_HLP") (first 120 chars: $(printf '%s' "$_r" | tr '\n' ' ' | head -c 120))"
		    fi
		    return 1 ;;
	esac
	# The Linux adapter can decode the full reply once for all _zj lookups.
	if command -v _zj_prepare >/dev/null 2>&1; then _zj_prepare "$_r" || return 1; fi
	_zm_signal="$(_zj "$_r" lte_rsrp)$(_zj "$_r" rssi)"
	[ -z "$_z_mt60" ] || _zm_signal="$_zm_signal$(_zj "$_r" rsrp)"
	case "$_zm_signal" in
		'')
			rm -f "$CACHE_DIR/ztestok_$(_sk "$_a" "$_HLP")"
			# Choose the firmware's advertised encoding before sending the
			# password. A refusal must never trigger a second login.
			_zm_tokf="$CACHE_DIR/ztestok_$(_sk "$_a" "$_HLP")"
			if [ ! -f "$_zm_tokf.fail" ] && [ ! -f "$_zm_tokf.sha256" ] && [ ! -f "$_zm_tokf.b64" ] && [ -n "$(_zj "$_r" wa_inner_version)" ]; then
				_zm_src=$(_hl_src "$_a" "$_HLP")
				_zm_cfg=$(curl -s --max-time 3 ${_zm_src:+--interface "$_zm_src"} -A "$UA" "http://$_a/js/config/ufi/mfxxx/config.js" 2>/dev/null)
				case "$_zm_cfg" in
					*PASSWORD_ENCODE_NEW:!1*|*PASSWORD_ENCODE_NEW:false*) : > "$_zm_tokf.b64" ;;
				esac
			fi
			if _zte_login "$_a" "$_HLP" >/dev/null 2>&1; then
				_r2=$(_zte_get "$_a" "$_zm_cmd" "$_HLP")
				case "$_r2" in *'"modem_main_state"'*|*'"ppp_status"'*)
					_r="$_r2"
					if command -v _zj_prepare >/dev/null 2>&1; then _zj_prepare "$_r" || return 1; fi ;;
				esac
			fi ;;
	esac
	_model="ZTE"
	case "$(_vidpid_for "$_HLP")" in 19d2:*|"") ;; *) _model="" ;; esac
	_ntype=$(_zj "$_r" network_type)
	_op=$(_zj "$_r" network_provider_fullname)
	[ -n "$_op" ] || _op=$(_zj "$_r" network_provider)
	_bars=$(_zj "$_r" signalbar | tr -cd '0-9')
	_pct=""; [ -n "$_bars" ] && _pct=$(( _bars * 20 )) && [ "$_pct" -gt 100 ] && _pct=100
	_rsrp=$(_zj "$_r" lte_rsrp | grep -oE -- '-?[0-9]+(\.[0-9]+)?' | head -1)
	_rsrq=$(_zj "$_r" lte_rsrq | tr -cd '0-9.-')
	[ -n "$_rsrq" ] || _rsrq=$(_zj "$_r" rsrq | tr -cd '0-9.-')
	_sinr=$(_zj "$_r" lte_snr | tr -cd '0-9.-')
	[ -n "$_sinr" ] || _sinr=$(_zj "$_r" Z_SINR | tr -cd '0-9.-')
	_rssi=$(_zj "$_r" lte_rssi | grep -oE -- '-?[0-9]+' | head -1)
	if [ -n "$_z_mt60" ]; then
		case "$_ntype" in *LTE*)
			[ -n "$_rsrp" ] || _rsrp=$(_zj "$_r" rsrp | tr -cd '0-9.-')
			[ -n "$_rsrq" ] || _rsrq=$(_zj "$_r" rsrq | tr -cd '0-9.-')
			[ -n "$_sinr" ] || _sinr=$(_zj "$_r" sinr | awk '/^-?[0-9]+$/ && $0 >= -200 && $0 <= 300 { print $0 / 10 }')
		esac
	fi
	[ -n "$_rssi" ] && [ "$_rssi" = "$_rsrp" ] && _rssi=""
	case "$_ntype" in *LTE*)
		_znv=$(_zj "$_r" nv_rsrp | tr -cd '0-9')
		[ -z "$_rsrp" ] && [ -n "$_znv" ] && [ "$_znv" -gt 0 ] && [ "$_znv" -le 97 ] && _rsrp=$(( _znv - 141 ))
		_znv=$(_zj "$_r" nv_rsrq | tr -cd '0-9')
		[ -z "$_rsrq" ] && [ -n "$_znv" ] && [ "$_znv" -le 40 ] && _rsrq=$(awk -v v="$_znv" 'BEGIN { printf "%.1f", (v - 40) / 2 }')
		_znv=$(_zj "$_r" nv_sinr | tr -cd '0-9-')
		[ -z "$_sinr" ] && [ -n "$_znv" ] && _sinr="$_znv" ;;
	esac
	_sp=$(sig_percent "$_ntype" "$_rsrp" "$_rsrq" "$_sinr" "" "" "$_rssi")
	[ -n "$_sp" ] && _pct="$_sp"
	[ -n "$_rssi" ] || _rssi=$(_zj "$_r" rssi | grep -oE -- '-?[0-9]+' | head -1)
	[ -n "$_rssi" ] && [ "$_rssi" = "$_rsrp" ] && _rssi=""
	_cid_hex=$(_zj "$_r" cell_id)
	_cid=""; [ -n "$_cid_hex" ] && _cid=$(printf '%d' "0x$_cid_hex" 2>/dev/null)
	_lac=$(_zj "$_r" lac_code)
	case "$_lac" in ''|0|0000)
		_ztac=$(_zj "$_r" tac_code | tr -cd '0-9')
		[ -n "$_ztac" ] && [ "$_ztac" -gt 0 ] && _lac=$(printf '%X' "$_ztac") ;;
	esac
	_zenb=""
	case "$_ntype" in *LTE*) [ -n "$_cid" ] && _zenb=$(( _cid >> 8 )) ;; esac
	_zpci=$(_zj "$_r" lte_pci | tr -cd '0-9')
	case "$_ntype" in *LTE*) [ -n "$_zpci" ] || _zpci=$(_zj "$_r" nv_pci | tr -cd '0-9') ;; esac
	_zearfcn=""; case "$_ntype" in *LTE*) _zearfcn=$(_zj "$_r" nv_arfcn | tr -cd '0-9') ;; esac
	_zband=$(_zj "$_r" lte_band | sed -nE 's/^(B|Band *)?([0-9]{1,3})$/\2/p')
	[ -n "$_zband" ] || _zband=$(_zj "$_r" wan_active_band | sed -n 's/^LTE[^0-9]*\([0-9][0-9]*\).*/\1/p')
	# The MT60's band_reg may keep the old band after a handover or RAT change.
	_zpband=""; [ -n "$_zband" ] && _zpband="B$_zband"
	_mcc=$(_zj "$_r" rmcc); [ -n "$_mcc" ] || _mcc=$(_zj "$_r" hmcc)
	_mnc=$(_zj "$_r" rmnc); [ -n "$_mnc" ] || _mnc=$(_zj "$_r" hmnc)
	[ -n "$_mcc" ] || _mcc=$(_zj "$_r" mcc | tr -cd '0-9')
	[ -n "$_mnc" ] || _mnc=$(_zj "$_r" mnc | tr -cd '0-9')
	_wanip=$(_zj "$_r" wan_ipaddr)
	_imei=$(_zj "$_r" imei)
	_imsi=$(_zj "$_r" sim_imsi)
	_iccid=$(_zj "$_r" iccid)
	[ -n "$_iccid" ] || _iccid=$(_zj "$_r" ziccid)
	_fw=$(_zj "$_r" wa_inner_version)
	[ -n "$_fw" ] || _fw=$(_zj "$_r" cr_version)
	_phone=$(_zj "$_r" msisdn)
	_mfm=$(printf '%s' "$_fw" | grep -oE 'MF[0-9]+[A-Za-z]*' | head -1 | sed 's/V$//')
	[ -n "$_mfm" ] || _mfm=$(_zj "$_r" hardware_version | grep -oE 'MF[0-9]+[A-Za-z]*' | head -1 | sed 's/V$//')
	case "$_fw" in
		OLAX_*|*_OLAX_*)
			_model="Olax"
			[ -n "$_mfm" ] || _mfm=$(printf '%s' "$_fw" | sed -n 's/.*OLAX_\([A-Za-z][0-9][A-Za-z0-9]*\).*/\1/p')
			[ -n "$_mfm" ] || _mfm=$(printf '%s' "$_fw" | grep -oE '^[A-Z]{1,4}[0-9]+' | head -1) ;;
	esac
	# OEM clones without "MF" in the strings: the model is the head of hardware_version
	# (GW510U-MB_B -> GW510-U, the name AT+CGMM reports).
	if [ -z "$_mfm" ]; then
		_mfm=$( { _zj "$_r" hardware_version; printf '%s\n' "$_fw"; } | grep -oE '^[A-Z]{2,}[0-9]{2,}[A-Z]*' | head -1)
		case "$_mfm" in GW510U) _mfm="GW510-U" ;; esac
	fi
	[ -n "$_mfm" ] && _model="${_model:+$_model }$_mfm"
	[ -n "$_z_mt60" ] && _model="Olax MT60"
	_zbat=$(_zj "$_r" battery_vol_percent | tr -cd '0-9')
	_zchg=$(_zj "$_r" battery_charging | tr -cd '0-9')
	[ -n "$_zbat" ] || _zbat=$(zx_battery "$_HLP")
	_zat_ok="" _z_web_radio="" _zec=""
	if [ -z "$_z_mt60" ] && command -v profile_get >/dev/null 2>&1; then
		_z_web_radio=$(profile_get "$(_vidpid_for "$_HLP")" web_radio)
	fi
	case "$_z_mt60:$_z_web_radio" in
		:mtk)
			_zat_fresh=1
			_zat=$(mtk_cell "$_a" "$_HLP") || _zat_fresh=""
			_zes=$(printf '%s\n' "$_zat" | sed -n 's/^+ECSQ: *//p' | head -1)
			if [ -n "$_zes" ]; then
				_zat_ok=1
				read -r _zq1 _zq2 _zq3 <<ZQ_EOF
$(printf '%s' "$_zes" | awk -F, '{
					q=$6; p=$7; n=$9
					printf "%s %s %s", (q<=0 && q>-200 ? sprintf("%.1f", q/4) : "-"), (p<0 && p>-700 ? sprintf("%.0f", p/4) : "-"), (n!=32767 && n>-200 && n<400 ? sprintf("%.1f", n/4) : "-") }')
ZQ_EOF
				[ "$_zq1" != "-" ] && _rsrq="$_zq1"
				[ "$_zq2" != "-" ] && _rsrp="$_zq2"
				[ "$_zq3" != "-" ] && _sinr="$_zq3"
				_zcs=$(printf '%s\n' "$_zat" | sed -n 's/^+CSQ: *\([0-9]*\).*/\1/p' | head -1)
				[ -n "$_zcs" ] && [ "$_zcs" -lt 99 ] && _rssi=$(( _zcs * 2 - 113 ))
				_zec=$(printf '%s\n' "$_zat" | sed -n 's/^+ECELL: *//p' | head -1 | tr -d '"')
				if [ -n "$_zec" ]; then
					read -r _zc1 _zc2 _zc3 _zc4 _zc5 <<ZC_EOF
$(printf '%s' "$_zec" | awk -F, '{ print $3, $4, $7, $5, $6 }')
ZC_EOF
					case "$_zc1" in ''|*[!0-9A-Fa-f]*|0FFFFFFF) ;; *)
						_cid_hex="$_zc1"; _cid=$(printf '%d' "0x$_zc1" 2>/dev/null); _zenb=$(( _cid >> 8 )) ;;
					esac
					case "$_zc2" in ''|*[!0-9A-Fa-f]*|FFFF) ;; *) _lac="$_zc2" ;; esac
					case "$_zc3" in ''|*[!0-9]*) ;; *) [ "$_zc3" -lt 504 ] && _zpci="$_zc3" ;; esac
					case "$_zc4" in [0-9][0-9][0-9]) [ -n "$_mcc" ] || _mcc="$_zc4" ;; esac
					case "$_zc5" in [0-9]|[0-9][0-9]|[0-9][0-9][0-9])
						[ -n "$_mnc" ] || _mnc=$(printf '%02d' "$_zc5") ;; esac
				fi
				_sp=$(sig_percent "$_ntype" "$_rsrp" "$_rsrq" "$_sinr" "" "" "$_rssi")
				[ -n "$_sp" ] && _pct="$_sp"
			fi ;;
	esac
	_zstate=$(_zj "$_r" modem_main_state)
	_zx_nosim=""
	case "$_zstate" in
		modem_sim_undetected|modem_sim_destroy|modem_destroy) _zx_nosim=1 ;;
	esac
	_pps=$(_zj "$_r" ppp_status)
	# ZX297520 in debug mode (0581/0536): the web API of OEM clones (GW510-U) leaves the network
	# type, operator, cell and RSRQ empty and reports ppp_disconnected on a working link.
	# The AT port has them: +ZEMSCIQ: 1,<act>,<cellid>,<rac>,<tac>,"<plmn>",<pci>,<earfcn>,<band>,
	# <rsrp+141>,<(rsrq+20)*2>,... (one command per request: the firmware runs only the first of a chain).
	usb_web_profile "$(_vidpid_for "$_HLP")"
	_zx_mode=$USB_WEB_MODE
	case "$_zx_mode" in hybrid)
		_zx_sec="$CFG.m_$(echo "$_HLP" | sed 's/[^A-Za-z0-9]/_/g')"
		_zx_noat=$(uci -q get "$_zx_sec.no_at")
		_zxp=""
		[ "$_zx_noat" = 1 ] || _zxp=$(uci -q get "$_zx_sec.at_port")
		_zxe=""; _zxc="$CACHE_DIR/zxat_$(_tk "$_HLP")"
		[ -n "$_zxp" ] && [ -c "$_zxp" ] && _zxe=$(at_query "$_zxp" "AT+ZEMSCIQ=1" 4 3 2>/dev/null \
			| tr -d '\r"' | sed -n 's/^+ZEMSCIQ: *1,//p' | head -1)
		# During a cell search ZEMSCIQ may describe a candidate cell even
		# though the modem has dropped all data contexts.
		_zxctx=""
		if [ -z "$_zx_nosim" ] && [ "$_ntype" = "No Service" ] && [ -n "$_zxe" ]; then
			_zxctx=$(at_query "$_zxp" "AT+CGACT?" 4 3 2>/dev/null | tr -d '\r ' \
				| sed -n 's/^+CGACT:[0-9][0-9]*,\([01]\)$/\1/p')
			case "$_zxctx" in *1*) _pps=ppp_connected ;; *0*) _zxe="" ;; *) _zxctx=unknown ;; esac
		fi
		# The port is often busy (the alignment page polls every 2 s, SMS reads, other polls):
		# then the last AT reading, up to 30 s old, stands in, instead of the card losing
		# SINR, RSRQ and the cell for that round.
		_zxold=""
		if [ "$_zx_noat" != 1 ] && [ -z "$_zx_nosim$_zxe" ] && [ -s "$_zxc" ] && [ "$_ntype" != "No Service" ]; then
			read -r _zxt _zxe _zxs _zxr _zxpp < "$_zxc"
			case "$_zxt" in ''|*[!0-9]*) _zxe="" ;; *) [ $(( $(uptime_s) - _zxt )) -le 30 ] && _zxold=1 || _zxe="" ;; esac
		fi
		if [ -n "$_zxe" ]; then
			IFS=, read -r _zx_act _zx_ci _zx_rac _zx_tac _zx_plmn _zx_pci _zx_arfcn _zx_band _zx_rsrp _zx_rsrq _zx_rest <<ZX_EOF
$_zxe
ZX_EOF
			case "$_zx_band" in ''|*[!0-9]*|0) _zx_band="" ;; esac
			if [ -n "$_zx_band" ]; then
				[ -n "$_zx_nosim" ] || case "$_ntype" in ''|*"No Service"*|*Limited*) _ntype="LTE" ;; esac
				[ -n "$_zpband" ] || _zpband="B$_zx_band"
				case "$_zx_ci" in ''|*[!0-9]*) ;; *)
					[ "$_zx_ci" -gt 0 ] && { _cid="$_zx_ci"; _cid_hex=$(printf '%X' "$_zx_ci"); _zenb=$(( _zx_ci >> 8 )); } ;;
				esac
				case "$_zx_tac" in ''|*[!0-9]*) ;; *) [ "$_zx_tac" -gt 0 ] && _lac=$(printf '%X' "$_zx_tac") ;; esac
				case "$_zx_pci" in ''|*[!0-9]*) ;; *) [ "$_zx_pci" -lt 504 ] && _zpci="$_zx_pci" ;; esac
				case "$_zx_arfcn" in ''|*[!0-9]*) ;; *) _zearfcn="$_zx_arfcn" ;; esac
				case "$_zx_rsrp" in ''|*[!0-9]*) ;; *) [ "$_zx_rsrp" -gt 0 ] && [ "$_zx_rsrp" -le 97 ] && _rsrp=$(( _zx_rsrp - 141 )) ;; esac
				case "$_zx_rsrq" in ''|*[!0-9]*) ;; *) [ "$_zx_rsrq" -le 34 ] && _rsrq=$(awk -v v="$_zx_rsrq" 'BEGIN { printf "%.1f", v / 2 - 20 }') ;; esac
				if [ -z "$_zx_nosim" ]; then
					case "$_zx_plmn" in [0-9][0-9][0-9][0-9][0-9]|[0-9][0-9][0-9][0-9][0-9][0-9])
						[ -n "$_mcc" ] || _mcc="${_zx_plmn%"${_zx_plmn#???}"}"
						[ -n "$_mnc" ] || _mnc="${_zx_plmn#???}" ;;
					esac
					# network_provider may hold the bare PLMN ("25020"): resolve it to a name.
					case "$_op" in *[!0-9]*) ;; *) _op="" ;; esac
					if [ -z "$_op" ] && [ -n "$_mcc$_mnc" ]; then
						_op=$(opname_pretty "$_mcc$_mnc" "")
						_zob=$(opname_brand "$_imsi") && _op="$_zob"
					fi
				fi
				# +ZSINR / +ZRSSI print values as integer,tenth pairs: "+ZSINR: 28,5,27,7,..." = 28.5 dB first.
				if [ -n "$_zxold" ]; then
					[ -n "$_sinr" ] || { [ "$_zxs" = - ] || _sinr="$_zxs"; }
					[ -n "$_rssi" ] || { [ "$_zxr" = - ] || _rssi="$_zxr"; }
				fi
				if [ -z "$_sinr" ] && [ -z "$_zxold" ]; then
					_sinr=$(at_query "$_zxp" "AT+ZSINR" 4 3 2>/dev/null | tr -d '\r ' \
						| sed -n 's/^+ZSINR:\(-\{0,1\}[0-9]\{1,2\}\),\([0-9]\),.*/\1.\2/p' | head -1)
				fi
				if [ -z "$_rssi" ] && [ -z "$_zxold" ]; then
					_rssi=$(at_query "$_zxp" "AT+ZRSSI" 4 3 2>/dev/null | tr -d '\r ' \
						| sed -n 's/^+ZRSSI:\(-[0-9]\{2,3\}\),[0-9],.*/\1/p' | head -1)
				fi
				_sp=$(sig_percent "$_ntype" "$_rsrp" "$_rsrq" "$_sinr" "" "" "$_rssi")
				[ -n "$_sp" ] && _pct="$_sp"
				if [ "$_pps" != ppp_connected ] && [ -z "$_zx_nosim$_zxold$_zxctx" ]; then
					at_query "$_zxp" "AT+CGACT?" 4 3 2>/dev/null | tr -d '\r ' | grep -q '^+CGACT:[0-9]*,1' \
						&& _pps=ppp_connected
				fi
				[ -n "$_zxold" ] && [ "$_zxpp" = ppp_connected ] && _pps=ppp_connected
				[ -n "$_zxold$_zx_nosim" ] || printf '%s %s %s %s %s\n' "$(uptime_s)" "$_zxe" "${_sinr:--}" "${_rssi:--}" "$_pps" > "$_zxc"
				case "$_wanip" in ''|0.0.0.0)
					[ "$_pps" = ppp_connected ] && _wanip=$(zx_wanip "$_HLP") ;;
				esac
			fi
		fi
		# GW510-U can keep five bars and the previous PPP state while
		# searching. A fresh AT serving band above takes precedence.
		if [ "$_ntype" = "No Service" ]; then
			_pct=0
			_pps=ppp_disconnected
		fi ;;
	esac
	# A missing or failed SIM overrides stale web identity and session data.
	# Keep fresh RF readings from the emergency cell, never cache its PLMN.
	if [ -n "$_zx_nosim" ]; then
		_op=""; _mcc=""; _mnc=""; _imsi=""; _iccid=""; _phone=""
		_pps=ppp_disconnected; _wanip=""
		if [ "$_zx_mode" = hybrid ] && [ -f "$_zxc" ]; then rm -f "$_zxc"; fi
	fi
	case "$_wanip" in ''|0.0.0.0)
		if [ "$_pps" = ppp_connected ]; then
			case "$_HC_S" in
				*.*.*.*) _wanip="$_HC_S" ;;
				*) [ -n "$_HC_D" ] && _wanip=$(ip -4 addr show dev "$_HC_D" 2>/dev/null | sed -n 's|.*inet \([0-9.]*\)/.*|\1|p' | head -1) ;;
			esac
		fi ;;
	esac
	_wanip6=""
	if [ "$_pps" = ppp_connected ]; then
		[ ! -r "$RES/extip-common.sh" ] || . "$RES/extip-common.sh"
		[ -z "$_HC_D" ] || _wanip6=$(_global6_for "$_HC_D")
		if [ -z "$_wanip6" ]; then
			_zw6=$(_zj "$_r" ipv6_wan_ipaddr)
			case "$_zw6" in
				[23]???:*) [ "$(_parse6 "$_zw6")" = "$_zw6" ] && _wanip6="$_zw6" ;;
			esac
		fi
	fi
	_reg=0
	if [ "$_pps" = "ppp_connected" ]; then
		if [ -n "$_mcc" ] && [ "$_mcc" = "$(_zj "$_r" hmcc)" ]; then _reg=1; else _reg=5; fi
		[ -z "$(_zj "$_r" hmcc)" ] && _reg=1
	fi
	case "$_zstate" in
		modem_waitpin) _reg="SIM PIN required" ;;
		modem_waitpuk) _reg="SIM PUK required" ;;
		modem_imsi_waitnck) _reg="Network personalization PIN required" ;;
		modem_sim_undetected) _reg="SIM not inserted" ;;
		modem_sim_destroy|modem_destroy) _reg="SIM failure" ;;
	esac
	_csq=""
	if [ -n "$_rssi" ]; then
		_csq=$(( ( _rssi + 113 ) / 2 ))
		[ "$_csq" -lt 0 ] && _csq=0; [ "$_csq" -gt 31 ] && _csq=31
	fi
	printf '{'
	printf '"backend":"hilink",'
	printf '"cport":"%s",' "$_a"
	_web_identity "$_HLP"
	printf '"modem":"%s",' "$(jsafe "$_model")"
	printf '"imei":"%s","imsi":"%s","iccid":"%s",' "$_imei" "$_imsi" "$_iccid"
	printf '"firmware":"%s","phone":"%s",' "$(jsafe "$_fw")" "$(jsafe "$_phone")"
	printf '"operator_name":"%s",' "$(jsafe "$_op")"
	printf '"operator_mcc":"%s","operator_mnc":"%s",' "$_mcc" "$_mnc"
	printf '"registration":"%s",' "$_reg"
	# PPP (or CGACT on a hybrid) confirms a session even if the firmware
	# omits realtime_time and both traffic counters. A USB address alone cannot.
	case "$_reg" in 1|5) printf '"data_connected":true,' ;; *) printf '"data_connected":false,' ;; esac
	if [ -n "$_zec" ] && [ -n "$_zat_fresh" ] && [ -n "$_zat_ok" ] && [ "$_zx_nosim" != 1 ]; then
		case "$_ntype" in *LTE*)
			_zdist=$(printf '+ECELL: %s\n' "$_zec" | awk -v short_ecell=1 -v cid_now="$_cid" -v pci="$_zpci" -f "$RES/lte-ta.awk")
			[ -z "$_zdist" ] || printf '"bs_distance":"%s",' "$_zdist" ;;
		esac
	fi
	_zmode="$_ntype"
	case "$_ntype" in *LTE*) [ -n "$_zpband" ] && _zmode="$_ntype $_zpband" ;; esac
	printf '"mode":"%s",' "$(jsafe "$_zmode")"
	printf '"signal":"%s",' "$_pct"
	printf '"rsrp":"%s","rsrq":"%s","sinr":"%s","rssi":"%s",' \
		"$_rsrp" "$_rsrq" "$_sinr" "$_rssi"
	printf '"cid_dec":"%s","cid_hex":"%s","lac_hex":"%s",' "$_cid" "$_cid_hex" "$_lac"
	printf '"pci":"%s","pband":"%s","enbid":"%s",' "$_zpci" "$_zpband" "$_zenb"
	[ -n "$_zearfcn" ] && printf '"earfcn":"%s",' "$_zearfcn"
	printf '"ipaddr":"%s",' "$_wanip"
	[ -n "$_wanip6" ] && printf '"ipaddr6":"%s",' "$_wanip6"
	case "$_ntype:$_lac" in *LTE*:[0-9A-Fa-f]*) _ztd=$(printf '%d' "0x$_lac" 2>/dev/null) && [ "$_ztd" -gt 0 ] && printf '"tac_dec":"%s",' "$_ztd" ;; esac
	_zapn=$(_zj "$_r" wan_apn)
	[ -n "$_zapn" ] && printf '"iface_apn":"%s",' "$(jsafe "$_zapn")"
	printf '"csq":"%s",' "$_csq"
	printf '"battery":"%s","battery_charging":"%s","hl_modes":"1",' "$_zbat" "$_zchg"
	if [ -n "$_z_mt60" ] && [ -z "$_rssi" ]; then
		printf '"na":"csq rssi",'
	fi
	case "$_z_mt60:$_z_web_radio" in
		:mtk)
			[ -n "$_zat_ok" ] || printf '"na":"csq rssi sinr rsrq pband",'
			_ztm=$(mtk_temps "$_a" "$_HLP")
			[ -n "$_ztm" ] && printf '"temps":"%s",' "$_ztm" ;;
	esac
	_zct=$(_zj "$_r" realtime_time | awk '/^[0-9]+$/ { printf "%.0f", $0 + 0 }')
	_zrx=$(_zj "$_r" realtime_rx_bytes | tr -cd '0-9')
	_ztx=$(_zj "$_r" realtime_tx_bytes | tr -cd '0-9')
	case "$_pps:$_zx_mode" in
		ppp_connected:hybrid)
			if [ -z "$_zct" ] || [ -z "$_zrx" ] || [ -z "$_ztx" ]; then
				_zstats=$(zx_wan_stats "$_HLP")
				IFS='|' read -r _zsec _zdown _zup <<-EOF
					$_zstats
				EOF
				_zct=${_zct:-$_zsec}
				_zrx=${_zrx:-$_zdown}
				_ztx=${_ztx:-$_zup}
			fi ;;
	esac
	if [ -n "$_zct" ] && [ "$_pps" = ppp_connected ]; then
		printf '"conn_time":"%s","conn_time_sec":"%s",' "$(printf "%dd, %02d:%02d:%02d" \
			$(( _zct / 86400 )) $(( _zct / 3600 % 24 )) $(( _zct / 60 % 60 )) $(( _zct % 60 )))" "$_zct"
	fi
	[ -n "$_zrx$_ztx" ] && printf '"rx":"%s","tx":"%s",' "$(_human "$_zrx")" "$(_human "$_ztx")"
	[ -n "$_zrx" ] && printf '"rx_bytes":"%s",' "$_zrx"
	[ -n "$_ztx" ] && printf '"tx_bytes":"%s",' "$_ztx"
	printf '"conn_status":"%s"' "$_pps"
	printf '}\n'
}

# $2: modem path, as in the ZTE helpers.
# MM200-1 exposes two small, read-only XML documents. Only consume fields
# with known units. dsc and onex have no confirmed signal scale.
_mm200_bytes() {
	awk 'NF==2 && $1 ~ /^[0-9]+([.][0-9]+)?$/ {
		n=index("BKMG",substr($2,1,1))
		if ($2=="Bytes") n=1
		else if ($2 !~ /^[KMG]Bytes$/) exit
		bytes=$1; while (--n>0) bytes*=1024; printf "%.0f", bytes
	}'
}

# Only query device-local status endpoints. A shared USB ID is not a
# sufficient reason to log in, send messages or change settings.
_ufi_read() {
	curl -q -fsS --noproxy '*' --max-time 2 --max-filesize 65536 --interface "$_HC_S" \
		-H 'X-Requested-With: XMLHttpRequest' -d "{\"funcNo\":$1}" "http://$_HC_A/ajax" 2>/dev/null
}

_ufi_field() {
	printf '%s' "$1" | jsonfilter -e "@.results[0].$2" 2>/dev/null
}

_ufi_metrics() {
	local status state mode op info dbm fw bars pct traffic rx tx connected=false reg=0 name=UFI
	status=$(_ufi_read 1001) || return 1
	state=$(_ufi_field "$status" netstatus)
	case "$state" in Connected) connected=true; reg=1 ;; Disconnected|Connecting) ;; *) return 1 ;; esac
	mode=$(_ufi_field "$status" netmode)
	case "$mode" in LTE|WCDMA|UMTS|HSPA|GSM|EDGE|4G|3G|2G) ;; UNKNOWN) mode=- ;; *) return 1 ;; esac
	op=$(_ufi_field "$status" oper)
	bars=$(_ufi_field "$status" rssi)
	info=$(_ufi_read 1029) || info=
	dbm=$(_ufi_field "$info" dbm | sed -n 's/^ *\(-[0-9][0-9]*\) *dBm *$/\1/p')
	fw=$(_ufi_field "$info" fwversion)
	case "$fw" in UZ801*) name=UZ801 ;; esac
	case "$bars" in [0-5]) pct=$((bars * 20)) ;; *) pct=- ;; esac
	printf '{"backend":"hilink","modem":"%s","cport":"%s",' "$name" "$_HC_A"
	_web_identity "$1"
	printf '"mode":"%s","firmware":"%s","signal":"%s",' "$mode" "$(jsafe "$fw")" "$pct"
	if [ "$dbm" -ge -140 ] 2>/dev/null && [ "$dbm" -le -20 ]; then printf '"rssi":"%s",' "$dbm"; fi
	if [ "$connected" = true ]; then
		traffic=$(_ufi_read 1003) || traffic=
		rx=$(_ufi_field "$traffic" down_bytes)
		tx=$(_ufi_field "$traffic" up_bytes)
		printf '%s %s\n' "$rx" "$tx" | awk 'NF==2 && $1~/^[0-9]+$/ && $2~/^[0-9]+$/ && length($1)<=12 && length($2)<=12 {printf "\"rx_bytes\":\"%.0f\",\"tx_bytes\":\"%.0f\",",$1*1024,$2*1024}'
		printf '"operator_name":"%s",' "$(jsafe "$op")"
	fi
	printf '"registration":"%s","data_connected":%s}\n' "$reg" "$connected"
}

# Require a fresh Mobile.Router response before accessing its optional API.
# Never use Huawei actions or submit credentials on a shared USB identifier.
_mark_request() {
	local endpoint=$1
	shift
	curl -q -fsS --noproxy '*' --max-time 3 --max-filesize 131072 --interface "if!$_HC_D" \
		"$@" "http://$_HC_A/$endpoint" 2>/dev/null
}

_mark_ready() {
	local home product
	_hl_ctx "$1" && [ -n "$_HC_D" ] || return 1
	product=$(cat "/sys/bus/usb/devices/$1/product" 2>/dev/null)
	case "$product" in Android|M150-4|MF150-4) ;; *) return 1 ;; esac
	home=$(_mark_request mark_home.w.xml) || return 1
	case "$home" in *'<status>'*'<rssi_info>'*'</status>'*) ;; *) return 1 ;; esac
	case "$home" in *'<cell_info>'*'</cell_info>'*) ;; *) return 1 ;; esac
}

_mark_parse_sms() {
	LC_ALL=C awk -v box="$1" '
	function field(k, t,a,b) {
		a=index($0,"<"k">"); if (!a) return ""
		t=substr($0,a+length(k)+2); b=index(t,"</"k">")
		if (!b) return ""
		t=substr(t,1,b-1)
		if (t~/^<!\[CDATA\[/ && t~/\]\]>$/) t=substr(t,10,length(t)-12)
		return t
	}
	function esc(t, i,c,s) {
		for(i=1;i<=length(t);i++){
			c=substr(t,i,1)
			if(c=="\\" || c=="\"") s=s "\\"
			s=s (c~/[[:cntrl:]]/?" ":c)
		}
		return s
	}
	{raw=raw $0 "\n"}
	END {
		n=split(raw,rows,"<sms_id>")
		for (i=2;i<=n;i++) {
			$0="<sms_id>" rows[i]
			id=field("sms_id"); src=field("sms_src"); body=field("sms_body"); stamp=field("sms_time")
			if (id!~/^[0-9]+$/ || id+0>=100000 || src!~/^1,/ || body!~/^1,/ || !stamp || seen[id+0]++) exit 1
			printf "%s{\"index\":%d,\"sender\":\"%s\",\"timestamp\":\"%s\",\"reference\":0,\"part\":1,\"total\":1,\"content\":\"%s\"}",i==2?"":",",box*100000+id,esc(substr(src,3)),esc(stamp),esc(substr(body,3))
		}
	}'
}

_mark_sms() {
	local box page=0 count part list payload n
	_mark_ready "$2" || return 1
	case "$1" in in) box=0 ;; out) box=1 ;; *) return 1 ;; esac
	while [ "$page" -lt 10 ]; do
		payload=$(_mark_request wxml/sms_box.xml -d "href=$box&page=$page") || return 1
		n=$(printf '%s' "$payload" | xval sms_count | awk -F, -v i="$((box+2))" 'NF==4 && $i~/^[0-9]+$/ {print $i+0}')
		[ -n "$n" ] && [ "$n" -le 200 ] || return 1
		[ "$page" != 0 ] || count=$n
		[ "$n" = "$count" ] || return 1
		list="$list$payload"
		page=$((page+1))
		[ $((page*20)) -lt "$count" ] || break
	done
	[ "$(printf '%s' "$list" | awk '{n+=gsub(/<sms_id>/,"")}END{print n+0}')" = "$count" ] || return 1
	part=$(printf '%s' "$list" | _mark_parse_sms "$box") || return 1
	printf '{"msg":[%s]}\n' "$part"
}

_mark_ussd() {
	local i=0 answer
	case "$1" in ''|*[!0-9*#+]*) return 1 ;; esac
	[ "${#1}" -le 32 ] && _mark_ready "$2" || return 1
	_mark_request wxml/ussd_send.xml --data-urlencode "send=$1" >/dev/null || return 1
	while [ "$i" -lt 9 ]; do
		i=$((i+1)); sleep 1
		answer=$(_mark_request ussd_res.w.xml | sed 's/<!\[CDATA\[//g;s/\]\]>//g' | xval res)
		case "$answer" in ''|-) ;; *) break ;; esac
	done
	_mark_request wxml/ussd_cancel.xml -d cancel=1 >/dev/null || :
	case "$answer" in ''|-) return 1 ;; esac
	printf '{"success":true,"content":"%s","reply":"%s","actionRequired":false}\n' "$(jsafe "$answer")" "$(jsafe "$answer")"
}

_mark_radio() {
	# Validate each field before using it as JSON. The packed TAC is only
	# meaningful if both the PLMN and the hexadecimal ECI agree.
	awk -F, '
	function metric(x,lo,hi) {
		gsub(/[[:space:]]/,"",x); sub(/dBm?$/,"",x)
		return (x ~ /^-?[0-9]+([.][0-9]+)?$/ && x+0>=lo && x+0<=hi) ? x : ""
	}
	NR==1 && NF==4 {
		print metric($1,-140,-40) "|" metric($2,-34,-2) "|" metric($3,-30,50) "|" metric($4,-140,-20)
	}
	NR==1 && NF!=4 {print "|||"}
	NR==2 && length($1)>=5 && length($1)<=6 && $1~/^[0-9]+$/ && $2~/^[0-9]+$/ && $2+0>0 && $2+0<268435456 && $3~/^[0-9]+$/ && $3+0<=503 {
		h=toupper($4); n=length($1); t=length(h)-n-7
		printf "\"operator_mcc\":\"%s\",\"operator_mnc\":\"%s\",\"cid_dec\":\"%d\",\"cid_hex\":\"%X\",\"pci\":\"%d\",\"enbid\":\"%d\",",substr($1,1,3),substr($1,4),$2,$2,$3,int($2/256)
		if (t>=1 && t<=4 && h~/^[0-9A-F]+$/ && substr(h,1,n)==$1 && substr(h,n+t+1)==sprintf("%07X",$2))
			printf "\"lac_hex\":\"%s\",",substr(h,n+1,t)
	}'
}

mm200_metrics_json() {
	local home= radio= rsrp= rsrq= sinr= rssi= pct=- name=MM200-1 product
	local path title status op mode reg connected rx tx duration seconds roam
	path=$(_hl_path "$1")
	_hl_ctx "$path" || return 1
	product=$(cat "/sys/bus/usb/devices/$path/product" 2>/dev/null)
	case "$product" in UZ801) _ufi_metrics "$path"; return $? ;; M150-4|MF150-4) name=$product ;; Android) name=Mobile.Router ;; esac
	title=$(curl -q -fsS --noproxy '*' --max-time 3 --max-filesize 65536 --interface "$_HC_S" "http://$_HC_A/mark_title.w.xml") || title=
	case "$title" in
		*'<title>'*'</title>'*|*'<dsc>'*'</dsc>'*) ;;
		*) [ "$product" = Android ] || return 1; _ufi_metrics "$path"; return $? ;;
	esac
	status=$(curl -q -fsS --noproxy '*' --max-time 3 --max-filesize 65536 --interface "$_HC_S" "http://$_HC_A/mark_conn.w.xml") || status=
	case "$status" in
		*'<status>'*'<netstatus>'*'</status>'*) ;;
		*) [ "$name" != MM200-1 ] || return 1
			home=$(curl -q -fsS --noproxy '*' --max-time 2 --max-filesize 65536 --interface "$_HC_S" "http://$_HC_A/mark_home.w.xml") || return 1
			case "$home" in *'<status>'*'<netstatus>'*'</status>'*) status=$home ;; *) return 1 ;; esac ;;
	esac
	reg=0; connected=false; op=; rx=; tx=; seconds=
	mode=$(printf '%s\n' "$status" | xval op_mode)
	case "${mode%%,*}" in LTE|WCDMA|UMTS|HSPA|GSM|EDGE) mode=${mode%%,*} ;; *) mode=- ;; esac
	if [ "$(printf '%s\n' "$status" | xval netstatus)" = 9 ] &&
	   [ "$(printf '%s\n' "$title" | xval netstatus)" = 9 ]; then
		connected=true; reg=1
		op=$(printf '%s\n' "$title" | xval cspn)
		roam=$(printf '%s\n' "$title" | xval roam)
		[ "$roam" != 1 ] || reg=5
		rx=$(printf '%s\n' "$status" | xval rx | _mm200_bytes)
		tx=$(printf '%s\n' "$status" | xval tx | _mm200_bytes)
		duration=$(printf '%s\n' "$status" | xval active_time)
		seconds=$(printf '%s\n' "$duration" | awk -F: '/^[0-9]+:[0-5][0-9]:[0-5][0-9]$/ {printf "%.0f", $1*3600+$2*60+$3}')
	fi
	if [ "$mode" = LTE ] && [ "$connected" = true ]; then
		[ -n "$home" ] || home=$(curl -q -fsS --noproxy '*' --max-time 2 --max-filesize 65536 --interface "$_HC_S" "http://$_HC_A/mark_home.w.xml" 2>/dev/null) || home=
		case "$home" in
			*'<status>'*'</status>'*)
				radio=$(printf '%s\n%s\n' "$(printf '%s' "$home" | xval rssi_info)" "$(printf '%s' "$home" | xval cell_info)" | _mark_radio)
				IFS='|' read -r rsrp rsrq sinr rssi <<EOF
$radio
EOF
				pct=$(sig_percent LTE "$rsrp" "$rsrq" "$sinr" "" "" "$rssi")
				;;
		esac
	fi
	printf '{"backend":"hilink","modem":"%s","cport":"%s",' "$name" "$_HC_A"
	[ -z "$rsrp" ] || printf '"rsrp":"%s",' "$rsrp"
	[ -z "$rsrq" ] || printf '"rsrq":"%s",' "$rsrq"
	[ -z "$sinr" ] || printf '"sinr":"%s",' "$sinr"
	[ -z "$rssi" ] || printf '"rssi":"%s",' "$rssi"
	printf '%s' "$radio" | sed -n '2p'
	case "$name" in M150-4|MF150-4|Mobile.Router)
		case "$home" in *'<rssi_info>'*|*'<cell_info>'*) printf '"mobile_router":true,' ;; esac ;;
	esac
	_web_identity "$path"
	printf '"operator_name":"%s","mode":"%s","signal":"%s",' "$(jsafe "$op")" "$mode" "${pct:--}"
	if [ -n "$rx" ] && [ -n "$tx" ]; then
		printf '"rx":"%s","tx":"%s","rx_bytes":"%s","tx_bytes":"%s",' "$(_human "$rx")" "$(_human "$tx")" "$rx" "$tx"
	fi
	[ -z "$seconds" ] || printf '"conn_time":"%s","conn_time_sec":"%s",' "$duration" "$seconds"
	printf '"registration":"%s","data_connected":%s}\n' "$reg" "$connected"
}

_yota_get() {
	_yg_src=$(_hl_src "$1" "$2")
	curl -s --max-time 6 ${_yg_src:+--interface "$_yg_src"} -A "$UA" "http://$1/status" 2>/dev/null | tr -d '\r'
}

# /status is a flat list of literal keys. Read it once, keeping identifiers
# as strings (including leading zeroes) and rejecting masked values.
_yota_fields() {
	awk '
	function digits(v) { return v ~ /^[0-9]+$/ ? v : "" }
	function hexid(v, n) {
		sub(/^0[xX]/, "", v)
		while (length(v) > n && substr(v,1,1) == "0") v = substr(v,2)
		return v ~ /^[[:xdigit:]]+$/ && length(v) <= n ? v : ""
	}
	function ipv4(ip, a, i) {
		if (split(ip, a, "[.]") != 4 || a[1]+0 <= 0 || a[1]+0 >= 224 || a[1]+0 == 127) return ""
		for (i = 1; i <= 4; i++)
			if (a[i] !~ /^[0-9]+$/ || length(a[i]) > 3 || a[i]+0 > 255) return ""
		return ip
	}
	function bytes(v) {
		if (v !~ /^[0-9]+$/) return ""
		sub(/^0+/, "", v)
		if (!length(v)) return "0"
		return length(v) <= 18 ? v : ""
	}
	function level(v) {
		sub(/[[:space:]]*dB[m]?$/, "", v)
		return v ~ /^-?[0-9]+([.][0-9]+)?$/ ? v : ""
	}
	/^[^=]+=/ {
		k = $0; sub(/[[:space:]]*=.*/, "", k)
		sub(/^[^=]*=[[:space:]]*/, ""); sub(/[[:space:]]*$/, "")
		gsub(/[|[:cntrl:]]/, " ")
		if (k ~ /^3GPP[.]/) sub(/^3GPP[.]/, "", k)
		else if (k !~ /^(DeviceName|FirmwareVersion|State|InterfaceType|SentBytes|ReceivedBytes|ConnectedTime|IP)$/) next
		if (!(k in v)) v[k] = $0
	}
	END {
		if (!("InterfaceType" in v)) exit 1
		iccid = v["UICC-ID"]; sub(/[Ff]$/, "", iccid)
		if (!length(digits(iccid))) iccid = v["ICCID"]
		sub(/[Ff]$/, "", iccid)
		ear = digits(v["EARFCN"])
		freq = v["CenterFreq"]
		# Gemtek 01.00.* shares the display name but sends EARFCN x 1000.
		# Only assume kHz on whole MHz boundaries for known YRMR2 firmware.
		khz = v["FirmwareVersion"] ~ /^(YRMR2_)?1[.]10([[:space:]]|$)/ || freq !~ /000$/
		if (!length(ear) && khz && tolower(v["DeviceName"]) == "modem yota 4g lte") {
			# TS 36.101 table 5.7.3-1, in units of 100 kHz.
			if (freq ~ /^[1-9][0-9]*00$/) {
				f = freq / 100
				if (f >= 18050 && f < 18800) ear = 1200 + f - 18050
				else if (f >= 26200 && f < 26900) ear = 2750 + f - 26200
				else if (f >= 7910 && f < 8210) ear = 6150 + f - 7910
			}
		} else if (!length(ear) && freq ~ /^[1-9][0-9]*000$/) {
			# Gemtek encodes the LTE channel in thousands.
			ear = substr(freq, 1, length(freq)-3)
		}
		pwr = level(v["TxPWR"])
		if (pwr+0 < -50 || pwr+0 > 23) pwr = ""
		rssi = level(v["RSSI"])
		if (rssi+0 < 0) {
			csq = int((int(rssi)+113)/2)
			if (csq < 0) csq = 0
			if (csq > 31) csq = 31
		}
		t = digits(v["ConnectedTime"])
		if (length(t) && t+0 <= 2147483647) {
			t = sprintf("%.0f", t)
			duration = sprintf("%dd, %02d:%02d:%02d", t/86400, t/3600%24, t/60%60, t%60)
		}
		OFS = "|"
		print v["DeviceName"], v["FirmwareVersion"], v["State"], v["InterfaceType"], \
			digits(v["IMEI"]), digits(v["IMSI"]), digits(iccid), v["MSISDN"], \
			level(v["RSRP"]), level(v["RSRQ"]), level(v["SINR"]), rssi, csq, \
			digits(v["MCC"]), digits(v["MNC"]), hexid(v["CI"],7), hexid(v["LAC"],4), \
			v["RoamingStatus"], v["SPN"], hexid(v["eNBID"],5), ear, pwr, \
			bytes(v["ReceivedBytes"]), bytes(v["SentBytes"]), ipv4(v["IP"]), t, duration
	}'
}

yota_metrics_json() {
	_HLP=$(_hl_path "$1")
	_hl_ctx "$_HLP" || return 1
	_a="$_HC_A"
	_r=$(_yota_get "$_a" "$_HLP")
	local fields iccid enb_hex ear band="" power rx tx ip seconds duration
	fields=$(printf '%s\n' "$_r" | _yota_fields) || return 1
	IFS='|' read -r _model _fw _state _itype _imei _imsi iccid _phone \
		_rsrp _rsrq _sinr _rssi _csq _mcc _mnc _cid_hex _lac _roam _op \
		enb_hex ear power rx tx ip seconds duration <<EOF
$fields
EOF
	if [ "$_state" = "No SIM" ]; then
		_imsi=""; iccid=""; _phone=""; _op=""; _mcc=""; _mnc=""
		_cid_hex=""; _lac=""; enb_hex=""
	fi
	_cid=""; _enb=""
	if [ -n "$_cid_hex" ]; then
		_cid=$(printf '%d' "0x$_cid_hex" 2>/dev/null)
		[ -n "$_cid" ] && _enb=$(( _cid >> 8 ))
	elif [ -n "$enb_hex" ]; then
		_enb=$(printf '%d' "0x$enb_hex")
	fi
	_num="$_mcc$_mnc"
	if [ ${#_num} -ge 5 ]; then
		_dbop=$(awk -F';' -v k="$_num" '$1 == k { print $3 }' "$RES/mccmnc.dat" 2>/dev/null \
			| head -1 | tr -d '\r' | sed 's/[[:space:]]*$//')
		[ -n "$_dbop" ] && _op="$_dbop"
	fi
	_obr=$(opname_brand "$_imsi") && _op="$_obr"
	_mode=""
	case "$_itype" in lte|LTE) _mode="LTE" ;; esac
	_pct=$(sig_percent "$_mode" "$_rsrp" "$_rsrq" "$_sinr" "" "" "$_rssi")
	_reg=0
	local _y_connected=false
	case "$_state" in
		Connected|"Подключено"*) _reg=1; _y_connected=true ;;
		# Yota reports RSRP while still trying to register.
		Scanning|Connecting) _reg=2 ;;
		"No SIM") _reg="SIM not inserted" ;;
		Disconnected*|"Отключено"*|"") ;;
		*) [ -n "$_rsrp" ] && _reg=1 ;;
	esac
	[ "$_reg" = 1 ] && [ "$_roam" = "1" ] && _reg=5
	if [ "$_mode" = LTE ] && [ "$_y_connected" = true ] && [ -n "$ear" ]; then
		band=$(awk -v ch="$ear" 'ch+0 >= $1 && ch+0 <= $2 { print $3; exit }' "$RES/lte-earfcn.tsv")
		[ -z "$band" ] || _mode="LTE B$band"
	fi
	case "$_model" in *[Yy][Oo][Tt][Aa]*|"") ;; *) _model="Yota $_model" ;; esac
	[ -n "$_model" ] || _model="Yota"
	printf '{'
	printf '"backend":"hilink",'
	printf '"cport":"%s",' "$_a"
	_web_identity "$_HLP"
	printf '"modem":"%s",' "$(jsafe "$_model")"
	printf '"imei":"%s","imsi":"%s","iccid":"%s",' "$_imei" "$_imsi" "$iccid"
	printf '"firmware":"%s","phone":"%s",' "$(jsafe "$_fw")" "$(jsafe "$_phone")"
	printf '"operator_name":"%s",' "$(jsafe "$_op")"
	printf '"operator_mcc":"%s","operator_mnc":"%s",' "$_mcc" "$_mnc"
	printf '"registration":"%s",' "$_reg"
	[ "$_state" != "No SIM" ] || printf '"sim_state":"absent",'
	printf '"mode":"%s",' "$_mode"
	printf '"signal":"%s",' "$_pct"
	printf '"rsrp":"%s","rsrq":"%s","sinr":"%s","rssi":"%s",' \
		"$_rsrp" "$_rsrq" "$_sinr" "$_rssi"
	printf '"cid_dec":"%s","cid_hex":"%s","lac_hex":"%s",' "$_cid" "$_cid_hex" "$_lac"
	printf '"enbid":"%s",' "$_enb"
	printf '"csq":"%s",' "$_csq"
	[ -z "$band" ] || printf '"pband":"B%s","earfcn":"%s",' "$band" "$ear"
	# Only use the active LTE session. USB counters can outlive it.
	printf '"data_connected":%s,' "$_y_connected"
	if [ "$_y_connected" = true ]; then
		[ -z "$power" ] || printf '"txpower":"%s dBm",' "$power"
		if [ -n "$rx" ] && [ -n "$tx" ]; then
			printf '"rx":"%s","tx":"%s","rx_bytes":"%s","tx_bytes":"%s",' "$(_human "$rx")" "$(_human "$tx")" "$rx" "$tx"
		fi
		[ -z "$ip" ] || printf '"ipaddr":"%s",' "$ip"
		[ -z "$duration" ] || printf '"conn_time_sec":"%s",' "$seconds"
	else
		duration=""
	fi
	printf '"conn_time":"%s",' "${duration:--}"
	printf '"conn_status":"%s"' "$(jsafe "$_state")"
	printf '}\n'
}

_ng_at() {
	command -v nc >/dev/null 2>&1 || return 1
	# no "timeout" applet in the stock busybox (and its nc has no -w): nc runs in the background
	# and is killed after 6 s
	mkdir -p /tmp/5gmodem 2>/dev/null
	_na_o=$(mktemp /tmp/5gmodem/ng.XXXXXX 2>/dev/null) || return 1
	{ printf 'ATE0\r\n%s\r\n' "$2"; sleep 2; } | nc "$1" 5510 > "$_na_o" 2>/dev/null &
	_na_p=$!
	_na_i=0
	while kill -0 "$_na_p" 2>/dev/null && [ "$_na_i" -lt 6 ]; do sleep 1; _na_i=$((_na_i + 1)); done
	kill "$_na_p" 2>/dev/null; wait "$_na_p" 2>/dev/null
	tr -d '\r' < "$_na_o"
	rm -f "$_na_o"
}

netgear_metrics_json() {
	_HLP=$(_hl_path "$1")
	_a=$(_addr_for "$_HLP") || return 1
	_ng_g=$(_ng_at "$_a" 'AT!GSTATUS?')
	case "$_ng_g" in *GSTATUS*) ;; *) return 1 ;; esac
	_ng_i=$(_ng_at "$_a" 'ATI')
	_ng_kv=$(printf '%s\n' "$_ng_g" | awk '
		function val(lbl,   p, s) {
			p = index($0, lbl); if (p == 0) return ""
			s = substr($0, p + length(lbl))
			sub(/^[ \t]*:[ \t]*/, "", s); sub(/[ \t]+[A-Z][A-Za-z ]*:.*$/, "", s); sub(/[ \t]+$/, "", s)
			return (s == "---" || s == "--") ? "" : s
		}
		# AirCard labels each field instead of opening a PCC section.
		/^LTE band \(cell 1\):/ { sec = "P" }
		/\(cell 1\)/ {
			sub(/ \(cell 1\)/, "")
			sub(/^Cell ID:/, "LTE Cell ID:")
			sub(/^Phy Cell ID:/, "Physical Cell ID:")
		}
		/^PCC:/      { sec = "P"; next }
		/^SCC[0-9]:/ { sec = "S" substr($0, 4, 1); next }
		/^System mode:/ {
			print "SYSMODE=" val("System mode")
			if ($0 ~ /PS state:[ \t]*Not attached/) print "DETACHED=1"
		}
		/^EMM state:[ \t]*Deregistered/ { print "DETACHED=1" }
		/^Mode:|[ \t]Mode:/ { print "STATE=" val("Mode") }
		sec != "" && /^LTE band:/         { print sec "BAND=" val("LTE band") }
		sec != "" && /^LTE bw:/           { v = val("LTE bw"); sub(/[ \t]*MHz.*/, "", v); print sec "BW=" v }
		sec != "" && /^LTE Rx chan:/      { print sec "EARFCN=" val("LTE Rx chan") }
		sec != "" && /^RSSI \(dBm\):/     { print sec "RSSI=" val("RSSI (dBm)") }
		sec != "" && /^RSRP \(dBm\):/     { print sec "RSRP=" val("RSRP (dBm)") }
		sec != "" && /^RSRQ \(dB\):/      { print sec "RSRQ=" val("RSRQ (dB)") }
		sec != "" && /^RSSNR \(dB\):/     { print sec "SINR=" val("RSSNR (dB)") }
		sec != "" && /^Tx Power \(dBm\):/ { print sec "TXPWR=" val("Tx Power (dBm)") }
		sec != "" && /^LTE Cell ID:/      { print sec "CID=" val("LTE Cell ID") }
		sec != "" && /^Physical Cell ID:/ { print sec "PCI=" val("Physical Cell ID") }
		sec != "" && /^TAC:/              { print sec "TAC=" val("TAC") }
	')
	_ngv() { printf '%s\n' "$_ng_kv" | sed -n "s|^$1=||p" | head -1; }
	_ngn() { printf '%s' "$1" | sed -n 's/^\(-\{0,1\}[0-9][0-9]*\(\.[0-9]*\)\{0,1\}\).*/\1/p'; }
	_ngb() { _b=$(printf '%s' "$1" | tr -cd '0-9'); [ -n "$_b" ] || return 0; [ -n "$2" ] && echo "B$_b @$2 MHz" || echo "B$_b"; }
	_rsrp=$(_ngn "$(_ngv PRSRP)"); _rsrq=$(_ngn "$(_ngv PRSRQ)")
	_sinr=$(_ngn "$(_ngv PSINR)"); _rssi=$(_ngn "$(_ngv PRSSI)")
	_pbw=$(_ngn "$(_ngv PBW)")
	_pband=$(_ngb "$(_ngv PBAND)" "$_pbw")
	_earfcn=$(_ngn "$(_ngv PEARFCN)"); _pci=$(_ngn "$(_ngv PPCI)")
	_cid=$(_ngn "$(_ngv PCID)"); _cid_hex=""; _enb=""
	[ -n "$_cid" ] && { _cid_hex=$(printf '%X' "$_cid" 2>/dev/null); _enb=$(( _cid >> 8 )); }
	_tac=$(_ngn "$(_ngv PTAC)"); _tac_hex=""
	[ -n "$_tac" ] && _tac_hex=$(printf '%X' "$_tac" 2>/dev/null)
	_tx=$(_ngn "$(_ngv PTXPWR)")
	_mode=""; [ "$(_ngv SYSMODE)" = "LTE" ] && _mode="LTE"
	_sc=""
	for _n in 1 2 3 4; do
		_sb=$(_ngb "$(_ngv S${_n}BAND)" "$(_ngn "$(_ngv S${_n}BW)")")
		[ -n "$_sb" ] || continue
		_mode="LTE-A"
		_sc="$_sc\"s${_n}band\":\"$_sb\",\"s${_n}earfcn\":\"$(_ngn "$(_ngv S${_n}EARFCN)")\",\"s${_n}pci\":\"$(_ngn "$(_ngv S${_n}PCI)")\",\"s${_n}rsrp\":\"$(_ngn "$(_ngv S${_n}RSRP)")\",\"s${_n}rsrq\":\"$(_ngn "$(_ngv S${_n}RSRQ)")\",\"s${_n}rssi\":\"$(_ngn "$(_ngv S${_n}RSSI)")\","
	done
	_model=$(printf '%s\n' "$_ng_i" | sed -n 's/^Model:[[:space:]]*//p' | head -1)
	_fw=$(printf '%s\n' "$_ng_i" | sed -n 's/^Revision:[[:space:]]*//p' | head -1)
	_imei=$(printf '%s\n' "$_ng_i" | sed -n 's/^IMEI:[[:space:]]*//p' | head -1 | tr -cd '0-9')
	case "$_model" in [Nn][Ee][Tt][Gg][Ee][Aa][Rr]*|"") ;; *) _model="Netgear $_model" ;; esac
	[ -n "$_model" ] || _model="Netgear"
	_pct=$(sig_percent "LTE" "$_rsrp" "$_rsrq" "$_sinr" "" "" "$_rssi")
	# ONLINE describes the radio. A detached modem can still measure a cell.
	_ng_state=$(_ngv STATE)
	[ "$(_ngv DETACHED)" != 1 ] || _ng_state="OFFLINE"
	_reg=0; [ "$_ng_state" = "ONLINE" ] && [ -n "$_mode" ] && _reg=1
	_csq=""
	case "$_rssi" in
		-[0-9]*) _ri=${_rssi%%.*}; _csq=$(( ( _ri + 113 ) / 2 ))
		         [ "$_csq" -lt 0 ] && _csq=0; [ "$_csq" -gt 31 ] && _csq=31 ;;
	esac
	printf '{'
	printf '"backend":"hilink",'
	printf '"cport":"%s:5510",' "$_a"
	printf '"protocol":"AT over TCP (Netgear)",'
	printf '"modem":"%s",' "$(jsafe "$_model")"
	printf '"imei":"%s","imsi":"","iccid":"",' "$_imei"
	printf '"firmware":"%s","phone":"",' "$(jsafe "$_fw")"
	printf '"registration":"%s",' "$_reg"
	printf '"mode":"%s",' "$_mode"
	printf '"signal":"%s",' "$_pct"
	printf '"rsrp":"%s","rsrq":"%s","sinr":"%s","rssi":"%s",' "$_rsrp" "$_rsrq" "$_sinr" "$_rssi"
	printf '"pci":"%s","pband":"%s","earfcn":"%s",' "$_pci" "$_pband" "$_earfcn"
	printf '"bandwidth":"%s",' "${_pbw:+$_pbw MHz}"
	printf '"cid_dec":"%s","cid_hex":"%s","enbid":"%s",' "$_cid" "$_cid_hex" "$_enb"
	printf '"tac_dec":"%s","tac_hex":"%s",' "$_tac" "$_tac_hex"
	printf '"txpower":"%s",' "${_tx:+$_tx dBm}"
	printf '%s' "$_sc"
	printf '"csq":"%s",' "$_csq"
	printf '"conn_status":"%s"' "$(jsafe "$_ng_state")"
	printf '}\n'
}

# Shared by the pure web and AT+HiLink collectors. Never use the configured
# LTEBand mask as evidence of the current band. Accept LTE channel zero.
_huawei_radio() {
	tr -d '\r' | awk -F '>' 'BEGIN { RS="<" }
		function metric(x,lo,hi) {
			sub(/dBm?$/, "", x)
			return (x ~ /^-?[0-9]+([.][0-9]+)?$/ && x+0>=lo && x+0<=hi) ? x : ""
		}
		$1 ~ /^(mode|band|earfcn|pci|dlbandwidth|txpower|tac|cqi0|cell_id|rsrp|rsrq|rssi|sinr)$/ {
			v=$2; sub(/[[:space:]]+$/, "", v); f[$1]=v
		}
		END {
			if (f["mode"] ~ /^(0|1|2|3|4|5|6)$/) exit
			b=f["band"]; ch=f["earfcn"]; p=f["pci"]; bw=f["dlbandwidth"]
			t=f["tac"]; q=f["cqi0"]; cid=f["cell_id"]
			sub(/^[bB]/,"",b)
			if (b !~ /^[0-9]+$/ || b+0<1 || b+0>88) b=""
			sub(/^DL: */,"",ch); sub(/ +UL:.*/,"",ch)
			if (ch !~ /^[0-9]+$/ || ch+0>70645) ch=""
			if (p !~ /^[0-9]+$/ || p+0>503) p=""
			sub(/ *MHz$/,"",bw)
			if (bw !~ /^[0-9]+([.][0-9]+)?$/ || bw+0<=0) bw=""
			if (match(f["txpower"],/PPusch: *-?[0-9]+dBm/)) {
				tx=substr(f["txpower"],RSTART,RLENGTH)
				sub(/^PPusch: */,"",tx); sub(/dBm$/,"",tx)
			}
			if (t !~ /^[0-9]+$/ || t+0>65535) t=""
			if (q !~ /^[0-9]+$/ || q+0>15) q=""
			if (cid !~ /^[0-9]+$/ || cid+0>268435455) cid=""
			print b "|" ch "|" p "|" bw "|" tx "|" t "|" q "|" cid "|" \
				metric(f["rsrp"],-156,-20) "|" metric(f["rsrq"],-43,3) "|" \
				metric(f["rssi"],-140,-1) "|" metric(f["sinr"],-30,50)
		}'
}

metrics_json() {
	_HLP=$(_hl_path "$1")
	case "$(_web_api "$_HLP")" in
		mm200) mm200_metrics_json "$_HLP"; return $? ;;
		yota-zte) yota_metrics_json "$_HLP" || zte_metrics_json "$_HLP"; return $? ;;
		mt60) zte_metrics_json "$_HLP"; return $? ;;
		zte)
			tenda_metrics_json "$_HLP"
			case $? in 0) return 0 ;; 2) return 1 ;; esac
			zte_metrics_json "$_HLP"; return $? ;;
		yota) yota_metrics_json "$_HLP"; return $? ;;
		netgear) netgear_metrics_json "$_HLP"; return $? ;;
		asr) asr_metrics_json "$_HLP"; return $? ;;
	esac
	_hl_ctx "$_HLP" || return 1
	_inf=$(api_get /api/device/information "$_HLP")
	[ -n "$_inf" ] || return 1
	_st=$(api_get /api/monitoring/status "$_HLP")
	_sig=$(api_get /api/device/signal "$_HLP")
	_tr=$(api_get /api/monitoring/traffic-statistics "$_HLP")
	_plmn=$(api_get /api/net/current-plmn "$_HLP")

	_model=$(printf '%s' "$_inf" | xval DeviceName)
	_vid=$(uci -q get "$CFG.m_$(echo "${_HLP:-$(uci -q get "$CFG.@5gmodem[0].active_modem")}" \
		| sed 's/[^A-Za-z0-9]/_/g').vidpid" | cut -d: -f1)
	case "$_vid" in
		12d1) _vend="Huawei" ;;
		19d2) _vend="ZTE" ;;
		1bbb) _vend="Alcatel" ;;
		2001) _vend="D-Link" ;;
		*)    _vend="" ;;
	esac
	case "$_model" in
		"$_vend"*|"") ;;
		*) [ -n "$_vend" ] && _model="$_vend $_model" ;;
	esac
	_imei=$(printf '%s' "$_inf" | xval Imei)
	_imsi=$(printf '%s' "$_inf" | xval Imsi)
	_iccid=$(printf '%s' "$_inf" | xval Iccid)
	_fw=$(printf '%s' "$_inf" | xval SoftwareVersion)
	_phone=$(printf '%s' "$_inf" | xval Msisdn)

	_cs=$(printf '%s' "$_st" | xval ConnectionStatus)
	_sigbars=$(printf '%s' "$_st" | xval SignalStrength)
	[ -n "$_sigbars" ] || _sigbars=$(printf '%s' "$_st" | xval SignalIcon)
	_maxbars=$(printf '%s' "$_st" | xval maxsignal)
	_ntype=$(printf '%s' "$_st" | xval CurrentNetworkType)
	_wanip=$(printf '%s' "$_st" | xval WanIPAddress)
	_sim=$(printf '%s' "$_st" | xval SimStatus)
	_roam=$(printf '%s' "$_st" | xval cellroam)
	_roamset=$(printf '%s' "$_st" | xval RoamingStatus)

	_rsrp=$(printf '%s' "$_sig" | xval rsrp | tr -cd '0-9-')
	_rsrq=$(printf '%s' "$_sig" | xval rsrq | tr -cd '0-9.-')
	_sinr=$(printf '%s' "$_sig" | xval sinr | tr -cd '0-9.-')
	_rssi=$(printf '%s' "$_sig" | xval rssi | tr -cd '0-9-')
	IFS='|' read -r _lband _learfcn _pci _ldlbw _htx _htac _hcqi _hcid _other <<EOF
$(printf '%s' "$_sig" | _huawei_radio)
EOF
	_cid=$(printf '%s' "$_sig" | xval cell_id | tr -cd '0-9')
	_cid_hex=""; _enb=""; _sect=""
	if [ -n "$_cid" ]; then
		_cid_hex=$(printf '%X' "$_cid" 2>/dev/null)
		_enb=$(( _cid >> 8 ))
		_sect=$(( _cid & 255 ))
	fi

	_lpband=""; _lbw=""
	if [ -n "$_lband" ]; then
		_lpband="B$_lband"
		if [ -n "$_ldlbw" ]; then
			_lbw="$_ldlbw MHz"
			_lpband="$_lpband @$_lbw"
		fi
	fi

	_up=$(printf '%s' "$_tr" | xval CurrentUpload)
	_down=$(printf '%s' "$_tr" | xval CurrentDownload)
	_ctime=$(printf '%s' "$_tr" | xval CurrentConnectTime)

	_op=$(printf '%s' "$_plmn" | xval FullName)
	[ -n "$_op" ] || _op=$(printf '%s' "$_plmn" | xval ShortName)
	_mcc=""; _mnc=""
	_num=$(printf '%s' "$_plmn" | xval Numeric | tr -cd '0-9')
	if [ ${#_num} -ge 5 ]; then _mcc=${_num%${_num#???}}; _mnc=${_num#???}; fi
	if [ -n "$_num" ]; then
		_dbop=$(awk -F';' -v k="$_num" '$1 == k { print $3 }' "$RES/mccmnc.dat" 2>/dev/null \
			| head -1 | tr -d '\r' | sed 's/[[:space:]]*$//')
		[ -n "$_dbop" ] && _op="$_dbop"
	fi
	_obr=$(opname_brand "$_imsi") && _op="$_obr"

	_pct=$(sig_percent "$(nettype_name "$_ntype")" "$_rsrp" "$_rsrq" "$_sinr" "" "" "$_rssi")
	if [ -z "$_pct" ] && [ -n "$_rssi" ]; then
		_pct=$(( ( _rssi + 113 ) * 100 / 62 ))
		[ "$_pct" -gt 100 ] && _pct=100
		[ "$_pct" -lt 0 ] && _pct=0
	fi
	if [ -z "$_pct" ] && [ -n "$_sigbars" ] && [ -n "$_maxbars" ] && [ "$_maxbars" -gt 0 ] 2>/dev/null; then
		_pct=$(( _sigbars * 100 / _maxbars ))
	fi

	if [ -n "$_imei" ] || [ -n "$_model" ]; then
		_hsec="m_$(echo "$_HLP" | sed 's/[^A-Za-z0-9]/_/g')"
		_ch=0
		_hlwr=1
		[ "$(uci -q get "$CFG.$_hsec.kind")" = "hilink" ] || {
			logger -t 5gmodem "hilink: $_hsec is not a HiLink modem - not writing model/IMEI from the web API"
			_hlwr=0
		}
		[ "$_hlwr" = 1 ] && [ -n "$_model" ] && [ "$(uci -q get "$CFG.$_hsec.model")" != "$_model" ] && {
			uci -q set "$CFG.$_hsec.model=$_model"
			uci -q set "$CFG.$_hsec.model_vp=$(uci -q get "$CFG.$_hsec.vidpid")"; _ch=1; }
		[ "$_hlwr" = 1 ] && [ -n "$_imei" ] && [ "$(uci -q get "$CFG.$_hsec.imei")" != "$_imei" ] && {
			uci -q set "$CFG.$_hsec.imei=$_imei"; _ch=1; }
		[ "$_ch" = "1" ] && uci -q commit "$CFG"
	fi

	_reg=0
	if conn_up "$_cs"; then
		[ "$_roam" = "1" ] && _reg=5 || _reg=1
	fi

	printf '{'
	printf '"backend":"hilink",'
	printf '"cport":"%s",' "$(_addr_for "$_HLP" 2>/dev/null)"
	_web_identity "$_HLP"
	printf '"modem":"%s",' "$(jsafe "$_model")"
	printf '"imei":"%s",' "$_imei"
	printf '"imsi":"%s",' "$_imsi"
	printf '"iccid":"%s",' "$_iccid"
	printf '"firmware":"%s",' "$(jsafe "$_fw")"
	printf '"phone":"%s",' "$(jsafe "$_phone")"
	printf '"operator_name":"%s",' "$(jsafe "$_op")"
	printf '"operator_mcc":"%s","operator_mnc":"%s",' "$_mcc" "$_mnc"
	printf '"registration":"%s",' "$_reg"
	printf '"allow_roaming":"%s",' "$([ "$_roamset" = "1" ] && echo 1 || echo 0)"
	printf '"mode":"%s",' "$(nettype_name "$_ntype")"
	printf '"signal":"%s",' "$_pct"
	printf '"rsrp":"%s","rsrq":"%s","sinr":"%s","rssi":"%s",' \
		"$_rsrp" "$_rsrq" "$_sinr" "$_rssi"
	printf '"pci":"%s","cqi":"%s","tac_dec":"%s","txpower":"%s",' "$_pci" "$_hcqi" "$_htac" "${_htx:+$_htx dBm}"
	printf '"pband":"%s","earfcn":"%s","bandwidth":"%s",' "$_lpband" "$_learfcn" "$_lbw"
	printf '"cid_dec":"%s","cid_hex":"%s",' "$_cid" "$_cid_hex"
	printf '"enbid":"%s","sector":"%s",' "$_enb" "$_sect"
	printf '"ipaddr":"%s",' "$_wanip"
	_ct_str="-"
	if [ -n "$_ctime" ] && [ "$_ctime" -ge 0 ] 2>/dev/null; then
		_ct_str=$(printf "%dd, %02d:%02d:%02d" \
			$(( _ctime / 86400 )) $(( _ctime / 3600 % 24 )) \
			$(( _ctime / 60 % 60 )) $(( _ctime % 60 )))
	fi
	printf '"conn_time":"%s","conn_time_sec":"%s",' "$_ct_str" "${_ctime:-0}"
	printf '"rx":"%s","tx":"%s",' "$(_human "$_down")" "$(_human "$_up")"
	_csq=""
	if [ -n "$_rssi" ]; then
		_csq=$(( ( _rssi + 113 ) / 2 ))
		[ "$_csq" -lt 0 ] && _csq=0
		[ "$_csq" -gt 31 ] && _csq=31
	fi
	printf '"csq":"%s",' "$_csq"
	printf '"sim_status":"%s","conn_status":"%s"' "$_sim" "$_cs"
	printf '}\n'
}

# Page size is a request. Some firmware returns fewer rows even on a full
# page. Use the folder count, never the capacity or all-folder usage.
_huawei_sms_pages() {
	local box tag total page=1 got=0 reply size first previous="" code advertised
	case "$1" in out) box=2; tag=LocalOutbox ;; *) box=1; tag=LocalInbox ;; esac
	total=$(api_get /api/sms/sms-count "$2" | xval "$tag")
	case "$total" in ''|*[!0-9]*|?????????*) total="" ;; esac
	while [ "$page" -le 100 ]; do
		reply=$(api_post /api/sms/sms-list \
			"<PageIndex>$page</PageIndex><ReadCount>50</ReadCount><BoxType>$box</BoxType>\
<SortType>0</SortType><Ascending>0</Ascending><UnreadPreferred>0</UnreadPreferred>" "$2")
		if [ "$?" = 75 ]; then echo '<PageError>locked'; return 1; fi
		case "$reply" in
			*'<response>'*'</response>'*) ;;
			*) code=$(printf '%s' "$reply" | xval code)
			   case "$code" in ''|*[!0-9a-zA-Z_-]*) ;; *) echo "<PageError>$code" ;; esac
			   return 1 ;;
		esac
		size=$(printf '%s' "$reply" | awk 'BEGIN{RS="<"} /^Message>/{n++} END{print n+0}')
		# Count may mean either page length or folder total.
		if [ "$page" -eq 1 ] && [ -z "$total" ]; then
			advertised=$(printf '%s' "$reply" | xval Count)
			case "$advertised" in
				''|*[!0-9]*|?????????*) ;;
				*) [ "$advertised" -le "$size" ] || total=$advertised ;;
			esac
		fi
		if [ "$size" -gt 0 ]; then
			first=$(printf '%s' "$reply" | xval Index)
			[ -n "$first" ] && [ "$first" != "$previous" ] || return 1
			previous=$first
		fi
		printf '%s\n' "$reply"
		got=$((got + size))
		if [ -n "$total" ]; then
			[ "$got" -eq "$total" ] && break
			[ "$got" -lt "$total" ] && [ "$size" -gt 0 ] || return 1
		elif [ "$size" -lt 50 ]; then
			break
		fi
		page=$((page + 1))
	done
	[ "$page" -le 100 ] && echo "<PagesComplete>$got"
}

sms_list() {
	_huawei_sms_pages "$1" "$2" | tr -d '\r' | sed 's|<|\
<|g' | LC_ALL=C awk '
		/^<PagesComplete>[0-9]+$/ { sub(/^<PagesComplete>/, ""); expected=$0+0; complete=1 }
		/^<PageError>[0-9a-zA-Z_-]+$/ { sub(/^<PageError>/, ""); err=$0 }
		function esc(v,   o, i, c) {
			o = ""
			for (i = 1; i <= length(v); i++) {
				c = substr(v, i, 1)
				if (c == "\\") o = o "\\\\"
				else if (c == "\"") o = o "\\\""
				else o = o c
			}
			v = o
			gsub(/\t/, " ", v); gsub(/\n/, " ", v); gsub(/\r/, " ", v)
			return v
		}
		function utf8(n) {
			if (n < 128) return sprintf("%c", n)
			if (n < 2048) return sprintf("%c%c", 192+int(n/64), 128+n%64)
			if (n < 65536) return sprintf("%c%c%c", 224+int(n/4096), 128+int(n/64)%64, 128+n%64)
			return sprintf("%c%c%c%c", 240+int(n/262144), 128+int(n/4096)%64, 128+int(n/64)%64, 128+n%64)
		}
		function xdec(v,   out, ref, digits, base, n, i, pos, size) {
			out = ""
			while (match(v, /&(lt|gt|quot|apos|amp|#x[0-9a-fA-F]+|#[0-9]+);/)) {
				pos = RSTART; size = RLENGTH; ref = substr(v, pos, size)
				if (ref == "&lt;") ref = "<"
				else if (ref == "&gt;") ref = ">"
				else if (ref == "&quot;") ref = "\""
				else if (ref == "&apos;") ref = "\047"
				else if (ref == "&amp;") ref = "&"
				else {
					digits = substr(ref, 3, length(ref)-3); base = 10; n = 0
					if (substr(digits, 1, 1) == "x") { base = 16; digits = substr(digits, 2) }
					for (i = 1; i <= length(digits); i++)
						n = n*base + index("0123456789abcdef", tolower(substr(digits, i, 1)))-1
					if (n == 9 || n == 10 || n == 13 || (n >= 32 && n <= 55295) || (n >= 57344 && n <= 65533) || (n >= 65536 && n <= 1114111))
						ref = utf8(n)
				}
				out = out substr(v, 1, pos-1) ref
				v = substr(v, pos+size)
			}
			return out v
		}
		/^<Message>/ { idx=""; ph=""; txt=""; dt=""; field=""; inc=0 }
		/^<Index>/ { field="idx"; sub(/^<Index>/, "") }
		/^<Phone>/ { field="ph"; sub(/^<Phone>/, "") }
		/^<Date>/ { field="dt"; sub(/^<Date>/, "") }
		/^<Content>/ { field="txt"; sub(/^<Content>/, "") }
		/^<\/(Index|Phone|Date|Content)>/ { field="" }
		field != "" {
			if (field == "idx") idx = idx $0
			else if (field == "ph") ph = ph $0
			else if (field == "dt") dt = dt $0
			else { if (inc) txt = txt "\n"; txt = txt $0; inc=1 }
			next
		}
		/^<\/Message>/ {
			inc=0
			if (idx !~ /^[0-9]+$/ || seen[idx+0]++) { bad=1; exit }
			rows[++n]=sprintf("{\"index\":%s,\"sender\":\"%s\",\"timestamp\":\"%s\",\"reference\":0,\"part\":1,\"total\":1,\"content\":\"%s\"}", idx+0, esc(xdec(ph)), esc(dt), esc(xdec(txt)))
		}
		END {
			if (bad || !complete || n != expected) {
				if (err == "locked") print "{\"error\":\"busy\"}"
				else if (err != "") printf "{\"error\":\"Huawei SMS API: %s\"}\n", err
				else print "{\"error\":\"Incomplete or changing Huawei SMS list\"}"
				exit
			}
			printf "{\"msg\":["
			for (i=1; i<=n; i++) printf "%s%s", (i>1 ? ",\n" : ""), rows[i]
			print "]}"
		}'
}

sms_send() {
	_n="$1"; _t="$2"
	[ -n "$_n" ] && [ -n "$_t" ] || { echo '{"error":"no number or text"}'; return 1; }
	_d=$(date '+%Y-%m-%d %H:%M:%S')
	_r=$(api_post /api/sms/send-sms \
		"<Index>-1</Index><Phones><Phone>$(_xesc "$_n")</Phone></Phones><Sca></Sca>\
<Content>$(_xesc "$_t")</Content><Length>${#_t}</Length><Reserved>1</Reserved><Date>$_d</Date>" "$3")
	case "$_r" in
		*'<response>OK</response>'*) echo '{"success":true}' ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)"; return 1 ;;
	esac
}

sms_delete() {
	_r=$(api_post /api/sms/delete-sms "<Index>$1</Index>" "$2")
	if [ "$?" = 75 ]; then echo '{"success":false,"unsent":true}'; return 1; fi
	case "$_r" in
		*'<response>OK</response>'*) echo '{"success":true}' ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)" ;;
	esac
}

_zte_sms_fetch() {
	_zte_get "$1" "sms_data_total&page=0&data_per_page=100&mem_store=$2&tags=10&order_by=order%20by%20id%20desc" "$3"
}

_zte_sms_parse() {
	awk -v box="$1" '
		BEGIN { printf "{\"msg\":["; first = 1 }
		function hv(s,   i, d, v) {
			v = 0
			for (i = 1; i <= length(s); i++) {
				d = index("0123456789abcdef", tolower(substr(s, i, 1))) - 1
				if (d < 0) return -1
				v = v * 16 + d
			}
			return v
		}
		function jesc(v,   o, i, c) {
			o = ""
			for (i = 1; i <= length(v); i++) {
				c = substr(v, i, 1)
				if (c == "\\") o = o "\\\\"
				else if (c == "\"") o = o "\\\""
				else o = o c
			}
			v = o
			gsub(/\t/, " ", v); gsub(/\n/, " ", v); gsub(/\r/, "", v)
			return v
		}
		function ucs2(h,   i, u, out) {
			if (h == "" || length(h) % 4 != 0 || h ~ /[^0-9A-Fa-f]/) return jesc(h)
			out = ""
			for (i = 1; i <= length(h); i += 4) {
				u = hv(substr(h, i, 4))
				if (u < 0) return jesc(h)
				if (u == 0) continue
				if (u == 34) out = out "\\\""
				else if (u == 92) out = out "\\\\"
				else if (u >= 32 && u < 127) out = out sprintf("%c", u)
				else out = out sprintf("\\u%04x", u)
			}
			return out
		}
		function ucs2num(h) {
			if (h ~ /^(00[0-9A-Fa-f][0-9A-Fa-f])+$/ && length(h) >= 8) return ucs2(h)
			return jesc(h)
		}
		function fld(r, k,   v) {
			if (!match(r, "\"" k "\"[[:space:]]*:[[:space:]]*\"[^\"]*\"")) return ""
			v = substr(r, RSTART, RLENGTH)
			sub("^\"" k "\"[[:space:]]*:[[:space:]]*\"", "", v); sub("\"$", "", v)
			return v
		}
		function zdate(d,   p, n) {
			n = split(d, p, ",")
			if (n < 6) return d
			return sprintf("20%02d-%02d-%02d %02d:%02d:%02d", p[1], p[2], p[3], p[4], p[5], p[6])
		}
		{
			p = match($0, /"messages"[[:space:]]*:[[:space:]]*\[/)
			if (p == 0) next
			s = substr($0, p)
			n = split(s, rec, /\},[ ]*\{/)
			for (k = 1; k <= n; k++) {
				id = fld(rec[k], "id")
				if (id == "" || id ~ /[^0-9]/) continue
				tag = fld(rec[k], "tag") + 0
				if (box == "out") { if (tag != 2 && tag != 3) continue }
				else              { if (tag != 0 && tag != 1) continue }
				if (!first) printf ",\n"; first = 0
				printf "{\"index\":%s,\"sender\":\"%s\",\"timestamp\":\"%s\",\"reference\":0,\"part\":1,\"total\":1,\"content\":\"%s\"}", \
					id, ucs2num(fld(rec[k], "number")), jesc(zdate(fld(rec[k], "date"))), \
					ucs2(fld(rec[k], "content"))
			}
		}
		END { print "]}" }'
}

zte_sms_list() {
	_zs_p=$(_hl_path "$2")
	_zs_a=$(_addr_for "$_zs_p") || { echo '{"error":"unavailable"}'; return 1; }
	# A locked panel can return a scalar "messages":"" instead of an array.
	# Only a real empty array means that we should look on the SIM.
	local store tried=0
	for store in 1 0; do
		_zs_r=$(_zte_sms_fetch "$_zs_a" "$store" "$_zs_p")
		if ! printf '%s' "$_zs_r" | grep -Eq '"messages"[[:space:]]*:[[:space:]]*\['; then
			if [ "$tried" = 0 ] && _zte_login "$_zs_a" "$_zs_p" >/dev/null 2>&1; then
				tried=1
				_zs_r=$(_zte_sms_fetch "$_zs_a" "$store" "$_zs_p")
			fi
			printf '%s' "$_zs_r" | grep -Eq '"messages"[[:space:]]*:[[:space:]]*\[' ||
				{ echo '{"error":"unavailable"}'; return 1; }
		fi
		[ "$store" = 1 ] && printf '%s' "$_zs_r" | grep -Eq '"messages"[[:space:]]*:[[:space:]]*\[[[:space:]]*\]' || break
	done
	printf '%s' "$_zs_r" | tr -d '\r\n' | _zte_sms_parse "${1:-in}"
}

zte_sms_count() {
	_zc_p=$(_hl_path "$1")
	_zc_a=$(_addr_for "$_zc_p") || return 1
	_zc_r=$(_zte_get "$_zc_a" "sms_capacity_info" "$_zc_p")
	# Some ZX297520 firmwares (GW510-U) answer {"sms_capacity_info":""} with multi_data=1.
	case "$_zc_r" in *'"sms_nv_total"'*) ;; *) _zc_r=$(_zte_get "$_zc_a" "sms_capacity_info&nomd" "$_zc_p") ;; esac
	_zc_u=$(_zj "$_zc_r" sms_nv_rev_total)
	_zc_m=$(_zj "$_zc_r" sms_nv_total)
	_zc_s=ME
	# zte_sms_list reads the SIM store when the modem store is empty: count what is shown
	case "$_zc_u" in ''|0)
		_zc_su=$(_zj "$_zc_r" sms_sim_rev_total)
		case "$_zc_su" in ''|0) ;; *) _zc_u="$_zc_su"; _zc_m=$(_zj "$_zc_r" sms_sim_total); _zc_s=SM ;; esac ;;
	esac
	printf '<LocalInbox>%s</LocalInbox><LocalMaxInbox>%s</LocalMaxInbox><LocalStore>%s</LocalStore>\n' \
		"${_zc_u:-0}" "$_zc_m" "$_zc_s"
}

_zte_ucs2hex() {
	printf '%s' "$1" | LC_ALL=C awk '
		BEGIN { for (i = 1; i < 256; i++) ord[sprintf("%c", i)] = i; body = ""; nl = 0 }
		{ body = (nl++ ? body "\n" $0 : $0) }
		END {
			n = length(body); i = 1; out = ""
			while (i <= n) {
				c = ord[substr(body, i, 1)]
				if (c < 0x80) { cp = c; i += 1 }
				else if (c >= 0xC0 && c < 0xE0) {
					cp = (c - 0xC0) * 64 + (ord[substr(body, i + 1, 1)] - 0x80); i += 2
				}
				else if (c >= 0xE0 && c < 0xF0) {
					cp = (c - 0xE0) * 4096 + (ord[substr(body, i + 1, 1)] - 0x80) * 64 \
					     + (ord[substr(body, i + 2, 1)] - 0x80); i += 3
				}
				else if (c >= 0xF0) {
					cp = (c - 0xF0) * 262144 + (ord[substr(body, i + 1, 1)] - 0x80) * 4096 \
					     + (ord[substr(body, i + 2, 1)] - 0x80) * 64 \
					     + (ord[substr(body, i + 3, 1)] - 0x80); i += 4
				}
				else { i += 1; continue }
				if (cp > 0xFFFF) {
					cp -= 0x10000
					out = out sprintf("%04X%04X", 0xD800 + int(cp / 1024), 0xDC00 + (cp % 1024))
				} else out = out sprintf("%04X", cp)
			}
			print out
		}'
}

_zte_smstime() {
	_zt_z=$(date +%z 2>/dev/null)
	_zt_s="+"; _zt_q=0
	case "$_zt_z" in
		[+-][0-9][0-9][0-9][0-9])
			_zt_s=$(printf '%s' "$_zt_z" | cut -c1)
			_zt_h=$(printf '%s' "$_zt_z" | cut -c2-3 | sed 's/^0*//')
			_zt_m=$(printf '%s' "$_zt_z" | cut -c4-5 | sed 's/^0*//')
			_zt_q=$(( ${_zt_h:-0} * 4 + ${_zt_m:-0} / 15 ))
			;;
	esac
	printf '%s;%s%s' "$(date '+%y;%m;%d;%H;%M;%S')" "$_zt_s" "$_zt_q"
}

zte_sms_send() {
	[ -n "$(printf '%s' "$1" | tr -d ' \t\r\n')" ] && [ -n "$2" ] || { echo '{"error":"no number or text"}'; return 1; }
	_zd_p=$(_hl_path "$3")
	_zd_a=$(_addr_for "$_zd_p") || { echo '{"success":false}'; return 1; }
	_zte_login "$_zd_a" "$_zd_p" >/dev/null 2>&1
	_zd_n=$(_zte_urlenc "$1")
	_zd_b=$(_zte_ucs2hex "$2")
	_zd_t=$(_zte_urlenc "$(_zte_smstime)")
	_zd_r=$(_zte_post_auth "$_zd_a" \
		"goformId=SEND_SMS&notCallback=true&Number=$_zd_n&sms_time=$_zd_t&MessageBody=$_zd_b&ID=-1&encode_type=UNICODE" "$_zd_p")
	if [ "$?" != 0 ] || [ "$(_zj "$_zd_r" result)" != success ]; then
		printf '{"success":false,"code":"%s"}\n' "$(jsafe "$(_zj "$_zd_r" result)")"
		return 1
	fi
	_zd_i=0
	_zd_start=$(uptime_s)
	while [ "$_zd_i" -lt 20 ] && [ "$(( $(uptime_s) - _zd_start ))" -lt 20 ]; do
		sleep 1
		_zd_status=$(_zte_get "$_zd_a" "sms_cmd_status_info&sms_cmd=4&nomd" "$_zd_p") || break
		[ -n "$_zd_status" ] || break
		case "$(_zj "$_zd_status" sms_cmd_status_result)" in
			3) echo '{"success":true}'; return 0 ;;
			2) echo '{"success":false,"code":"cmd"}'; return 1 ;;
			'')
				# Older firmware only acknowledges the POST. Never turn
				# a lost reply after a pending status into success.
				if [ "$_zd_i" = 0 ] && [ "$(printf '%s' "$_zd_status" | tr -d '[:space:]')" = '{}' ]; then
					echo '{"success":true}'; return 0
				fi ;;
		esac
		_zd_i=$((_zd_i + 1))
	done
	echo '{"success":false,"code":"unconfirmed"}'
	return 1
}

zte_sms_delete() {
	_zx_p=$(_hl_path "$2")
	_zx_a=$(_addr_for "$_zx_p") || { echo '{"success":false}'; return 1; }
	_zte_login "$_zx_a" "$_zx_p" >/dev/null 2>&1
	# $1: one id or a list "1;2;3", as the stick's own page sends it
	_zx_r=$(_zte_post_auth "$_zx_a" "goformId=DELETE_SMS&msg_id=$1;&notCallback=true" "$_zx_p")
	case "$_zx_r" in
		*success*) ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(_zj "$_zx_r" result)"; return 1 ;;
	esac
	# The delete runs inside the stick after "success"; its page polls sms_cmd_status_info
	# (answer sms_cmd_status_result: 3 done, 2 failed, 1 running) before the next command. Without the wait the next delete was
	# refused while the previous one still ran.
	_zx_n=0
	while [ "$_zx_n" -lt 20 ]; do
		case "$(_zj "$(_zte_get "$_zx_a" "sms_cmd_status_info&sms_cmd=6&nomd" "$_zx_p")" sms_cmd_status_result)" in
			3) echo '{"success":true}'; return 0 ;;
			2) echo '{"success":false,"code":"cmd"}'; return 1 ;;
			'') break ;;	# firmware without the status field: nothing to wait for
		esac
		sleep 1; _zx_n=$((_zx_n + 1))
	done
	echo '{"success":true}'
}
# APN of a ZTE goform stick (APN_PROC_EX, as the stick's own page sends it). Profiles are
# APN_configtmp0..19 "name($)apn($)user($)dial($)auth($)..($)..($)pdp($)..."; ours is named
# "5gmodem" and reused, so repeated writes do not fill the stick's list.
# $1: modem path. Prints {"mode","apn","profile","pdp","auto_apn"}.
zte_apn_get() {
	_za_p=$(_hl_path "$1")
	_za_a=$(_addr_for "$_za_p") || { echo '{}'; return 1; }
	_zte_login "$_za_a" "$_za_p" >/dev/null 2>&1
	_za_r=$(_zte_get "$_za_a" "apn_mode,wan_apn,m_profile_name,pdp_type,ipv6_wan_apn,apn_auto_config" "$_za_p")
	case "$_za_r" in *'"apn_mode"'*) ;; *) echo '{}'; return 1 ;; esac
	_za_auto=$(_zj "$_za_r" apn_auto_config | awk -F'[(][$][)]' '{ print $2 }')
	printf '{"mode":"%s","apn":"%s","profile":"%s","pdp":"%s","auto_apn":"%s"}\n' \
		"$(jsafe "$(_zj "$_za_r" apn_mode)")" "$(jsafe "$(_zj "$_za_r" wan_apn)")" \
		"$(jsafe "$(_zj "$_za_r" m_profile_name)")" "$(jsafe "$(_zj "$_za_r" pdp_type)")" "$(jsafe "$_za_auto")"
}

_zte_urlenc() { printf '%s' "$1" | sed 's/%/%25/g; s/&/%26/g; s/+/%2B/g; s/=/%3D/g; s/ /%20/g; s/;/%3B/g'; }

# $1: APN ("" = the stick's own automatic choice), $2: IP|IPv4v6 (default IP), $3: modem path.
zte_apn_set() {
	_zs_apn="$1"; _zs_pdp="${2:-IP}"; _zs_p=$(_hl_path "$3")
	case "$_zs_pdp" in IP|IPv4v6) ;; *) _zs_pdp=IP ;; esac
	case "$_zs_apn" in *[!A-Za-z0-9._-]*) echo '{"success":false,"error":"bad apn"}'; return 1 ;; esac
	_zs_a=$(_addr_for "$_zs_p") || { echo '{"success":false,"error":"no address"}'; return 1; }
	_zte_login "$_zs_a" "$_zs_p" >/dev/null 2>&1
	if [ -z "$_zs_apn" ]; then
		_zs_r=$(_zte_post_auth "$_zs_a" "goformId=APN_PROC_EX&apn_mode=auto" "$_zs_p")
	else
		_zs_l=$(_zte_get "$_zs_a" "$(i=0; while [ $i -lt 20 ]; do printf 'APN_configtmp%d,' $i; i=$((i+1)); done)apn_num_preset" "$_zs_p")
		# our profile if it is there, else the first empty slot after the preset ones
		_zs_i=$(printf '%s' "$_zs_l" | awk -v RS=',' '
			match($0, /"APN_configtmp[0-9]+":"[^"]*"/) {
				n = $0; sub(/^.*APN_configtmp/, "", n); sub(/".*/, "", n); n += 0
				v = $0; sub(/^[^:]*:"/, "", v); sub(/"$/, "", v)
				if (v ~ /^5gmodem\(\$\)/ && mine == "") mine = n
				if (v == "" && free == "") free = n
			}
			END { print (mine != "" ? mine : free) }')
		[ -n "$_zs_i" ] || { echo '{"success":false,"error":"no free profile slot"}'; return 1; }
		_zs_e=$(_zte_urlenc "$_zs_apn")
		_zs_q="goformId=APN_PROC_EX&apn_action=save&apn_mode=manual&profile_name=5gmodem&wan_dial=*99%23&pdp_type=$_zs_pdp&pdp_select=auto&index=$_zs_i&wan_apn=$_zs_e&ppp_auth_mode=none&ppp_username=&ppp_passtmp="
		[ "$_zs_pdp" = IPv4v6 ] && _zs_q="$_zs_q&dns_mode=auto&prefer_dns_manual=&standby_dns_manual=&ipv6_wan_apn=$_zs_e&ipv6_ppp_auth_mode=none&ipv6_ppp_username=&ipv6_ppp_passtmp="
		_zs_r=$(_zte_post_auth "$_zs_a" "$_zs_q" "$_zs_p")
		case "$_zs_r" in *success*) ;; *) printf '{"success":false,"error":"save refused"}\n'; return 1 ;; esac
		_zs_r=$(_zte_post_auth "$_zs_a" "goformId=APN_PROC_EX&apn_mode=manual&apn_action=set_default&set_default_flag=1&pdp_type=$_zs_pdp&index=$_zs_i" "$_zs_p")
	fi
	case "$_zs_r" in *success*) ;; *) printf '{"success":false,"error":"refused"}\n'; return 1 ;; esac
	# the new APN applies to the next data session: reconnect the stick's own dial-up
	_zte_post_auth "$_zs_a" "goformId=DISCONNECT_NETWORK" "$_zs_p" >/dev/null 2>&1
	sleep 3
	_zte_post_auth "$_zs_a" "goformId=CONNECT_NETWORK" "$_zs_p" >/dev/null 2>&1
	echo '{"success":true}'
}

_tenda_sms_conv() {
	awk '
		function fld(r, k,   v) {
			if (match(r, "\"" k "\":\"[^\"]*\"")) {
				v = substr(r, RSTART, RLENGTH); sub("^\"" k "\":\"", "", v); sub("\"$", "", v); return v
			}
			if (match(r, "\"" k "\":[a-z0-9]+")) {
				v = substr(r, RSTART, RLENGTH); sub("^\"" k "\":", "", v); return v
			}
			return ""
		}
		{
			n = split($0, rec, "{")
			printf "{\"messages\":["
			first = 1; ph = ""
			for (k = 1; k <= n; k++) {
				if (rec[k] ~ /"list":/) { ph = fld(rec[k], "phone"); continue }
				id = fld(rec[k], "id")
				if (id == "" || id ~ /[^0-9]/) continue
				if (fld(rec[k], "isSend") == "true") tag = (fld(rec[k], "status") == "false") ? 3 : 2
				else tag = (fld(rec[k], "isRead") == "true") ? 1 : 0
				t = fld(rec[k], "time") + 0
				if (!first) printf ","; first = 0
				printf "{\"id\":\"%s\",\"number\":\"%s\",\"tag\":\"%d\",\"date\":\"%s\",\"content\":\"%s\"}", \
					id, ph, tag, strftime("%y,%m,%d,%H,%M,%S", t), fld(rec[k], "content")
			}
			print "]}"
		}'
}

tenda_sms_list() {
	_ts_p=$(_hl_path "$2")
	_ts_a=$(_addr_for "$_ts_p") || { echo '{"msg":[]}'; return 1; }
	_ts_r=$(_tenda_get "$_ts_a" smsList "$_ts_p")
	case "$_ts_r" in
		*'"smsList"'*) ;;
		*) echo '{"msg":[]}'; return 1 ;;
	esac
	printf '%s' "$_ts_r" | tr -d '\r\n' | _tenda_sms_conv | _zte_sms_parse "${1:-in}"
}

tenda_sms_count() {
	_tc_n=$(tenda_sms_list in "$1" | jsonfilter -e '@.msg[*].index' 2>/dev/null | wc -l)
	printf '<LocalInbox>%s</LocalInbox>\n' "${_tc_n:-0}"
}

tenda_sms_send() {
	[ -n "$1" ] && [ -n "$2" ] || { echo '{"error":"no number or text"}'; return 1; }
	_td_p=$(_hl_path "$3")
	_td_a=$(_addr_for "$_td_p") || { echo '{"success":false}'; return 1; }
	_td_n=$(printf '%s' "$1" | tr -cd '0-9+')
	_td_e=UNICODE
	printf '%s' "$2" | grep -q '[^ -~]' || _td_e=GSM7_default
	_td_r=$(_tenda_set "$_td_a" sendSms \
		"{\"sendSms\":{\"phone\":\"$_td_n\",\"content\":\"$(_zte_ucs2hex "$2")\",\"encode_type\":\"$_td_e\",\"id\":\"-1\",\"time\":\"$(date +%s)\"}}" "$_td_p")
	if _tenda_ok "$_td_r"; then echo '{"success":true}'; else
		printf '{"success":false,"code":"%s"}\n' "$(_zj "$_td_r" errCode)"; return 1; fi
}

tenda_sms_markread() {
	_tr_p=$(_hl_path "$2")
	_tr_a=$(_addr_for "$_tr_p") || { echo '{"success":false}'; return 1; }
	_tr_ids=$(printf '%s' "$1" | tr -c '0-9' ' ' | awk '{ for (i = 1; i <= NF; i++) printf "%s\"%s\"", (i > 1 ? "," : ""), $i }')
	[ -n "$_tr_ids" ] || { echo '{"success":true}'; return 0; }
	_tr_r=$(_tenda_set "$_tr_a" viewSms "{\"viewSms\":{\"id\":[$_tr_ids]}}" "$_tr_p")
	if _tenda_ok "$_tr_r"; then echo '{"success":true}'; else
		printf '{"success":false,"code":"%s"}\n' "$(_zj "$_tr_r" errCode)"; fi
}

tenda_sms_delete() {
	_tx_p=$(_hl_path "$2")
	_tx_a=$(_addr_for "$_tx_p") || { echo '{"success":false}'; return 1; }
	_tx_r=$(_tenda_set "$_tx_a" delSmsList "{\"delSmsList\":{\"idList\":[\"$(printf '%s' "$1" | tr -cd '0-9')\"]}}" "$_tx_p")
	if _tenda_ok "$_tx_r"; then echo '{"success":true}'; else
		printf '{"success":false,"code":"%s"}\n' "$(_zj "$_tx_r" errCode)"; fi
}

hl_ussd() {
	_code="$1"
	[ -n "$_code" ] || { echo '{"error":"no code"}'; return 1; }

	_hl_ctx "$2" >/dev/null 2>&1
	api_post /api/ussd/release "" "$2" >/dev/null 2>&1

	_r=$(api_post /api/ussd/send \
		"<content>$(_xesc "$_code")</content><codeType>CodeType</codeType><timeout></timeout>" "$2")
	case "$_r" in
		*'<response>OK</response>'*) ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)"; return 1 ;;
	esac

	_n=0
	while [ "$_n" -lt 30 ]; do
		sleep 1
		_g=$(api_get /api/ussd/get "$2")
		_c=$(printf '%s' "$_g" | xval content)
		if [ -n "$_c" ]; then
			api_post /api/ussd/release "" "$2" >/dev/null 2>&1
			_c=$(printf '%s' "$_c" | tr -d '\r' | tr '\n' ' ' \
				| sed 's/\\/\\\\/g; s/"/\\"/g')
			printf '{"success":true,"content":"%s"}\n' "$_c"
			return 0
		fi
		_n=$(( _n + 1 ))
	done
	api_post /api/ussd/release "" "$2" >/dev/null 2>&1
	echo '{"success":false,"error":"timeout"}'
	return 1
}

_hl_hexsplit() {
	_hx=$(printf '%s' "$1" | tr -d '\r\n')
	case "$_hx" in 0[xX]*) _hx=${_hx#??} ;; esac
	case "$_hx" in ''|*[!0-9A-Fa-f]*) return 1 ;; esac
	while [ "${#_hx}" -gt 1 ]; do
		case "$_hx" in 0*) _hx=${_hx#0} ;; *) break ;; esac
	done
	[ "${#_hx}" -le 16 ] || return 1
	if [ "${#_hx}" -gt 8 ]; then
		_hx_hi=${_hx%????????}; _hx_lo=${_hx#"$_hx_hi"}
	else
		_hx_hi=0; _hx_lo=$_hx
	fi
	_hx_hi=$(( 0x$_hx_hi )); _hx_lo=$(( 0x$_hx_lo ))
}

_hl_lte_all() {
	_la=$(printf '%s' "$1" | tr -d '\r\n')
	case "$_la" in 0[xX]*) _la=${_la#??} ;; esac
	case "$_la" in ''|*[!0-9A-Fa-f]*) return 1 ;; esac
	while [ "${#_la}" -gt 1 ]; do
		case "$_la" in 0*) _la=${_la#0} ;; *) break ;; esac
	done
	[ "${#_la}" -ge 8 ] || return 1
	case "${_la#?}" in *[!Ff]*) return 1 ;; esac
	return 0
}

_mask_to_bands() {
	_hl_hexsplit "$1" || return 1
	_i=0; _out=""
	while [ "$_i" -lt 32 ]; do
		if [ $(( (_hx_lo >> _i) & 1 )) -eq 1 ]; then _out="$_out $(( _i + 1 ))"; fi
		_i=$(( _i + 1 ))
	done
	_i=0
	while [ "$_i" -lt 32 ]; do
		if [ $(( (_hx_hi >> _i) & 1 )) -eq 1 ]; then _out="$_out $(( _i + 33 ))"; fi
		_i=$(( _i + 1 ))
	done
	echo "$_out" | xargs
}

_bands_to_mask() {
	_mlo=0; _mhi=0
	for _b in $1; do
		case "$_b" in ''|*[!0-9]*) continue ;; esac
		while [ "${#_b}" -gt 1 ]; do
			case "$_b" in 0*) _b=${_b#0} ;; *) break ;; esac
		done
		[ "${#_b}" -le 2 ] && [ "$_b" -ge 1 ] && [ "$_b" -le 64 ] || return 1
		if [ "$_b" -le 32 ]; then
			_mlo=$(( _mlo | (1 << (_b - 1)) ))
		else
			_mhi=$(( _mhi | (1 << (_b - 33)) ))
		fi
	done
	if [ "$_mhi" -gt 0 ]; then
		printf '%X%08X\n' "$_mhi" "$_mlo"
	else
		printf '%X\n' "$_mlo"
	fi
}

_hl_lte_fallback="1 2 3 4 5 7 8 20 28 32 38 40 41"

_hl_ltelist() {
	api_get /api/net/net-mode-list "$1" 2>/dev/null | tr -d '\r\n' \
		| sed -n 's/.*<LTEBandList>\(.*\)<\/LTEBandList>.*/\1/p'
}

hl_supbands() {
	case "$(_web_api "$(_hl_path "$1")")" in
		asr) _a=$(_addr_for "$(_hl_path "$1")") && _asr_supbands "$_a" "$(_hl_path "$1")"; return $? ;;
	esac
	_sl=$(_hl_ltelist "$1")
	[ -n "$_sl" ] || return 1
	{
		printf '%s' "$_sl" | grep -oE 'LTE BC[0-9]+' | sed 's/LTE BC//'
		for _sv in $(printf '%s' "$_sl" | grep -oE '<Value>[0-9A-Fa-f]+</Value>' | sed 's/<[^>]*>//g'); do
			_hl_lte_all "$_sv" && continue
			_mask_to_bands "$_sv" | tr ' ' '\n'
		done
	} | grep -E '^[0-9]+$' | sort -nu | xargs
}

_hl_lte_allval() {
	for _sv in $(_hl_ltelist "$1" | grep -oE '<Value>[0-9A-Fa-f]+</Value>' | sed 's/<[^>]*>//g'); do
		_hl_lte_all "$_sv" && { echo "$_sv"; return 0; }
	done
	echo "7FFFFFFFFFFFFFFF"
}

_asr_supbands() {
	_as_f="$CACHE_DIR/asrbands_$(_tk "$1")"
	if [ ! -s "$_as_f" ] || [ -n "$(find "$_as_f" -mmin +1440 2>/dev/null)" ]; then
		_as_src=$(_srcip_for "$2" "$1")
		curl -s --max-time 8 ${_as_src:+--interface "$_as_src"} -A "$UA" \
			"http://$1/html/internet/band_setting.html" 2>/dev/null \
			| grep -oE 'id="band[0-9]+"' | tr -cd '0-9\n' | sort -nu | xargs > "$_as_f"
	fi
	cat "$_as_f"
}

asr_getbands() {
	_HLP=$(_hl_path "$1")
	_a=$(_addr_for "$_HLP") || return 1
	_ag_sup=$(_asr_supbands "$_a" "$_HLP")
	_ag_t=$(_asr_api "$_a" GET band/getType "" "$_HLP" | tr -cd '0-9')
	if [ "$_ag_t" = 2 ]; then
		_ag_l=$(_asr_api "$_a" GET band/getSetting "" "$_HLP" | tr -c '0-9' ' ' | xargs)
		[ -n "$_ag_l" ] && { echo "$_ag_l"; return 0; }
	fi
	[ -n "$_ag_sup" ] || return 1
	echo "$_ag_sup"
}

asr_setbands() {
	_HLP=$(_hl_path "$2")
	_a=$(_addr_for "$_HLP") || { echo '{"success":false,"error":"noaddr"}'; return 1; }
	_asb_l=$(printf '%s' "$1" | tr -c '0-9' ' ' | xargs | tr ' ' ',')
	_asb_sup=" $(_asr_supbands "$_a" "$_HLP") "
	_asb_all=1
	for _b in $_asb_sup; do
		case ",$_asb_l," in *",$_b,"*) ;; *) _asb_all=0 ;; esac
	done
	if [ "$1" = default ] || [ -z "$_asb_l" ] || [ "$_asb_all" = 1 ]; then
		_asr_api "$_a" POST band/updateType '{"band":"1"}' "$_HLP" >/dev/null
		_asr_api "$_a" POST band/updateSetting '{"band":"250"}' "$_HLP" >/dev/null
	else
		for _b in $(printf '%s' "$_asb_l" | tr ',' ' '); do
			case "$_asb_sup" in *" $_b "*) ;; *) echo '{"success":false,"error":"bad band"}'; return 1 ;; esac
		done
		_asr_api "$_a" POST band/updateType '{"band":"2"}' "$_HLP" >/dev/null
		_asr_api "$_a" POST band/updateSetting "{\"band\":\"$_asb_l\"}" "$_HLP" >/dev/null
	fi
	echo '{"success":true}'
}

hl_getbands() {
	case "$(_web_api "$(_hl_path "$1")")" in asr) asr_getbands "$1"; return $? ;; esac
	_r=$(api_get /api/net/net-mode "$1")
	_lte=$(printf '%s' "$_r" | xval LTEBand)
	[ -n "$_lte" ] || return 1
	if _hl_lte_all "$_lte"; then
		_gb=$(hl_supbands "$1")
		[ -n "$_gb" ] || _gb=$(uci -q get "$CFG.m_$(echo "$(_hl_path "$1")" | sed 's/[^A-Za-z0-9]/_/g').band_full" \
			| tr -c '0-9\n' ' ' | xargs)
		[ -n "$_gb" ] || _gb="$_hl_lte_fallback"
		echo "$_gb"
		return 0
	fi
	_mask_to_bands "$_lte"
}

hl_setbands() {
	case "$(_web_api "$(_hl_path "$2")")" in asr) asr_setbands "$1" "$2"; return $? ;; esac
	_cur=$(api_get /api/net/net-mode "$2")
	_nm=$(printf '%s' "$_cur" | xval NetworkMode)
	[ -n "$_nm" ] || _nm="03"
	# Changing LTE alone must not undo the current GSM/UMTS selection.
	_nb=$(printf '%s' "$_cur" | xval NetworkBand)
	case "$_nb" in ''|*[!0-9A-Fa-f]*) _nb="3FFFFFFF" ;; esac
	if [ "$1" = "default" ] || [ -z "$1" ]; then
		_lte=$(_hl_lte_allval "$2")
	else
		_lte=$(_bands_to_mask "$1") || { echo '{"success":false,"error":"bad band"}'; return 1; }
		[ "$_lte" = "0" ] && return 1
	fi
	_r=$(api_post /api/net/net-mode \
		"<NetworkMode>$_nm</NetworkMode><NetworkBand>$_nb</NetworkBand><LTEBand>$_lte</LTEBand>" "$2")
	case "$_r" in
		*'<response>OK</response>'*) echo '{"success":true}' ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)" ;;
	esac
}

_hl_nb_all() { [ $(( ($1 & 0x3FFFFFFF) == 0x3FFFFFFF )) -eq 1 ]; }

_umts_bit() {
	case "$1" in
		1) echo 400000 ;;
		2) echo 800000 ;;
		5) echo 4000000 ;;
		8) echo 2000000000000 ;;
		*) echo "" ;;
	esac
}
_gsm_bit() {
	case "$1" in
		900)  echo 300 ;;
		1800) echo 80 ;;
		850)  echo 80000 ;;
		1900) echo 200000 ;;
		*) echo "" ;;
	esac
}
_hl_bandbit() { [ "$1" = 3g ] && _umts_bit "$2" || _gsm_bit "$2"; }

_umts_roman() {
	case "$1" in
		I) echo 1 ;; II) echo 2 ;; IV) echo 4 ;; V) echo 5 ;;
		VI) echo 6 ;; VIII) echo 8 ;; *) echo "" ;;
	esac
}

hl_supbands3g() {
	api_get /api/net/net-mode-list "$1" 2>/dev/null | grep -oE 'WCDMA BC[IVX]+' | sed 's/WCDMA BC//' \
		| while read -r _rn; do _n=$(_umts_roman "$_rn"); [ -n "$_n" ] && echo "$_n"; done | sort -nu | xargs
}
hl_supbands2g() {
	api_get /api/net/net-mode-list "$1" 2>/dev/null | grep -oE 'GSM[0-9]+' | sed 's/GSM//' | sort -nu | xargs
}

hl_supmask3g() {
	_mm=0
	for _x in $(api_get /api/net/net-mode-list "$1" 2>/dev/null | sed 's/<LTEBandList>.*//' \
			| grep -oE '<Value>[0-9A-Fa-f]+</Value>' | sed 's/<[^>]*>//g'); do
		_mm=$(( _mm | $(printf '%d' "0x$_x") ))
	done
	echo "$_mm"
}

_hl_ratmask() {
	_rm=0; _rt="$1"; shift
	for _b in "$@"; do
		case "$_b" in ''|*[!0-9]*) continue ;; esac
		_bit=$(_hl_bandbit "$_rt" "$_b"); [ -n "$_bit" ] && _rm=$(( _rm | $(printf '%d' "0x$_bit") ))
	done
	echo "$_rm"
}

_hl_getbands() {
	_rt="$1"; _p="$2"
	_nb=$(api_get /api/net/net-mode "$_p" | xval NetworkBand)
	[ -n "$_nb" ] || return 1
	_m=$(printf '%d' "0x$_nb" 2>/dev/null) || return 1
	[ "$_rt" = 3g ] && _sup=$(hl_supbands3g "$_p") || _sup=$(hl_supbands2g "$_p")
	_hl_nb_all "$_m" && { echo $_sup | xargs; return; }
	for _b in $_sup; do
		_bit=$(_hl_bandbit "$_rt" "$_b"); [ -n "$_bit" ] || continue
		[ $(( (_m & $(printf '%d' "0x$_bit")) != 0 )) -eq 1 ] && printf '%s ' "$_b"
	done
	echo ""
}
hl_getbands3g() { _hl_getbands 3g "$1"; }
hl_getbands2g() { _hl_getbands 2g "$1"; }

_hl_setbands() {
	_rt="$1"; _selarg="$2"; _p="$3"
	_cur=$(api_get /api/net/net-mode "$_p")
	_nm=$(printf '%s' "$_cur" | xval NetworkMode); [ -n "$_nm" ] || _nm="00"
	_lte=$(printf '%s' "$_cur" | xval LTEBand);    [ -n "$_lte" ] || _lte="7FFFFFFFFFFFFFFF"
	_nb=$(printf '%s' "$_cur" | xval NetworkBand); [ -n "$_nb" ] || _nb="3FFFFFFF"
	_m=$(printf '%d' "0x$_nb")
	[ "$_rt" = 3g ] && _sup=$(hl_supbands3g "$_p") || _sup=$(hl_supbands2g "$_p")
	_allsup=$(hl_supmask3g "$_p")
	_thismask=$(_hl_ratmask "$_rt" $_sup)
	_othermask=$(( _allsup & ~_thismask ))
	if _hl_nb_all "$_m"; then _keep=$_othermask; else _keep=$(( _m & _othermask )); fi
	[ "$_selarg" = "default" ] || [ -z "$_selarg" ] && _sel="$_sup" || _sel="$_selarg"
	_new=$(( _keep | $(_hl_ratmask "$_rt" $_sel) ))
	_newnb=$(printf '%X' "$_new")
	_r=$(api_post /api/net/net-mode \
		"<NetworkMode>$_nm</NetworkMode><NetworkBand>$_newnb</NetworkBand><LTEBand>$_lte</LTEBand>" "$_p")
	case "$_r" in
		*'<response>OK</response>'*) echo '{"success":true}' ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)" ;;
	esac
}
hl_setbands3g() { _hl_setbands 3g "$1" "$2"; }
hl_setbands2g() { _hl_setbands 2g "$1" "$2"; }

_zte_login_jar() {
	if [ -n "${WEB_AUTH_DIR:-}" ] && [ -z "${_WEB_HELD:-}" ]; then
		_web_login_once "$2" _zte_login_jar "$@"; return $?
	fi
	_zlj_nonce=""
	if [ "$3" = 1 ] && [ ! -f "$CACHE_DIR/ztestok_$(_sk "$1" "$2").sha256" ]; then
		_zlj_nonce=$(_zj "$(_zte_get "$1" 'LD&nomd' "$2")" LD)
	fi
	if [ "$3" != 1 ] || [ -n "$_zlj_nonce" ] || [ -f "$CACHE_DIR/ztestok_$(_sk "$1" "$2").sha256" ]; then
		rm -f "$CACHE_DIR/ztestok_$(_sk "$1" "$2")"
		_zte_login "$1" "$2" >/dev/null
		return $?
	fi
	_zlj_p=$(_zte_pass "$2")
	if [ "$3" = 1 ]; then
		_zlj_u=$(uci -q get "$CFG.m_$(echo "$2" | sed 's/[^A-Za-z0-9]/_/g').web_user")
		_zlj_p="${_zlj_u:-admin}
$_zlj_p"
	fi
	_zlj_r=$(_zte_set "$1" "goformId=LOGIN&password=$(_zte_b64 "$_zlj_p" | sed 's/+/%2B/g; s/\//%2F/g; s/=/%3D/g')" \
		"$CACHE_DIR/ztejar_$(_sk "$1" "$2")" "$2")
	case "$(_zj "$_zlj_r" result)" in
		0|4) return 0 ;;
		?*) _web_rejected ;;
	esac
	return 1
}

_zte_post_auth() {
	local status=0
	_zpa_j="$CACHE_DIR/ztejar_$(_sk "$1" "$3")"
	_zpa_r=$(_zte_set "$1" "$2" "$_zpa_j" "$3") || status=$?
	case "$_zpa_r" in *'"success"'*) printf '%s' "$_zpa_r"; return 0 ;; esac
	# A modem may already have sent the message or advanced the dialogue.
	# Only retry if the request never went out or was explicitly denied.
	case "$2" in
		goformId=SEND_SMS\&*|goformId=DELETE_SMS\&*|goformId=USSD_PROCESS\&*)
			if [ "$status" != 125 ]; then
				case "$(_zj "$_zpa_r" result)" in
					unauthorized|not_login) ;;
					failure)
						# IP sessions can still read net_select after login expires.
						case "$2" in
							goformId=USSD_PROCESS\&USSD_operator=ussd_send\&*)
								[ "$(cat "$CACHE_DIR/ztestok_$(_sk "$1" "$3")" 2>/dev/null)" = "-" ] && [ "$status" = 0 ] ;;
							*) false ;;
						esac || { printf '%s' "$_zpa_r"; return 1; } ;;
					*) printf '%s' "$_zpa_r"; return 1 ;;
				esac
			fi ;;
	esac
	_zpa_jt=0; [ -z "$_zpa_r" ] && _zpa_jt=1
	_zte_login_jar "$1" "$3" "$_zpa_jt" || return 1
	_zpa_r=$(_zte_set "$1" "$2" "$_zpa_j" "$3")
	printf '%s' "$_zpa_r"
	case "$_zpa_r" in *'"success"'*) return 0 ;; esac
	return 1
}

mt60_band_data() {
	olax_mt60_usb "$1" || return 1
	_hl_ctx "$1" || return 1
	_zte_get "$_HC_A" 'band_list&nomd' "$1"
}

mt60_band_numbers() {
	jsonfilter -s "$1" -e "@.$2[*].band_key" 2>/dev/null |
		sed -n 's/^Band\([1-9][0-9]\{0,2\}\)$/\1/p' | sort -nu |
		awk '{ printf "%s%s", sep, $0; sep=" " }'
}

mt60_bands() {
	local reply supported enabled
	reply=$(mt60_band_data "$1") || return 1
	supported=$(mt60_band_numbers "$reply" band_list)
	[ -n "$supported" ] || return 1
	enabled=$(mt60_band_numbers "$reply" current_band_list)
	[ -n "$enabled" ] || return 1
	enabled=$(awk -v supported="$supported" -v enabled="$enabled" 'BEGIN {
		n=split(enabled, enabled_bands, " "); for (i=1; i<=n; i++) active[enabled_bands[i]]=1
		n=split(supported, bands, " "); for (i=1; i<=n; i++) if (active[bands[i]]) { printf "%s%s", sep, bands[i]; sep=" " }
	}')
	[ -n "$enabled" ] || return 1
	printf '%s|%s\n' "$supported" "$enabled"
}

mt60_setbands() {
	local wanted="$1" path="$2" reply supported sim band payload="" sep="" jar result
	reply=$(mt60_band_data "$path") || return 1
	supported=$(mt60_band_numbers "$reply" band_list)
	[ -n "$supported" ] || return 1
	sim=$(_zj "$reply" simId)
	case "$sim" in ''|*[!0-9]*) return 1 ;; esac
	[ "$wanted" != default ] || wanted="$supported"
	case "$wanted" in *[!0-9\ ]*) return 1 ;; esac
	for band in $wanted; do
		case " $supported " in *" $band "*) ;; *) return 1 ;; esac
		payload="$payload${sep}%22Band$band%22"
		sep=%2C
	done
	[ -n "$payload" ] || return 1
	_hl_ctx "$path" || return 1
	_zte_login_jar "$_HC_A" "$path" 1 || return 1
	jar="$CACHE_DIR/ztejar_$(_sk "$_HC_A" "$path")"
	result=$(_zte_set "$_HC_A" "goformId=SET_BAND&band_list=%5B$payload%5D&simId=$sim" "$jar" "$path") || return 1
	[ "$(_zj "$result" result)" = success ] || return 1
	echo '{"success":true}'
}

_adb_to() {
	_at_t="$1"; shift
	_5GM_ADB=1 adb "$@" 2>/dev/null 1000>&- 6>&- 7>&- 8>&- 9>&- &
	_at_p=$!
	( sleep "$_at_t" & _ws=$!; trap 'kill $_ws 2>/dev/null; exit' TERM; wait $_ws; kill "$_at_p" 2>/dev/null ) </dev/null >/dev/null 2>&1 &
	_at_w=$!
	wait "$_at_p" 2>/dev/null
	kill "$_at_w" 2>/dev/null
}

_adb_foreign() {
	for _af_p in $(pgrep -x adb 2>/dev/null); do
		tr '\0' ' ' < "/proc/$_af_p/cmdline" 2>/dev/null | grep -q -- "$1" || continue
		tr '\0' '\n' < "/proc/$_af_p/environ" 2>/dev/null | grep -qx '_5GM_ADB=1' && continue
		return 0
	done
	return 1
}

_mtk_adb_on() {
	_ma_s="$1:5555"
	_adb_foreign "$_ma_s" && return 1
	case "$(_adb_to 4 devices)" in
		*"$_ma_s	device"*) return 0 ;;
		*"$_ma_s	"*) return 1 ;;
	esac
	_ma_r=$(_adb_to 6 connect "$_ma_s")
	case "$_ma_r" in
		*"connected to"*)
			sleep 1
			case "$(_adb_to 4 devices)" in *"$_ma_s	device"*) return 0 ;; esac
			return 1 ;;
		*refused*|*"unable to connect"*|*"failed to connect"*) ;;
		*) return 1 ;;
	esac
	[ "$(uci -q get "$CFG.m_$(echo "$2" | sed 's/[^A-Za-z0-9]/_/g').hl_adb")" = 0 ] && return 1
	_ma_f="$CACHE_DIR/mtkadb_$(_tk "$1")"
	[ -f "$_ma_f" ] && [ -z "$(find "$_ma_f" -mmin +10 2>/dev/null)" ] && return 1
	: > "$_ma_f"
	_zte_login_jar "$1" "$2" 1 || return 1
	_ma_j="$CACHE_DIR/ztejar_$(_sk "$1" "$2")"
	_ma_src=$(_hl_src "$1" "$2")
	case "$(curl -s --max-time 8 ${_ma_src:+--interface "$_ma_src"} -A "$UA" -b "$_ma_j" -c "$_ma_j" \
		-H "Referer: http://$1/index.html" "http://$1/adbWifiDebugForm.do?adb=1" 2>/dev/null)" in
		*enabled*) logger -t 5gmodem "hilink(mtk): ADB over network enabled on $1 for temperatures" ;;
		*) return 1 ;;
	esac
	sleep 2
	case "$(_adb_to 6 connect "$_ma_s")" in *"connected to"*) ;; *) return 1 ;; esac
	sleep 1
	case "$(_adb_to 4 devices)" in *"$_ma_s	device"*) return 0 ;; esac
	return 1
}

_mtk_usock() {
	_mu_s="$1:5555"; _mu_b=/usr/share/5gmodem/mtk/usock-armv7
	[ -f "$_mu_b" ] || return 1
	_mu_n=$(wc -c < "$_mu_b" | tr -cd '0-9')
	[ "$(_adb_to 5 -s "$_mu_s" shell "toybox wc -c < /data/local/tmp/5gm-usock 2>/dev/null" | tr -cd '0-9')" = "$_mu_n" ] && return 0
	_adb_to 8 -s "$_mu_s" push "$_mu_b" /data/local/tmp/5gm-usock >/dev/null
	_adb_to 5 -s "$_mu_s" shell "chmod 755 /data/local/tmp/5gm-usock" >/dev/null
	[ "$(_adb_to 5 -s "$_mu_s" shell "toybox wc -c < /data/local/tmp/5gm-usock 2>/dev/null" | tr -cd '0-9')" = "$_mu_n" ]
}

mtk_at() {
	_ma_a="$1"; _ma_p="$2"; shift 2
	if [ "$_ma_a" = local ]; then
		MTK_MODE=""; MTK_USOCK=/usr/share/5gmodem/mtk/usock-armv7
		[ -f /usr/share/5gmodem/mtk/env.sh ] && . /usr/share/5gmodem/mtk/env.sh
		if [ -n "$MTK_MODE" ] && [ "$MTK_MODE" != rild ]; then
			_ma_d=$(uci -q get "$CFG.m_ccci.at_port")
			[ -c "$_ma_d" ] || _ma_d=$MTK_AT
			command -v at_lock >/dev/null 2>&1 || . "$RES/atlock.sh"
			at_lock "$_ma_d" 15 || return 1
			for _ma_x in "$@"; do
				if sms_tool -d "$_ma_d" at "$_ma_x"; then echo OK; else echo ERROR; fi
			done | tr -d '\r' | grep -v '^$'
			at_unlock
			return 0
		fi
		for _ma_x in "$@"; do
			"$MTK_USOCK" /dev/socket/rild-atci "$_ma_x" 3000
		done | tr -d '\r' | grep -v '^$'
		return 0
	fi
	command -v adb >/dev/null 2>&1 || return 1
	_mtk_adb_on "$_ma_a" "$_ma_p" || return 1
	_mtk_usock "$_ma_a" || return 1
	_ma_c=""
	for _ma_x in "$@"; do
		_ma_c="$_ma_c/data/local/tmp/5gm-usock /dev/socket/rild-atci '$_ma_x' 3000;"
	done
	_adb_to 12 -s "$_ma_a:5555" shell "$_ma_c" | tr -d '\r' | grep -v '^$'
}

mtk_cell() {
	_mc_f="$CACHE_DIR/mtkcell_$(_tk "$1")"
	if [ -s "$_mc_f" ] && [ $(( $(date +%s) - $(date -r "$_mc_f" +%s 2>/dev/null || echo 0) )) -lt 8 ]; then
		cat "$_mc_f"; return 0
	fi
	_mc_o=$(mtk_at "$1" "$2" AT+ECSQ AT+ECELL AT+CSQ)
	case "$_mc_o" in
		*+ECSQ:*) printf '%s\n' "$_mc_o" > "$_mc_f" ;;
		*) # Keep fallback signal readings, but do not reuse old timing advance.
			if [ -s "$_mc_f" ] && [ -z "$(find "$_mc_f" -mmin +10 2>/dev/null)" ]; then
				cat "$_mc_f"; return 1
			fi ;;
	esac
	printf '%s\n' "$_mc_o"
}

_mtk_pbse() {
	mtk_at "$1" "$2" "AT+EPBSE?" | sed -n 's/^+EPBSE: *//p' | head -1 | tr -d ' '
}

_mtk_lte_bands() {
	awk -v f="$1" -v t="$2" 'BEGIN { o=""
		for (i=0; i<32; i++) if (int(f/2^i)%2) o=o (o?" ":"") (i+1)
		for (i=0; i<32; i++) if (int(t/2^i)%2) o=o (o?" ":"") (i+33)
		print o }'
}

mtk_bandcap() {
	_mb_s="$CFG.m_$(echo "$2" | sed 's/[^A-Za-z0-9]/_/g')"
	_mb_c=$(uci -q get "$_mb_s.mtk_bandcap")
	_mb_v=$(_mtk_pbse "$1" "$2")
	[ -n "$_mb_v" ] || return 1
	if [ -z "$_mb_c" ]; then
		uci -q set "$_mb_s.mtk_bandcap=$_mb_v"; uci -q commit "$CFG"; _mb_c="$_mb_v"
	else
		_mb_n=$(printf '%s|%s' "$_mb_c" "$_mb_v" | awk -F'[|,]' '{ printf "%d,%d,%d,%d", or($1,$5), or($2,$6), or($3,$7), or($4,$8) }' 2>/dev/null)
		if [ -n "$_mb_n" ] && [ "$_mb_n" != "$_mb_c" ]; then
			uci -q set "$_mb_s.mtk_bandcap=$_mb_n"; uci -q commit "$CFG"; _mb_c="$_mb_n"
		fi
	fi
	printf '%s|%s' "$_mb_c" "$_mb_v"
}

mtk_setbands() {
	_a=$(_addr_for "$2") || { echo '{"success":false}'; return 1; }
	_ms_cv=$(mtk_bandcap "$_a" "$2")
	_ms_cap=${_ms_cv%%|*}; _ms_cur=${_ms_cv#*|}
	[ -n "$_ms_cap" ] && [ -n "$_ms_cur" ] || { echo '{"success":false}'; return 1; }
	_ms_g=$(echo "$_ms_cur" | cut -d, -f1); _ms_u=$(echo "$_ms_cur" | cut -d, -f2)
	if [ "$1" = default ] || [ -z "$1" ]; then
		_ms_f=$(echo "$_ms_cap" | cut -d, -f3); _ms_t=$(echo "$_ms_cap" | cut -d, -f4)
	else
		_ms_f=0; _ms_t=0
		for _b in $(echo "$1" | tr ',' ' '); do
			case "$_b" in ''|*[!0-9]*) continue ;; esac
			if [ "$_b" -ge 1 ] && [ "$_b" -le 32 ]; then _ms_f=$(( _ms_f | (1 << (_b - 1)) ))
			elif [ "$_b" -ge 33 ] && [ "$_b" -le 64 ]; then _ms_t=$(( _ms_t | (1 << (_b - 33)) )); fi
		done
		_ms_f=$(( _ms_f & $(echo "$_ms_cap" | cut -d, -f3) ))
		_ms_t=$(( _ms_t & $(echo "$_ms_cap" | cut -d, -f4) ))
		[ $(( _ms_f | _ms_t )) -gt 0 ] || { echo '{"success":false,"error":"no supported band"}'; return 1; }
	fi
	case "$(mtk_at "$_a" "$2" "AT+EPBSE=$_ms_g,$_ms_u,$_ms_f,$_ms_t")" in
		*OK*) rm -f "$CACHE_DIR/mtkcell_$(_tk "$_a")"; echo '{"success":true}' ;;
		*) echo '{"success":false}' ;;
	esac
}

mtk_bands_json() {
	_a=$(_addr_for "$1") || return 1
	_mj_cv=$(mtk_bandcap "$_a" "$1")
	_mj_cap=${_mj_cv%%|*}; _mj_cur=${_mj_cv#*|}
	[ -n "$_mj_cap" ] || return 1
	printf '%s|%s\n' "$(_mtk_lte_bands "$(echo "$_mj_cap" | cut -d, -f3)" "$(echo "$_mj_cap" | cut -d, -f4)")" \
		"$(_mtk_lte_bands "$(echo "$_mj_cur" | cut -d, -f3)" "$(echo "$_mj_cur" | cut -d, -f4)")"
}

_mtk_rat_bits() {
	case "$1" in
		2g) echo "1:900 3:1800 4:1900 7:850" ;;
		3g) echo "0:1 1:2 2:3 3:4 4:5 5:6 6:7 7:8 8:9 9:10 18:19" ;;
	esac
}

_mtk_rat_list() {
	_mrl_o=""
	for _mrl_p in $(_mtk_rat_bits "$1"); do
		[ $(( ($2 >> ${_mrl_p%%:*}) & 1 )) = 1 ] && _mrl_o="$_mrl_o ${_mrl_p#*:}"
	done
	echo $_mrl_o | tr ' ' '\n' | sort -n | xargs
}

_mtk_rat_field() {
	case "$1" in 2g) echo 1 ;; 3g) echo 2 ;; esac
}

mtk_bands_rat() {
	_a=$(_addr_for "$2") || return 1
	_mr_cv=$(mtk_bandcap "$_a" "$2")
	_mr_cap=${_mr_cv%%|*}; _mr_cur=${_mr_cv#*|}
	[ -n "$_mr_cap" ] || return 1
	_mr_f=$(_mtk_rat_field "$1")
	printf '%s|%s\n' "$(_mtk_rat_list "$1" "$(echo "$_mr_cap" | cut -d, -f"$_mr_f")")" \
		"$(_mtk_rat_list "$1" "$(echo "$_mr_cur" | cut -d, -f"$_mr_f")")"
}

mtk_setbands_rat() {
	_a=$(_addr_for "$3") || { echo '{"success":false}'; return 1; }
	_ms_cv=$(mtk_bandcap "$_a" "$3")
	_ms_cap=${_ms_cv%%|*}; _ms_cur=${_ms_cv#*|}
	[ -n "$_ms_cap" ] && [ -n "$_ms_cur" ] || { echo '{"success":false}'; return 1; }
	_ms_f=$(_mtk_rat_field "$1")
	_ms_c=$(echo "$_ms_cap" | cut -d, -f"$_ms_f")
	if [ "$2" = default ] || [ -z "$2" ]; then
		_ms_n=$_ms_c
	else
		_ms_n=0
		for _b in $(echo "$2" | tr ',' ' '); do
			for _ms_p in $(_mtk_rat_bits "$1"); do
				[ "${_ms_p#*:}" = "$_b" ] && _ms_n=$(( _ms_n | (1 << ${_ms_p%%:*}) ))
			done
		done
		_ms_n=$(( _ms_n & _ms_c ))
		[ "$_ms_n" -gt 0 ] || { echo '{"success":false,"error":"no supported band"}'; return 1; }
	fi
	_ms_g=$(echo "$_ms_cur" | cut -d, -f1); _ms_u=$(echo "$_ms_cur" | cut -d, -f2)
	_ms_l=$(echo "$_ms_cur" | cut -d, -f3); _ms_h=$(echo "$_ms_cur" | cut -d, -f4)
	[ "$1" = 2g ] && _ms_g=$_ms_n || _ms_u=$_ms_n
	case "$(mtk_at "$_a" "$3" "AT+EPBSE=$_ms_g,$_ms_u,$_ms_l,$_ms_h")" in
		*OK*) rm -f "$CACHE_DIR/mtkcell_$(_tk "$_a")"; echo '{"success":true}' ;;
		*) echo '{"success":false}' ;;
	esac
}

mtk_getmode() {
	case "$(mtk_at local "$1" "AT+ERAT?" | sed -n 's/^+ERAT: *[0-9]*, *[0-9]*, *\([0-9]*\).*/\1/p' | head -1)" in
		3) echo 4 ;;
		1) echo 2 ;;
		0) echo 8 ;;
		*) echo 1 ;;
	esac
}

mtk_setmode() {
	case "$1" in
		4) _mm_r=3 ;;
		2) _mm_r=1 ;;
		8) _mm_r=0 ;;
		*) _mm_r=6 ;;
	esac
	case "$(mtk_at local "$2" "AT+ERAT=$_mm_r,0")" in
		*OK*) rm -f "$CACHE_DIR/mtkcell_$(_tk local)"; echo '{"success":true}' ;;
		*) echo '{"success":false}' ;;
	esac
}

mtk_temps() {
	_mt_f="$CACHE_DIR/mtktemps_$(_tk "$1")"
	if [ -f "$_mt_f" ] && [ -z "$(find "$_mt_f" -mmin +1 2>/dev/null)" ]; then
		cat "$_mt_f"; return 0
	fi
	command -v adb >/dev/null 2>&1 || return 1
	_mt_o=""
	_mtk_adb_on "$1" "$2" && _mt_o=$(_adb_to 6 -s "$1:5555" shell \
		'for z in /sys/class/thermal/thermal_zone*; do echo "$(cat $z/type) $(cat $z/temp)"; done' | tr -d '\r' \
		| awk '{ k=""
			if ($1=="mtktspa") k="pa"; else if ($1=="mtktscpu") k="cpu"; else if ($1=="mtktswmt") k="wifi"
			else if ($1=="mtktspmic") k="pmic"; else if ($1=="mtktsbattery") k="bat"; else if ($1=="mtktsAP") k="board"
			if (k != "" && $2 ~ /^-?[0-9]+$/ && $2 > 0) printf "%s%s=%.1f", (n++ ? " " : ""), k, $2/1000 }')
	if [ -n "$_mt_o" ]; then
		printf '%s' "$_mt_o" > "$_mt_f"
	elif [ -s "$_mt_f" ] && [ -z "$(find "$_mt_f" -mmin +10 2>/dev/null)" ]; then
		_mt_o=$(cat "$_mt_f")
	fi
	printf '%s' "$_mt_o"
}

# Some ZX297520 firmwares omit realtime_* from goform. Read the mobile
# interface on the stick in one call. Host USB counters include panel traffic.
zx_wan_stats() {
	_zw_s=$(cat "/sys/bus/usb/devices/$1/serial" 2>/dev/null)
	[ -n "$_zw_s" ] && command -v adb >/dev/null 2>&1 || return 1
	_adb_foreign "$_zw_s" && return 1
	case "$(_adb_to 4 devices)" in *"$_zw_s	device"*) ;; *) return 1 ;; esac
	_adb_to 4 -s "$_zw_s" shell '
		n=$(nv get default_wan_name 2>/dev/null)
		case "$n" in ""|*[!A-Za-z0-9_.-]*) n=wan1 ;; esac
		dir=/sys/class/net/$n/statistics
		printf "%s|%s|%s\n" "$(nv get realtime_time 2>/dev/null)" \
			"$(cat "$dir/rx_bytes" 2>/dev/null)" "$(cat "$dir/tx_bytes" 2>/dev/null)"
	' | tr -d '\r' | awk -F'|' 'NF == 3 {
		if ($1 ~ /^[0-9]+$/ && length($1) <= 9) printf "%.0f", $1
		printf "|%s|%s\n", ($2 ~ /^[0-9]+$/ ? $2 : ""), ($3 ~ /^[0-9]+$/ ? $3 : "")
		exit
	}'
}

# WAN address of a ZX297520 stick over ADB: some firmwares (GW510-U) keep wan_ipaddr at 0.0.0.0
# in the web API and in nv, while the address sits on the wan1 interface. Cached for a minute.
zx_wanip() {
	_zw_s=$(cat "/sys/bus/usb/devices/$1/serial" 2>/dev/null)
	[ -n "$_zw_s" ] || return 1
	_zw_f="$CACHE_DIR/zxwan_$(_tk "$1")"
	if [ -f "$_zw_f" ] && [ -z "$(find "$_zw_f" -mmin +1 2>/dev/null)" ]; then
		cat "$_zw_f"; return 0
	fi
	command -v adb >/dev/null 2>&1 || return 1
	_adb_foreign "$_zw_s" && return 1
	case "$(_adb_to 4 devices)" in *"$_zw_s	device"*) ;; *) return 1 ;; esac
	_zw_n=$(_adb_to 6 -s "$_zw_s" shell 'nv get default_wan_name' | tr -d '\r' | head -1)
	case "$_zw_n" in ''|*[!A-Za-z0-9_.-]*) _zw_n=wan1 ;; esac
	_zw_o=$(_adb_to 6 -s "$_zw_s" shell "ip -4 addr show $_zw_n" | tr -d '\r' \
		| sed -n 's/^ *inet \([0-9.]*\)\/.*/\1/p' | head -1)
	case "$_zw_o" in ''|0.0.0.0|*[!0-9.]*) : > "$_zw_f"; return 1 ;; esac
	printf '%s' "$_zw_o" > "$_zw_f"
	printf '%s' "$_zw_o"
}

zx_battery() {
	_zb_d="/sys/bus/usb/devices/$1"
	_zb_s=$(cat "$_zb_d/serial" 2>/dev/null)
	[ -n "$_zb_s" ] || return 1
	_zb_i=""
	for _zb_x in "$_zb_d":*; do
		[ "$(cat "$_zb_x/bInterfaceClass" 2>/dev/null)/$(cat "$_zb_x/bInterfaceSubClass" 2>/dev/null)" = ff/42 ] && _zb_i=1
	done
	[ -n "$_zb_i" ] || return 1
	_zb_f="$CACHE_DIR/zxbat_$(_tk "$1")"
	if [ -f "$_zb_f" ] && [ -z "$(find "$_zb_f" -mmin +1 2>/dev/null)" ]; then
		cat "$_zb_f"; return 0
	fi
	command -v adb >/dev/null 2>&1 || return 1
	_adb_foreign "$_zb_s" && return 1
	case "$(_adb_to 4 devices)" in *"$_zb_s	device"*) ;; *) return 1 ;; esac
	_zb_o=$(_adb_to 6 -s "$_zb_s" shell \
		'cat /sys/class/power_supply/battery/voltage_now; nv get mmi_battery_voltage_line' | tr -d '\r' \
		| awk 'NR == 1 { v = $1 + 0 } NR == 2 { n = split($1, t, "+") }
			END {
				if (v < 2500 || v > 4500 || n < 2) exit
				if (v <= t[1]) { print 0; exit }
				if (v >= t[n]) { print 100; exit }
				for (i = 2; i <= n; i++) if (v < t[i]) break
				printf "%d", ((i - 2) + (v - t[i - 1]) / (t[i] - t[i - 1])) * 100 / (n - 1) + 0.5
			}')
	case "$_zb_o" in ''|*[!0-9]*) return 1 ;; esac
	printf '%s' "$_zb_o" > "$_zb_f"
	printf '%s' "$_zb_o"
}

hl_getmode() {
	case "$(_web_api "$(_hl_path "$1")")" in asr) echo 1; return 0 ;; esac
	_nm=$(api_get /api/net/net-mode "$1" | xval NetworkMode)
	case "$_nm" in
		03) echo 4 ;;
		02) echo 2 ;;
		01) echo 8 ;;
		00|"") echo 1 ;;
		*) echo 1 ;;
	esac
}

hl_setmode() {
	case "$(_web_api "$(_hl_path "$2")")" in asr) echo '{"success":false,"error":"unsupported"}'; return 1 ;; esac
	case "$1" in
		1) _nm="00" ;;
		8) _nm="01" ;;
		2) _nm="02" ;;
		4) _nm="03" ;;
		*) echo '{"error":"bad mode"}'; return 1 ;;
	esac
	_cur=$(api_get /api/net/net-mode "$2")
	_nb=$(printf '%s' "$_cur" | xval NetworkBand); [ -n "$_nb" ] || _nb="3FFFFFFF"
	_lte=$(printf '%s' "$_cur" | xval LTEBand); [ -n "$_lte" ] || _lte="7FFFFFFFFFFFFFFF"
	_r=$(api_post /api/net/net-mode \
		"<NetworkMode>$_nm</NetworkMode><NetworkBand>$_nb</NetworkBand><LTEBand>$_lte</LTEBand>" "$2")
	case "$_r" in
		*'<response>OK</response>'*) echo '{"success":true}' ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)" ;;
	esac
}

_msm_web_post() {
	{
		printf 'header = "Authorization: %s"\n' "$(curl_kq "${_msm_token:-null}")"
		printf 'data-binary = "%s"\n' "$(curl_kq "$(printf '%s' "$1" | tr -d '\r\n')")"
	} | curl -fsS --noproxy '*' --max-time 3 --interface "$_msm_dev" -K - \
		-H 'Content-Type: application/json;charset=UTF-8' "http://$_msm_addr/himiapi/json" 2>/dev/null
}

_msm_web_netdev_matches() {
	[ -n "$_msm_dev" ] || return 1
	local iface
	for iface in /sys/bus/usb/devices/"$_msm_path":*/net/"$_msm_dev"; do
		[ ! -d "$iface" ] || return 0
	done
	return 1
}

_msm_web_config() {
	local config
	config=$(_msm_web_post '{"cmdid":"getconfig","sessionId":null}') || return 1
	[ "$(printf '%s' "$config" | jsonfilter -e '@.reply')" = ok ] || return 1
	_msm_slots=$(printf '%s' "$config" | jsonfilter -e '@.simnum')
	_msm_simlock=$(printf '%s' "$config" | jsonfilter -e '@.simhaspwd')
	case "$_msm_slots:$_msm_simlock" in [123]:true|[123]:false) return 0 ;; *) return 1 ;; esac
}

_msm_web_login() {
	local request reply temp
	[ ! -f "$_msm_session.fail" ] || [ -n "$(find "$_msm_session.fail" -mmin +15 2>/dev/null)" ] || return 1
	request=$(
		. /usr/share/libubox/jshn.sh
		json_init
		json_add_string cmdid login
		json_add_string username "$(_web_user "$_msm_path")"
		json_add_string password "$(_web_pass "$_msm_path")"
		json_add_null sessionId
		json_dump
	)
	reply=$(_msm_web_post "$request") || return 1
	_msm_token=$(printf '%s' "$reply" | jsonfilter -e '@.session')
	case "$_msm_token" in
		''|null|*[!a-zA-Z0-9._-]*) (umask 077; : > "$_msm_session.fail"); return 1 ;;
	esac
	rm -f "$_msm_session.fail"
	temp=$(mktemp "$_msm_session.XXXXXX") || return 1
	printf '%s\n' "$_msm_token" > "$temp" && mv -f "$temp" "$_msm_session" && return 0
	rm -f "$temp"
	return 1
}

_msm_web_request() {
	local payload reply _msm_token
	_msm_token=$(cat "$_msm_session" 2>/dev/null)
	case "$_msm_token" in null|*[!a-zA-Z0-9._-]*) _msm_token= ;; esac
	[ -n "$_msm_token" ] || _msm_web_login || return 1
	payload=$(printf '{"cmdid":"%s","sessionId":"%s"%s}' "$1" "$_msm_token" "${2:-}")
	reply=$(_msm_web_post "$payload") || return 1
	if [ "$(printf '%s' "$reply" | jsonfilter -e '@.reply')" = SessionOut ]; then
		rm -f "$_msm_session"
		_msm_token=
		_msm_web_login || return 1
		payload=$(printf '{"cmdid":"%s","sessionId":"%s"%s}' "$1" "$_msm_token" "${2:-}")
		reply=$(_msm_web_post "$payload") || return 1
	fi
	[ "$(printf '%s' "$reply" | jsonfilter -e '@.reply')" = ok ] || return 1
	printf '%s\n' "$reply"
}

_msm_web_slots() {
	local status
	status=$(_msm_web_request getsimset) || return 1
	_msm_active=$(printf '%s' "$status" | jsonfilter -e '@.params.simcurrent')
	_msm_selected=$(printf '%s' "$status" | jsonfilter -e '@.params.simset')
	case "$_msm_slots:$_msm_active" in 1:0|2:[01]|3:[012]) return 0 ;; *) return 1 ;; esac
}

_msm_web_apn() (
	local reply current profile name apn pdp i
	reply=$(_msm_web_request getapninfo) || exit 1
	current=$(printf '%s' "$reply" | jsonfilter -e '@.params.apncurrent')
	case "$1" in
		'')
			. /usr/share/libubox/jshn.sh
			json_init
			json_add_string current "$current"
			json_add_array profiles
			i=0
			while [ "$i" -lt 100 ]; do
				profile=$(printf '%s' "$reply" | jsonfilter -e "@.params.apnlist[$i]")
				[ -n "$profile" ] || break
				name=$(printf '%s' "$profile" | jsonfilter -e '@.apnname')
				apn=$(printf '%s' "$profile" | jsonfilter -e '@.apn')
				pdp=$(printf '%s' "$profile" | jsonfilter -e '@.pdptype')
				json_add_object ''
				json_add_string index "$i"
				json_add_string name "$name"
				json_add_string apn "$apn"
				json_add_string pdp "$pdp"
				json_close_object
				i=$((i + 1))
			done
			json_close_array
			json_dump
			;;
		*[!0-9]*|???*) exit 1 ;;
		*)
			profile=$(printf '%s' "$reply" | jsonfilter -e "@.params.apnlist[$1]")
			[ -n "$profile" ] || exit 1
			[ "$1" = "$current" ] || _msm_web_request setcurrentapn ",\"params\":$profile" >/dev/null || exit 1
			echo '{"ok":true}'
			;;
	esac
)

msm_web() {
	local _msm_path="$2" _msm_addr _msm_dev _msm_session _msm_token="" _msm_slots _msm_simlock _msm_active _msm_selected
	local sys overview mode field target i writable
	legacy_android_usb "$_msm_path" || return 1
	_hl_ctx "$_msm_path" || return 1
	_msm_addr=$_HC_A; _msm_dev=$_HC_D
	# Prove that the selected RNDIS device speaks this API before sending credentials or controls.
	_msm_web_netdev_matches && _msm_web_config || return 1
	_msm_session="$(_sess_file "$_msm_addr" "$_msm_path").msmweb"
	case "$1" in
		identify) echo '{"msm_web":true}' ;;
		metrics)
			echo 'web 1'
			sys=$(_msm_web_request getsysinfo)
			overview=$(_msm_web_request getoverview)
			printf 'cid %s\n' "$(printf '%s' "$sys" | jsonfilter -e '@.params.cellid')"
			for field in IMEI IMSI ICCID; do
				printf '%s %s\n' "$field" "$(printf '%s' "$overview" | jsonfilter -e "@.params.$field")"
			done
			if _msm_web_slots; then
				printf 'slots %s\nslot %s\nsimlock %s\n' "$_msm_slots" "$_msm_active" "$_msm_simlock"
			fi
			;;
		mode)
			mode=$(_msm_web_request getnetworkmode | jsonfilter -e '@.params.netmode')
			case "$mode" in 0) echo 1 ;; 1) echo 4 ;; 2) echo 2 ;; *) return 1 ;; esac
			;;
		setmode)
			case "$3" in 1) mode=0 ;; 4) mode=1 ;; 2) mode=2 ;; *) return 1 ;; esac
			_msm_web_request setnetworkmode ",\"params\":{\"netmode\":\"$mode\"}" >/dev/null
			;;
		slots)
			_msm_web_slots || return 1
			writable=false
			[ "$_msm_simlock" = false ] && [ "$_msm_slots" -gt 1 ] && writable=true
			printf '{"type":"android","active":"%s","writable":%s,"slots":[' "$((_msm_active + 1))" "$writable"
			for i in 1 2 3; do
				[ "$i" -le "$_msm_slots" ] || break
				[ "$i" = 1 ] || printf ','
				printf '{"id":"%s","label":"SIM %s"}' "$i" "$i"
			done
			printf ']}\n'
			;;
		setslot)
			case "$3" in 1|2|3) target=$(( $3 - 1 )) ;; *) return 1 ;; esac
			_msm_web_slots && [ "$_msm_simlock" = false ] && [ "$target" -lt "$_msm_slots" ] || return 1
			[ "$target" = "$_msm_selected" ] || _msm_web_request setsimnum ",\"params\":$target,\"params1\":\"\"" >/dev/null
			;;
		apn)
			_msm_web_apn "$3" || { echo '{"ok":false}'; return 1; }
			;;
		reboot)
			_msm_web_request rebootcmd ',"params":"reboot"' >/dev/null
			;;
		*) return 1 ;;
	esac
}

# Shared by OpenWrt and Linux. A rejected or ambiguous write must not restart the stick.
_zte_device_mode() {
	local _a _r _result
	_a=$(_addr_for "$(_hl_path "$1")") || { echo '{"success":false,"code":"noaddr"}'; return; }
	_r=$(_zte_set "$_a" "goformId=SET_DEVICE_MODE&debug_enable=$2" "" "$1")
	_result=$(_zj "$_r" result)
	case "$_result" in
		'set_devicemode successfully!'|successfully|success)
			if _tenda_on "$_a" "$1"; then
				_tenda_set "$_a" deviceAction '{"deviceAction":{"action":"0"}}' "$1" >/dev/null
			else
				_zte_set "$_a" "goformId=REBOOT_DEVICE" "" "$1" >/dev/null
			fi
			printf '{"success":true,"mode":"%s","reboot":1}\n' "$3" ;;
		*) printf '{"success":false,"code":"%s"}\n' "$(jsafe "$_result")" ;;
	esac
}

if [ "$2" = mt60 ] && [ -r "$RES/mt60-web.sh" ]; then
	. "$RES/mt60-web.sh"
	if mt60_native; then
		case "$1" in
			json|metrics) exec ubus -t 4 call mt60 radio ;;
			addr) printf '%s\n' "${MT60_ORIGIN#http://}" ;;
			devname) echo 'OLAX MT60' ;;
			probe) printf '{"hilink":1,"addr":"%s"}\n' "${MT60_ORIGIN#http://}" ;;
			*) printf '%s\n' '{"success":false}'; exit 1 ;;
		esac
		exit 0
	fi
fi

case "$1" in
	smscount) _os_path="$2" ;;
	smsread|smsdel|smsmarkread) _os_path="$3" ;;
	smssend) _os_path="$4" ;;
esac
case "${_os_path:-}" in *[!0-9.-]*) _os_path="" ;; esac
if [ -n "${_os_path:-}" ] && openstick_netdev "/sys/bus/usb/devices/$_os_path" >/dev/null; then
	case "$1" in
		smsmarkread) echo '{"success":true}'; exit 0 ;;
		*) exec "$RES/openstick.sh" "$_os_path" "$1" "$2" "$3" ;;
	esac
fi

case "$1" in
	msmweb)       msm_web "$2" "$3" "$4"; exit $? ;;
	devname)     api_get /api/device/information "$2" 2>/dev/null | xval DeviceName ;;
	probe)
		_a=$(_addr_for "$2") || { echo '{"hilink":0}'; exit 0; }
		_pv=$(_vidpid_for "$2")
		[ -n "$_pv" ] || _pv="$(cat "/sys/bus/usb/devices/$2/idVendor" 2>/dev/null):$(cat "/sys/bus/usb/devices/$2/idProduct" 2>/dev/null)"
		usb_web_profile "$_pv" "$(cat "/sys/bus/usb/devices/$2/product" 2>/dev/null)"
		if [ "$USB_WEB_API" = mm200 ]; then
			if [ "$USB_WEB_MODE" = probe ] && ! mm200_metrics_json "$2" >/dev/null; then
				echo '{"hilink":0}'; exit 0
			fi
			printf '{"hilink":1,"addr":"%s","classify":"mm200"}\n' "$_a"
			exit 0
		fi
		if [ "$USB_WEB_API" = asr ]; then
			printf '{"hilink":1,"addr":"%s","classify":"asr"}\n' "$_a"
			exit 0
		fi
		if [ "$USB_WEB_API" = netgear ]; then
			case "$(_ng_at "$_a" ATI)" in
				*OK*) printf '{"hilink":1,"addr":"%s","classify":"netgear"}\n' "$_a" ;;
				*) printf '{"hilink":0,"addr":"%s"}\n' "$_a" ;;
			esac
			exit 0
		fi
		_r=$(api_get /api/device/basic_information "$2")
		case "$_r" in
			*'<classify>'*) printf '{"hilink":1,"addr":"%s","classify":"%s"}\n' \
				"$_a" "$(printf '%s' "$_r" | xval classify)" ; exit 0 ;;
		esac
		_r=$(_zte_get "$_a" modem_main_state "$2")
		case "$_r" in
			*'"modem_main_state"'*)
				_zp_tokf="$CACHE_DIR/ztestok_$(_sk "$_a" "$2")"
				if [ ! -f "$_zp_tokf.sha256" ] && [ ! -f "$_zp_tokf.b64" ]; then
					_zp_src=$(_hl_src "$_a" "$2")
					_zp_cfg=$(curl -s --max-time 3 ${_zp_src:+--interface "$_zp_src"} -A "$UA" "http://$_a/js/config/ufi/mfxxx/config.js" 2>/dev/null)
					case "$_zp_cfg" in *PASSWORD_ENCODE_NEW:!1*|*PASSWORD_ENCODE_NEW:false*) : > "$_zp_tokf.b64" ;; esac
				fi
				printf '{"hilink":1,"addr":"%s","classify":"zte"}\n' "$_a"; exit 0 ;;
		esac
		case "$(_yota_get "$_a" "$2")" in
			*InterfaceType*=*) printf '{"hilink":1,"addr":"%s","classify":"yota"}\n' "$_a" ;;
			*) printf '{"hilink":0,"addr":"%s"}\n' "$_a" ;;
		esac
		;;
	json|metrics) metrics_json "$2" ;;
	asr)
		_a=$(_addr_for "$5") || exit 1
		case "$2" in
			get) _asr_call "$_a" GET "$3" "" "$5" ;;
			set) _asr_call "$_a" POST "$3" "$4" "$5" ;;
			api) _asr_api "$_a" GET "$3" "" "$5" ;;
		esac ;;
	addr)        _addr_for "$2" ;;
	huawei-radio) api_get /api/device/signal "$2" | _huawei_radio ;;
	get)         api_get "$2" "$3" ;;
	connect)
		case "$(_web_api "$2")" in
			zte|mt60|yota-zte) _a=$(_addr_for "$2") && _zte_post_auth "$_a" "goformId=CONNECT_NETWORK" "$2" >/dev/null ;;
			*) api_post /api/dialup/mobile-dataswitch "<dataswitch>1</dataswitch>" "$2" ;;
		esac ;;
	disconnect)
		case "$(_web_api "$2")" in
			zte|mt60|yota-zte) _a=$(_addr_for "$2") && _zte_post_auth "$_a" "goformId=DISCONNECT_NETWORK" "$2" >/dev/null ;;
			*) api_post /api/dialup/mobile-dataswitch "<dataswitch>0</dataswitch>" "$2" ;;
		esac ;;
	reboot)
		case "$(_web_api "$2")" in
			zte|mt60|yota-zte)
				_a=$(_addr_for "$2") || exit 0
				if _tenda_on "$_a" "$2"; then
					_tenda_set "$_a" deviceAction '{"deviceAction":{"action":"0"}}' "$2" >/dev/null
				else
					_zte_post_auth "$_a" "goformId=REBOOT_DEVICE" "$2" >/dev/null
				fi ;;
			*) api_post /api/device/control "<Control>1</Control>" "$2" ;;
		esac ;;
	mode)
		case "$2" in
			debug|1) _m=1 ;;
			normal|0) _m=0 ;;
			*) echo '{"error":"mode must be debug or normal"}'; exit 0 ;;
		esac
		case "$(_web_api "$3")" in
			zte|mt60|yota-zte) _zte_device_mode "$3" "$_m" "$2"; exit 0 ;;
		esac
		_r=$(api_post /api/device/mode "<mode>$_m</mode>" "$3")
		case "$_r" in
			*'<response>OK</response>'*) printf '{"success":true,"mode":"%s"}\n' "$2" ;;
			*) printf '{"success":false,"code":"%s"}\n' "$(printf '%s' "$_r" | xval code)" ;;
		esac
		;;
	smsread)     case "$(_web_api "$3")" in
			mm200) _mark_sms "${2:-in}" "$3" ;;
			asr) asr_sms_list "${2:-in}" "$3" ;;
			zte|mt60|yota-zte) if _is_tenda "$3"; then tenda_sms_list "${2:-in}" "$3"; else zte_sms_list "${2:-in}" "$3"; fi ;;
			*) sms_list "${2:-in}" "$3" ;;
		esac ;;
	smscount)    case "$(_web_api "$2")" in
			mm200) echo '{"success":false,"error":"unsupported"}'; exit 1 ;;
			asr) asr_sms_count "$2" ;;
			zte|mt60|yota-zte) if _is_tenda "$2"; then tenda_sms_count "$2"; else zte_sms_count "$2"; fi ;;
			*) api_get /api/sms/sms-count "$2" | _huawei_sms_usage ;;
		esac ;;
	smssend)     case "$(_web_api "$4")" in
			mm200) echo '{"success":false,"error":"unsupported"}'; exit 1 ;;
			asr) asr_sms_send "$2" "$3" "$4" ;;
			zte|mt60|yota-zte) if _is_tenda "$4"; then tenda_sms_send "$2" "$3" "$4"; else zte_sms_send "$2" "$3" "$4"; fi ;;
			*) sms_send "$2" "$3" "$4" ;;
		esac
		exit $? ;;
	smsdel)      case "$(_web_api "$3")" in
			mm200) echo '{"success":false,"error":"unsupported"}'; exit 1 ;;
			asr) asr_sms_delete "$2" "$3" ;;
			zte|mt60|yota-zte) if _is_tenda "$3"; then tenda_sms_delete "$2" "$3"; else zte_sms_delete "$2" "$3"; fi ;;
			*) sms_delete "$2" "$3" ;;
		esac
		exit $? ;;
	smsmarkread) case "$(_web_api "$3")" in
			mm200) echo '{"success":false,"error":"unsupported"}'; exit 1 ;;
			asr) asr_sms_markread "$2" "$3" ;;
			zte|mt60|yota-zte) if _is_tenda "$3"; then tenda_sms_markread "$2" "$3"; else echo '{"success":true}'; fi ;;
			*) echo '{"success":true}' ;;
		esac ;;
	ussd)        case "$(_web_api "$3")" in
			mm200) _mark_ussd "$2" "$3" ;;
			*) hl_ussd "$2" "$3" ;;
		esac ;;
	getbands)    hl_getbands "$2" ;;
	setbands)    hl_setbands "$2" "$3" ;;
	supbands)    hl_supbands "$2" ;;
	getbands3g)  hl_getbands3g "$2" ;;
	setbands3g)  hl_setbands3g "$2" "$3" ;;
	supbands3g)  hl_supbands3g "$2" ;;
	getbands2g)  hl_getbands2g "$2" ;;
	setbands2g)  hl_setbands2g "$2" "$3" ;;
	supbands2g)  hl_supbands2g "$2" ;;
	getmode)     hl_getmode "$2" ;;
	zteapn)
		case "$2" in
			get) zte_apn_get "$3" ;;
			set) zte_apn_set "$3" "$4" "$5" ;;
			*) echo '{"error":"usage: zteapn get [path] | set <apn> <IP|IPv4v6> [path]"}'; exit 1 ;;
		esac ;;
	mt60bands)   mt60_bands "$2"; exit $? ;;
	mt60setbands) mt60_setbands "$2" "$3"; exit $? ;;
	ztebands|ztesetbands|ztebands3g|ztesetbands3g|zteussd|zgetmode|zsetmode)
		. "$RES/zte-ext.sh"
		case "$1" in
			ztebands)      zte_bands "$2" ;;
			ztesetbands)   zte_setbands "$2" "$3"; exit $? ;;
			ztebands3g)    zte_bands_3g "$2" ;;
			ztesetbands3g) zte_setbands_3g "$2" "$3"; exit $? ;;
			zteussd)       zte_ussd "$2" "$3" "$4"; exit $? ;;
			zgetmode)      zte_getmode "$2" ;;
			zsetmode)      zte_setmode "$2" "$3"; exit $? ;;
		esac ;;
	mtkbands)    mtk_bands_json "$2" ;;
	mtksetbands) mtk_setbands "$2" "$3" ;;
	mtkgetmode)  mtk_getmode "$2" ;;
	mtkbands3g)  mtk_bands_rat 3g "$2" ;;
	mtkbands2g)  mtk_bands_rat 2g "$2" ;;
	mtksetbands3g) mtk_setbands_rat 3g "$2" "$3" ;;
	mtksetbands2g) mtk_setbands_rat 2g "$2" "$3" ;;
	mtksetmode)  mtk_setmode "$2" "$3" ;;
	setmode)     hl_setmode "$2" "$3" ;;
	getroaming)  hl_getroaming "$2" ;;
	setroaming)  hl_setroaming "$2" "$3" ;;
	*)
		echo "usage: hilink.sh {probe|json|addr|get <ep>|connect|disconnect|reboot} [usb-path]" >&2
		exit 1
		;;
esac
exit 0
