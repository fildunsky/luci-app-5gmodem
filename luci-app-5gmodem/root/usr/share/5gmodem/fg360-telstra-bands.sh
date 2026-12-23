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
	value=$(TELSTRA_WAIT=6 /usr/sbin/telstra-at "${1:-AT+EPBSEH?}" | tr -d '\r" ' |
		sed -n 's/^+EPBSEH://p' | tr 'a-f,' 'A-F ' |
		# FG360 omits the high LTE word when no band above B32 is enabled.
		sed -E 's/^([0-9A-F]{8} [0-9A-F]{8} [0-9A-F]{8}) ([0-9A-F]{24})$/\100000000 \2/')
	valid_mask "$value" && printf '%s\n' "$value"
}

# EPBSEH uses low 32-bit words first, with bit 0 for band 1.
# GSM uses the same frequency map as MediaTek EPBSE in hilink.sh.
mask_list() {
	local rat="$1" mask="$2" word bits i pos=1 list="" b
	while [ -n "$mask" ]; do
		word=${mask%"${mask#????????}"}
		mask=${mask#????????}
		bits=$((0x$word))
		i=0
		while [ "$i" -lt 32 ]; do
			if [ $((bits & 1)) -ne 0 ]; then
				b=$pos
				case "$rat" in
					2g) case "$i" in 1) b=900 ;; 3) b=1800 ;; 4) b=1900 ;; 7) b=850 ;; *) return 1 ;; esac ;;
					3g) case "$pos" in [1-9]|10|19) ;; *) return 1 ;; esac ;;
				esac
				list="${list:+$list }$b"
			fi
			bits=$((bits >> 1)); pos=$((pos+1)); i=$((i+1))
		done
	done
	[ -n "$list" ] || return 1
	if [ "$rat" = 2g ]; then
		echo "$list" | tr ' ' '\n' | sort -n | xargs
	else
		echo "$list"
	fi
}

snapshot() {
	current=$(read_mask) || return 1
	all=$(get band_mask_all | tr a-f A-F)
	if ! valid_mask "$all"; then
		all=$(read_mask 'AT+EPBSEH=?') || all=$current
	fi
	set -- $current $all
	gsm=$1; umts=$2; lte=$3; nr=$4
	gsm_all=$5; umts_all=$6; lte_all=$7; nr_all=$8
}

group() {
	local b
	case "$1" in
		2g) cap=$gsm_all; active=$gsm ;;
		3g) cap=$umts_all; active=$umts ;;
		lte) cap=$lte_all; active=$lte ;;
		nsa) cap=$nr_all; active=$nr ;;
		*) return 1 ;;
	esac
	supported=$(mask_list "$1" "$cap") && enabled=$(mask_list "$1" "$active") || return 1
	for b in $enabled; do case " $supported " in *" $b "*) ;; *) return 1 ;; esac; done
}

band_json() {
	local b sep="" suffix="$2"
	group "$1" || return 0
	printf ',"supported%s":[' "$suffix"
	for b in $supported; do printf '%s{"band":%s}' "$sep" "$b"; sep=,; done
	printf '],"enabled%s":[%s]' "$suffix" "$(echo "$enabled" | tr ' ' ',')"
}

manual() {
	[ "$(get band_steer)" != 1 ] && [ -x /usr/sbin/telstra-bands ] &&
		[ -x /usr/libexec/telstra/telstra-bands ]
}

select_group() {
	local rat="$1" wanted="$2" band lo=0 hi=0 top=0 bit
	group "$rat" || return 1
	[ "$wanted" != default ] || wanted=$supported
	case "$wanted" in ''|*[!0-9\ ]*) return 1 ;; esac
	for band in $wanted; do
		case " $supported " in *" $band "*) ;; *) return 1 ;; esac
		if [ "$rat" = 2g ]; then
			case "$band" in 900) bit=1 ;; 1800) bit=3 ;; 1900) bit=4 ;; 850) bit=7 ;; *) return 1 ;; esac
		else
			bit=$((band-1))
		fi
		if [ "$bit" -lt 32 ]; then lo=$((lo | (1 << bit)))
		elif [ "$bit" -lt 64 ]; then hi=$((hi | (1 << (bit-32))))
		else top=$((top | (1 << (bit-64)))); fi
	done
	[ "$lo:$hi:$top" != 0:0:0 ] || return 1
	case "$rat" in
		2g) gsm=$(printf '%08X' "$lo") ;;
		3g) umts=$(printf '%08X' "$lo") ;;
		lte) lte=$(printf '%08X%08X' "$lo" "$hi") ;;
		nsa) nr=$(printf '%08X%08X%08X' "$lo" "$hi" "$top") ;;
	esac
}

