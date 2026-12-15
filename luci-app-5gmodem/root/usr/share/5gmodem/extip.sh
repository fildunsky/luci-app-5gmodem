#!/bin/sh
[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

CACHE="/tmp/5gmodem/extip.json"
LOCK="/tmp/5gmodem/extip.lock"
DEV=""

. /usr/share/5gmodem/extip-common.sh
TTL_DEFAULT=300
TMO=7

_now() { read -r _n _ < /proc/uptime; printf '%s' "${_n%%.*}"; }

_esc() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }

_host() { printf '%s' "$1" | sed -e 's#^[a-zA-Z]*://##' -e 's#/.*##' -e 's#:.*##'; }

_defdev() { ip -4 route show default 2>/dev/null | awk 'NR==1{for(i=1;i<NF;i++) if($i=="dev"){print $(i+1); exit}}'; }

_devof() {
	[ -n "$1" ] || return 0
	if [ -e "/sys/class/net/$1" ]; then printf '%s' "$1"; return 0; fi
	_d=$(ifstatus "$1" 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null)
	[ -n "$_d" ] || _d=$(ifstatus "${1}_4" 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null)
	[ -n "$_d" ] && [ -e "/sys/class/net/$_d" ] && printf '%s' "$_d"
}

_rkey() {
	if [ -n "$DEV" ]; then
		_a4=$(ip -4 -o addr show dev "$DEV" 2>/dev/null | awk 'NR==1{print $4}')
		_a6=$(ip -6 -o addr show dev "$DEV" scope global 2>/dev/null | awk 'NR==1{print $4}')
		printf '%s@%s@%s|%s' "$DEV" "$_a4" "$_a6" "$(_defdev)"
		return 0
	fi
	_r4=$(ip -4 route show default 2>/dev/null | awk 'NR==1{print $3"@"$5}')
	_r6=$(ip -6 route show default 2>/dev/null | awk 'NR==1{print $3"@"$5}')
	printf '%s|%s' "$_r4" "$_r6"
}

_setscope() {
	DEV=$(_devof "$1")
	[ -n "$DEV" ] && [ "$DEV" = "$(_defdev)" ] && DEV=""
	if [ -n "$DEV" ]; then
		_sfx=$(printf '%s' "$DEV" | tr -c 'A-Za-z0-9_.-' '_')
		CACHE="/tmp/5gmodem/extip_$_sfx.json"
		LOCK="/tmp/5gmodem/extip_$_sfx.lock"
	fi
}

_has_v6() {
	[ -n "$(ip -6 route show default 2>/dev/null | head -1)" ] || return 1
	[ -z "$DEV" ] && return 0
	[ -n "$(ip -6 -o addr show dev "$DEV" scope global 2>/dev/null | head -1)" ]
}

_parse6() {
	# Check the entire token. Matching just a prefix loses the suffix after ::.
	printf '%s\n' "$1" | awk '
	function groups(part,    n,i,a) {
		if (part == "") return 0
		if (part ~ /^:|:$/) return -1
		n=split(part,a,":")
		for (i=1;i<=n;i++)
			if (length(a[i])>4 || a[i] !~ /^[0-9a-fA-F]+$/) return -1
		return n
	}
	function valid(ip,    pos,left,right) {
		pos=index(ip,"::")
		if (!pos) return groups(ip)==8
		left=groups(substr(ip,1,pos-1))
		right=groups(substr(ip,pos+2))
		return left>=0 && right>=0 && left+right<8
	}
	{
		n=split($0,fields,/[^[:alnum:]:.]+/)
		for (i=1;i<=n;i++)
			if (fields[i] ~ /:/ && valid(fields[i])) { print fields[i]; exit }
	}'
}

