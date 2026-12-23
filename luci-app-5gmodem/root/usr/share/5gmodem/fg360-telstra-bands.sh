#!/bin/sh
# Called only by bands.sh for the Telstra netifd owner. All MIPC access
# goes through the port's wrappers, which share a lock with telstra-monitor.
set -f
get() { uci -q get "network.wan.$1"; }
[ "$(get proto)" = telstra ] || exit 1

mipc=/usr/share/5gmodem/fg360-mipc
. /usr/share/5gmodem/fg360-radio.sh

radio_available() {
	[ -x "$mipc" ] && [ "$("$mipc" radio-version 2>/dev/null)" = 1 ]
}

at() {
	local reply
	reply=$(LD_LIBRARY_PATH=/opt/telstra/lib "$mipc" "$1") || return 1
	printf '%s\n' "$reply" | terminal_ok || return 1
	printf '%s\n' "$reply"
}

radio_read() {
	local reply
	reply=$(at "AT+$1?") || return 1
	printf '%s\n' "$reply" | payload "$1"
}

# Only NR carriers in the current MIPC report, never a capability mask
# or an LTE anchor on a cell advertising EN-DC.
live_nr_bands() {
	at 'AT+EDMFAPP=6,4' | tr -d '\r' | awk -F, '
		/^\+EDMFAPP: *6,4,"NR PCC",/ && $4 ~ /^[1-9][0-9]*$/ && $4 <= 1024 && $6 > 0 { print $4 }
		/^\+EDMFAPP: *6,4,"NR SCC [0-9]+",/ && $4 == 1 && $6 ~ /^[1-9][0-9]*$/ && $6 <= 1024 && $8 > 0 { print $6 }
	' | sort -nu
}

lte_lock() {
	local value
	value=$(radio_read EMMCHLCK) || return 1
	case "$value" in
		0|0,*) echo off ;;
		1,7,0,*) parse_lock "$value" 7 ;;
		*) return 1 ;;
	esac
}

write_cell() {
	local prior wanted expected
	prior=$(lte_lock) || return 1
	[ -n "$prior" ] || return 1
	case "$1" in
		off)
			wanted=0; expected=off
			if [ "$CELL_TRIAL_OWNER" = 1 ]; then
				[ "$prior" = "$CELL_TRIAL_EXPECTED" ] || return 1
			fi ;;
		cell)
			valid_number "$2" 46589 && valid_number "$3" 503 || return 1
			[ "$CELL_TRIAL_OWNER" != 1 ] || [ "$prior" = off ] || return 1
			wanted="1,7,0,$2,$3"; expected="cell $2 $3" ;;
		*) return 1 ;;
	esac
	[ "$prior" != "$expected" ] || return 0
	at "AT+EMMCHLCK=$wanted" >/dev/null || return 1
	[ "$(lte_lock)" = "$expected" ]
}

write_arch() {
	local prior wanted
	case "$1" in
		sa|3) wanted=3 ;; nsa|5) wanted=5 ;; full|auto|sa+nsa|7) wanted=7 ;; *) return 1 ;;
	esac
	prior=$(radio_read E5GOPT) || return 1
	case "$prior" in 3|5|7) ;; *) return 1 ;; esac
	[ "$prior" != "$wanted" ] || return 0
	at "AT+E5GOPT=$wanted" >/dev/null || return 1
	[ "$(radio_read E5GOPT)" = "$wanted" ]
}

read_mode() {
	TELSTRA_AT_TIMEOUT=1800 TELSTRA_WAIT=2 /usr/sbin/telstra-at 'AT+ERAT?' | tr -d '\r ' |
		awk -F, '/^\+ERAT:/ && $3 ~ /^(1|3|15|19|21)$/ { print $3; exit }'
}

# The stock UI uses MIPC RAT 1 for UMTS. The port's rpcd only accepts
# LTE/NR profiles. Temporary switches must not modify the netifd profile.
live_rat() {
	case "$1" in 1|3|15|19|21) ;; *) return 1 ;; esac
	TELSTRA_WAIT=2 timeout 9 telstra-cli --nw_set_rat "$1" </dev/null >/dev/null || return 1
	[ "$(read_mode)" = "$1" ]
}

cs_ready() {
	local reg act
	reg=$(TELSTRA_AT_TIMEOUT=1800 TELSTRA_WAIT=1 /usr/sbin/telstra-at 'AT+CREG?' | tr -d '\r ' | awk -F, '/^\+CREG:/{print $2; exit}')
	case "$reg" in 1|5) ;; *) return 1 ;; esac
	act=$(TELSTRA_AT_TIMEOUT=1800 TELSTRA_WAIT=1 /usr/sbin/telstra-at 'AT+COPS?' | tr -d '\r ' | awk -F, '/^\+COPS:/{print $4; exit}')
	case "$act" in 2|4|5|6) return 0 ;; *) return 1 ;; esac
}

