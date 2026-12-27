#!/bin/sh

# for=<usb path>, anywhere in the arguments: the modem to restart instead of uci active_modem.
# Its AT port, interface and USB path are used; an explicit second argument still wins.
FOR=""
for _fa in "$@"; do
	shift
	case "$_fa" in
		for=*)
			case "${_fa#for=}" in
				''|*[!0-9A-Za-z.:_-]*) : ;;
				*) FOR="${_fa#for=}" ;;
			esac ;;
		*) set -- "$@" "$_fa" ;;
	esac
done
FORARG="${FOR:+for=$FOR}"
# the modem this run is about
_sel_modem() {
	[ -n "$FOR" ] && { printf '%s\n' "$FOR"; return 0; }
	uci -q get 5gmodem.@5gmodem[0].active_modem
}

MODE="$1"
PORT="$2"
case "$MODE" in
	soft|hard|power|haspower|usbpower|hasusbpower|usbvbus) ;;
	/dev/*)    PORT="$MODE"; MODE="soft" ;;
	*)         MODE="soft" ;;
esac

# An interface the user switched off (auto=0: "mobile data off", airplane mode, "Bring up on
# boot" unticked) stays down after a modem restart.
_rb_up() {
	[ "$(uci -q get "network.$1.auto")" = 0 ] && return 0
	ubus call "network.interface.$1" up >/dev/null 2>&1 || ifup "$1" >/dev/null 2>&1
}
# A restart brings the radio back: let "mobile.sh tick" put airplane mode on again.
case "$MODE" in soft|hard|power|usbpower) rm -f /tmp/5gmodem/airplane.applied 2>/dev/null ;; esac

POWER_GPIOS="modem_power modem_reset 4g 5g1 5g2"
case "$(cat /tmp/sysinfo/board_name 2>/dev/null)" in
	securifi,almond-3s|securifi,almond3s) POWER_GPIOS="modem_power 4g 5g1 5g2" ;;
esac
first_power_gpio() {
	for _g in $POWER_GPIOS; do
		[ -e "/sys/class/gpio/$_g/value" ] && { echo "$_g"; return 0; }
	done
	return 1
}

_usb_port_dir() {
	case "$1" in
		*.*)
			_hub="${1%.*}"
			_pn="${1##*.}"
			echo "/sys/bus/usb/devices/$_hub/$_hub:1.0/$_hub-port$_pn"
			;;
		*-*)
			_bus="${1%%-*}"; _pn="${1##*-}"
			echo "/sys/bus/usb/devices/usb$_bus/$_bus-0:1.0/usb$_bus-port$_pn"
			;;
	esac
}

usb_power_method() {
	_pd=$(_usb_port_dir "$1")
	[ -n "$_pd" ] && [ -w "$_pd/disable" ] && { echo "disable"; return 0; }
	[ -w "/sys/bus/usb/devices/$1/authorized" ] && { echo "authorized"; return 0; }
	[ -w /sys/bus/usb/drivers/usb/unbind ] && [ -e "/sys/bus/usb/devices/$1" ] \
		&& { echo "rebind"; return 0; }
	return 1
}

# The regulator for this board belongs to the platform controller, not the hub.
# Keep controller-wide cycling exclusive to the manual button on a dedicated bus.
XHCI=/sys/bus/platform/drivers/xhci-mtk
XHCI_ID=11200000.usb
_cudy_vbus() {
	local ctrl bus dev entry vp
	case "$(cat /tmp/sysinfo/board_name 2>/dev/null)" in
		cudy,tr3000-v1|cudy,tr3000-v1-ubootmod|cudy,wbr3000uax-v1|cudy,wbr3000uax-v1-ubootmod) ;;
		*) return 1 ;;
	esac
	case "$1" in ''|*[!0-9-]*|*-*-*|-*|*-) return 1 ;; *-*) ;; *) return 1 ;; esac
	ctrl=$(readlink -f "$XHCI/$XHCI_ID") || return 1
	[ -e "$ctrl/of_node/vbus-supply" ] && [ -w "$XHCI/unbind" ] && [ -w "$XHCI/bind" ] || return 1
	bus=${1%%-*}
	dev="$ctrl/usb$bus/$1"
	[ "$(readlink -f "/sys/bus/usb/devices/$1")" = "$dev" ] || return 1
	[ -r "$dev/idVendor" ] && [ -r "$dev/idProduct" ] && [ -r "$dev/bDeviceClass" ] || return 1
	vp="$(cat "$dev/idVendor"):$(cat "$dev/idProduct")"
	[ "$(uci -q get "5gmodem.m_${bus}_${1#*-}.vidpid")" = "$vp" ] || return 1
	# Both USB 2 and SuperSpeed roots lose power together. Exclude hubs, disks
	# (including a modem's card reader) and any other device on either root.
	for entry in "$ctrl"/usb*/[0-9]*-*/idVendor; do
		[ "$entry" = "$dev/idVendor" ] || return 1
	done
	case "$(cat "$dev/bDeviceClass")" in 08|09|'') return 1 ;; esac
	for entry in "$dev"/"$1":*/bInterfaceClass; do
		[ -r "$entry" ] || return 1
		case "$(cat "$entry")" in 08|09|'') return 1 ;; esac
	done
	return 0
}

