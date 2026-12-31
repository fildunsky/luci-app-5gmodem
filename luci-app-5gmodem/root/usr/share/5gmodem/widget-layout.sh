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
			if (index(n, "-")) {
				if (split(n, b, "-") != 2) exit 1
				n = b[1]; style = b[2]
				metric = k ~ /^(rsrp|sinr|rsrq|rssi|rscp|ecio|temp)$/
				meter = metric || k == "ant" || k == "carriers"
				if (n == 0 || !((style == "ring" && metric) ||
				    (style == "bars" && meter) || (style == "line" && k == "chart") ||
				    (style == "value" && (meter || k == "time" || k == "traffic")))) exit 1
			}
			t = k ~ /^(ping|services)-[a-z0-9]+$/ && length(k) <= (k ~ /^ping-/ ? 53 : 57)
			if (!t && k !~ /^(route|speed|rsrp|sinr|rsrq|rssi|rscp|ecio|temp|traffic|time|chart|ant|carriers|neighbors|trial|ttl|reboot|freq|cell|hist)$/) exit 1
			if (n !~ /^(0|1|2|4|8|12|16)$/ || (n == 1 && !t) || (n == 12 && k != "speed")) exit 1
			if (n && n < 8 && k ~ /^(chart|carriers|neighbors|trial|ttl|reboot|freq|cell|hist)$/) exit 1
			if (n && n < 4 && k == "route") exit 1
			if (n) visible++
		}
		if (!visible) exit 1
	}'
}

read_layouts() {
	pro=0:auto
	simple=0:auto
	if [ -e "$file" ]; then
		{ IFS= read -r pro && IFS= read -r simple; } < "$file" || return 1
		for row in "$pro" "$simple"; do
			case "$row" in *[!a-z0-9=,:-]*) return 1 ;; [0-9]*:*) ;; *) return 1 ;; esac
		done
	fi
}

if [ "$#" -eq 0 ]; then
	read_layouts || exit 1
else
	[ "$#" -eq 3 ] || exit 1
	case "$1" in pro|simple) ;; *) exit 1 ;; esac
	case "$2" in ''|*[!0-9]*|0?*) exit 1 ;; esac
	[ "${#2}" -le 9 ] && validate_layout "$3" || exit 1
	exec 9>/tmp/5gmodem-widget-layout.lock || exit 1
	flock 9 || exit 1
	read_layouts || exit 1
	current=$pro
	[ "$1" != simple ] || current=$simple
	if [ "$2" = 0 ] || [ "$current" != "$2:$3" ]; then
		if [ "${current%%:*}" != "$2" ]; then
			printf '{"conflict":true}\n'
			exit 0
		fi
		next=$(( $2 + 1 )):$3
		if [ "$1" = simple ]; then simple=$next; else pro=$next; fi
		mkdir -p "$dir" || exit 1
		tmp=$(mktemp "$file.XXXXXX") || exit 1
		trap 'rm -f "$tmp"' EXIT
		printf '%s\n%s\n' "$pro" "$simple" > "$tmp" && mv -f "$tmp" "$file" || exit 1
	fi
fi
printf '{"pro":"%s","simple":"%s"}\n' "$pro" "$simple"
