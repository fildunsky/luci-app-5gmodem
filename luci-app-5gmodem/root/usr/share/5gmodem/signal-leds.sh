#!/bin/sh

[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null
RES=/usr/share/5gmodem
CFG=5gmodem
set -f

LEDS_DIR="${LEDS_DIR:-/sys/class/leds}"

LED_NAMES=$(uci -q get "$CFG.@5gmodem[0].signal_leds_names")

enabled() {
	case "$(uci -q get "$CFG.@5gmodem[0].signal_leds")" in
		0) return 1 ;;
		*) return 0 ;;
	esac
}

INTERVAL=$(uci -q get "$CFG.@5gmodem[0].signal_leds_interval")
case "$INTERVAL" in ''|*[!0-9]*) INTERVAL=15 ;; esac
[ "$INTERVAL" -lt 5 ] && INTERVAL=5

RGB_NAMES=$(uci -q get "$CFG.@5gmodem[0].signal_leds_rgb")
if [ -z "$RGB_NAMES" ]; then
	RGB_NAMES="red green blue"
	[ ! -e "$LEDS_DIR/red" ] && [ -e "$LEDS_DIR/red:wan" ] && RGB_NAMES="red:wan green:wan blue:wan"
fi

bars_present() {
	[ -n "$LED_NAMES" ] || return 1
	for _l in $LED_NAMES; do
		[ -w "$LEDS_DIR/$_l/brightness" ] || return 1
	done
	return 0
}

# Board-specific names are also used by Wi-Fi signal meters and dual modem
# activity LEDs. Only select these on boards with a matching cellular bank.
numbered() {
	local n="$2"
	while [ "$n" -le "$3" ]; do
		LED_NAMES="${LED_NAMES:+$LED_NAMES }$1$n"
		n=$((n + 1))
	done
}

LEVEL_STYLE=bars
board_leds() {
	local board="" prefix
	[ ! -r /tmp/sysinfo/board_name ] || read -r board < /tmp/sysinfo/board_name
	case "$board" in
		cudy,lt400e-v1) numbered blue:signal 1 3 ;;
		cudy,lt700-outdoor-v1) numbered green:mobile- 1 3 ;;
		asus,4g-ax56) numbered white:rssi- 1 3 ;;
		bolt,arion) numbered blue:sig 1 3 ;;
		wavlink,ws-wn572hp3-4g) LED_NAMES="blue:rssilow blue:rssimedium blue:rssihigh" ;;
		teltonika,rutc50|teltonika,rutm50) numbered green:rssi- 1 3 ;;
		glinet,gl-x2000) numbered green:indicator- 1 4 ;;
		glinet,gl-x3000|glinet,gl-xe3000) numbered green:5g:led 1 4 ;;
		meig,slt866) numbered blue:signal 1 4 ;;
		totolink,lr1200) numbered blue:rssi 1 4 ;;
		tplink,archer-mr200) numbered white:signal 1 4 ;;
		mikrotik,chateau-5g-r17-ax) numbered green:mobile- 1 5 ;;
		telco-electronics,x1)
			LED_NAMES="green:modem-rssi-lowest green:modem-rssi-low green:modem-rssi-medium green:modem-rssi-high green:modem-rssi-highest" ;;
		teltonika,rut230-v1) numbered green:signal-strength- 0 4 ;;
		teltonika,rut955|teltonika,rut955-h7v3c0) numbered green:signal 0 4 ;;
		teltonika,rut200|teltonika,rut241|teltonika,rut976|teltonika,rut9x1|teltonika,rut9x6|teltonika,rutm11)
			numbered green:rssi- 1 5 ;;
		tozed,zlt-s12-pro) numbered blue:signal 1 5 ;;

		# One signal lens with separate colour channels, weakest first.
		cudy,p2-v1) LEVEL_STYLE=level; LED_NAMES="red:mobile yellow:mobile white:mobile" ;;
		arcadyan,aw1000) LEVEL_STYLE=level; LED_NAMES="red:signal blue:signal green:signal" ;;
		teltonika,rutm30|zbtlink,zbt-z8114ax-ds)
			LEVEL_STYLE=level; LED_NAMES="red:rssi blue:rssi green:rssi" ;;
		dlink,dwr-960|dlink,dwr-961-a1) LEVEL_STYLE=level; LED_NAMES="red:signal green:signal" ;;
		dlink,dwr-512-b|dlink,dwr-921-c1|dlink,dwr-922-e2)
			LEVEL_STYLE=level; LED_NAMES="red:sigstrength green:sigstrength" ;;
		*)
			# LT300 v3, LT500 Outdoor v1, TP-Link MR and compatible boards.
			for prefix in white green oem:green; do
				[ -e "$LEDS_DIR/$prefix:signal0" ] && continue
				[ -e "$LEDS_DIR/$prefix:signal4" ] && continue
				numbered "$prefix:signal" 1 3
				bars_present && return 0
				LED_NAMES=""
			done ;;
	esac
}