_cudy_bind() {
	local attempt
	for attempt in 1 2 3; do
		[ -e "$XHCI/$XHCI_ID" ] && return 0
		echo "$XHCI_ID" > "$XHCI/bind" && [ -e "$XHCI/$XHCI_ID" ] && return 0
		sleep 1
	done
	logger -p daemon.err -t 5gmodem "usbvbus: failed to restore $XHCI_ID"
	return 1
}

_cudy_cycle() (
	mkdir /tmp/5gmodem-vbus.lock 2>/dev/null || exit 1
	_restore=0
	trap '[ "$_restore" = 0 ] || _cudy_bind; rmdir /tmp/5gmodem-vbus.lock' EXIT
	trap 'exit 1' HUP INT TERM
	_cudy_vbus "$1" || exit 1
	_restore=1
	echo "$XHCI_ID" > "$XHCI/unbind" || exit 1
	sleep 2
	[ ! -e "$XHCI/$XHCI_ID" ] || exit 1
	_cudy_bind || exit 1
	_restore=0
)

# GPIO 14 feeds the whole USB rail. Never call this from automatic usbpower.
_ROUTERICH=/sys/class/gpio/usb-enable/value
_routerich_vbus() {
	local path="$1" usb="/sys/bus/usb/devices/$1" vp entry serial modem=0
	[ "$(cat /tmp/sysinfo/board_name 2>/dev/null)" = routerich,ax3000-v1 ] &&
		[ -w "$_ROUTERICH" ] && [ "$(cat "$_ROUTERICH")" = 1 ] || return 1
	printf '%s\n' "$path" | grep -Eq '^[0-9]+-[0-9]+$' || return 1
	[ -r "$usb/idVendor" ] && [ -r "$usb/idProduct" ] || return 1
	vp="$(cat "$usb/idVendor"):$(cat "$usb/idProduct")"
	[ "$(uci -q get "5gmodem.m_${path%-*}_${path#*-}.vidpid")" = "$vp" ] || return 1
	serial=$(uci -q get "5gmodem.m_${path%-*}_${path#*-}.serial")
	[ -z "$serial" ] || [ "$serial" = "$(cat "$usb/serial" 2>/dev/null)" ] || return 1
	for entry in /sys/bus/usb/devices/[0-9]*-*/idVendor; do
		[ "$entry" = "$usb/idVendor" ] || return 1
	done
	case "$(cat "$usb/bDeviceClass")" in 08|09|'') return 1 ;; esac
	for entry in "$usb"/"$path":*/bInterfaceClass; do
		[ -r "$entry" ] || return 1
		case "$(cat "$entry")" in
			08|09|'') return 1 ;;
			02|ff) modem=1 ;;
		esac
	done
	[ "$modem" = 1 ]
}

_routerich_restore() {
	local n
	for n in 1 2 3; do
		echo 1 > "$_ROUTERICH" && [ "$(cat "$_ROUTERICH")" = 1 ] && return 0
		sleep 1
	done
	logger -p daemon.err -t 5gmodem "usbvbus: failed to restore USB power"
	return 1
}

