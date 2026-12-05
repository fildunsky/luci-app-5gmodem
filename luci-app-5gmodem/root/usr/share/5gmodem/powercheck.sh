#!/bin/sh

RES=/usr/share/5gmodem

PATHS=$("$RES/listmodems.sh" 2>/dev/null | jsonfilter -e '@[*].path' 2>/dev/null)

TOTAL=0
COUNT=0
PRESENT=""

for P in $PATHS; do
	D="/sys/bus/usb/devices/$P"
	[ -d "$D" ] || continue
	COUNT=$((COUNT + 1))
	PRESENT="$PRESENT $P"

	MA=$(cat "$D/bMaxPower" 2>/dev/null | tr -cd '0-9')
	[ -n "$MA" ] && TOTAL=$((TOTAL + MA))
done

# An unbound USB network interface is normal with Ethernet data in RC mode.
# Keep kernel faults visible even when the affected device has disappeared.
NOW=$(cut -d. -f1 /proc/uptime 2>/dev/null)
dmesg 2>/dev/null | awk -v now="$NOW" -v paths="$PRESENT" -v count="$COUNT" -v ma="$TOTAL" '
	BEGIN { n = split(paths, modem, " ") }
	now != "" && /^\[ *[0-9]+\.[0-9]+\] +/ {
		line = tolower($0)
		stamp = substr(line, 2) + 0
		if (stamp > now + 1 || now - stamp > 120) next
		sub(/^\[[^]]+\] +/, "", line)
		if (line !~ /^(usb|hub) / || line !~ /error -71([^0-9]|$)|cannot enable|over-current/)
			next
		fault = 1
		split(line, fields, " ")
		path = fields[2]
		sub(/:$/, "", path)
		if (path ~ /^usb[0-9]+-port[0-9]+$/) {
			sub(/^usb/, "", path)
			sub(/-port/, "-", path)
		} else if (path ~ /-port[0-9]+$/) {
			sub(/-port/, ".", path)
		}
		for (i = 1; i <= n; i++)
			if (modem[i] == path || index(modem[i], path ".") == 1) affected[i] = 1
	}
	END {
		for (i = 1; i <= n; i++)
			if (affected[i]) who = who (who == "" ? "" : " ") modem[i]
		printf "{\"modems\":%d,\"total_ma\":%d,\"kernel_errors\":%d,\"suspect\":%d,\"paths\":\"%s\"}\n", count, ma, fault, fault, who
	}
'