[ -n "$LED_NAMES" ] || board_leds

rgb_present() {
	set -- $RGB_NAMES
	[ $# = 3 ] || return 1
	for _l in "$@"; do
		[ -w "$LEDS_DIR/$_l/brightness" ] || return 1
	done
	return 0
}

STYLE=$(uci -q get "$CFG.@5gmodem[0].signal_leds_style")
case "$STYLE" in
	bars) STYLE=$LEVEL_STYLE ;;
	rgb) ;;
	*) if [ -z "$LED_NAMES" ] && rgb_present; then STYLE=rgb; else STYLE=$LEVEL_STYLE; fi ;;
esac

# detect, once and the init script's off run in separate processes.
RGB_MARK=/tmp/5gmodem/signal-leds.timer
if [ "$STYLE" = rgb ]; then LED_NAMES=$RGB_NAMES; fi

forget_timer() {
	local bank
	if [ -r "$RGB_MARK" ] && read -r bank < "$RGB_MARK" && [ "$bank" = "$RGB_NAMES" ]; then
		rm -f "$RGB_MARK"
	fi
}

# A brightness write can disconnect a kernel trigger. Never claim an active
# bank, including when a trigger is attached after the service has started.
triggers_free() {
	local led triggers bank
	set -- $LED_NAMES
	RGB_OWNED=0
	for led in "$@"; do
		triggers=none
		if [ -e "$LEDS_DIR/$led/trigger" ]; then
			read -r triggers < "$LEDS_DIR/$led/trigger" || [ -n "$triggers" ] || return 1
		fi
		if [ "$STYLE" = rgb ] && [ "$led" = "$1" ] && [ -r "$RGB_MARK" ] &&
		   read -r bank < "$RGB_MARK" && [ "$bank" = "$RGB_NAMES" ]; then
			case " $triggers " in
				*" [timer] "*|" timer ")
					if [ "$(cat "$LEDS_DIR/$led/delay_on" 2>/dev/null)" = 500 ] &&
					   [ "$(cat "$LEDS_DIR/$led/delay_off" 2>/dev/null)" = 500 ]; then
						RGB_OWNED=1
						continue
					fi ;;
			esac
			forget_timer
		fi
		case " $triggers " in
			*" [none] "*|" none ") ;;
			*) return 1 ;;
		esac
	done
	return 0
}

# Some defaults (e.g. P2 and GL-X3000) assign the LEDs to netdev before
# the corresponding interface exists. Check persistent ownership as well.
bank_free() {
	local assigned entry
	assigned=$(uci -q show system | sed -n "s/^[^.]*\.[^.]*\.sysfs='\([^']*\)'$/\1/p")
	assigned="$assigned $(uci -q show "$CFG" | sed -n "s/^[^.]*\.[^.]*\.leds_[^=]*='\([^']*\)'$/\1/p")"
	for entry in $assigned; do
		if [ "$STYLE" = rgb ] && [ "${entry%%=*}" = "${RGB_NAMES%% *}" ]; then forget_timer; fi
		case " $LED_NAMES " in *" ${entry%%=*} "*) return 1 ;; esac
	done
	triggers_free
}

