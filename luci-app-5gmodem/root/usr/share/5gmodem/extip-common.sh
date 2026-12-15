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

# Exclude private and unfinished addresses from both WebUI metrics and curl.
_global6_for() {
	[ -n "$1" ] || return 1
	ip -6 -o addr show dev "$1" scope global 2>/dev/null | awk '
		/(^|[[:space:]])(tentative|deprecated|dadfailed)([[:space:]]|$)/ { next }
		{ for (i=1;i<NF;i++) if ($i=="inet6" && $(i+1) ~ /^[23][[:xdigit:]][[:xdigit:]][[:xdigit:]]:/) {
			sub(/\/.*/, "", $(i+1)); print $(i+1); exit
		} }'
}
