#!/bin/sh
# One versioned line per view. Optional styles follow the size (rsrp=4-ring).
# Zero hides an auto-discovered item. Never accept labels or arbitrary paths.
dir=/etc/5gmodem
file=$dir/widget-layouts
umask 077

validate_layout() {
	[ "$1" = auto ] && return 0
	[ -n "$1" ] && [ "${#1}" -le 8192 ] || return 1
	case "$1" in *[!a-z0-9=,-]*) return 1 ;; esac
	printf '%s\n' "$1" | awk -F, '
	NF > 128 { exit 1 }
	{
		for (i = 1; i <= NF; i++) {
			if (split($i, a, "=") != 2 || seen[a[1]]++) exit 1
			k = a[1]; n = a[2]
			if (n ~ /-b[012]$/) {
				if (k !~ /^(route|speed|(ping|services)-[a-z0-9]+)$/ || n ~ /^0-/) exit 1
				sub(/-b[012]$/, "", n)
			}
			raw = n
			if (length(n) > 8 && substr(n, length(n)-7) ~ /^-m[0-9a-f]+$/) {
				if (k != "cell" || substr(n, length(n)-5) == "ffffff") exit 1
				n = substr(n, 1, length(n)-8)
			}
			if (n ~ /-fit$/) {
				if (k != "ant" && k != "carriers") exit 1
				sub(/-fit$/, "", n)
			}
			if (n ~ /-h[123]$/) sub(/-h[123]$/, "", n)
			if ((n == 0 || n == 1) && n != raw) exit 1
			group = k ~ /^group[1-4]$/
			if (group && n !~ /-/) exit 1
			if (index(n, "-")) {
				if (split(n, b, "-") != 2) exit 1
				n = b[1]; style = b[2]
				metric = k ~ /^(rsrp|sinr|rsrq|rssi|rscp|ecio|temp)$/
				meter = metric || k ~ /^(ant|carriers|cell|neighbors|trial|modems)$/
				if (group) {
					if (style !~ /^(r[a-k][a-k]|[rgf][a-k][a-k][a-k][a-k])$/) exit 1
					for (j=2;j<=length(style);j++) if (index(substr(style,j+1),substr(style,j,1))) exit 1
				}
				if (n == 0 || n == 1 || !(group || (style == "range" && k == "ant") || (style == "wide" && k == "route" && n == 4) ||
				    (style == "delta" && metric && k != "temp") ||
				    (style == "histogram" && k ~ /^ping-/) ||
				    (k == "quota" && style == "pace") ||
				    (k == "rates" && style ~ /^(scales|plot)(fixed)?$/) ||
				    (meter && style ~ /^(ring|bars|smooth|value)$/) || (style == "line" && k == "chart") ||
				    (k == "stack" && style ~ /^(signal|bands|temps|session|events|cycle|smart)$/) ||
				    (k == "checks" && style ~ /^(answers|delay)$/) ||
				    (k == "compare" && style ~ /^(cells|aerials|rates|latency)(fixed)?$/) ||
				    (style == "value" && (k == "time" || k == "traffic")))) exit 1
			}
			t = k ~ /^(ping|services)-[a-z0-9]+$/ && length(k) <= (k ~ /^ping-/ ? 53 : 57)
			if (!t && !group && k !~ /^(route|speed|rsrp|sinr|rsrq|rssi|rscp|ecio|temp|traffic|time|quota|rates|chart|compare|stack|ant|carriers|neighbors|trial|ttl|reboot|freq|cell|hist|checks|timeline|modems|second|watchdog|quality|handover|gps)$/) exit 1
			if (k=="second" && n != 16) exit 1
			if (k=="gps" && n !~ /^(2|4|8|16)$/) exit 1
			if ((group || k=="checks" || k=="modems" || k=="watchdog" || k=="quality" || k=="handover") && n !~ /^(4|8|16)$/) exit 1
			if (k=="timeline" && n !~ /^(8|16)$/) exit 1
			if (n !~ /^(0|1|2|4|8|12|16)$/ || (n == 1 && !t && k != "route" && k != "speed") || (n == 12 && k != "speed")) exit 1
			if (n == 2 && k == "route") exit 1
			if (n) visible++
		}
		if (!visible) exit 1
	}'
}

# Optional third record has its own revision so a layout edit cannot
# overwrite appearance changes made from another browser.
valid_look() {
	local meter
	case "$1" in none-*|soft-*|full-*) ;; *) return 1 ;; esac
	meter=${1#*-}
	case "$meter" in
		auto|bars|ring|value) return 0 ;;
		auto-*|bars-*|ring-*|value-*) ;;
		*) return 1 ;;
	esac
	case "${1#*-*-}" in
		auto-*|blue-*|green-*|purple-*|rose-*) ;;
		*) return 1 ;;
	esac
	case "${1#*-*-*-}" in [0-3][0-9a-f][0-9a-f]) ;; *) return 1 ;; esac
}

read_layouts() {
	look=
	phonepro=
	phonesimple=
	pro=0:auto
	simple=0:auto
	if [ -e "$file" ]; then
		{ IFS= read -r pro && IFS= read -r simple && {
			IFS= read -r look || [ -z "$look" ]
			IFS= read -r phonepro || :
			IFS= read -r phonesimple || :
		}; } < "$file" || return 1
		if [ -n "$look" ]; then
			case "${look%%:*}" in ''|*[!0-9]*|0?*) return 1 ;; esac
			valid_look "${look#*:}" || return 1
		fi
		for row in "$pro" "$simple" "${phonepro:-0:auto}" "${phonesimple:-0:auto}"; do
			case "$row" in *[!a-z0-9=,:-]*) return 1 ;; [0-9]*:*) ;; *) return 1 ;; esac
		done
	fi
}