leds_present() {
	if [ "$STYLE" = rgb ]; then
		rgb_present || return 1
	else
		bars_present || return 1
		set -- $LED_NAMES
		LEVELS=$#
	fi
	bank_free || { BUSY=1; return 1; }
}

RGB_LAST=""

rgb_set() {
	# A trigger may have attached while we were collecting modem data.
	if [ "$1" = "$RGB_LAST" ] && triggers_free && { [ "$1" != redblink ] || [ "$RGB_OWNED" = 1 ]; }; then return 0; fi
	RGB_LAST=""
	bank_free || return 1
	set -- $RGB_NAMES "$1"
	if [ "$RGB_OWNED" = 1 ]; then
		[ "$4" != redblink ] || { RGB_LAST=redblink; return 0; }
		printf 'none' > "$LEDS_DIR/$1/trigger" 2>/dev/null || return 1
		forget_timer
	fi
	for _l in "$1" "$2" "$3"; do
		printf '0' > "$LEDS_DIR/$_l/brightness" 2>/dev/null || return 1
	done
	case "$4" in
		blue)  printf '%s' "$(led_max "$3")" > "$LEDS_DIR/$3/brightness" 2>/dev/null ;;
		green) printf '%s' "$(led_max "$2")" > "$LEDS_DIR/$2/brightness" 2>/dev/null ;;
		redblink)
			if [ -e "$LEDS_DIR/$1/trigger" ] && printf 'timer' > "$LEDS_DIR/$1/trigger" 2>/dev/null; then
				printf '500' > "$LEDS_DIR/$1/delay_on" 2>/dev/null &&
					printf '500' > "$LEDS_DIR/$1/delay_off" 2>/dev/null &&
					printf '%s\n' "$RGB_NAMES" > "$RGB_MARK" && { RGB_LAST=redblink; return 0; }
				printf 'none' > "$LEDS_DIR/$1/trigger" 2>/dev/null || return 1
			fi
			printf '%s' "$(led_max "$1")" > "$LEDS_DIR/$1/brightness" 2>/dev/null ;;
	esac
	RGB_LAST="$4"
}

led_max() {
	_m=$(cat "$LEDS_DIR/$1/max_brightness" 2>/dev/null)
	case "$_m" in ''|*[!0-9]*|0) _m=255 ;; esac
	printf '%s' "$_m"
}

set_leds() {
	if [ "$STYLE" = rgb ]; then
		[ "$1" = 0 ] && rgb_set off
		return
	fi
	_want="$1"; _i=0
	for _l in $LED_NAMES; do
		_i=$((_i + 1))
		if [ "$_i" -eq "$_want" ] || { [ "$STYLE" = bars ] && [ "$_i" -lt "$_want" ]; }; then
			printf '%s' "$(led_max "$_l")" > "$LEDS_DIR/$_l/brightness" 2>/dev/null
		else
			printf '0' > "$LEDS_DIR/$_l/brightness" 2>/dev/null
		fi
	done
}

METRIC=$(uci -q get "$CFG.@5gmodem[0].signal_leds_metric")
case "$METRIC" in rsrp|rsrq|sinr|signal) ;; *) METRIC=rsrp ;; esac

leds_for_metric() {
	_v=$(printf '%s' "$1" | sed -n 's/^\(-\{0,1\}[0-9]\{1,\}\).*/\1/p')
	[ -n "$_v" ] || { printf '0'; return; }
	# The original three steps use the second and fourth cutoffs. Four
	# segments add a middle step and five also distinguish weak signals.
	case "${2:-$METRIC}" in
		rsrp) set -- -110 -100 -90 -80 ;;
		rsrq) set -- -18 -15 -12 -10 ;;
		sinr) set -- -5 0 5 10 ;;
		signal)
			[ "$_v" -gt 0 ] || { printf '0'; return; }
			set -- 25 45 60 75 ;;
	esac
	local n=1
	[ "$LEVELS" -ge 5 ] && [ "$_v" -ge "$1" ] && n=$((n + 1))
	[ "$LEVELS" -ge 2 ] && [ "$_v" -ge "$2" ] && n=$((n + 1))
	[ "$LEVELS" -ge 4 ] && [ "$_v" -ge "$3" ] && n=$((n + 1))
	[ "$LEVELS" -ge 3 ] && [ "$_v" -ge "$4" ] && n=$((n + 1))
	printf '%s' "$n"
}