restore_rat() {
	trap - EXIT HUP INT TERM
	if ! live_rat "$old" && ! live_rat "$old"; then
		logger -t 5gmodem 'FG360: failed to restore radio mode after USSD'
		exit 32
	fi
	# A lost PDP context can leave netifd reporting up on a dead link.
	[ "$was_up" = true ] || return 0
	sleep 5
	[ "$(get proto)" = telstra ] && [ "$(get auto)" != 0 ] &&
		[ "$(uci -q get '5gmodem.@5gmodem[0].airplane')" != 1 ] || return 0
	local dev
	set -- $(ifstatus wan | jsonfilter -e '@.up' -e '@.pending' -e '@.autostart' -e '@.l3_device')
	[ "$1 $2 $3" = "true false true" ] && [ "$4" = "$previous_dev" ] || return 0
	dev=$4
	case "$dev" in ccmni[0-9]|ccmni[0-9][0-9]) ;; *) return 0 ;; esac
	[ "$(cat "/sys/class/net/$dev/operstate" 2>/dev/null)" = down ] || return 0
	ubus call network.interface.wan down >/dev/null && {
		ubus call network.interface.wan up >/dev/null || ubus call network.interface.wan up >/dev/null
	}
}

ussd3g() {
	local start now
	old=$(read_mode)
	case "$old" in 1|3|15|19|21) ;; *) exit 30 ;; esac
	[ "$(uci -q get '5gmodem.@5gmodem[0].airplane')" != 1 ] || exit 30
	if ! cs_ready; then
		if [ "$old" != 1 ]; then
			was_up=$(ifstatus wan | jsonfilter -e '@.up')
			previous_dev=$(ifstatus wan | jsonfilter -e '@.l3_device')
			trap 'restore_rat' EXIT
			trap 'exit 30' HUP INT TERM
			live_rat 1 || exit 30
		fi
		read -r start _unused </proc/uptime
		until cs_ready; do
			read -r now _unused </proc/uptime
			[ $((${now%.*} - ${start%.*})) -lt 35 ] || exit 31
			sleep 2
		done
	fi
	LD_LIBRARY_PATH=/opt/telstra/lib /usr/share/5gmodem/fg360-mipc ussd
	exit $?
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
	imsjson)
		config=$(TELSTRA_WAIT=1 telstra-cli --ims_get_config 2>/dev/null) || config=
		status=$(TELSTRA_WAIT=1 telstra-cli --ims_get_status 2>/dev/null) || status=
		case "$config" in 'Current: Off') enabled=false ;; 'Current: On') enabled=true ;; *) enabled=null ;; esac
		case "$status" in Registered) registered=true ;; Unregistered) registered=false ;; *) registered=null ;; esac
		printf '{"enabled":%s,"registered":%s}\n' "$enabled" "$registered"
		exit ;;
	get5gmode) radio_available && architecture "$(radio_read E5GOPT)"; exit $? ;;
	getcelllock) radio_available && lte_lock; exit $? ;;
	txpowerjson) radio_available && tx_power_json; exit $? ;;
	setcelllock|set5gmode|settxpower)
		radio_available || exit 1
		exec 7>/tmp/5gmodem/telstra-write.lock || exit 1
		flock -n 7 || exit 1
		[ -z "$(uci -q changes network)" ] || exit 1
		[ "$(uci -q get '5gmodem.@5gmodem[0].airplane')" != 1 ] || exit 1
		if [ -d /tmp/5gmodem/trial-ccci/running ] && [ "$CELL_TRIAL_OWNER" != 1 ]; then exit 1; fi
		[ "$(get band_steer)" != 1 ] || [ "$1:$2" = setcelllock:off ] || exit 1
		case "$1" in
			setcelllock) write_cell "$2" "$3" "$4" ;;
			set5gmode) write_arch "$2" ;;
			settxpower)
				valid_number "$2" 1024 && [ "$2" -gt 0 ] && [ "${2#0}" = "$2" ] || exit 1
				case "$3" in 23|26|29) change_tx_power "$2" "$3" ;; *) exit 1 ;; esac ;;
		esac
		exit $? ;;
	mgmtinfo) echo '{"source":"vendor"}'; exit ;;
	getmode) read_mode; exit ;;
	getsupportedmodes) printf '21:Auto 1:3G 3:4G 19:4G+5G 15:5G\n'; exit ;;
	ussd3g|setmode|setmodelive|setbands|setall)
		exec 7>/tmp/5gmodem/telstra-write.lock || exit 1
		flock -n 7 || exit 1
		[ -z "$(uci -q changes network)" ] || exit 1
		case "$1" in
			ussd3g) ussd3g ;;
			setmodelive) live_rat "$2"; exit $? ;;
			setmode)
				case "$2" in 1|3|15|19|21) ;; *) exit 1 ;; esac
				if [ "$2" = 1 ]; then
					live_rat 1 || exit 1
				else
					ubus -t 45 call telstra-cell set_mode "{\"mode\":$2}" | jsonfilter -e '@.ok' | grep -qx true || exit 1
				fi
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
printf '{"modem":"Fibocom FG360","ims_query":true'
mode=$(read_mode)
if [ -n "$mode" ]; then
	printf ',"currentmode":"%s","modes":[{"id":"21","label":"Auto"},{"id":"1","label":"3G"},{"id":"3","label":"4G"},{"id":"19","label":"4G+5G"},{"id":"15","label":"5G"}]' "$mode"
fi
if radio_available; then
	lock=$(lte_lock)
	arch=$(architecture "$(radio_read E5GOPT)")
	if [ "$(get band_steer)" != 1 ]; then
		[ -z "$arch" ] || printf ',"mode5g":"%s","select5g":true' "$arch"
		printf ',"fg360":true'
	elif [ "$lock" = off ]; then
		lock=
	fi
	[ -z "$lock" ] || printf ',"celllock":"%s"' "$lock"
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