_routerich_cycle() (
	mkdir /tmp/5gmodem-vbus.lock 2>/dev/null || exit 1
	trap 'rmdir /tmp/5gmodem-vbus.lock' EXIT
	_routerich_vbus "$1" || exit 1
	# Keep the restore worker independent of the LuCI request. USB hotplug
	# and netifd own the reconnect, including the manual-down policy.
	trap '' HUP
	trap 'exit 1' INT TERM
	trap '_routerich_restore; rmdir /tmp/5gmodem-vbus.lock' EXIT
	echo 0 > "$_ROUTERICH" && [ "$(cat "$_ROUTERICH")" = 0 ] || exit 1
	(
		trap 'exit 1' INT TERM
		trap '_routerich_restore; rmdir /tmp/5gmodem-vbus.lock' EXIT
		sleep 10
	) </dev/null >/dev/null 2>&1 &
	trap - EXIT
)

if [ "$MODE" = hasusbpower ]; then
	_p="$PORT"
	[ -n "$_p" ] || _p=$(_sel_modem)
	_m=$(usb_power_method "$_p" 2>/dev/null)
	_cudy_vbus "$_p" 2>/dev/null && _m=xhci-mtk
	_routerich_vbus "$_p" 2>/dev/null && _m=usb-enable
	echo "{\"path\":\"$_p\",\"method\":\"$_m\"}"
	exit 0
fi

if [ "$MODE" = usbpower ] || [ "$MODE" = usbvbus ]; then
	_p="$PORT"
	[ -n "$_p" ] || _p=$(_sel_modem)
	[ -n "$_p" ] || { echo '{"success":false,"error":"no modem path"}'; exit 0; }
	if [ "$MODE" = usbvbus ]; then
		if [ "$(cat /tmp/sysinfo/board_name 2>/dev/null)" = routerich,ax3000-v1 ]; then
			if _routerich_cycle "$_p" 2>/dev/null; then
				echo '{"success":true,"mode":"usbvbus","method":"usb-enable"}'
			else
				echo '{"success":false,"error":"USB power cycle failed"}'
			fi
			exit 0
		fi
		if ! _cudy_cycle "$_p" 2>/dev/null; then
			logger -p daemon.err -t 5gmodem "usbvbus: controller cycle failed or refused for $_p"
			echo '{"success":false,"error":"USB power cycle failed"}'
			exit 0
		fi
		_m=xhci-mtk
		rm -f /tmp/5gmodem/airplane.applied 2>/dev/null
	else
		_m=$(usb_power_method "$_p") || { echo '{"success":false,"error":"no usb power control"}'; exit 0; }
	fi
	_pd=$(_usb_port_dir "$_p")
	(
		case "$_m" in
			disable)
				_pp=$(readlink -f "$_pd/peer" 2>/dev/null)
				[ -n "$_pp" ] && [ -w "$_pp/disable" ] || _pp=""
				_pfirst="$_pd"; _plast="$_pp"
				if [ -n "$_pp" ]; then
					_pbus=$(basename "$(dirname "$(dirname "$_pd")")")
					case "$_pbus" in usb*) ;; *) _pbus="usb${_pbus%%-*}" ;; esac
					[ "$(cat "/sys/bus/usb/devices/$_pbus/speed" 2>/dev/null)" -ge 5000 ] 2>/dev/null \
						|| { _pfirst="$_pp"; _plast="$_pd"; }
					echo 1 > "$_pp/disable" 2>/dev/null
				fi
				echo 1 > "$_pd/disable" 2>/dev/null
				sleep 6
				echo 0 > "$_pfirst/disable" 2>/dev/null
				if [ -n "$_plast" ]; then
					sleep 2
					echo 0 > "$_plast/disable" 2>/dev/null
				fi
				_up_n=0
				while [ "$_up_n" -lt 40 ] && [ ! -e "/sys/bus/usb/devices/$_p" ]; do
					sleep 1; _up_n=$((_up_n + 1))
				done
				if [ ! -e "/sys/bus/usb/devices/$_p" ]; then
					echo 0 > "$_pd/disable" 2>/dev/null
					[ -n "$_pp" ] && echo 0 > "$_pp/disable" 2>/dev/null
					logger -p daemon.err -t 5gmodem "usbpower: $_p did NOT come back after port disable - disable=$(cat "$_pd/disable" 2>/dev/null); a USB controller reset or reboot may be needed"
				fi
				;;
			authorized)
				echo 0 > "/sys/bus/usb/devices/$_p/authorized" 2>/dev/null
				sleep 6
				echo 1 > "/sys/bus/usb/devices/$_p/authorized" 2>/dev/null
				;;
			rebind)
				echo "$_p" > /sys/bus/usb/drivers/usb/unbind 2>/dev/null
				sleep 6
				echo "$_p" > /sys/bus/usb/drivers/usb/bind 2>/dev/null
				;;
		esac
		logger -t 5gmodem "usbpower: $_p power-cycled ($_m)"
		sleep 20
		/usr/share/5gmodem/modemswitch.sh resolve >/dev/null 2>&1
		_ifn=$(uci -q get "5gmodem.m_$(echo "$_p" | sed 's/[^A-Za-z0-9]/_/g').network")
		[ -n "$_ifn" ] || [ "$_p" != "$(uci -q get 5gmodem.@5gmodem[0].active_modem)" ] \
			|| _ifn=$(uci -q get 5gmodem.@5gmodem[0].network)
		if [ -n "$_ifn" ]; then
			sleep 5
			ifdown "$_ifn" >/dev/null 2>&1
			sleep 2
			_rb_up "$_ifn"
		fi
	) >/dev/null 2>&1 </dev/null &
	echo "{\"success\":true,\"mode\":\"usbpower\",\"method\":\"$_m\",\"path\":\"$_p\"}"
	sleep 1
	exit 0
