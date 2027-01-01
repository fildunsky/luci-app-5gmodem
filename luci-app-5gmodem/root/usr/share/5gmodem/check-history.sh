#!/bin/sh
# Sourced by sessionwatch, netpri and stats. Use the existing page probe and
# the shared route lock. No extra timers, AT commands or persistent files.

_check_targets() {
	_uci5g_dump | awk -F= '
		$2=="pingwidget" { keys[++n]=$1; next }
		{ val=substr($2,2,length($2)-2) }
		$1~/\.host$/ { sub(/\.host$/, "", $1); host[$1]=val }
		$1~/\.mode$/ { sub(/\.mode$/, "", $1); mode[$1]=val }
		END {
			for (i=1;i<=n;i++) {
				k=keys[i]; h=host[k]
				if (length(h)>120 || h !~ /^[A-Za-z0-9._:][A-Za-z0-9._:-]*$/ || seen[h]++) continue
				key=h; gsub(/[^A-Za-z0-9.-]/,"_",key)
				print h, (mode[k]~/^(10|30|60|300)$/ ? mode[k] : 0),key
			}
		}'
}

# Called with uplink.lock held, once per accepted result, never on a cache hit.
_check_record() {
	local file="$1/recent" stamp="$2" host="$3" reply="$4" ms
	case "$reply" in *'"busy":'*|*'"pending":'*) return 0 ;; esac
	case "$reply" in
		'{"ok":1,"ms":'*) ms=${reply#*\"ms\":}; ms=${ms%%[!0-9]*}
			case "$ms" in ''|0?*|?????????*) return ;; esac ;;
		'{"ok":0}'|'{"ok":0,'*) ms=-1 ;;
		*) return ;;
	esac
	# Each automatic target produces at most 40 samples per window, even
	# with the dashboard open. Bound manual traffic as well.
	[ -f "$file" ] || : > "$file"
	awk -v now="$stamp" -v host="$host" -v ms="$ms" '
		$1>now-600 && $1<=now { rows[n++%419]=$0 }
		END {
			for (i=n>419?n-419:0;i<n;i++) print rows[i%419]
			print now,host,ms
		}' "$file" > "$file.tmp" && mv -f "$file.tmp" "$file"
}

_check_history() {
	local file=/tmp/5gmodem/ping/recent
	[ -s "$file" ] && [ "$(uci5g_get '@5gmodem[0]' widget_status)" != 0 ] || return 0
	_check_targets | awk -v now="$1" '
		FILENAME=="-" { allowed[$1]=1; next }
		NF==3 && $1~/^[0-9]+$/ && $1>now-600 && $1<=now && allowed[$2] && $3~/^(-1|[0-9]+)$/ {
			printf "%s[\"%s\",%d,%d]", (n++ ? "," : ""),$2,$1,$3
		}' - "$file"
}

_check_background() {
	local dir=/tmp/5gmodem/ping now host period key last seen reply count=0
	# Don't compete with a throughput measurement. A stale status file alone
	# must not suppress all subsequent samples.
	if [ -s /tmp/5gmodem/speedtest.json ]; then
		read -r reply < /tmp/5gmodem/speedtest.json
		case "$reply" in *'"running":1'*) pgrep -f 5gmodem-speedtest >/dev/null 2>&1 && return 0 ;; esac
	fi
	read -r now _ < /proc/uptime || return 0
	now=${now%%.*}
	# Oldest results first. Never start a batch of ten network jobs at once.
	_check_targets | while read -r host period key; do
		[ "$period" -gt 0 ] || continue
		[ "$period" -ge 30 ] || period=30
		# Let the existing ping command reclaim abandoned locks.
		[ ! -d "$dir/$key.lock" ] || [ -n "$(find "$dir/$key.lock" -maxdepth 0 -mmin +1 2>/dev/null)" ] || continue
		seen=0
		[ ! -s "$dir/$key.ui" ] || read -r seen < "$dir/$key.ui"
		case "$seen" in ''|*[!0-9]*) seen=0 ;; esac
		[ "$seen" = 0 ] || [ "$((now-seen))" -gt "$((period+5))" ] || continue
		last=0
		if [ -s "$dir/$key.json" ] && read -r reply < "$dir/$key.json"; then
			last=${reply##*\"sample\":}; last=${last%%[!0-9]*}
			[ -n "$last" ] || last=0
		fi
		[ "$last" = 0 ] || [ "$((now-last))" -ge "$period" ] || continue
		printf '%s %s\n' "$last" "$host"
	done | sort -n | while read -r last host; do
		"$RES/netpri.sh" ping "$host" background </dev/null >/dev/null 2>&1
		count=$((count+1))
		[ "$count" -lt 3 ] || break
	done
}
