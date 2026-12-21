#!/bin/sh
# Called only by bands.sh for the Telstra netifd owner. All MIPC access
# goes through the port's wrappers, which share a lock with telstra-monitor.
set -f
get() { uci -q get "network.wan.$1"; }
[ "$(get proto)" = telstra ] || exit 1

read_mode() {
	TELSTRA_WAIT=5 /usr/sbin/telstra-at 'AT+ERAT?' | tr -d '\r ' |
		awk -F, '/^\+ERAT:/ && $3 ~ /^(3|15|19|21)$/ { print $3; exit }'
}

valid_mask() {
	case "$1" in *[!0-9A-F\ ]*) return 1 ;; esac
	[ "${#1}" = 59 ] && printf '%s\n' "$1" | grep -Eq '^[0-9A-F]{8} [0-9A-F]{8} [0-9A-F]{16} [0-9A-F]{24}$'
}

read_mask() {
	local value
	value=$(TELSTRA_WAIT=6 /usr/sbin/telstra-at 'AT+EPBSEH?' | tr -d '\r" ' |
		sed -n 's/^+EPBSEH://p' | tr 'a-f,' 'A-F ' |
		# FG360 omits the high LTE word when no band above B32 is enabled.
		sed -E 's/^([0-9A-F]{8} [0-9A-F]{8} [0-9A-F]{8}) ([0-9A-F]{24})$/\100000000 \2/')
	valid_mask "$value" && printf '%s\n' "$value"
}

# EPBSEH puts the low LTE word first. Keep GSM, UMTS and NR opaque.
lte_list() {
	local word pos=1 bits i
	set -- $1
	for word in "${3%????????}" "${3#????????}"; do
		bits=$((0x$word))
		i=0
		while [ "$i" -lt 32 ]; do
			[ $((bits & 1)) -eq 0 ] || echo "$pos"
			bits=$((bits >> 1)); pos=$((pos+1)); i=$((i+1))
		done
	done
}

snapshot() {
	current=$(read_mask) || return 1
	all=$(get band_mask_all | tr a-f A-F)
	valid_mask "$all" || all=$current
	supported=$(lte_list "$all" | xargs)
	enabled=$(lte_list "$current" | xargs)
	[ -n "$supported" ] && [ -n "$enabled" ] || return 1
	for b in $enabled; do case " $supported " in *" $b "*) ;; *) return 1 ;; esac; done
}

manual() {
	[ "$(get band_steer)" != 1 ] && [ -x /usr/sbin/telstra-bands ] &&
		[ -x /usr/libexec/telstra/telstra-bands ]
}

write_mask() {
	local wanted="$1" lo=0 hi=0 band next actual
	manual && snapshot || return 1
	[ "$wanted" != default ] || wanted=$supported
	for band in $wanted; do
		case "$band" in [1-9]|[1-6][0-9]) ;; *) return 1 ;; esac
		case " $supported " in *" $band "*) ;; *) return 1 ;; esac
		if [ "$band" -le 32 ]; then lo=$((lo | (1 << (band-1))))
		else hi=$((hi | (1 << (band-33)))); fi
	done
	[ "$lo" != 0 ] || [ "$hi" != 0 ] || return 1
	set -- $current
	next=$(printf '%s %s %08X%08X %s' "$1" "$2" "$lo" "$hi" "$4")
	[ "$next" != "$current" ] || return 0
	manual || return 1
	TELSTRA_WAIT=15 /usr/sbin/telstra-bands $next >/dev/null || return 1
	for delay in 0 1 1; do
		[ "$delay" = 0 ] || sleep "$delay"
		actual=$(read_mask) && [ "$actual" = "$next" ] && break
	done
	[ "$actual" = "$next" ] && manual && [ "$(get proto)" = telstra ] || return 1
	# Persist only verified masks. The port reapplies them at netifd setup.
	uci -q set "network.wan.band_mask_all=$all" &&
		uci -q set "network.wan.band_mask=$next" && uci -q commit network || return 1
	if [ "$(get auto)" != 0 ] && [ "$(uci -q get '5gmodem.@5gmodem[0].airplane')" != 1 ]; then
		ubus call telstra-cell reconnect | jsonfilter -e '@.ok' | grep -qx true
	fi
}

case "$1" in
	mgmtinfo) echo '{"source":"vendor"}'; exit ;;
	getmode) read_mode; exit ;;
	getsupportedmodes) printf '21 Auto\n19 LTE/NR\n15 NR\n3 LTE\n'; exit ;;
	setmode|setmodelive|setbands|setall)
		exec 6>/tmp/5gmodem/telstra-write.lock || exit 1
		flock -n 6 || exit 1
		[ -z "$(uci -q changes network)" ] || exit 1
		case "$1" in
			setmode|setmodelive)
				case "$2" in 3|15|19|21) ;; *) exit 1 ;; esac
				ubus -t 45 call telstra-cell set_mode "{\"mode\":$2}" | jsonfilter -e '@.ok' | grep -qx true || exit 1
				for delay in 0 1 1; do
					[ "$delay" = 0 ] || sleep "$delay"
					mode=$(read_mode)
					[ "$mode" = "$2" ] && break
				done
				[ "$mode" = "$2" ] && [ "$(get proto)" = telstra ] || exit 1
				uci -q set "network.wan.rat_mode=$2" && uci -q commit network
				exit $? ;;
			setbands) write_mask "$2"; exit $? ;;
			setall)
				if [ "$#" = 2 ] && [ "${2#lte=}" != "$2" ] && write_mask "${2#lte=}"; then
					printf '{"id":"%s","state":"done","takeover":0,"applied":["lte"],"failed":[]}\n' "$$"
				else
					printf '{"id":"%s","state":"done","takeover":0,"applied":[],"failed":[{"what":"lte","why":"rejected"}]}\n' "$$"
				fi
				exit ;;
		esac ;;
	getbands) snapshot && echo "$enabled"; exit $? ;;
	getsupportedbands) snapshot && echo "$supported"; exit $? ;;
	json|jsonrefresh|mgmtjson) ;;
	*) exit 1 ;;
esac
[ "$1" != mgmtjson ] || printf '{"source":"vendor","bands":'
printf '{"modem":"Fibocom FG360"'
mode=$(read_mode)
if [ -n "$mode" ]; then
	printf ',"currentmode":"%s","modes":[{"id":"21","label":"Auto"},{"id":"19","label":"LTE/NR"},{"id":"15","label":"NR"},{"id":"3","label":"LTE"}]' "$mode"
fi
if snapshot; then
	manual || printf ',"readonly":true,"mode_writable":true'
	printf ',"supported":['
	sep=
	for b in $supported; do printf '%s{"band":%s}' "$sep" "$b"; sep=,; done
	printf '],"enabled":[%s]' "$(echo "$enabled" | tr ' ' ',')"
else
	printf ',"nobandctl":true'
fi
printf '}'
[ "$1" != mgmtjson ] || printf '}'
echo