# A preset is a copy of the draft, never an update to the live layout.
# Keep revisions for deleted slots so stale tabs cannot recreate a set.
widget_sets() {
	local path record current name tmp slot sep
	case "$2" in pro|simple) ;; *) return 1 ;; esac
	path=$dir/widget-sets
	exec 9>/tmp/5gmodem-widget-layout.lock || return 1
	flock 9 || return 1
	if [ "$#" -eq 5 ]; then
		case "$3" in [1-4]) ;; *) return 1 ;; esac
		case "$4" in ''|*[!0-9]*|0?*) return 1 ;; esac
		[ "${#4}" -le 9 ] || return 1
		name=${5%%:*}
		if [ "$5" != 'none:auto' ]; then
			case "$name" in ''|*[!a-f0-9]*) return 1 ;; esac
			[ "${#name}" -le 192 ] && [ "$(( ${#name} % 2 ))" = 0 ] || return 1
			[ "${5#*:}" != auto ] && validate_layout "${5#*:}" || return 1
		fi
		slot=$path/$2$3
		current=0
		if [ -f "$slot" ]; then
			IFS=: read -r current record < "$slot" || return 1
		fi
		if [ "$current" != "$4" ]; then printf '{"conflict":true}\n'; return 0; fi
		mkdir -p "$path" || return 1
		tmp=$(mktemp "$path/.new.XXXXXX") || return 1
		printf '%s:%s\n' "$(( $4 + 1 ))" "$5" > "$tmp" && mv -f "$tmp" "$slot" || return 1
	elif [ "$#" -ne 2 ]; then return 1; fi
	printf '{"sets":{'
	sep=
	for slot in 1 2 3 4; do
		[ -f "$path/$2$slot" ] || continue
		IFS= read -r record < "$path/$2$slot" || return 1
		case "$record" in *[!a-z0-9=,:-]*) return 1 ;; esac
		printf '%s"%s":"%s"' "$sep" "$slot" "$record"
		sep=,
	done
	printf '}}\n'
}

if [ "$1" = sets ]; then
	widget_sets "$@"
	exit $?
elif [ "$#" -eq 0 ]; then
	read_layouts || exit 1
else
	# A combined editor save must validate both revisions under the same lock.
	if [ "$#" -eq 5 ]; then
		[ "$1" != look ] && valid_look "$5" || exit 1
		case "$4" in ''|*[!0-9]*|0?*) exit 1 ;; esac
		[ "${#4}" -le 9 ] || exit 1
	else
		[ "$#" -eq 3 ] || exit 1
	fi
	case "$1" in pro|simple|phonepro|phonesimple|look) ;; *) exit 1 ;; esac
	case "$2" in ''|*[!0-9]*|0?*) exit 1 ;; esac
	[ "${#2}" -le 9 ] || exit 1
	if [ "$1" = look ]; then valid_look "$3"; else validate_layout "$3"; fi || exit 1
	exec 9>/tmp/5gmodem-widget-layout.lock || exit 1
	flock 9 || exit 1
	read_layouts || exit 1
	current=$pro
	[ "$1" != phonepro ] || current=${phonepro:-0:auto}
	[ "$1" != phonesimple ] || current=${phonesimple:-0:auto}
	[ "$1" != simple ] || current=$simple
	[ "$1" != look ] || current=${look:-0:soft-auto}
	if [ "$#" -eq 5 ]; then
		old_look=${look:-0:soft-auto}
		if [ "${old_look%%:*}" != "$4" ]; then
			printf '{"conflict":true}\n'
			exit 0
		fi
		look=$(( $4 + 1 )):$5
	fi
	if [ "$#" -eq 5 ] || [ "$2" = 0 ] || [ "$current" != "$2:$3" ]; then
		if [ "${current%%:*}" != "$2" ]; then
			printf '{"conflict":true}\n'
			exit 0
		fi
		next=$(( $2 + 1 )):$3
		case "$1" in phonepro) phonepro=$next ;; phonesimple) phonesimple=$next ;; simple) simple=$next ;; look) look=$next ;; pro) pro=$next ;; esac
		mkdir -p "$dir" || exit 1
		tmp=$(mktemp "$file.XXXXXX") || exit 1
		trap 'rm -f "$tmp"' EXIT
		{
			printf '%s\n%s\n' "$pro" "$simple" && {
				if [ -n "$phonepro$phonesimple" ]; then
					printf '%s\n%s\n%s\n' "$look" "$phonepro" "$phonesimple"
				elif [ -n "$look" ]; then printf '%s\n' "$look"; fi
			}
		} > "$tmp" && mv -f "$tmp" "$file" || exit 1
	fi
fi
printf '{"pro":"%s","simple":"%s"' "$pro" "$simple"
[ -z "$look" ] || printf ',"look":"%s"' "$look"
[ -z "$phonepro" ] || printf ',"phonepro":"%s"' "$phonepro"
[ -z "$phonesimple" ] || printf ',"phonesimple":"%s"' "$phonesimple"
printf '}\n'