_fetch() {
	_fu="$1"; _ff="$2"; _fa="$3"
	[ $# -ge 4 ] && _fd="$4" || _fd="$DEV"
	case "$_fu" in http://*|https://*) ;; *) return 1 ;; esac
	if command -v curl >/dev/null 2>&1; then
		set -- -"$_ff" -fsL --max-time "$TMO"
		case "$_fu" in https://*) set -- "$@" --proto-redir '=https' ;; esac
		if [ -n "$_fd" ]; then
			if [ "$_ff" = "6" ]; then
				_fsrc6=$(ip -6 -o addr show dev "$_fd" scope global 2>/dev/null \
					| awk '{for(i=1;i<=NF;i++) if($i=="inet6"){sub(/\/.*/,"",$(i+1)); if($(i+1) !~ /^fe80:/){print $(i+1); exit}}}')
				[ -n "$_fsrc6" ] && set -- "$@" --interface "$_fsrc6" || set -- "$@" --interface "$_fd"
			else
				set -- "$@" --interface "$_fd"
			fi
		fi
		[ -n "$_fa" ] && set -- "$@" -A "$_fa"
		case "$_fu" in *-internet.yandex.net/*) set -- "$@" -H "Origin: https://yandex.ru" ;; esac
		curl "$@" "$_fu" 2>/dev/null
	else
		[ -n "$_fd" ] && return 0
		if [ -n "$_fa" ]; then
			wget -"$_ff" -q -O - -T "$TMO" -U "$_fa" "$_fu" 2>/dev/null
		else
			wget -"$_ff" -q -O - -T "$TMO" "$_fu" 2>/dev/null
		fi
	fi
}

_write() {
	printf '%s' "$1" > "$CACHE.$$" 2>/dev/null && mv "$CACHE.$$" "$CACHE" 2>/dev/null
}

_enabled() { [ "$(_u extip_enabled)" = "1" ]; }

_refresh() {
	URL4=$(_url4)
	URL6=$(_url6)
	UA=$(_u extip_ua)

	IP4=""; CC=""; IP6=""; SRC4=""; SRC6=""
	if [ -n "$URL4" ]; then
		_o=$(_fetch "$URL4" 4 "$UA")
		IP4=$(_parse4 "$_o")
		[ -z "$IP4" ] || CC=$(_parsecc "$_o")
		[ -n "$IP4" ] && SRC4=$(_host "$URL4")
	fi
	if [ -n "$URL6" ] && _has_v6; then
		_o6=$(_fetch "$URL6" 6 "$UA")
		IP6=$(_parse6 "$_o6")
		[ -n "$IP6" ] && SRC6=$(_host "$URL6")
		[ -z "$IP6" ] || [ -n "$CC" ] || CC=$(_parsecc "$_o6")
	fi
	if [ -z "$CC" ] && [ -n "${IP4:-$IP6}" ]; then
		_cu=$(_ccurl)
		if [ -n "$_cu" ]; then
			_ccip="${IP4:-$IP6}"
			CC=$(_parsecc "$(_fetch "$(printf '%s' "$_cu" | sed "s|{ip}|$_ccip|g")" 4 "$UA" "")")
			[ -n "$CC" ] || [ -z "$IP4" ] || [ -z "$IP6" ] || \
				CC=$(_parsecc "$(_fetch "$(printf '%s' "$_cu" | sed "s|{ip}|$IP6|g")" 4 "$UA" "")")
		fi
	fi

	_write "$(printf '{"enabled":1,"dev":"%s","ip":"%s","ip6":"%s","cc":"%s","src":"%s","src6":"%s","ts":%s,"rk":"%s"}' \
		"$(_esc "$DEV")" "$(_esc "$IP4")" "$(_esc "$IP6")" "$(_esc "$CC")" \
		"$(_esc "$SRC4")" "$(_esc "$SRC6")" "$(_now)" "$(_esc "$(_rkey)")")"
}

_spawn() {
	(
		flock -n 9 2>/dev/null || exit 0
		_refresh
	) 9>"$LOCK" >/dev/null 2>&1 </dev/null &
}

case "$1" in
get)
	if ! _enabled; then
		rm -f /tmp/5gmodem/extip.json /tmp/5gmodem/extip_*.json 2>/dev/null
		echo '{"enabled":0}'
		exit 0
	fi
	_setscope "$2"
	TTL=$(_u extip_ttl); case "$TTL" in ''|*[!0-9]*) TTL="$TTL_DEFAULT" ;; esac
	[ "$TTL" -ge 30 ] 2>/dev/null || TTL="$TTL_DEFAULT"
	OLD=$(cat "$CACHE" 2>/dev/null)
	STALE=1
	if [ -n "$OLD" ]; then
		_ts=$(printf '%s' "$OLD" | sed -n 's/.*"ts":\([0-9]*\).*/\1/p')
		_rk=$(printf '%s' "$OLD" | sed -n 's/.*"rk":"\([^"]*\)".*/\1/p')
		case "$_ts" in ''|*[!0-9]*) _ts=0 ;; esac
		_age=$(( $(_now) - _ts ))
		[ "$_age" -lt 0 ] && _age=0
		if [ "$_age" -lt "$TTL" ] && [ "$_rk" = "$(_rkey)" ]; then STALE=0; fi
	fi
	[ "$STALE" = 1 ] && _spawn
	if [ -n "$OLD" ]; then printf '%s\n' "$OLD"; else echo '{"enabled":1}'; fi
	;;
now)
	_enabled || { echo '{"enabled":0}'; exit 0; }
	_setscope "$2"
	_refresh
	cat "$CACHE" 2>/dev/null || echo '{"enabled":1}'
	echo
	;;
flush)
	rm -f /tmp/5gmodem/extip.json /tmp/5gmodem/extip_*.json 2>/dev/null
	echo '{"ok":1}'
	;;
probe)
	_pu="$2"; _pf="$3"; _pa="$4"
	case "$_pf" in 6) _pf=6 ;; *) _pf=4 ;; esac
	[ -n "$_pu" ] || { echo '{"ok":0,"error":"no-url"}'; exit 0; }
	_po=$(_fetch "$_pu" "$_pf" "$_pa")
	if [ "$_pf" = 6 ]; then _pi=$(_parse6 "$_po"); else _pi=$(_parse4 "$_po"); fi
	_pc=$(_parsecc "$_po")
	if [ -z "$_pc" ] && [ -n "$_pi" ] && [ "$_pf" = 4 ]; then
		_pcu="$5"; [ -n "$_pcu" ] || _pcu=$(_ccurl)
		[ -n "$_pcu" ] && _pc=$(_parsecc "$(_fetch "$(printf '%s' "$_pcu" | sed "s|{ip}|$_pi|g")" 4 "$_pa")")
	fi
	if [ -n "$_pi" ]; then
		printf '{"ok":1,"ip":"%s","cc":"%s","src":"%s"}\n' \
			"$(_esc "$_pi")" "$(_esc "$_pc")" "$(_esc "$(_host "$_pu")")"
	else
		printf '{"ok":0,"error":"no-answer","src":"%s"}\n' "$(_esc "$(_host "$_pu")")"
	fi
	;;
*)
	echo "Usage: $0 get [iface] | now [iface] | flush | probe <url> [4|6] [ua] [country-url]" >&2
	exit 1
	;;
esac