update_rgb() {
	_j=$(SW_BG=1 "$RES/5gmodem.sh" cached $((INTERVAL + 5)) 2>/dev/null)
	_reg=$(printf '%s' "$_j" | jsonfilter -e '@.registration' 2>/dev/null)
	_mode=$(printf '%s' "$_j" | jsonfilter -e '@.mode' 2>/dev/null)
	_ip=$(printf '%s' "$_j" | jsonfilter -e '@.ipaddr' 2>/dev/null)
	case "$_reg" in
		1|5)
			case "$_mode" in
				LTE*|*LTE*|5G*|*NR*)
					case "$_ip" in ''|-) rgb_set redblink ;; *) rgb_set blue ;; esac ;;
				*) rgb_set green ;;
			esac ;;
		*) rgb_set redblink ;;
	esac
}

update_once() {
	[ "$STYLE" = rgb ] && { update_rgb; return; }
	_j=$(SW_BG=1 "$RES/5gmodem.sh" cached $((INTERVAL + 5)) 2>/dev/null)
	_reg=$(printf '%s' "$_j" | jsonfilter -e '@.registration' 2>/dev/null)

	case "$_reg" in
		1|5) : ;;
		*) triggers_free && set_leds 0; return ;;
	esac

	_val=$(printf '%s' "$_j" | jsonfilter -e "@.$METRIC" 2>/dev/null)
	_n=$(leds_for_metric "$_val")
	if [ "$_n" = 0 ] && [ "$METRIC" != signal ]; then
		_val=$(printf '%s' "$_j" | jsonfilter -e '@.signal' 2>/dev/null)
		_n=$(leds_for_metric "$_val" signal)
	fi
	triggers_free && set_leds "$_n"
}

case "$1" in
detect)
	if leds_present; then
		if [ "$STYLE" = rgb ]; then
			printf '{"available":1,"style":"rgb","leds":"%s"}\n' "$RGB_NAMES"
		else
			printf '{"available":1,"style":"%s","leds":"%s"}\n' "$STYLE" "$LED_NAMES"
		fi
	elif [ "$BUSY" = 1 ]; then
		printf '{"available":0,"busy":1}\n'
	else
		printf '{"available":0}\n'
	fi
	;;
once)
	leds_present || { printf '{"error":"no leds"}\n'; exit 0; }
	update_once
	;;
off)
	leds_present && set_leds 0
	;;
metric)
	case "$2" in
		rsrp|rsrq|sinr|signal)
			uci -q set "$CFG.@5gmodem[0].signal_leds_metric=$2"
			uci -q commit "$CFG"
			/etc/init.d/5gmodem-leds restart >/dev/null 2>&1
			printf '{"metric":"%s"}\n' "$2"
			;;
		*) printf '{"error":"bad metric"}\n' ;;
	esac
	;;
enable|disable)
	[ "$1" = "enable" ] && _v=1 || _v=0
	uci -q set "$CFG.@5gmodem[0].signal_leds=$_v"
	uci -q commit "$CFG"
	if [ "$_v" = 1 ]; then
		/etc/init.d/5gmodem-leds enable >/dev/null 2>&1
		/etc/init.d/5gmodem-leds restart >/dev/null 2>&1
	else
		/etc/init.d/5gmodem-leds stop >/dev/null 2>&1
		/etc/init.d/5gmodem-leds disable >/dev/null 2>&1
	fi
	printf '{"signal_leds":%s}\n' "$_v"
	;;
run)
	leds_present || exit 0
	enabled || exit 0
	while :; do
		update_once
		sleep "$INTERVAL"
	done
	;;
*)
	echo "usage: $0 detect|once|off|run|metric <rsrp|rsrq|sinr|signal>|enable|disable" >&2
	exit 1
	;;
esac
exit 0