fi

if [ "$MODE" = haspower ]; then
	echo "{\"gpio\":\"$(first_power_gpio)\"}"
	exit 0
fi

if [ "$MODE" = power ]; then
	[ "$PORT" != usb-enable ] || { echo '{"success":false,"error":"Use the manual USB power button"}'; exit 0; }
	G="$PORT"; [ -n "$G" ] || G=$(first_power_gpio)
	GP="/sys/class/gpio/$G/value"
	if [ -z "$G" ] || [ ! -e "$GP" ]; then
		# no power GPIO on this board. Asked without a GPIO name (the preset SMS command "modem",
		# a button): do the strongest restart there is instead of answering and doing nothing
		if [ -z "$PORT" ]; then
			_pf_p=$(_sel_modem)
			if [ -n "$_pf_p" ] && usb_power_method "$_pf_p" >/dev/null 2>&1; then
				logger -t 5gmodem "reboot: no modem power GPIO - power-cycling the USB port instead"
				exec "$0" usbpower $FORARG
			fi
			logger -t 5gmodem "reboot: no modem power GPIO and no USB port power control - hard restart instead"
			exec "$0" hard $FORARG
		fi
		echo '{"success":false,"error":"no modem power gpio"}'; exit 0
	fi
	_pg_on=$(cat "$GP" 2>/dev/null)
	case "$_pg_on" in 0|1) ;; *) _pg_on=0 ;; esac
	_pg_off=$((1 - _pg_on))
	_pg_path=$(_sel_modem 2>/dev/null)
	_pg_was=0
	_pg_dn=""
	[ -n "$_pg_path" ] && [ -e "/sys/bus/usb/devices/$_pg_path" ] && {
		_pg_was=1
		_pg_dn=$(cat "/sys/bus/usb/devices/$_pg_path/devnum" 2>/dev/null)
	}
	_pg_back() {
		[ -e "/sys/bus/usb/devices/$_pg_path" ] || return 1
		[ "$(cat "/sys/bus/usb/devices/$_pg_path/devnum" 2>/dev/null)" != "$_pg_dn" ]
	}
	_pg_kick() {
		_pg_pd=$(_usb_port_dir "$_pg_path")
		[ -w "$_pg_pd/disable" ] || return 1
		_pg_pp=$(readlink -f "$_pg_pd/peer" 2>/dev/null)
		[ -n "$_pg_pp" ] && echo 1 > "$_pg_pp/disable" 2>/dev/null
		echo 1 > "$_pg_pd/disable" 2>/dev/null
		sleep 3
		[ -n "$_pg_pp" ] && echo 0 > "$_pg_pp/disable" 2>/dev/null
		sleep 2
		echo 0 > "$_pg_pd/disable" 2>/dev/null
		return 0
	}
	_pg_wait() {
		_pg_w=0
		while [ "$_pg_w" -lt "$1" ]; do
			_pg_back && return 0
			sleep 1; _pg_w=$((_pg_w + 1))
		done
		_pg_back
	}
	(
		echo "$_pg_off" > "$GP" 2>/dev/null
		sleep 5
		_pg_gone=1
		[ "$_pg_was" = 1 ] && [ -e "/sys/bus/usb/devices/$_pg_path" ] \
			&& [ "$(cat "/sys/bus/usb/devices/$_pg_path/devnum" 2>/dev/null)" = "$_pg_dn" ] && _pg_gone=0
		echo "$_pg_on" > "$GP" 2>/dev/null
		[ -n "$_pg_path" ] || exit 0
		if [ "$_pg_was" = 1 ]; then
			if [ "$_pg_gone" = 1 ]; then
				_pg_wait 150 && exit 0
				_pg_why="did not return within 150 s"
			else
				_pg_why="stayed on the bus with $G off, $G does not power it"
			fi
			if _pg_kick; then
				logger -t 5gmodem "power: $_pg_path $_pg_why - reset its USB port"
				if _pg_wait 150; then
					logger -t 5gmodem "power: $_pg_path came back after the USB port reset"
					exit 0
				fi
			elif _pg_wait 120; then
				exit 0
			fi
			logger -t 5gmodem "power: $_pg_path still missing - powering the slot off for 15 s"
			echo "$_pg_off" > "$GP" 2>/dev/null
			sleep 15
			echo "$_pg_on" > "$GP" 2>/dev/null
			sleep 20
			_pg_kick
			if _pg_wait 240; then
				logger -t 5gmodem "power: $_pg_path came back after the long power-off"
				exit 0
			fi
			logger -p daemon.err -t 5gmodem "power: $_pg_path did not come back after the power cycle, USB port resets and a long power-off - reboot the router"
			exit 0
		fi
		_pg_n=0
		while [ "$_pg_n" -lt 120 ] && [ ! -e "/sys/bus/usb/devices/$_pg_path" ]; do
			sleep 1; _pg_n=$((_pg_n + 1))
		done
		[ -e "/sys/bus/usb/devices/$_pg_path" ] && exit 0
		echo "$_pg_off" > "$GP" 2>/dev/null
		_pg_n=0
		while [ "$_pg_n" -lt 120 ] && [ ! -e "/sys/bus/usb/devices/$_pg_path" ]; do
			sleep 1; _pg_n=$((_pg_n + 1))
		done
		if [ -e "/sys/bus/usb/devices/$_pg_path" ]; then
			logger -t 5gmodem "power: $_pg_path came back with $G=$_pg_off - left it at $_pg_off"
			exit 0
		fi
		echo "$_pg_on" > "$GP" 2>/dev/null
		logger -t 5gmodem "power: $_pg_path did not come back with either value of $G - restored $_pg_on"
	) >/dev/null 2>&1 </dev/null &
	echo "{\"success\":true,\"mode\":\"power\",\"gpio\":\"$G\"}"
	sleep 1
	exit 0
