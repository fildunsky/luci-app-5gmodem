# Shared by the external address card and speed test.
URL4_DEFAULT="https://api.country.is/"
URL6_DEFAULT="https://api6.ipify.org"
CCURL_DEFAULT="https://api.country.is/{ip}"

_u() { uci -q get "5gmodem.@5gmodem[0].$1"; }

_url4() { _v=$(_u extip_url);    [ -n "$_v" ] || _v=$(_u speedtest_ip_url); [ -n "$_v" ] || _v="$URL4_DEFAULT"; printf '%s' "$_v"; }
_url6() { _v=$(_u extip_url6);   [ -n "$_v" ] || _v="$URL6_DEFAULT"; printf '%s' "$_v"; }
_ccurl() { _v=$(_u extip_cc_url); [ -n "$_v" ] || _v=$(_u speedtest_cc_url); [ -n "$_v" ] || _v="$CCURL_DEFAULT"; printf '%s' "$_v"; }

_parse4() {
	printf '%s' "$1" | grep -oE '(^|[^0-9.:])([0-9]{1,3}\.){3}[0-9]{1,3}([^0-9.:]|$)' \
		| grep -oE '([0-9]{1,3}\.){3}[0-9]{1,3}' \
		| awk -F. '$1<=255&&$2<=255&&$3<=255&&$4<=255 && $1!=0&&$1!=10&&$1!=127&&$1<224 && !($1==169&&$2==254) && !($1==172&&$2>=16&&$2<=31) && !($1==192&&$2==168) && !($1==100&&$2>=64&&$2<=127) {print; exit}'
}

_parsecc() {
	_c=$(printf '%s\n' "$1" | tr -d '\r' | grep -oE '^[A-Za-z][A-Za-z]$' | head -1)
	[ -n "$_c" ] || _c=$(printf '%s' "$1" \
		| grep -oiE '"country(_?code)?"[[:space:]]*:[[:space:]]*"[A-Za-z][A-Za-z]"' \
		| grep -oE '[A-Za-z][A-Za-z]"$' | tr -d '"' | head -1)
	printf '%s' "$_c" | tr 'a-z' 'A-Z'
}