verified_mask() {
	local delay actual
	for delay in 0 1 1; do
		[ "$delay" = 0 ] || sleep 1
		actual=$(read_mask) && [ "$actual" = "$1" ] && return 0
	done
	return 1
}

restore_mask() {
	local live
	live=$(read_mask) && [ "$live" = "$current" ] && return 0
	TELSTRA_WAIT=15 /usr/sbin/telstra-bands $current >/dev/null && verified_mask "$current" && return 0
	logger -t 5gmodem 'FG360: could not restore previous band masks'
	return 1
}

write_mask() {
	local arg rat next seen=""
	[ "$#" -gt 0 ] && manual || return 1
	[ "$(uci -q get '5gmodem.@5gmodem[0].airplane')" != 1 ] || return 1
	if [ -d /tmp/5gmodem/trial-ccci/running ] && [ "$CELL_TRIAL_OWNER" != 1 ]; then return 1; fi
	snapshot || return 1
	for arg in "$@"; do
		case "$arg" in *=*) ;; *) return 1 ;; esac
		rat=${arg%%=*}
		case "$rat" in 2g|3g|lte|nsa) failed=$rat ;; *) return 1 ;; esac
		case " $seen " in *" $rat "*) return 1 ;; esac
		select_group "$rat" "${arg#*=}" || return 1
		seen="$seen $rat"
		applied="${applied:+$applied,}\"$rat\""
	done
	next="$gsm $umts $lte $nr"
	[ "$next" != "$current" ] || return 0
	manual && [ "$(get proto)" = telstra ] && [ -z "$(uci -q changes network)" ] || return 1
	if ! TELSTRA_WAIT=15 /usr/sbin/telstra-bands $next >/dev/null ||
	   ! verified_mask "$next" || ! manual || [ "$(get proto)" != telstra ] ||
	   [ -n "$(uci -q changes network)" ]; then
		restore_mask
		return 1
	fi
	# Persist only verified masks. The port reapplies them at netifd setup.
	if ! uci -q set "network.wan.band_mask_all=$all" ||
	   ! uci -q set "network.wan.band_mask=$next" || ! uci -q commit network; then
		uci -q revert network.wan.band_mask
		uci -q revert network.wan.band_mask_all
		restore_mask
		return 1
	fi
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
	applyresult) echo '{"state":"none"}'; exit ;;
	mgmtinfo) echo '{"source":"vendor"}'; exit ;;
	getmode) read_mode; exit ;;
	getsupportedmodes) printf '21:Auto 1:3G 3:4G 19:4G+5G 15:5G\n'; exit ;;
	ussd3g|setmode|setmodelive|setbands|setbands2g|setbands3g|setbands5gnsa|setall)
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
			setbands*)
				case "$1" in setbands) rat=lte ;; setbands5gnsa) rat=nsa ;; *) rat=${1#setbands} ;; esac
				[ "$#" = 2 ] && write_mask "$rat=$2"; exit $? ;;
			setall)
				shift
				applied=""; failed=lte
				if write_mask "$@"; then
					printf '{"id":"%s","state":"done","takeover":0,"applied":[%s],"failed":[]}\n' "$$" "$applied"
				else
					printf '{"id":"%s","state":"done","takeover":0,"applied":[],"failed":[{"what":"%s","why":"rejected"}]}\n' "$$" "$failed"
				fi
				exit ;;
		esac ;;
	getbands|getbands2g|getbands3g|getbands5gnsa|getsupportedbands|getsupportedbands2g|getsupportedbands3g|getsupportedbands5gnsa)
		case "${1##*bands}" in '') rat=lte ;; 5gnsa) rat=nsa ;; *) rat=${1##*bands} ;; esac
		snapshot && group "$rat" || exit 1
		case "$1" in getsupported*) echo "$supported" ;; *) echo "$enabled" ;; esac
		exit ;;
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
if snapshot && group lte; then
	manual || printf ',"readonly":true,"mode_writable":true'
	band_json lte ''
	band_json 2g 2g
	band_json 3g 3g
	band_json nsa 5gnsa
else
	printf ',"nobandctl":true'
fi
printf '}'
[ "$1" != mgmtjson ] || printf '}'
echo