fi

_rb_act=$(uci -q get 5gmodem.@5gmodem[0].active_modem)
_rb_am=""
if [ -n "$PORT" ]; then
	_rb_tp=$(readlink -f "/sys/class/tty/${PORT##*/}/device" 2>/dev/null)
	_rb_tp=${_rb_tp%/*}; _rb_tp=${_rb_tp##*/}
	_rb_am=${_rb_tp%%:*}
	case "$_rb_am" in [0-9]*-[0-9]*) ;; *) _rb_am="" ;; esac
fi
[ -n "$_rb_am" ] || _rb_am="$FOR"
[ -n "$_rb_am" ] || _rb_am="$_rb_act"
if [ "$_rb_am" = ccci ]; then
	. /usr/share/5gmodem/lib.sh 2>/dev/null
	if fg360_native ccci; then
		# Only a full restart explicitly addressed to the built-in modem.
		# Never promote a watchdog reconnect or USB fallback to an MD reset.
		if [ "$MODE" = hard ] && [ "$FOR" = ccci ] && [ -z "$PORT" ] &&
		   fg360_telstra && [ -x /usr/sbin/telstra-power ] &&
		   [ -x /usr/libexec/telstra/telstra-power ]; then
			if [ "$(uci -q get 5gmodem.@5gmodem[0].airplane)" != 1 ] &&
			   /usr/sbin/telstra-power restart >/dev/null; then
				echo '{"success":true,"mode":"ccci-restart"}'
			else
				echo '{"success":false,"error":"CCCI restart failed"}'
			fi
			exit 0
		fi
		if [ "$MODE" != soft ]; then
			echo '{"success":false,"error":"Only reconnect is available on the built-in modem"}'
			exit 0
		fi
		_rb_native_iface=$(fg360_native_iface ccci)
		if [ -z "$_rb_native_iface" ] || [ "$(uci -q get "network.$_rb_native_iface.auto")" = 0 ] \
		   || [ "$(uci -q get 5gmodem.@5gmodem[0].airplane)" = 1 ]; then
			echo '{"success":false,"error":"Mobile data is disabled or the MIPC interface is missing"}'
			exit 0
		fi
		if fg360_telstra; then
			if [ "$(ubus call telstra-cell reconnect | jsonfilter -e '@.ok')" = true ]; then
				echo '{"success":true,"mode":"mipc-reconnect"}'
			else
				echo '{"success":false,"error":"MIPC reconnect failed"}'
			fi
			exit 0
		fi
		if /usr/share/fg360-modem/fg360_control.sh reconnect-data 127.0.0.1:17171 "$_rb_native_iface" >/dev/null 2>&1; then
			echo '{"success":true,"mode":"mipc-reconnect"}'
		else
			echo '{"success":false,"error":"MIPC reconnect failed"}'
		fi
		exit 0
	fi
fi
_rb_if=""
if [ -n "$_rb_am" ]; then
	_rb_if=$(uci -q get "5gmodem.m_$(echo "$_rb_am" | sed 's/[^A-Za-z0-9]/_/g').network")
fi
if [ -z "$_rb_if" ] && [ "$_rb_am" = "$_rb_act" ]; then
	_rb_if=$(uci -q get 5gmodem.@5gmodem[0].network)
fi
if [ -n "$_rb_am" ]; then
	_rb_sec="m_$(echo "$_rb_am" | sed 's/[^A-Za-z0-9]/_/g')"
	if [ "$(uci -q get "5gmodem.$_rb_sec.vidpid")" = 05c6:9024 ] &&
	   /usr/share/5gmodem/hilink.sh msmweb identify "$_rb_am" >/dev/null; then
		if /usr/share/5gmodem/hilink.sh msmweb reboot "$_rb_am"; then
			echo '{"success":true,"mode":"hilink-api"}'
			exit 0
		fi
		echo '{"success":false,"error":"MSM8916 web reboot failed"}'
		exit 1
	fi
	if [ "$(uci -q get "5gmodem.$_rb_sec.kind")" = "hilink" ]; then
		( /usr/share/5gmodem/hilink.sh reboot "$_rb_am" ) >/dev/null 2>&1 </dev/null &
		echo '{"success":true,"mode":"hilink-api"}'
		sleep 1
		exit 0
	fi
fi

# detect.sh answers for uci active_modem only: another modem gets the port saved in its own
# section, with the same ModemManager guard detect.sh applies
if [ -z "$PORT" ] && [ -n "$FOR" ] && [ "$FOR" != "$_rb_act" ]; then
	. /usr/share/5gmodem/lib.sh 2>/dev/null
	PORT=$(uci -q get "5gmodem.$_rb_sec.at_port")
	if proto_in mm "$(uci -q get "network.$_rb_if.proto" 2>/dev/null)"; then
		. /usr/share/5gmodem/quirks.sh 2>/dev/null
		if mm_at_allowed "$FOR" "$_rb_sec"; then
			[ -n "$MM_AT_PORT" ] && PORT="$MM_AT_PORT"
		else
			PORT=""
		fi
	fi
	[ -n "$PORT" ] || { echo '{"success":false,"error":"AT port not found"}'; exit 0; }
fi
[ -n "$PORT" ] || PORT=$(/usr/share/5gmodem/detect.sh 2>/dev/null)
[ -n "$PORT" ] || { echo '{"success":false,"error":"AT port not found"}'; exit 0; }

. /usr/share/5gmodem/atlock.sh
. /usr/share/5gmodem/lib.sh 2>/dev/null
at_lock "$PORT" 15 || { echo '{"success":false,"error":"AT port busy"}'; exit 0; }

_rb_sr=""
if [ -c "$PORT" ] && [ "$(cat "/sys/bus/usb/devices/$_rb_am/idVendor" 2>/dev/null)" = 1199 ] \
	&& [ "$(cat "/sys/bus/usb/devices/$_rb_am/idProduct" 2>/dev/null)" != a001 ] \
	&& command -v at_query >/dev/null 2>&1; then
	_rb_cf="/tmp/5gmodem/sierra_cnd_$(echo "${PORT##*/}" | tr -c 'A-Za-z0-9' '_')"
	for _rb_pw in $(cat "$_rb_cf" 2>/dev/null) A710 F710; do
		case "$(at_query "$PORT" "AT!ENTERCND=\"$_rb_pw\"" 3)" in
			*ERROR*) ;;
			*) break ;;
		esac
	done
	if _rb_o=$(at_query "$PORT" 'AT!RESET' 3); then
		case "$_rb_o" in
			*ERROR*) logger -t 5gmodem "sierra: AT!RESET rejected on $PORT - falling back to AT+CFUN" ;;
			*) _rb_sr=1; logger -t 5gmodem "sierra: $_rb_am reset with AT!RESET ($MODE restart)" ;;
		esac
	fi
fi

if [ "$MODE" = "hard" ] || [ -n "$_rb_sr" ]; then
	IF="$_rb_if"
	_AMP="$_rb_am"
	_rb_mi=""
	if [ -n "$_rb_sr" ]; then
		[ "$(uci -q get "network.$IF.proto")" = mbim ] && { _rb_mi="$IF"; IF=""; }
	else
		( sms_tool -d "$PORT" at "AT+CFUN=1,1" ) >/dev/null 2>&1 </dev/null &
	fi
	if [ -n "$IF" ] && [ -n "$_AMP" ]; then
	# the lock fd is closed here, so drop the inherited marker too: with it at_query
	# below believed the lock was still held and sent AT+CFUN without the queue
	( eval "exec $AT_LOCK_FD>&-"; unset _AT_LOCK_HELD
	  _n=0
	  while [ "$_n" -lt 40 ] && [ -e "/sys/bus/usb/devices/$_AMP" ]; do sleep 1; _n=$((_n+1)); done
	  _n=0
	  while [ "$_n" -lt 100 ] && [ ! -e "/sys/bus/usb/devices/$_AMP" ]; do sleep 1; _n=$((_n+1)); done
	  [ -e "/sys/bus/usb/devices/$_AMP" ] || exit 0
	  sleep 8
	  if [ "$(uci -q get 5gmodem.@5gmodem[0].airplane)" != 1 ] && [ "$(uci -q get "network.$IF.proto")" != ccmni ]; then
		_n=0
		while [ "$_n" -lt 10 ] && [ ! -c "$PORT" ]; do sleep 2; _n=$((_n + 1)); done
		case "$(at_query "$PORT" "AT+CFUN?" 6 3 2>/dev/null | tr -d '\r' | sed -n 's/.*+CFUN: *\([0-9]*\).*/\1/p' | head -1)" in
			0|4)
				logger -t 5gmodem "reboot: $_AMP came back with the radio off - turning it on (AT+CFUN=1)"
				at_query "$PORT" "AT+CFUN=1" 15 >/dev/null 2>&1
				sleep 5 ;;
		esac
	  fi
	  ubus call "network.interface.$IF" down >/dev/null 2>&1
	  sleep 3
	  _rbd=$(uci -q get "network.$IF.device")
	  proto_in uqmi "$(uci -q get "network.$IF.proto")" || _rbd=""
	  case "$_rbd" in
		/dev/cdc-wdm*)
			_n=0
			while [ "$_n" -lt 24 ]; do
				case "$(uqmi -s -d "$_rbd" -t 3000 --uim-get-sim-state 2>/dev/null)" in
					*'"card_application_state":"ready"'*) break ;;
				esac
				sleep 5; _n=$((_n + 1))
			done ;;
	  esac
	  _rb_up "$IF"
	) >/dev/null 2>&1 </dev/null &
	fi
	if [ -n "$_rb_mi" ] && [ -n "$_AMP" ]; then
	( eval "exec $AT_LOCK_FD>&-"
	  read -r _t0 _ < /proc/uptime
	  _n=0
	  while [ "$_n" -lt 40 ] && [ -e "/sys/bus/usb/devices/$_AMP" ]; do sleep 1; _n=$((_n+1)); done
	  _n=0
	  while [ "$_n" -lt 100 ] && [ ! -e "/sys/bus/usb/devices/$_AMP" ]; do sleep 1; _n=$((_n+1)); done
	  [ -e "/sys/bus/usb/devices/$_AMP" ] || exit 0
	  sleep 60
	  read -r _t1 _ < /proc/uptime
	  _st=$(ifstatus "$_rb_mi" 2>/dev/null)
	  printf '%s\n' "$_st" | grep -q '"up": true' || exit 0
	  [ "$(printf '%s\n' "$_st" | jsonfilter -e '@.uptime' 2>/dev/null)" -gt $(( ${_t1%.*} - ${_t0%.*} )) ] 2>/dev/null || exit 0
	  logger -t 5gmodem "sierra: $_rb_mi kept its old session after AT!RESET - reconnecting"
	  ubus call "network.interface.$_rb_mi" down >/dev/null 2>&1
	  sleep 3
	  _rb_up "$_rb_mi"
	) >/dev/null 2>&1 </dev/null &
	fi
elif [ -n "$_rb_if" ] && [ "$(uci -q get "network.$_rb_if.proto")" = ccmni ]; then
	IF="$_rb_if"
	( ubus call "network.interface.$IF" down >/dev/null 2>&1
		sms_tool -d "$PORT" at "AT+CFUN=0" >/dev/null 2>&1
		sleep 2
		sms_tool -d "$PORT" at "AT+CFUN=4" >/dev/null 2>&1
		at_unlock
		_rb_up "$IF"
	) >/dev/null 2>&1 </dev/null &
	eval "exec $AT_LOCK_FD>&-"
else
	IF="$_rb_if"
	[ -n "$IF" ] && : > "/tmp/5gmodem/bandrestore_$IF" 2>/dev/null
	( sms_tool -d "$PORT" at "AT+CFUN=4" >/dev/null 2>&1
		sleep 3
		_cf_n=0
		while [ "$_cf_n" -lt 3 ]; do
			_cf_n=$((_cf_n + 1))
			sms_tool -d "$PORT" at "AT+CFUN=1" >/dev/null 2>&1
			sleep 2
			case "$(sms_tool -d "$PORT" at "AT+CFUN?" 2>/dev/null)" in *"+CFUN: 1"*) break ;; esac
		done
		at_unlock
		[ -n "$IF" ] || exit 0
		sleep 6
		ubus call "network.interface.$IF" down >/dev/null 2>&1
		sleep 3
		_rb_up "$IF"
	) >/dev/null 2>&1 </dev/null &
fi

echo "{\"success\":true,\"mode\":\"$MODE\"}"
sleep 1
exit 0
