#!/bin/sh

#
# (c) 2010-2025 Cezary Jackiewicz <cezary@eko.one.pl>
#
# (c) 2021-2025 modified by Rafał Wabik - IceG - From eko.one.pl forum
#

band3g() {
	case "${1}" in
		wcdma-2100)        echo "B1 (2100 MHz)";;
		wcdma-pcs-1900)    echo "B2 (1900 MHz)";;
		wcdma-dcs-1800)    echo "B3 (1800 MHz)";;
		wcdma-1700-us)     echo "B4 (1700 MHz)";;
		wcdma-850)         echo "B5 (850 MHz)";;
		wcdma-800)         echo "B6 (800 MHz)";;
		wcdma-2600)        echo "B7 (2600 MHz)";;
		wcdma-900)         echo "B8 (900 MHz)";;
		wcdma-1700-japan)  echo "B9 (1700 MHz)";;
		wcdma-1500-japan)  echo "B11 (1500 MHz)";;
		wcdma-850-japan)   echo "B19 (850 MHz)";;
		[0-9]*)
			case "${1}" in
				1056[2-9]|10[6-7][0-9][0-9]|108[0-3][0-9]) echo "B1 (2100 MHz)";;
				96[6-9][0-9]|99[0-3][0-9])                 echo "B2 (1900 MHz)";;
				116[2-9]|1[2-4][0-9][0-9]|150[0-9]|151[0-3]) echo "B3 (1800 MHz)";;
				15[4-9][0-9]|16[0-9][0-9]|17[0-3][0-9])    echo "B4 (1700 MHz)";;
				43[5-9][0-9]|44[0-5][0-9])                 echo "B5 (850 MHz)";;
				22[4-9][0-9]|2[3-4][0-9][0-9]|25[0-5][0-9]|256[0-3]) echo "B7 (2600 MHz)";;
				29[4-9][0-9]|30[0-8][0-9])                 echo "B8 (900 MHz)";;
			esac;;
	esac
}

earfcn2band() {
	case "$1" in ''|*[!0-9]*) return ;; esac
	awk -v channel="$1" 'channel >= $1 && channel <= $2 { print $3; exit }' "$RES/lte-earfcn.tsv"
}

band4g() {
	[ -n "$1" ] || return 0
	echo -n "B${1}"
	case "${1}" in
		"1") echo " (2100 MHz)";;
		"2") echo " (1900 MHz)";;
		"3") echo " (1800 MHz)";;
		"4") echo " (1700 MHz)";;
		"5") echo " (850 MHz)";;
		"7") echo " (2600 MHz)";;
		"8") echo " (900 MHz)";;
		"11") echo " (1500 MHz)";;
		"12") echo " (700 MHz)";;
		"13") echo " (700 MHz)";;
		"14") echo " (700 MHz)";;
		"17") echo " (700 MHz)";;
		"18") echo " (850 MHz)";;
		"19") echo " (850 MHz)";;
		"20") echo " (800 MHz)";;
		"21") echo " (1500 MHz)";;
		"24") echo " (1600 MHz)";;
		"25") echo " (1900 MHz)";;
		"26") echo " (850 MHz)";;
		"28") echo " (700 MHz)";;
		"29") echo " (700 MHz)";;
		"30") echo " (2300 MHz)";;
		"31") echo " (450 MHz)";;
		"32") echo " (1500 MHz)";;
		"34") echo " (2000 MHz)";;
		"37") echo " (1900 MHz)";;
		"38") echo " (2600 MHz)";;
		"39") echo " (1900 MHz)";;
		"40") echo " (2300 MHz)";;
		"41") echo " (2500 MHz)";;
		"42") echo " (3500 MHz)";;
		"43") echo " (3700 MHz)";;
		"46") echo " (5200 MHz)";;
		"47") echo " (5900 MHz)";;
		"48") echo " (3500 MHz)";;
		"50") echo " (1500 MHz)";;
		"51") echo " (1500 MHz)";;
		"53") echo " (2400 MHz)";;
		"54") echo " (1600 MHz)";;
		"65") echo " (2100 MHz)";;
		"66") echo " (1700 MHz)";;
		"67") echo " (700 MHz)";;
		"69") echo " (2600 MHz)";;
		"70") echo " (1700 MHz)";;
		"71") echo " (600 MHz)";;
		"72") echo " (450 MHz)";;
		"73") echo " (450 MHz)";;
		"74") echo " (1500 MHz)";;
		"75") echo " (1500 MHz)";;
		"76") echo " (1500 MHz)";;
		"85") echo " (700 MHz)";;
		"87") echo " (410 MHz)";;
		"88") echo " (410 MHz)";;
		"103") echo " (700 MHz)";;
		"106") echo " (900 MHz)";;
		*) echo "";;
	esac
}

band5g() {
	[ -n "$1" ] || return 0
	echo -n "n${1}"
	case "${1}" in
		"1") echo " (2100 MHz)";;
		"2") echo " (1900 MHz)";;
		"3") echo " (1800 MHz)";;
		"5") echo " (850 MHz)";;
		"7") echo " (2600 MHz)";;
		"8") echo " (900 MHz)";;
		"12") echo " (700 MHz)";;
		"13") echo " (700 MHz)";;
		"14") echo " (700 MHz)";;
		"18") echo " (850 MHz)";;
		"20") echo " (800 MHz)";;
		"24") echo " (1600 MHz)";;
		"25") echo " (1900 MHz)";;
		"26") echo " (850 MHz)";;
		"28") echo " (700 MHz)";;
		"29") echo " (700 MHz)";;
		"30") echo " (2300 MHz)";;
		"34") echo " (2100 MHz)";;
		"38") echo " (2600 MHz)";;
		"39") echo " (1900 MHz)";;
		"40") echo " (2300 MHz)";;
		"41") echo " (2500 MHz)";;
		"46") echo " (5200 MHz)";;
		"47") echo " (5900 MHz)";;
		"48") echo " (3500 MHz)";;
		"50") echo " (1500 MHz)";;
		"51") echo " (1500 MHz)";;
		"53") echo " (2400 MHz)";;
		"54") echo " (1600 MHz)";;
		"65") echo " (2100 MHz)";;
		"66") echo " (1700/2100 MHz)";;
		"67") echo " (700 MHz)";;
		"70") echo " (2000 MHz)";;
		"71") echo " (600 MHz)";;
		"74") echo " (1500 MHz)";;
		"75") echo " (1500 MHz)";;
		"76") echo " (1500 MHz)";;
		"77") echo " (3700 MHz)";;
		"78") echo " (3500 MHz)";;
		"79") echo " (4700 MHz)";;
		"80") echo " (1800 MHz)";;
		"81") echo " (900 MHz)";;
		"82") echo " (800 MHz)";;
		"83") echo " (700 MHz)";;
		"84") echo " (2100 MHz)";;
		"85") echo " (700 MHz)";;
		"86") echo " (1700 MHz)";;
		"89") echo " (850 MHz)";;
		"90") echo " (2500 MHz)";;
		"91") echo " (800/1500 MHz)";;
		"92") echo " (800/1500 MHz)";;
		"93") echo " (900/1500 MHz)";;
		"94") echo " (900/1500 MHz)";;
		"95") echo " (2100 MHz)";;
		"96") echo " (6000 MHz)";;
		"97") echo " (2300 MHz)";;
		"98") echo " (1900 MHz)";;
		"99") echo " (1600 MHz)";;
		"100") echo " (900 MHz)";;
		"101") echo " (1900 MHz)";;
		"102") echo " (6200 MHz)";;
		"104") echo " (6700 MHz)";;
		"105") echo " (600 MHz)";;
		"106") echo " (900 MHz)";;
		"109") echo " (700/1500 MHz)";;
		"257") echo " (28 GHz)";;
		"258") echo " (26 GHz)";;
		"259") echo " (41 GHz)";;
		"260") echo " (39 GHz)";;
		"261") echo " (28 GHz)";;
		"262") echo " (47 GHz)";;
		"263") echo " (60 GHz)";;
		*) echo "";;
	esac
}

getdevicevendorproduct() {
	devname="$(basename $1)"
	case "$devname" in
		'ttyMTK'*)
			echo "soc/$(soc_modem_vidpid | tr -d :)"
			;;
		'wwan'*'at'*)
			devpath="$(readlink -f /sys/class/wwan/$devname/device)"
			T=${devpath%/*/*/*}
			if [ -d "${devpath%/wwan/*}/remoteproc" ]; then
				echo "soc/$(soc_modem_vidpid | tr -d :)"
			elif [ -e $T/vendor ] && [ -e $T/device ]; then
				V=$(cat $T/vendor)
				D=$(cat $T/device)
				S=$(cat $T/subsystem_vendor 2>/dev/null)
				S=${S#0x}
				if [ -n "$S" ] && { [ -e "$RES/modem/pci/${V/0x/}${D/0x/}_$S" ] || [ -n "$(profile_get "pci/${V#0x}${D#0x}_$S" metrics)" ]; }; then
					echo "pci/${V/0x/}${D/0x/}_$S"
				else
					echo "pci/${V/0x/}${D/0x/}"
				fi
			fi
			;;
		'ttyACM'*)
			devpath="$(readlink -f /sys/class/tty/$devname/device)"
			T=${devpath%/*}
			echo "usb/$(cat $T/idVendor)$(cat $T/idProduct)"
			;;
		'tty'*)
			devpath="$(readlink -f /sys/class/tty/$devname/device)"
			T=${devpath%/*/*}
			echo "usb/$(cat $T/idVendor)$(cat $T/idProduct)"
			;;
		*)
			devpath="$(readlink -f /sys/class/usbmisc/$devname/device)"
			T=${devpath%/*}
			echo "usb/$(cat $T/idVendor)$(cat $T/idProduct)"
			;;
	esac
}

RES="/usr/share/5gmodem"

. "$RES/lib.sh"
. "$RES/noatports.sh"

_active_path() { uci -q get 5gmodem.@5gmodem[0].active_modem 2>/dev/null; }

_POLL_AM=$(_active_path)
_ACT_AM="$_POLL_AM"
[ -n "$_POLL_AM" ] || ! fg360_native || _POLL_AM=ccci

case "$1" in
	cached) _pm_arg="$3" ;;
	peek)   _pm_arg="$2" ;;
	hist)   _pm_arg="$2" ;;
	*)      _pm_arg="" ;;
esac
case "$_pm_arg" in
	for=*) _pm_arg="${_pm_arg#for=}" ;;
esac
case "$_pm_arg" in
	'' ) : ;;
	*[!0-9.:_-]*) [ "$1" != hist ] || POLL_MODEM="$_pm_arg" ;;
	*) POLL_MODEM="$_pm_arg" ;;
esac

_PINNED=""
if [ -n "$POLL_MODEM" ]; then
	case "$POLL_MODEM" in
		*[!A-Za-z0-9.:_-]*) ;;
		*)
			if [ -d "/sys/bus/usb/devices/$POLL_MODEM" ] || fg360_native "$POLL_MODEM" \
			   || "$RES/registry.sh" paths 2>/dev/null | grep -qx "$POLL_MODEM"; then
				_POLL_AM="$POLL_MODEM"
				_PINNED=1
			fi
			;;
	esac
fi

if [ "$1" = peek ] && [ -n "$_pm_arg" ] && [ "$_pm_arg" != "$_POLL_AM" ]; then
	echo '{}'; exit 0
fi
_MKEY=$(snap_key "$_POLL_AM")
HIST="/tmp/5gmodem/hist_$_MKEY"
CACHE="/tmp/5gmodem/metrics_$_MKEY.json"
STAMP="/tmp/5gmodem/metrics_$_MKEY.stamp"
LOCKDIR="/tmp/5gmodem/poll_$_MKEY.lock"

_cleanup_tmp() { [ -n "$_stp" ] && kill "$_stp" "$_stk" 2>/dev/null; rm -f /tmp/5gmodem/st.$$.* "$CACHE.p$$" "$CACHE.$$" 2>/dev/null; }
trap '_cleanup_tmp' EXIT
trap 'exit 143' INT TERM HUP

_active_onbus() {
	[ -n "$_POLL_AM" ] && [ -e "/sys/bus/usb/devices/$_POLL_AM" ] && echo 1 || echo 0
}

_USB_GEN=""
_USB_EVENT="/tmp/5gmodem/usb_event_$_MKEY"
_usb_generation() {
	usb_attachment_id "/sys/bus/usb/devices/$_POLL_AM" "$_USB_EVENT"
}
case "$_POLL_AM" in
	*[!0-9.-]*) ;;
	[0-9]*-[0-9]*) _USB_GEN=$(_usb_generation 2>/dev/null) || _USB_GEN=gone ;;
esac

_snapshot_current() {
	[ -z "$_USB_GEN" ] || { [ "$_USB_GEN" != gone ] && [ "$(_usb_generation 2>/dev/null)" = "$_USB_GEN" ]; }
}

_snapshot_owned() {
	local owner
	[ -z "$_USB_GEN" ] || {
		[ -s "$CACHE.owner" ] && read -r owner < "$CACHE.owner" &&
			[ "$owner" = "$_USB_GEN" ] && _snapshot_current
	}
}

# Only serialize the short publication, never the modem query. The hotplug
# handler uses the same lock. A stale writer must not erase a newer snapshot.
_publish_locked() {
	if [ -n "$_USB_GEN" ]; then
		flock 5 && _snapshot_current || return 1
		if ! _snapshot_owned; then
			rm -f "$HIST" "$STAMP" "$CACHE" || return 1
			printf '%s\n' "$_USB_GEN" > "$CACHE.owner" || return 1
		fi
		if [ "$2" = tagged ]; then
			mv -f "$1" "$CACHE.g$$" || return 1
		else
			sed '1s/^{/{"usb_generation":"'"$_USB_GEN"'",/' "$1" > "$CACHE.g$$" || return 1
		fi
		mv -f "$CACHE.g$$" "$CACHE" || return 1
		rm -f "$1"
	else
		mv -f "$1" "$CACHE" || return 1
	fi
	uptime_s > "$STAMP"
	[ "$2" = partial ] || _history_record "$2"
	_snapshot_current
}

_publish_snapshot() {
	if [ -z "$_USB_GEN" ]; then
		_publish_locked "$@"
	else
		_publish_locked "$@" 5>"$CACHE.lock"
	fi && return 0
	rm -f "$1" "$CACHE.g$$"
	printf '{"error":"Device not found","onbus":"0","path":"%s"}\n' "$_POLL_AM"
	exit 0
}

serve_cache() {
	_snapshot_owned || { echo '{}'; return; }
	_a="${1:-0}"
	_sc_al=$(alias_for_path "$_POLL_AM")
	[ -n "$_sc_al" ] || _sc_al="-"
	case "$_sc_al" in
		*\\*|*\"*) _sc_al=$(printf '%s' "$_sc_al" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g') ;;
	esac
	case "$_sc_al" in
		*[\&\|\\]*) _sc_al=$(printf '%s' "$_sc_al" | sed 's/[&|\\]/\\&/g') ;;
	esac
	sed -e "s/\"age\":[[:space:]]*\"[0-9]*\"/\"age\":\"$_a\"/" \
		-e "s|^\"alias\":\".*\",$|\"alias\":\"$_sc_al\",|" \
		"$CACHE" 2>/dev/null || cat "$CACHE"
}

_snapshot_age() {
	[ -s "$CACHE" ] && _snapshot_owned || return 1
	IFS=' ' read -r _n _ < /proc/uptime; _n="${_n%%.*}"
	_t=""; read -r _t 2>/dev/null < "$STAMP"
	case "$_t" in ''|*[!0-9]*) return 1 ;; esac
	_a=$((_n - _t)); [ "$_a" -ge 0 ] || return 1
	printf '%s' "$_a"
}

# USSD owns the single MIPC channel until the network replies. Avoid
# queuing an AT batch or replacing a valid snapshot with empty CPIN data.
_fg360_ussd_busy() {
	local lock=/tmp/5gmodem/ussd.lock.fg360
	[ -f "$lock" ] && [ -s /tmp/5gmodem/ussd.json ] || return 1
	[ "$(jsonfilter -i /tmp/5gmodem/ussd.json -e '@.status' 2>/dev/null)" = running ] || return 1
	! (flock -n 8) 8<"$lock" 2>/dev/null
}

_fg360_csq() (
	file=/tmp/5gmodem/fg360-csq
	now=$(uptime_s)
	read -r stamp value 2>/dev/null < "$file" || :
	case "$stamp" in ''|*[!0-9]*) stamp=0 ;; esac
	if [ "$stamp" -gt 0 ] && [ "$((now - stamp))" -lt 30 ]; then
		printf '%s' "$value"
		exit 0
	fi
	exec 6>/tmp/5gmodem/fg360-csq.lock
	flock -n 6 || exit 0
	read -r stamp value 2>/dev/null < "$file" || :
	case "$stamp" in ''|*[!0-9]*) stamp=0 ;; esac
	if [ "$stamp" -eq 0 ] || [ "$((now - stamp))" -ge 30 ]; then
		value=$(fg360_at 'AT+CSQ' low 2 0 6>&- 2>/dev/null \
			| tr -d '\r' | sed -n 's/^+CSQ:[[:space:]]*\([0-9][0-9]*\),.*/\1/p' | head -1)
		printf '%s %s\n' "$now" "$value" > "$file"
	fi
	printf '%s' "$value"
)

_take_lock() {
	if mkdir "$LOCKDIR" 2>/dev/null; then return 0; fi
	_lt=$(cat "$LOCKDIR/stamp" 2>/dev/null)
	case "$_lt" in ''|*[!0-9]*) _lt="" ;; esac
	_ls=""
	if [ -n "$_lt" ]; then
		[ "$(( $(uptime_s) - _lt ))" -gt 40 ] && _ls=1
	elif [ -n "$(find "$LOCKDIR" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then
		_ls=1
	fi
	if [ -n "$_ls" ]; then
		rm -rf "$LOCKDIR" 2>/dev/null
		mkdir "$LOCKDIR" 2>/dev/null && return 0
	fi
	return 1
}

# A recycled USB path or an address shared by two sticks is not an identity.
_hl_instance() {
	local n
	n=-
	if [ -r "/sys/bus/usb/devices/$_POLL_AM/devnum" ]; then
		read -r n < "/sys/bus/usb/devices/$_POLL_AM/devnum" || return 1
	fi
	printf '%s:%s:%s:%s' "$_POLL_AM" "$n" "$_USB_GEN" "$(uci -q get "5gmodem.$_hl_sec.network")"
}

_hl_fresh() {
	local t owner age
	[ -s "$_hl_cache" ] && [ -f "$_hl_cache.t" ] && read -r t owner < "$_hl_cache.t" || return 1
	case "$t" in ''|*[!0-9]*) return 1 ;; esac
	[ "$owner" = "$_hl_owner" ] || return 1
	age=$(( $(uptime_s) - t ))
	[ "$age" -ge 0 ] && [ "$age" -lt "$1" ] && cat "$_hl_cache"
}

_hl_sec=$(secname "$_POLL_AM")
export QMI_TARGET_PATH="$_POLL_AM"
_hl_at=$(uci -q get "5gmodem.$_hl_sec.at_port")
[ -n "$_hl_at" ] && [ -c "$_hl_at" ] && _hl_at="yes" || _hl_at=""
hl_web_metrics "$_hl_sec" && _hl_at=""
_hl_kind=$(uci -q get "5gmodem.$_hl_sec.kind")
_openstick_net=""
[ -z "$_POLL_AM" ] || _openstick_net=$(openstick_netdev "/sys/bus/usb/devices/$_POLL_AM")

_WANT=""
for _a in "$@"; do
	case "$_a" in
		for=*) _WANT="${_a#for=}" ;;
	esac
done
if [ -n "$_WANT" ]; then
	case "$_WANT" in
		*[!A-Za-z0-9.:_-]*)
			printf '{"error":"bad path"}\n'; exit 0 ;;
	esac
	if [ "$_WANT" != "$_POLL_AM" ]; then
		printf '{"error":"not_active","path":"%s","want":"%s"}\n' "$_POLL_AM" "$_WANT"
		exit 0
	fi
fi

# Preserve the original eight PCC fields. Optional field nine holds
# [slot, RSRP, RSRQ, SINR, RSSI, PCI, channel, band] for each measured SCC.
# Optional field ten holds [temperature, received, sent, connection uptime].
_history_read() {
	[ -s "$HIST" ] || { echo '[]'; return; }
	awk -v now="$(uptime_s)" '
		function carrier(g,    v,m,i,b,s) {
			m = split(g, v, " ")
			if (m < 8) return ""
			s = ""
			for (i = 2; i <= 7; i++) {
				if (v[i] != "-" && v[i] !~ /^-?[0-9]+([.][0-9]+)?$/) return ""
				s = s ",\"" v[i] "\""
			}
			b = v[8]
			for (i = 9; i <= m; i++) b = b " " v[i]
			gsub(/[^a-zA-Z0-9 @().+-]/, "", b)
			return s ",\"" substr(b,1,64) "\""
		}
		# Optional device metrics follow the carrier list. Keep old rows intact.
		function device(g,    v,i) {
			if (split(g, v, " ") != 5) return ""
			if (v[2] !~ /^-?[0-9]+([.][0-9]+)?$/ || length(v[2]) > 10) v[2] = "-"
			for (i = 3; i <= 4; i++)
				if (v[i] !~ /^[0-9]+([.][0-9]+)?[KMGT]?i?B$/ || length(v[i]) > 23) v[i] = "-"
			if (v[5] !~ /^[0-9]+$/ || length(v[5]) > 10) v[5] = "-"
			if (v[2] v[3] v[4] == "---") return ""
			return ",[\"" v[2] "\",\"" v[3] "\",\"" v[4] "\",\"" v[5] "\"]"
		}
		BEGIN { printf "[" }
		$1 ~ /^[0-9]+$/ {
			a = now - $1
			if (a < 0 || a > 600) next
			m = split($0, groups, /[|]/)
			p = carrier(groups[1])
			if (!p) next
			printf "%s[%d%s", (n++ ? "," : ""), a, p
			sep = ",["
			d = ""
			for (j = 2; j <= m; j++) {
				if (groups[j] ~ /^d /) { d = device(groups[j]); continue }
				if (groups[j] !~ /^[1-4] /) continue
				c = carrier(groups[j])
				if (!c) continue
				printf "%s[%s%s]", sep, substr(groups[j],1,1), c
				sep = ","
			}
			if (sep == ",") printf "]"
			else if (d) printf ",[]"
			printf "%s]", d
		}
		END { print "]" }' "$HIST"
}

if [ "$1" = "hist" ]; then
	if [ -n "$_pm_arg" ] && [ "$_pm_arg" != "$_POLL_AM" ]; then echo '[]'; exit 0; fi
	case "$3" in generation=*) [ "$3" = "generation=$_USB_GEN" ] || { echo '[]'; exit 0; } ;; esac
	_snapshot_owned || { echo '[]'; exit 0; }
	_history_read
	exit 0
fi

# AT collectors already have the values in ash. Keep this path cheap and
# usable on older releases without ucode.
_history_carrier() {
	local slot="$1" state="$2" band="$3" fields="" value
	shift 3
	case "$state" in *deactiv*|*inactiv*|*DEACTIV*|*INACTIV*) return ;; esac
	case "$band" in ''|*[!A-Za-z0-9.@\(\)\ +\-]*) band=- ;; esac
	case "$1$2$3$4" in
		''|-|--|---|----) [ "$slot" = 0 ] || return ;;
		*) measured=1 ;;
	esac
	for value in "$@"; do
		case "$value" in ''|*[!0-9.-]*) value=- ;; esac
		fields="$fields $value"
	done
	if [ "$slot" = 0 ]; then
		line="$fields $band"
	elif [ "$band" != - ] || { [ -n "$6" ] && [ "$6" != - ]; }; then
		line="$line|$slot$fields $band"
	fi
}

# Only complete, newly published snapshots can contribute a sample.
_history_record() {
	local stamp line="" measured="" temp rx tx duration
	IFS=' ' read -r stamp _ < /proc/uptime
	if [ "$1" = at ]; then
		_history_carrier 0 "" "$PBAND" "$RSRP" "$RSRQ" "$SINR" "$RSSI" "$PCI" "$EARFCN"
		_history_carrier 1 "$S1STATE" "$S1BAND" "$S1RSRP" "$S1RSRQ" "$S1SINR" "$S1RSSI" "$S1PCI" "$S1EARFCN"
		_history_carrier 2 "$S2STATE" "$S2BAND" "$S2RSRP" "$S2RSRQ" "$S2SINR" "$S2RSSI" "$S2PCI" "$S2EARFCN"
		_history_carrier 3 "$S3STATE" "$S3BAND" "$S3RSRP" "$S3RSRQ" "$S3SINR" "$S3RSSI" "$S3PCI" "$S3EARFCN"
		_history_carrier 4 "$S4STATE" "$S4BAND" "$S4RSRP" "$S4RSRQ" "$S4SINR" "$S4RSSI" "$S4PCI" "$S4EARFCN"
		temp=${TEMP%% *}; temp=${temp%%&*}; temp=${temp%%°*}
		case "$temp" in ''|*[!0-9.-]*) temp=- ;; esac
		rx=${_SN_RX_BYTES:+${_SN_RX_BYTES}B}; tx=${_SN_TX_BYTES:+${_SN_TX_BYTES}B}
		duration=$CT
		case "$duration" in ''|*[!0-9]*) duration=- ;; esac
		if [ "$temp" != - ] || [ -n "$rx$tx" ]; then
			line="$line|d $temp ${rx:--} ${tx:--} $duration"
		elif [ -z "$measured" ]; then
			return 0
		fi
	else
		line=$(ucode "$RES/signal-history.uc" "$CACHE" 2>/dev/null) || return 0
		[ -n "$line" ] || return 0
	fi
	printf '%s %s\n' "${stamp%%.*}" "$line" >> "$HIST" 2>/dev/null || return 0
	if [ "$(wc -l < "$HIST" 2>/dev/null)" -gt 260 ] 2>/dev/null; then
		tail -n 240 "$HIST" > "$HIST.$$" 2>/dev/null && mv -f "$HIST.$$" "$HIST"
	fi
}

_resolve_missing_path() {
	_sh_mark=/tmp/5gmodem/selfresolve
	_sh_now=$(cut -d. -f1 /proc/uptime)
	_sh_last=$(cat "$_sh_mark" 2>/dev/null); case "$_sh_last" in ''|*[!0-9]*) _sh_last=0 ;; esac
	if [ -n "$_POLL_AM" ] && [ "$((_sh_now - _sh_last))" -ge 60 ]; then
		local paths
		paths=$("$RES/listmodems.sh" | jsonfilter -e '@[*].path' 2>/dev/null)
		printf '%s' "$_sh_now" > "$_sh_mark" 2>/dev/null
		[ -n "$paths" ] && ! printf '%s\n' "$paths" | grep -qxF "$_POLL_AM" || return 0
		logger -t 5gmodem "active modem \"$_POLL_AM\" is missing from the list - re-evaluating (resolve)"
		( unset _AT_LOCK_HELD; exec 7>&- 8>&- 9>&-; "$RES/modemswitch.sh" resolve >/dev/null 2>&1 & ) </dev/null
	fi
}

_missing_usb_modem() {
	local node="/sys/bus/usb/devices/$1" file cls seen=""
	[ -d /sys/bus/usb/devices ] || return 1
	[ -e "$node" ] || return 0
	# A storage device, hub or HID can reuse a registered modem port.
	# Keep composite devices and devices still enumerating eligible.
	for file in "$node":*/bInterfaceClass; do
		[ -r "$file" ] || return 1
		read -r cls < "$file" || return 1
		case "$cls" in 03|08|09) seen=1 ;; *) return 1 ;; esac
	done
	[ -n "$seen" ]
}

# Saved USB profiles can outlive the hardware, including across boots.
# Check before serving a cached snapshot or polling a configured MM interface.
case "$_POLL_AM" in
	*[!0-9.-]*) ;;
	[0-9]*-[0-9]*)
		if _missing_usb_modem "$_POLL_AM"; then
			if [ "$1" != peek ] && [ "$_POLL_AM" = "$_ACT_AM" ]; then
				_resolve_missing_path
			fi
			printf '{"error":"Device not found","onbus":"0","path":"%s"}\n' "$_POLL_AM"
			exit 0
		fi
		;;
esac

if [ "$1" = "peek" ]; then
	if [ -n "$_openstick_net" ]; then
		_peer_node=/sys/bus/usb/devices/$_POLL_AM
		_peer_vp="$(cat "$_peer_node/idVendor"):$(cat "$_peer_node/idProduct")"
	fi
	if [ -n "$_openstick_net" ] && {
		[ "$(jsonfilter -i "$CACHE" -e '@.backend' 2>/dev/null)" != router ] ||
		[ "$(jsonfilter -i "$CACHE" -e '@.vidpid' 2>/dev/null)" != "$_peer_vp" ];
	}; then
		echo '{}'
		exit 0
	fi
	if [ "$_hl_kind" = "hilink" ] && [ -z "$_hl_at" ]; then
		_hl_cache="/tmp/5gmodem/hilink_metrics_$_MKEY"
		_hl_owner=$(_hl_instance) && _hl_fresh 120 || echo '{}'
		exit 0
	fi
	_age=$(_snapshot_age) && { serve_cache "$_age"; exit 0; }
	[ -s "$CACHE" ] && { serve_cache 9999; exit 0; }
	echo '{}'
	exit 0
fi

if fg360_native "$_POLL_AM"; then
	if [ "$1" = cached ] && _fg_age=$(_snapshot_age) && [ "$_fg_age" -lt 5 ] \
	   && [ "$(jsonfilter -i "$CACHE" -e '@.backend' 2>/dev/null)" = fg360 ]; then
		serve_cache "$_fg_age"
		exit 0
	fi
	_fg_iface=$(fg360_native_iface)
	_fg_netdev=$(fg360_native_netdev "$_fg_iface")
	if [ -n "$_fg_netdev" ] && fg360_telstra && _fg360_ussd_busy &&
	   _fg_age=$(_snapshot_age) && [ "$_fg_age" -lt 40 ] &&
	   [ "$(jsonfilter -i "$CACHE" -e '@.netdev' 2>/dev/null)" = "$_fg_netdev" ] &&
	   [ "$(cat "/sys/class/net/$_fg_netdev/carrier" 2>/dev/null)" = 1 ]; then
		serve_cache "$_fg_age"
		exit 0
	fi
	_fg_snapshot() {
		if fg360_telstra; then
			local csq ip6 status rat key pct carrier
			local extended=0
			if ! bg_at_off ccci; then
				csq=$(_fg360_csq)
				[ ! -x "$RES/fg360-mipc" ] || extended=1
			fi
			ip6=$(ubus call network.interface.wan_6 status | jsonfilter -e '@["ipv6-address"][0].address')
			status=$(ubus -t 35 call telstra-cell status) || return 1
			# Use the same quality scale as the other modem profiles.
			rat=LTE; key=lte
			if [ "$(jsonfilter -s "$status" -e '@.network.act')" = 11 ]; then
				rat=NR; key=nr
			fi
			pct=$(sig_percent "$rat" "$(jsonfilter -s "$status" -e "@.$key.rsrp")" \
				"$(jsonfilter -s "$status" -e "@.$key.rsrq")" "$(jsonfilter -s "$status" -e "@.$key.sinr")")
			# After a SIM swap netifd can still report the previous PDP uptime.
			case "$_fg_netdev" in
				ccmni[0-9]*)
					read -r carrier < "/sys/class/net/$_fg_netdev/carrier" || carrier=
					;;
			esac
			printf '%s\n' "$status" | ucode "$RES/fg360-telstra.uc" "$_fg_netdev" "$csq" "$ip6" "$pct" "$extended" "$carrier" "$CACHE" "$(uptime_s)"
		else
			FG360_STATUS_LIBRARY=1 /usr/bin/lua "$RES/fg360-status.lua" "$_fg_iface" "$_fg_netdev" "$(_fg360_csq)"
		fi
	}
	if _fg_snapshot > "$CACHE.p$$" 2>/dev/null \
	   && [ "$(jsonfilter -i "$CACHE.p$$" -e '@.backend' 2>/dev/null)" = fg360 ]; then
		mv "$CACHE.p$$" "$CACHE" && uptime_s > "$STAMP" && _history_record
		_fg_operator=$(jsonfilter -i "$CACHE" -e '@.operator_name' 2>/dev/null)
		if [ "$_fg_iface" = wan ] && fg360_telstra && [ -z "$_fg_operator" ]; then
			rm -f /tmp/5gmodem/op_wan /tmp/5gmodem/netpri_op_wan
		elif [ -n "$_fg_iface" ] && [ -n "$_fg_operator" ]; then
			operator_clean "$_fg_operator" > "/tmp/5gmodem/op_$_fg_iface" 2>/dev/null
		fi
		serve_cache 0
	else
		rm -f "$CACHE.p$$"
		printf '{"backend":"fg360","path":"ccci","onbus":"1","modem":"Fibocom FG360","error":"Modem status unavailable"}\n'
	fi
	exit 0
fi

if [ -n "$_POLL_AM" ] \
   && { [ -n "$_openstick_net" ] || is_iphone "$_POLL_AM" || { [ "$_hl_kind" = tether ] && ! known_modem_path "$_POLL_AM"; }; }; then
	if [ "$(_active_onbus)" != 1 ]; then
		printf '{"error":"Device not found","onbus":"0","path":"%s","tether":"%s","tether_state":"gone"}\n' \
			"$_POLL_AM" "$(tether_os "$_POLL_AM")"
		exit 0
	fi
	_tj_os=$(tether_os "$_POLL_AM")
	if [ "$_tj_os" = iphone ]; then
		usbmuxd_ensure >/dev/null 2>&1
		_tj_st=$(iphone_state "$_POLL_AM")
		_tj_nd=$(iphone_netdev "$_POLL_AM")
	elif [ -n "$_openstick_net" ]; then
		_tj_nd=$_openstick_net
		_tj_st=ready
	else
		_tj_nd=""
		for _tj_n in /sys/bus/usb/devices/"$_POLL_AM":*/net/*; do
			[ -e "$_tj_n" ] && { _tj_nd="${_tj_n##*/}"; break; }
		done
		_tj_st=ready; [ -n "$_tj_nd" ] || _tj_st=no_netdev
	fi
	_tj_if=$(uci -q get "5gmodem.$_hl_sec.network")
	_tj_ip=""; _tj_gw=""
	_tj_js=""
	if [ -n "$_tj_if" ]; then
		_tj_js=$(ubus call "network.interface.$_tj_if" status 2>/dev/null)
	fi
	if [ -n "$_openstick_net" ] &&
	   [ "$(printf '%s' "$_tj_js" | jsonfilter -e '@.l3_device' 2>/dev/null)" != "$_tj_nd" ]; then
		# The DHCP connection may predate the change of USB identity.
		_tj_if=$(ubus call network.interface dump 2>/dev/null |
			jsonfilter -e "@.interface[@.l3_device=\"$_tj_nd\"].interface" 2>/dev/null | head -1)
		_tj_js=""
		[ -z "$_tj_if" ] || _tj_js=$(ubus call "network.interface.$_tj_if" status 2>/dev/null)
	fi
	if [ -n "$_tj_js" ]; then
		_tj_ip=$(printf '%s' "$_tj_js" | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null)
		[ "$_tj_os" = router ] && _tj_gw=$(printf '%s' "$_tj_js" \
			| jsonfilter -e '@.route[@.target="0.0.0.0"].nexthop' 2>/dev/null | head -1)
	fi
	[ -z "$_openstick_net" ] || [ -n "$_tj_ip" ] || _tj_st=no_ip
	_tj_nm=$(model_alias "$(cat "/sys/bus/usb/devices/$_POLL_AM/product" 2>/dev/null)" | tr -d '"\\')
	# A model read over USB debugging earlier stays the name after debugging is switched off (the product id changes
	# with it, the vendor does not).
	_tj_sm=$(uci -q get "5gmodem.$_hl_sec.model")
	[ -n "$_tj_sm" ] && [ "$(uci -q get "5gmodem.$_hl_sec.model_vp" | cut -d: -f1)" = "$(cat "/sys/bus/usb/devices/$_POLL_AM/idVendor" 2>/dev/null)" ] \
		&& _tj_nm=$(printf '%s' "$_tj_sm" | tr -d '"\\')
	[ -z "$_openstick_net" ] || [ -s "/etc/5gmodem-private/usb/$_hl_sec.json" ] || _tj_nm="AI OpenStick"
	if [ "$_tj_os" = android ] && [ -f "$RES/android.sh" ]; then
		if [ "$1" = cached ] && _tj_age=$(_snapshot_age) && [ "$_tj_age" -lt 5 ] \
			&& [ "$(jsonfilter -i "$CACHE" -e '@.backend' 2>/dev/null)" = android ]; then
			serve_cache "$_tj_age"; exit 0
		fi
		. "$RES/android.sh"
		_tj_android=$(android_json "$_POLL_AM" "$_tj_if" "$_tj_ip" "$_tj_nd")
		if [ -n "$_tj_android" ]; then
			_tj_ear=$(printf '%s' "$_tj_android" | jsonfilter -e '@.earfcn' 2>/dev/null)
			_tj_band=$(earfcn2band "$_tj_ear")
			_tj_bands=""
			if [ -n "$_tj_band" ]; then
				_tj_bands="B$_tj_band"
				_tj_android="${_tj_android%?},\"pband\":\"B$_tj_band\"}"
			fi
			for _tj_c in 1 2 3 4; do
				_tj_sb=$(printf '%s' "$_tj_android" | jsonfilter -e "@.s${_tj_c}band" 2>/dev/null)
				if [ -z "$_tj_sb" ]; then
					_tj_se=$(printf '%s' "$_tj_android" | jsonfilter -e "@.s${_tj_c}earfcn" 2>/dev/null)
					_tj_sn=$(earfcn2band "$_tj_se")
					[ -n "$_tj_sn" ] && { _tj_sb="B$_tj_sn"; _tj_android="${_tj_android%?},\"s${_tj_c}band\":\"$_tj_sb\"}"; }
				fi
				[ -n "$_tj_sb" ] && _tj_bands="${_tj_bands:+$_tj_bands + }${_tj_sb%% *}"
			done
			# 5G NSA: the NR carrier next to the LTE anchor is reported as one more carrier of the standard card.
			_tj_nrb=$(printf '%s' "$_tj_android" | jsonfilter -e '@.nr_band' 2>/dev/null)
			_tj_nsa=""
			if [ -n "$_tj_nrb" ]; then
				_tj_k=1
				while [ "$_tj_k" -le 4 ] && [ -n "$(printf '%s' "$_tj_android" | jsonfilter -e "@.s${_tj_k}band" 2>/dev/null)" ]; do
					_tj_k=$((_tj_k + 1))
				done
				if [ "$_tj_k" -le 4 ]; then
					_tj_nrx=",\"s${_tj_k}band\":\"$_tj_nrb\",\"s${_tj_k}state\":\"activated\""
					for _tj_f in pci:pci arfcn:earfcn rsrp:rsrp rsrq:rsrq sinr:sinr; do
						_tj_v=$(printf '%s' "$_tj_android" | jsonfilter -e "@.nr_${_tj_f%%:*}" 2>/dev/null)
						[ -n "$_tj_v" ] && _tj_nrx="$_tj_nrx,\"s${_tj_k}${_tj_f#*:}\":\"$_tj_v\""
					done
					_tj_android="${_tj_android%?}$_tj_nrx}"
					_tj_bands="${_tj_bands:+$_tj_bands + }$_tj_nrb"
					_tj_nsa=1
				fi
			fi
			_tj_ca=$(printf '%s' "$_tj_android" | jsonfilter -e '@.android_ca' 2>/dev/null)
			_tj_mode=LTE; [ "$_tj_ca" = 1 ] && _tj_mode=LTE-A
			case "$_tj_bands" in *' + '*) _tj_mode=LTE-A ;; esac
			[ -n "$_tj_nsa" ] && _tj_mode="5G NSA"
			[ -n "$_tj_bands" ] && _tj_mode="$_tj_mode | $_tj_bands"
			_tj_android=$(printf '%s' "$_tj_android" | sed "s/\"mode\":\"LTE\"/\"mode\":\"$_tj_mode\"/")
			_tj_ct=$(printf '%s' "$_tj_js" | jsonfilter -e '@.uptime' 2>/dev/null)
			_tj_ctstr=-
			case "$_tj_ct" in
				''|*[!0-9]*) _tj_ct=- ;;
				*) _tj_ctstr=$(printf '%dd, %02d:%02d:%02d' $((_tj_ct / 86400)) $((_tj_ct / 3600 % 24)) $((_tj_ct / 60 % 60)) $((_tj_ct % 60))) ;;
			esac
			_tj_bytes=$(ifconfig "$_tj_nd" 2>/dev/null | awk -F'[()]' '/bytes/ {printf "%s|%s",$2,$4}')
			_tj_android="${_tj_android%?},\"conn_time\":\"$_tj_ctstr\",\"conn_time_sec\":\"$_tj_ct\",\"rx\":\"$(json_esc "${_tj_bytes%%|*}")\",\"tx\":\"$(json_esc "${_tj_bytes#*|}")\"}"
			printf '%s\n' "$_tj_android" > "$CACHE.a$$"
			_publish_snapshot "$CACHE.a$$"
			_tj_op=$(printf '%s' "$_tj_android" | jsonfilter -e '@.operator_name' 2>/dev/null)
			[ -n "$_tj_if" ] && [ -n "$_tj_op" ] && operator_clean "$_tj_op" > "/tmp/5gmodem/op_$_tj_if" 2>/dev/null
			# The lists of modems and uplinks name the device from the section, not from the USB descriptor
			# ("SAMSUNG_Android"): the phone's own name is kept there like the model of an AT modem.
			_tj_ml=$(printf '%s' "$_tj_android" | jsonfilter -e '@.modem' 2>/dev/null)
			_tj_vp="$(cat "/sys/bus/usb/devices/$_POLL_AM/idVendor" 2>/dev/null):$(cat "/sys/bus/usb/devices/$_POLL_AM/idProduct" 2>/dev/null)"
			if [ -n "$_tj_ml" ] && [ -n "$_hl_sec" ] \
			   && { [ "$(uci -q get "5gmodem.$_hl_sec.model")" != "$_tj_ml" ] || [ "$(uci -q get "5gmodem.$_hl_sec.model_vp")" != "$_tj_vp" ]; }; then
				uci -q set "5gmodem.$_hl_sec.model=$_tj_ml"
				uci -q set "5gmodem.$_hl_sec.model_vp=$_tj_vp"
				uci -q commit 5gmodem
				rm -f /tmp/5gmodem/listmodems.cache /tmp/5gmodem/listmodems.stamp 2>/dev/null
			fi
			serve_cache 0
			exit 0
		fi
	fi
	if [ "$_tj_os" = router ] && [ "$_tj_st" = ready ] && [ -n "$_tj_gw" ]; then
		if [ -n "$_openstick_net" ] && "$RES/openstick.sh" "$_POLL_AM" snapshot > "$CACHE.p$$"; then
			_publish_snapshot "$CACHE.p$$"
			_os_operator=$(jsonfilter -i "$CACHE" -e '@.operator_name' 2>/dev/null)
			[ -z "$_tj_if" ] || [ -z "$_os_operator" ] ||
				operator_clean "$_os_operator" > "/tmp/5gmodem/op_$_tj_if" 2>/dev/null
			serve_cache 0
			exit 0
		fi
		_rt=$(remote_tele "$_tj_gw" "$_openstick_net")
		_rt_rsrp=$(printf '%s' "$_rt" | jsonfilter -e '@.rsrp' 2>/dev/null)
		_rt_op=$(printf '%s' "$_rt" | jsonfilter -e '@.oper' 2>/dev/null)
		if [ -n "$_rt_rsrp$_rt_op" ]; then
			_rt_md=$(printf '%s' "$_rt" | jsonfilter -e '@.mode' 2>/dev/null)
			_rt_bd=$(printf '%s' "$_rt" | jsonfilter -e '@.band' 2>/dev/null)
			_rt_ca=$(printf '%s' "$_rt" | jsonfilter -e '@.ca' 2>/dev/null)
			_rt_tp=$(printf '%s' "$_rt" | jsonfilter -e '@.temp' 2>/dev/null)
			# per-sensor list from a device running this app; only "name=number" pairs are kept
			_rt_tps=$(printf '%s' "$_rt" | jsonfilter -e '@.temps' 2>/dev/null | tr ' ' '\n' | grep -E '^[a-z]{1,12}=-?[0-9]{1,3}(\.[0-9])?$' | head -8 | tr '\n' ' ')
			_rt_tps=${_rt_tps% }
			_rt_ml=$(printf '%s' "$_rt" | jsonfilter -e '@.model' 2>/dev/null | tr -d '"\\')
			_rt_ph=$(printf '%s' "$_rt" | jsonfilter -e '@.phone' 2>/dev/null | tr -cd '+0-9')
			_rt_pr=dhcp
			for _rt_i in /sys/bus/usb/devices/"$_POLL_AM":*; do
				[ -f "$_rt_i/bInterfaceClass" ] || continue
				case "$(cat "$_rt_i/bInterfaceClass")/$(cat "$_rt_i/bInterfaceSubClass")/$(cat "$_rt_i/bInterfaceProtocol")" in
					02/0d/*) _rt_pr=ncm; break ;;
					02/06/*) _rt_pr=ecm; break ;;
					ef/04/01|e0/01/03) _rt_pr=rndis; break ;;
				esac
			done
			case "$_rt_md" in
				4G) _rt_md=LTE ;; 4G+) _rt_md=LTE-A ;; 3G) _rt_md=WCDMA ;; 2G) _rt_md=GSM ;;
			esac
			[ -n "$_rt_bd" ] && _rt_md="${_rt_md:+$_rt_md | }${_rt_ca:-$_rt_bd}"
			_rt_ct=$(printf '%s' "$_tj_js" | jsonfilter -e '@.uptime' 2>/dev/null)
			_rt_cts="-"; _rt_ctsn="-"; _rt_cto="-"
			case "$_rt_ct" in
				''|*[!0-9]*) ;;
				*) _rt_cto="$_rt_ct"
				   _rt_cts=$(printf "%dd, %02d:%02d:%02d" $((_rt_ct / 86400)) $((_rt_ct / 3600 % 24)) $((_rt_ct / 60 % 60)) $((_rt_ct % 60)))
				   _rt_ctsn=$(date "+%Y%m%d%H%M%S" -d "@$(($(date +%s) - _rt_ct))") ;;
			esac
			_rt_rx="-"; _rt_tx="-"
			_rt_l3=$(printf '%s' "$_tj_js" | jsonfilter -e '@.l3_device' 2>/dev/null)
			if [ -n "$_rt_l3" ]; then
				_rt_x=$(ifconfig "$_rt_l3" 2>/dev/null | awk -F[\(\)] '/bytes/ {printf "%s|%s",$2,$4}')
				[ -n "$_rt_x" ] && { _rt_rx="${_rt_x%%|*}"; _rt_tx="${_rt_x##*|}"; }
			fi
			_rt_tmp="$CACHE.r$$"
			printf '{"backend":"router","protocol":"%s","iface_proto":"%s","path":"%s","vidpid":"%s:%s","modem":"%s","operator_name":"%s","registration":"1","mode":"%s","pband":"%s","signal":"%s","rsrp":"%s","rsrq":"%s","sinr":"%s","mtemp":"%s","temps":"%s","phone":"%s","conn_time":"%s","conn_time_sec":"%s","conn_time_since":"%s","rx":"%s","tx":"%s","iface":"%s","ipaddr":"%s","tether":"router","tether_state":"ready","gateway":"%s","netdev":"%s"}\n' \
				"$_rt_pr" "$_rt_pr" "$_POLL_AM" "$(cat "/sys/bus/usb/devices/$_POLL_AM/idVendor" 2>/dev/null)" "$(cat "/sys/bus/usb/devices/$_POLL_AM/idProduct" 2>/dev/null)" \
				"${_rt_ml:-$_tj_nm}" "$(printf '%s' "$_rt_op" | tr -d '"\\')" "$_rt_md" "${_rt_bd:--}" \
				"$(printf '%s' "$_rt" | jsonfilter -e '@.sig' 2>/dev/null)" "$_rt_rsrp" \
				"$(printf '%s' "$_rt" | jsonfilter -e '@.rsrq' 2>/dev/null)" \
				"$(printf '%s' "$_rt" | jsonfilter -e '@.sinr' 2>/dev/null)" \
				"${_rt_tp:+$_rt_tp &deg;C}" "${_rt_tps:--}" "${_rt_ph:--}" "$_rt_cts" "$_rt_cto" "$_rt_ctsn" "$_rt_rx" "$_rt_tx" "$_tj_if" "${_tj_ip:--}" "$_tj_gw" "$_tj_nd" > "$_rt_tmp"
			if jsonfilter -i "$_rt_tmp" -e '@.modem' >/dev/null 2>&1; then
				_publish_snapshot "$_rt_tmp"
				serve_cache 0
				_rt_opc=$(operator_clean "$_rt_op")
				[ -n "$_tj_if" ] && [ -n "$_rt_opc" ] && printf '%s' "$_rt_opc" > "/tmp/5gmodem/op_$_tj_if" 2>/dev/null
				_rt_vp="$(cat "/sys/bus/usb/devices/$_POLL_AM/idVendor" 2>/dev/null):$(cat "/sys/bus/usb/devices/$_POLL_AM/idProduct" 2>/dev/null)"
				if [ -n "$_rt_ml" ] && { [ "$(uci -q get "5gmodem.$_hl_sec.model")" != "$_rt_ml" ] || [ "$(uci -q get "5gmodem.$_hl_sec.model_vp")" != "$_rt_vp" ]; }; then
					uci -q set "5gmodem.$_hl_sec.model=$_rt_ml"
					uci -q set "5gmodem.$_hl_sec.model_vp=$_rt_vp"
					uci -q commit 5gmodem
					rm -f /tmp/5gmodem/listmodems.cache /tmp/5gmodem/listmodems.stamp 2>/dev/null
				fi
			fi
			rm -f "$_rt_tmp"
			exit 0
		fi
	fi
	_os_hint=""
	if [ -n "$_openstick_net" ] && openstick_api_available; then
		_os_hint=',"openstick":true'
	fi
	printf '{"error":"Device not found","onbus":"1","path":"%s","tether":"%s","tether_state":"%s","tether_name":"%s","netdev":"%s","iface":"%s","ipaddr":"%s","gateway":"%s"%s}\n' \
		"$_POLL_AM" "$_tj_os" "$_tj_st" "$_tj_nm" "$_tj_nd" "$_tj_if" "$_tj_ip" "$_tj_gw" "$_os_hint"
	exit 0
fi

if [ -f "/var/run/5gmodem-mm-inhibit/${_POLL_AM}.pause" ]; then
	_age=$(_snapshot_age) && { serve_cache "$_age"; exit 0; }
	[ -s "$CACHE" ] && { serve_cache 9999; exit 0; }
	echo '{}'
	exit 0
fi

if [ "$_hl_kind" = "hilink" ] && [ -z "$_hl_at" ]; then
	_hl_cache="/tmp/5gmodem/hilink_metrics_$_MKEY"
	_hl_ttl="${2:-5}"
	case "$_hl_ttl" in ''|*[!0-9]*) _hl_ttl=5 ;; esac
	_hl_owner=$(_hl_instance) || { echo '{}'; exit 0; }
	_hl_fresh "$_hl_ttl" && exit 0
	# Serialize only collection for this modem. Never unlink the lock on hotplug.
	exec 6>"/tmp/5gmodem/hl_read_$_MKEY.lock"
	_hl_wait=0
	while ! flock -n 6; do
		[ "$_hl_wait" -lt 5 ] || { _hl_fresh 30 || echo '{}'; exit 0; }
		sleep 1
		_hl_wait=$((_hl_wait + 1))
		[ "$(_hl_instance)" = "$_hl_owner" ] || { echo '{}'; exit 0; }
		_hl_fresh "$_hl_ttl" && exit 0
	done
	[ "$(_hl_instance)" = "$_hl_owner" ] || { echo '{}'; exit 0; }
	_hl_fresh "$_hl_ttl" && exit 0
	_hl_out=$("$RES/hilink.sh" json "$_POLL_AM" 6>&- 2>/dev/null) || _hl_out=""
	[ "$(_hl_instance)" = "$_hl_owner" ] || { echo '{}'; exit 0; }
	case "$_hl_out" in
		'{}'|*'"error":'*) _hl_out="" ;;
		'{'*'}') printf '%s' "$_hl_out" | jsonfilter -e '@' >/dev/null 2>&1 || _hl_out="" ;;
		*) _hl_out="" ;;
	esac
	case "$_hl_out" in
		'{'*)
			case "$_hl_out" in
				*'"rx":'*) ;;
				*)
					_hl_if=$(uci -q get "5gmodem.$_hl_sec.network")
					_hl_l3=""
					[ -n "$_hl_if" ] && _hl_l3=$(ifstatus "$_hl_if" 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null)
					_hl_x=""
					[ -n "$_hl_l3" ] && _hl_x=$(ifconfig "$_hl_l3" 2>/dev/null | awk -F[\(\)] '/bytes/ {printf "%s|%s",$2,$4}')
					_hl_ifj=""
					case "$_hl_out" in *'"iface":'*) ;; *) _hl_ifj="\"iface\":\"$_hl_if\"," ;; esac
					[ -n "$_hl_x" ] && _hl_out="{\"rx\":\"${_hl_x%%|*}\",\"tx\":\"${_hl_x##*|}\",$_hl_ifj${_hl_out#\{}"
					;;
			esac
			if [ -n "$_USB_GEN" ]; then
				_snapshot_current || { echo '{}'; exit 0; }
				_hl_out="{\"usb_generation\":\"$_USB_GEN\",${_hl_out#\{}"
			fi
			if printf '%s\n' "$_hl_out" > "$_hl_cache.tmp.$$" && mv "$_hl_cache.tmp.$$" "$_hl_cache"; then
				printf '%s %s\n' "$(uptime_s)" "$_hl_owner" > "$_hl_cache.t.tmp.$$" && mv "$_hl_cache.t.tmp.$$" "$_hl_cache.t"
			fi
			# The snapshot that telemetry, sessionwatch and local screens read
			# (metrics_<key>.json + .stamp) was never written for web-API sticks, so
			# their band, levels, IP and APN never reached tele.json.
			case "$_hl_out" in *'"iface":'*) _hl_sj="$_hl_out" ;;
				*) _hl_sj="{\"iface\":\"$(uci -q get "5gmodem.$_hl_sec.network")\",${_hl_out#\{}" ;;
			esac
			printf '%s\n' "$_hl_sj" > "$CACHE.h$$" && _publish_snapshot "$CACHE.h$$" tagged
			printf '%s\n' "$_hl_out"
			_hl_on=$(printf '%s' "$_hl_out" | jsonfilter -e '@.operator_name' 2>/dev/null)
			_hl_oi=$(uci -q get "5gmodem.$_hl_sec.network")
			[ -n "$_hl_on" ] && [ -n "$_hl_oi" ] && printf '%s' "$_hl_on" > "/tmp/5gmodem/op_$_hl_oi" 2>/dev/null
			_hl_ml=$(printf '%s' "$_hl_out" | jsonfilter -e '@.modem' 2>/dev/null)
			_hl_vp=$(uci -q get "5gmodem.$_hl_sec.vidpid")
			if [ -n "$_hl_ml" ] && [ "$(uci -q get "5gmodem.$_hl_sec.kind")" = hilink ] \
			   && { [ "$(uci -q get "5gmodem.$_hl_sec.model")" != "$_hl_ml" ] || [ "$(uci -q get "5gmodem.$_hl_sec.model_vp")" != "$_hl_vp" ]; }; then
				uci -q set "5gmodem.$_hl_sec.model=$_hl_ml"
				uci -q set "5gmodem.$_hl_sec.model_vp=$_hl_vp"
				uci -q commit 5gmodem
				rm -f /tmp/5gmodem/listmodems.cache /tmp/5gmodem/listmodems.stamp 2>/dev/null
			fi
			;;
		*)
			_hl_fresh 30 || echo "{\"error\":\"Device not found\",\"onbus\":\"$(_active_onbus)\"}"
			;;
	esac
	exit 0
fi

if [ "$1" = "cached" ]; then
	[ -z "$SW_BG" ] && uptime_s > /tmp/5gmodem/page_active 2>/dev/null
	_ttl="${2:-15}"
	case "$_ttl" in ''|*[!0-9]*) _ttl=15 ;; esac
	_age=$(_snapshot_age)
	if [ -n "$_age" ] && [ "$_age" -lt "$_ttl" ]; then
		serve_cache "$_age"
		exit 0
	fi
	if [ -z "$_age" ]; then
		if [ ! -d "$LOCKDIR" ]; then
			( exec 8>&- 9>&-; POLL_MODEM="$POLL_MODEM" "$RES/5gmodem.sh" json ) >/dev/null 2>&1 </dev/null &
		fi
		_w=0
		while [ "$_w" -lt 20 ]; do
			sleep 1; _w=$((_w + 1))
			_a=$(_snapshot_age) && { serve_cache "$_a"; exit 0; }
			[ "$_w" -ge 2 ] && [ ! -d "$LOCKDIR" ] && break
		done
		[ "$_w" -ge 20 ] && { echo '{"error":"busy"}'; exit 0; }
	fi
	if ! _take_lock; then
		_a=$(_snapshot_age) && { serve_cache "$_a"; exit 0; }
		_w=0
		while [ "$_w" -lt 20 ]; do
			sleep 1; _w=$((_w + 1))
			_a=$(_snapshot_age) && { serve_cache "$_a"; exit 0; }
			[ -d "$LOCKDIR" ] || break
		done
		echo '{"error":"busy"}'
		exit 0
	fi
	uptime_s > "$LOCKDIR/stamp" 2>/dev/null
	trap 'rm -rf "$LOCKDIR" 2>/dev/null; _cleanup_tmp' EXIT
else
	if _take_lock; then
		uptime_s > "$LOCKDIR/stamp" 2>/dev/null
		trap 'rm -rf "$LOCKDIR" 2>/dev/null; _cleanup_tmp' EXIT
	else
		_age=$(_snapshot_age)
		[ -n "$_age" ] && [ "$_age" -lt 3 ] && { serve_cache "$_age"; exit 0; }
	fi
fi
_SN_DEVICE_GEN=$(modem_generation "$_POLL_AM")

# Respect the polled modem's setting before discovery or any serial lock.
_hl_noat=$(uci -q get "5gmodem.$_hl_sec.no_at" 2>/dev/null)
# Burst AT polling on the rpmsg data channels can crash the modem.
_BAM_QMI=""
case "$_POLL_AM" in
	*.remoteproc)
		_BAM_QMI=$(bam_qmi_port "$_POLL_AM" "$(uci -q get "5gmodem.$_hl_sec.network")")
		[ -z "$_BAM_QMI" ] || _hl_noat=1 ;;
esac
if [ "$_hl_noat" = 1 ]; then
	DEVICE=""
elif [ -n "$_PINNED" ]; then
	_pin_rec=$("$RES/registry.sh" path "$_POLL_AM" 2>/dev/null)
	DEVICE=$(printf '%s' "$_pin_rec" | jsonfilter -e '@.at_port' 2>/dev/null)
	if [ -n "$DEVICE" ] \
	   && { [ "$(printf '%s' "$_pin_rec" | jsonfilter -e '@.owner' 2>/dev/null)" = "mm" ] \
	        || proto_in proxy "$(uci -q get "network.$(uci -q get "5gmodem.$_hl_sec.network" 2>/dev/null).proto" 2>/dev/null)"; }; then
		. "$RES/quirks.sh" 2>/dev/null
		mm_at_allowed "$_POLL_AM" "$_hl_sec" || DEVICE=""
		[ -n "$MM_AT_PORT" ] && DEVICE="$MM_AT_PORT"
	fi
else
	DEVICE=$($RES/detect.sh)
fi

_LT4220_MM_QMI=""
if [ -n "$_POLL_AM" ]; then
	_LT4220_MM_QMI=$(lt4220_mm_qmi_port "$_POLL_AM" "$(uci -q get "5gmodem.$_hl_sec.network")")
fi
# Keep the active ModemManager QMI session independent of an unresponsive tty.
[ -z "$_LT4220_MM_QMI" ] || DEVICE=""

. "$RES/atlock.sh"
if [ -n "$DEVICE" ] && at_dialer_busy "$DEVICE"; then
	_age=$(_snapshot_age)
	[ -n "$_age" ] && { serve_cache "$_age"; exit 0; }
	echo '{}'
	exit 0
fi
if [ -n "$DEVICE" ] && ! at_lock "$DEVICE" 10; then
	_age=$(_snapshot_age)
	[ -n "$_age" ] && { serve_cache "$_age"; exit 0; }
	echo '{}'
	exit 0
fi

if [ -n "$DEVICE" ] && [ -n "$_POLL_AM" ]; then
	_own_rec=$("$RES/listmodems.sh" 2>/dev/null)
	if [ -n "$(printf '%s' "$_own_rec" | jsonfilter -e "@[@.path=\"$_POLL_AM\"].path" 2>/dev/null)" ]; then
		_own_ttys=$(printf '%s' "$_own_rec" | jsonfilter -e "@[@.path=\"$_POLL_AM\"].tty[*]" 2>/dev/null | tr '\n' ' ')
		case " $_own_ttys " in
			*" $DEVICE "*) : ;;
			*) logger -t 5gmodem "port $DEVICE does not belong to modem $_POLL_AM - skipping the poll"
			   DEVICE="" ;;
		esac
	fi
fi

PORTOK="/tmp/5gmodem/portok_$_MKEY"
_pok=""
if [ -n "$DEVICE" ]; then
	read -r _pok_port _pok_t _pok_gen 2>/dev/null < "$PORTOK"
	case "$_pok_t" in ''|*[!0-9]*) _pok_t="" ;; esac
	if [ "$_pok_gen" = "$_SN_DEVICE_GEN" ] && [ "$_pok_port" = "$DEVICE" ] && [ -n "$_pok_t" ] \
	   && [ "$(( $(uptime_s) - _pok_t ))" -lt 30 ] 2>/dev/null; then
		_pok=1
	fi
fi
if [ -n "$DEVICE" ]; then
	_probe_failure=""
	if [ -z "$_pok" ] && [ "$(uci -q get '5gmodem.@5gmodem[0].auto_port')" = 1 ] &&
	   profile_at_blocked "$_POLL_AM" "$DEVICE"; then
		_probe_failure=blocked
	elif [ -z "$_pok" ] && ! "$RES/atprobe.sh" "$DEVICE"; then
		_probe_failure=silent
	fi
	if [ -n "$_probe_failure" ]; then
		_failed_port=$DEVICE
		DEVICE=""
		at_unlock
		. "$RES/at-rescan.sh"
		rescan_at "$_failed_port" "$_probe_failure"
	fi
fi
lt4220_mbim_port() {
	local node="/sys/bus/usb/devices/$1" ctrl port
	[ "$(cat "$node/idVendor" 2>/dev/null):$(cat "$node/idProduct" 2>/dev/null)" = 03f0:0857 ] || return 1
	[ "$(cat "$node/bConfigurationValue" 2>/dev/null)" = 3 ] || return 1
	ctrl="$node:3.0"
	[ "$(readlink "$ctrl/driver" 2>/dev/null | sed 's|.*/||')" = cdc_mbim ] || return 1
	for port in "$ctrl"/usbmisc/cdc-wdm*; do
		[ -e "$port" ] && [ -c "/dev/${port##*/}" ] || continue
		printf '/dev/%s\n' "${port##*/}"
		return 0
	done
	return 1
}

_LT4220_MBIM=""
_LT4220_QMI=""
if [ -z "$DEVICE" ] && [ -n "$_POLL_AM" ]; then
	_LT4220_MBIM=$(lt4220_mbim_port "$_POLL_AM")
	[ -n "$_LT4220_MBIM" ] || _LT4220_QMI=$(lt4220_qmi_port "$_POLL_AM" "$(uci -q get "5gmodem.$_hl_sec.network")")
fi
if [ -z "$DEVICE$_LT4220_QMI$_LT4220_MM_QMI$_BAM_QMI" ]; then
	_amp0_if=$(uci -q get "5gmodem.$_hl_sec.network")
	if [ -z "$_LT4220_MBIM" ] && [ "$(uci -q get "network.$_amp0_if.proto" 2>/dev/null)" != modemmanager ] \
	   && ! { [ "$_hl_noat" = "1" ] && [ "$(_active_onbus)" = 1 ]; } \
	   && ! mm_owns_path "$_POLL_AM"; then
		_resolve_missing_path
		_age=$(_snapshot_age)
		[ -n "$_age" ] && [ "$_age" -lt 30 ] && { serve_cache "$_age"; exit 0; }
		if [ "$(_active_onbus)" = 1 ] && [ -n "$_POLL_AM" ] \
		   && [ -n "$("$RES/listmodems.sh" 2>/dev/null | jsonfilter -e "@[@.path=\"$_POLL_AM\"].tty[0]" 2>/dev/null)" ]; then
			[ -n "$_age" ] && { serve_cache "$_age"; exit 0; }
			echo '{"error":"Device not found","onbus":"1","hasports":"1"}'
			exit 0
		fi
		echo "{\"error\":\"Device not found\",\"onbus\":\"$(_active_onbus)\"}"
		exit 0
	fi
fi

_st_ident_cmd() {
	case " $* " in *" -D "*) return 0 ;; esac
	case " $* " in *" at "*) : ;; *) return 0 ;; esac
	eval "_stq=\${$#}"
	case "$_stq" in *";"*|*"@"*) return 0 ;; esac
	case "$_stq" in
		*[Gg][Mm][IiMmRr]*|*[Gg][Ss][Nn]*|*[Ii][Mm][Ii]*|*[Cc][Ii][Dd]*|*[Gg][Tt][Pp][Kk][Gg]*) : ;;
		*) return 0 ;;
	esac
	_stn_c=$(printf '%s' "$_stq" | tr 'a-z' 'A-Z' | sed 's/^AT//; s/^[+#]//; s/[? ]*$//')
	case "$_stn_c" in
		CGMI|GMI|CGMM|GMM|CGMR|GMR|CGSN|GSN|CIMI|CCID|ICCID|QCCID|GTPKGVER)
			printf '%s' "$_stn_c" ;;
	esac
}

_st_static_key() {
	[ -n "$STATIC_CACHE" ] || return 0
	_stn_k=$(_st_ident_cmd "$@")
	[ -n "$_stn_k" ] && printf '%s' "${STATIC_CACHE}_cmd_$_stn_k"
}

_st_drop_ok() { tr -s '\r\n' '\n\n' | grep -vE '^[[:space:]]*OK[[:space:]]*$'; }
_st_static_ok() {
	[ -s "$1" ] || return 1
	grep -q "ERROR" "$1" && return 1
	tr -d '\r' < "$1" | grep -qvE '^AT|^OK$|^$' || return 1
	case "$_stc" in
		*_cmd_CGSN|*_cmd_GSN|*_cmd_CIMI|*_cmd_CCID|*_cmd_ICCID|*_cmd_QCCID)
			grep -qE '[0-9]{14}' "$1" || return 1 ;;
	esac
	return 0
}
_st_n=0
if (sleep 0.0) 2>/dev/null; then _sts=0.05; else _sts=1; fi
sms_tool() {
	[ -n "$DEVICE" ] || return 0
	_sti=$(_st_ident_cmd "$@")
	for _stq in "$@"; do :; done
	_stc=""
	[ -n "$STATIC_CACHE" ] && [ -n "$_sti" ] && _stc="${STATIC_CACHE}_cmd_$_sti"
	if [ -n "$_stc" ] && [ -s "$_stc" ]; then
		case "$_sti" in CGMM|GMM|CGMI|GMI)
			at_text_file "$_stc" || rm -f "$_stc" ;;
		esac
	fi
	if [ -n "$_stc" ] && [ -s "$_stc" ]; then
		_st_drop_ok < "$_stc"
		return 0
	fi
	_st_n=$((_st_n + 1)); _stf="/tmp/5gmodem/st.$$.$_st_n"
	if [ "$_sts" = 1 ]; then
		{
			( sleep 8 </dev/null & _stw=$!; trap 'kill $_stw; exit' TERM; wait $_stw; echo t ) &
			echo $! > "$_stf.s"
			( /usr/bin/sms_tool "$@" > "$_stf" 2>/dev/null </dev/null & _stw=$!
			  trap 'kill $_stw; exit' TERM; wait $_stw; echo d ) &
			echo $! > "$_stf.p"
		} 2>/dev/null 8>&- 9>&- | read -r _str
		kill "$(cat "$_stf.s" 2>/dev/null)" 2>/dev/null
		_stp=$(cat "$_stf.p" 2>/dev/null)
		[ -n "$_stp" ] && kill -0 "$_stp" 2>/dev/null && kill "$_stp" 2>/dev/null
		rm -f "$_stf.s" "$_stf.p"
	else
		/usr/bin/sms_tool "$@" > "$_stf" 2>/dev/null 8>&- 9>&- &
		_stp=$!
		IFS=' ' read -r _stu _ < /proc/uptime; _st0="${_stu%.*}${_stu#*.}"
		_stkd=""
		while kill -0 "$_stp" 2>/dev/null; do
			sleep "$_sts"
			IFS=' ' read -r _stu _ < /proc/uptime; _stw=$(( ${_stu%.*}${_stu#*.} - _st0 ))
			[ "$_stw" -ge 1000 ] && break
			[ -z "$_stkd" ] && [ "$_stw" -ge 800 ] && { kill "$_stp" 2>/dev/null; _stkd=1; }
		done
		kill -0 "$_stp" 2>/dev/null || wait "$_stp" 2>/dev/null
	fi
	_stp=""; _stk=""
	case "$_sti:${_stq:-}" in
		CGMM:*|GMM:*|CGMI:*|GMI:*|*:[Aa][Tt][Ii])
			at_text_file "$_stf" || { rm -f "$_stf"; return 1; } ;;
	esac
	if [ -n "$_stc" ] && _st_static_ok "$_stf"; then
		cp "$_stf" "$_stc.$$" 2>/dev/null && mv "$_stc.$$" "$_stc" 2>/dev/null
	fi
	if [ -n "$_sti" ]; then _st_drop_ok < "$_stf" 2>/dev/null
	else cat "$_stf" 2>/dev/null; fi
	rm -f "$_stf"
}

_MM_OWNS=""
_SN_NOAT=""
if [ "$_hl_noat" = "1" ]; then
	_MM_OWNS=1
	_SN_NOAT=1
	DEVICE=""
else
	_mo_if=$(uci -q get "5gmodem.$_hl_sec.network")
	if [ "$(uci -q get "network.$_mo_if.proto" 2>/dev/null)" != modemmanager ] \
	   && mm_owns_path "$_POLL_AM"; then
		_MM_OWNS=1
		. "$RES/quirks.sh" 2>/dev/null
		if mm_at_allowed "$_POLL_AM" "$_hl_sec"; then
			[ -n "$MM_AT_PORT" ] && DEVICE="$MM_AT_PORT"
		else
			DEVICE=""
		fi
	fi
fi

O=""
if [ -n "$_BAM_QMI" ]; then
	_CPORT_MM=$_BAM_QMI
elif [ -n "$_LT4220_MBIM" ]; then
	_CPORT_MM=$_LT4220_MBIM
	_SN_NOAT=1
elif [ -n "$_LT4220_QMI$_LT4220_MM_QMI" ]; then
	_CPORT_MM="${_LT4220_QMI:-$_LT4220_MM_QMI}"
	_SN_NOAT=1
elif [ -e /usr/bin/sms_tool ]; then
	O=$(sms_tool -D -d $DEVICE at "AT+CPIN?;+CSQ;+COPS=3,0;+COPS?;+COPS=3,2;+COPS?;+CREG=2;+CREG?;+CEREG=2;+CEREG?;+CNUM;+CIMI")
	case "$O" in
		"") : ;;
		*"+CREG:"*|*"+CEREG:"*) : ;;
		*)
			O=$(sms_tool -D -d $DEVICE at "AT+CPIN?;+CSQ")
			O="$O
$(sms_tool -D -d $DEVICE at "AT+COPS=3,0;+COPS?")
$(sms_tool -D -d $DEVICE at "AT+COPS=3,2;+COPS?")
$(sms_tool -D -d $DEVICE at "AT+CREG=2;+CREG?")
$(sms_tool -D -d $DEVICE at "AT+CEREG=2;+CEREG?")
$(sms_tool -D -d $DEVICE at "AT+CNUM")
$(sms_tool -D -d $DEVICE at "AT+CIMI")"
			;;
	esac
	if [ -z "$O" ] && [ -n "$DEVICE" ]; then
		_at_recover "$DEVICE"
		rm -f "$PORTOK" 2>/dev/null
		_wg=$(_snapshot_age) && {
			_failed_port=$DEVICE
			at_unlock
			. "$RES/at-rescan.sh"
			# The current batch belongs to the old port. Use the new one on the next poll.
			rescan_at "$_failed_port" silent
			logger -t 5gmodem "poll of $_failed_port is stuck - serving the previous snapshot (${_wg}s)"
			serve_cache "$_wg"; exit 0
		}
	fi
	case "$O" in
		*"+CSQ:"*) [ ! -f "/tmp/5gmodem/rescan_$_MKEY" ] || rm -f "/tmp/5gmodem/rescan_$_MKEY"
			printf '%s %s %s\n' "$DEVICE" "$(uptime_s)" "$_SN_DEVICE_GEN" > "$PORTOK" 2>/dev/null ;;
	esac
else
	O=$(gcom -d $DEVICE -s $RES/info.gcom 2>/dev/null)
fi

getpath() {
	devname="$(basename $1)"
	case "$devname" in
	'ttyMTK'*)
		P=/sys/kernel/ccci
		;;
	'wwan'*'at'*)
		devpath="$(readlink -f /sys/class/wwan/$devname/device)"
		P=${devpath%/*/*/*}
		;;
	'ttyACM'*)
		devpath="$(readlink -f /sys/class/tty/$devname/device)"
		P=${devpath%/*}
		;;
	'tty'*)
		devpath="$(readlink -f /sys/class/tty/$devname/device)"
		P=${devpath%/*/*}
		;;
	*)
		devpath="$(readlink -f /sys/class/usbmisc/$devname/device/)"
		P=${devpath%/*}
		;;
	esac
}

CONFIG=modemdefine
MODEMZ=0
[ -f /etc/config/$CONFIG ] && MODEMZ=$(uci show $CONFIG 2>/dev/null | grep -o "@modemdefine\[[0-9]*\]\.modem" | wc -l | xargs)
if [ -n "$_LT4220_MBIM$_LT4220_QMI$_LT4220_MM_QMI" ]; then
	SEC=$(uci -q get "5gmodem.$_hl_sec.network")
elif [ "$MODEMZ" -gt 1 ]; then
	SEC=$(uci -q get modemdefine.@general[0].main_network)
elif [ "$MODEMZ" -eq 0 ]; then
	SEC=$(uci -q get "5gmodem.$_hl_sec.network")
	[ -n "$SEC" ] || [ -n "$_PINNED" ] || SEC=$(uci -q get 5gmodem.@5gmodem[0].network)
elif [ "$MODEMZ" -eq 1 ]; then
	SEC=$(uci -q get modemdefine.@modemdefine[0].network)
fi

if [ -z "$SEC" ]; then
	_AMP=$(printf '%s' "${_POLL_AM:-$(uci -q get 5gmodem.@5gmodem[0].active_modem 2>/dev/null)}" | tr -c 'A-Za-z0-9' '_')
	[ -n "$_AMP" ] && SEC=$(uci -q get "5gmodem.m_${_AMP%_}.network" 2>/dev/null)
fi

if [ -z "$SEC" ] && [ -z "$_LT4220_MBIM" ]; then
	getpath $DEVICE
	PORIG=$P
	for DEV in /sys/class/tty/* /sys/class/usbmisc/*; do
		[ -e "$DEV" ] || continue
		getpath "/dev/${DEV##/*/}"
		if [ "x$PORIG" == "x$P" ]; then
			SEC=$(uci show network | grep "/dev/${DEV##/*/}" | cut -f2 -d.)
			[ -n "$SEC" ] && break
		fi
	done
fi

if [ -z "$SEC" ] && [ -z "$_LT4220_MBIM" ]; then
	for PROTO in modemmanager qmi mbim ncm wwan; do
		S=$(uci show network 2>/dev/null | sed -n "s/^network\.\([^.]*\)\.proto='$PROTO'\$/\1/p" | head -1)
		if [ -n "$S" ]; then
			SEC=$S
			break
		fi
	done
fi

CONN_TIME="-"
RX="-"
TX="-"
_SN_RX_BYTES=""
_SN_TX_BYTES=""

SECSTATUS=$(ifstatus "$SEC" 2>/dev/null)
_SECST_FOR="$SEC"
NETUP=""
case "$SECSTATUS" in *'"up": true'*) NETUP=1 ;; esac
if [ -n "$NETUP" ]; then

		CT=$(uci -q -P /var/state/ get network.$SEC.connect_time)
		if [ -z "$CT" ]; then
			CT=$(echo "$SECSTATUS" | awk -F[:,] '/uptime/ {print $2}' | xargs)
		else
			UPTIME=$(uptime_s)
			CT=$((UPTIME-CT))
		fi
		if [ -n "$CT" ]; then

			D=$((CT / 60 / 60 / 24))
			H=$((CT / 60 / 60 % 24))
			M=$((CT / 60 % 60))
			S=$((CT % 60))
			CONN_TIME=$(printf "%dd, %02d:%02d:%02d" $D $H $M $S)
			CONN_TIME_SINCE=$(date "+%Y%m%d%H%M%S" -d "@$(($(date +%s) - CT))")
			
		fi
		
		IFACE=$(echo "$SECSTATUS" | awk -F\" '/l3_device/ {print $4}')
		if [ -n "$IFACE" ]; then
			_RXTX=$(ifconfig "$IFACE" 2>/dev/null | awk -F[\(\)] '/bytes/ {printf "%s|%s",$2,$4}')
			if [ -n "$_RXTX" ]; then
				RX="${_RXTX%%|*}"
				TX="${_RXTX##*|}"
				# Keep exact counters for interval deltas. Formatted MiB/GiB round off small transfers.
				IFS= read -r _SN_RX_BYTES 2>/dev/null < "/sys/class/net/$IFACE/statistics/rx_bytes" || _SN_RX_BYTES=""
				IFS= read -r _SN_TX_BYTES 2>/dev/null < "/sys/class/net/$IFACE/statistics/tx_bytes" || _SN_TX_BYTES=""
			fi
		fi
fi

_nas_port="${_BAM_QMI:-$_LT4220_QMI}"
if [ -n "$_nas_port" ] && [ -n "$NETUP" ] && proto_in uqmi "$(uci -q get "network.$SEC.proto")"; then
	# These NAS queries use their own client, independent of the WDS bearer.
	# Wait for netifd to finish setting it up before opening the channel.
	case "$SECSTATUS" in
		*'"pending": true'*|*'"teardown": true'*) ;;
		*)
			_lt_sample=$(
				if [ -n "$_BAM_QMI" ]; then
					_QMI8916_PORT=$_BAM_QMI
					qmi_channel_free || exit 1
				fi
				exec 9>"/var/lock/5gmodem_qmi_${_nas_port##*/}.lock"
				for _lt_try in 1 2 3; do
					if flock -n 9; then
						uqmi -s -d "$_nas_port" -t 1500 --get-serving-system --get-signal-info
						break
					fi
					sleep 1
				done
			) 2>/dev/null
			_lt_serv=$(printf '%s\n' "$_lt_sample" | sed -n '1p')
			_lt_sig=$(printf '%s\n' "$_lt_sample" | sed -n '2p')
			;;
	esac
fi

CSQ=$(printf '%s\n' "$O" | awk -F, '/^[[:space:]]*\+CSQ:/ {
	sub(/^[[:space:]]*\+CSQ:[[:space:]]*/, "", $1)
	sub(/[[:space:]]+$/, "", $1)
	if ($1 ~ /^[0-9]+$/ && $1 + 0 <= 31) { print $1 + 0; exit }
}')
if [ -n "$CSQ" ]; then
	CSQ_PER=$(($CSQ * 100/31))
else
	CSQ=""
	CSQ_PER=""
fi

COPS=""
COPS_MCC=""
COPS_MNC=""
COPS_FROM_MODEM=0
COPS_NUM=$(echo "$O" | awk -F[\"] '/^\+COPS:\s*.,2/ {print $2}')
if [ -n "$_lt_serv" ]; then
	_lt_mcc=$(jsonfilter -s "$_lt_serv" -e '@.plmn_mcc' 2>/dev/null)
	_lt_mnc=$(jsonfilter -s "$_lt_serv" -e '@.plmn_mnc' 2>/dev/null)
	case "$_lt_mcc:$_lt_mnc" in
		[0-9][0-9][0-9]:[0-9]) COPS_NUM="${_lt_mcc}0$_lt_mnc" ;;
		[0-9][0-9][0-9]:[0-9][0-9]|[0-9][0-9][0-9]:[0-9][0-9][0-9]) COPS_NUM="$_lt_mcc$_lt_mnc" ;;
	esac
fi
if [ -n "$COPS_NUM" ]; then
	COPS_MCC=${COPS_NUM:0:3}
	COPS_MNC=${COPS_NUM:3:3}
fi

TCOPS=$(echo "$O" | awk -F[\"] '/^\+COPS:\s*.,0/ {print $2}')
if [ -n "$TCOPS" ] && [ $(( ${#TCOPS} % 4 )) -eq 0 ] && echo "$TCOPS" | grep -qE '^[0-9A-Fa-f]+$'; then
	DEC=""
	for h in $(echo "$TCOPS" | sed 's/\(....\)/\1 /g'); do
		c=$((0x$h))
		if [ "$c" -lt 128 ]; then
			DEC="$DEC$(printf "\\$(printf '%03o' "$c")")"
		elif [ "$c" -lt 2048 ]; then
			DEC="$DEC$(printf "\\$(printf '%03o' $((192 | (c >> 6))))\\$(printf '%03o' $((128 | (c & 63))))")"
		else
			DEC="$DEC$(printf "\\$(printf '%03o' $((224 | (c >> 12))))\\$(printf '%03o' $((128 | ((c >> 6) & 63))))\\$(printf '%03o' $((128 | (c & 63))))")"
		fi
	done
	[ -n "$DEC" ] && TCOPS="$DEC"
fi
[ "x$TCOPS" != "x" ] && { COPS="$TCOPS"; COPS_FROM_MODEM=1; }

_MCC_K="-"; _MCC_N=""; _MCC_L=""
_mcc_row() {
	[ "$1" = "$_MCC_K" ] && return 0
	_MCC_K="$1"; _MCC_N=""; _MCC_L=""
	case "$1" in ''|*[!0-9]*) return 0 ;; esac
	_mcc_r=$(awk -F';' -v c="$1" '$1 "" == c "" { n = n " " $3; if (!f) { l = $2; f = 1 } }
		END { gsub(/[ \t\r\n]+/, " ", n); sub(/^ /, "", n); sub(/ $/, "", n); printf "%s;%s", l, n }' "$RES/mccmnc.dat" 2>/dev/null)
	_MCC_L="${_mcc_r%%;*}"; _MCC_N="${_mcc_r#*;}"
}

if [ -z "$COPS" ]; then
	if [ -n "$COPS_NUM" ]; then
		_mcc_row "$COPS_NUM"
		COPS="$_MCC_N"
		LOC="$_MCC_L"
	fi
fi
[ -z "$COPS" ] && COPS=$COPS_NUM

PHONE=$(echo "$O" | awk -F'"' '/^\+CNUM:/{for(i=1;i<=NF;i++){if($i ~ /^[+]?[0-9][0-9][0-9][0-9][0-9]+$/){print $i; exit}}}')
case "$PHONE" in
	00[0-9][0-9]00[0-9][0-9]*|+00[0-9][0-9]00[0-9][0-9]*)
		PHONE=$(echo "$PHONE" | awk '{s=$0; p=""; if(substr(s,1,1)=="+"){p="+"; s=substr(s,2)}
			if(length(s)%4 || s !~ /^(00[0-9][0-9])+$/){print $0; exit}
			o=""; for(i=1;i<=length(s);i+=4){c=substr(s,i+2,2); if(c>="30" && c<="39") o=o (c-30); else exit} print p o}')
		;;
esac
if [ -n "$PHONE" ] && [ "${PHONE#+}" = "$PHONE" ]; then
	echo "$O" | grep '^+CNUM:' | grep -q ',145' && PHONE="+$PHONE"
fi

case "$COPS" in
    *\ *) 
        COPS=$(echo "$COPS" | awk '{if(NF==2 && tolower($1)==tolower($2)){print $1}else{print $0}}')
        ;;
esac

isp_num="$COPS_MCC $COPS_MNC"
isp_numws="$COPS_MCC$COPS_MNC"
isp="$isp_numws"

case "$COPS" in
    ''|*[!0-9\ ]*)
        # the space in the pattern is required, see docs/subsystems/polling.md#operator-name
        ;;
    *) 
        isp_rev="$COPS_MNC $COPS_MCC"
        isp_revws="$COPS_MNC$COPS_MCC"
        if [ "$COPS" = "$isp_num" ] || [ "$COPS" = "$isp_numws" ] || \
           [ "$COPS" = "$isp_rev" ] || [ "$COPS" = "$isp_revws" ]; then
            if [ -n "$isp" ]; then
                _mcc_row "$isp"
                COPS="$_MCC_N"
                LOC="$_MCC_L"
            fi
        fi
	;;
esac

SIMID=$(echo "$O" | tr -d '\r' | grep -xE '[0-9]{14,16}' | head -1)

OPCACHE="/tmp/5gmodem/operator_$SIMID"
_opc_v=""
[ -n "$SIMID" ] && [ -f "$OPCACHE" ] && IFS= read -r _opc_v 2>/dev/null < "$OPCACHE"
if [ -n "$COPS" ] && echo "$COPS" | grep -qE '^[0-9 ]+$'; then
	CACHED=""
	if [ -n "$SIMID" ]; then
		CACHED="$_opc_v"
	fi
	if [ -n "$CACHED" ]; then
		COPS="$CACHED"
	elif [ -n "$COPS_NUM" ]; then
		_mcc_row "$COPS_NUM"; NAME="$_MCC_N"
		[ -n "$NAME" ] && COPS="$NAME"
	fi
elif [ "$COPS_FROM_MODEM" = "1" ] && [ -n "$SIMID" ] && [ -n "$COPS" ]; then
	[ "$_opc_v" = "$COPS" ] || printf '%s\n' "$COPS" > "$OPCACHE"
fi

SPNCACHE="/tmp/5gmodem/spn_v2_$SIMID"
SPN=""
if [ -n "$SIMID" ] && [ -s "$SPNCACHE" ]; then
	IFS= read -r SPN 2>/dev/null < "$SPNCACHE"
elif [ -n "$SIMID" ] && [ -f "$SPNCACHE.none" ] && [ -z "$(find "$SPNCACHE.none" -mmin +4 2>/dev/null)" ]; then
	:
elif [ -n "$SIMID" ]; then
	_spn_raw=$(sms_tool -d "$DEVICE" at "AT+CRSM=176,28486,0,0,17" 2>/dev/null | tr -d '\r" ')
	SPNHEX=$(printf '%s\n' "$_spn_raw" \
		| sed -n 's/.*+CRSM:[^,]*,[^,]*,\([0-9A-Fa-f][0-9A-Fa-f]*\).*/\1/p')
	if [ -n "$SPNHEX" ]; then
		SPN=$(sim_spn_decode "$SPNHEX")
		[ -n "$SPN" ] && [ -n "$SIMID" ] && printf '%s\n' "$SPN" > "$SPNCACHE"
	fi
	if [ -z "$SPN" ] && [ -n "$SIMID" ]; then
		case "$_spn_raw" in
			*+CRSM:*|*ERROR*) : > "$SPNCACHE.none" 2>/dev/null ;;
		esac
	fi
fi
SPN_NAME=""
if [ -n "$SPN" ] && ! echo "$SPN" | grep -qE '^[0-9 ]*$'; then
	MCCNAME=""
	[ -n "$COPS_NUM" ] && { _mcc_row "$COPS_NUM"; MCCNAME="$_MCC_N"; }
	if [ -n "$MCCNAME" ] && [ "$(echo "$SPN" | tr 'A-Z' 'a-z')" = "$(echo "$MCCNAME" | tr 'A-Z' 'a-z')" ]; then
		SPN_NAME="$MCCNAME"
	else
		SPN_NAME="$SPN"
	fi
fi

LOCATIONFILE=/tmp/5gmodem/location
if [ -e "$LOCATIONFILE" ]; then
	LOC=""; IFS= read -r LOC 2>/dev/null < "$LOCATIONFILE"
	if [ -n "$LOC" ]; then
		_loc_prev="$LOC"
		if [ "$LOC" = "-" ]; then
			rm -f "$LOCATIONFILE"
			_loc_prev=""
		fi
		_mcc_row "$COPS_NUM"; LOC="$_MCC_L"
		if [ -n "$LOC" ] && [ "$LOC" != "$_loc_prev" ]; then
			echo "$LOC" > /tmp/5gmodem/location
		fi
	fi
else
	case "$COPS_MCC$COPS_MNC" in
		*[!0-9]* | '')
			;;
		*)
			if [ -n "$LOC" ]; then
				_mcc_row "$COPS_MCC$COPS_MNC"; LOC="$_MCC_L"
				echo "$LOC" > /tmp/5gmodem/location
			else
				echo "-" > /tmp/5gmodem/location
			fi
			;;
	esac
fi

SIM_STATE=""
_cpin_ready=""
T=$(echo "$O" | awk -F[,\ ] '/^\+CPIN:/ {print $0;exit}' | xargs)
if [ -n "$T" ]; then
	case "$T" in
		"+CPIN: READY"|*PIN2*|*PUK2*) _cpin_ready=ready ;;
		"+CPIN: SIM PIN") SIM_STATE="SIM PIN required" ;;
		"+CPIN: SIM PUK") SIM_STATE="SIM PUK required" ;;
		"+CPIN: NOT INSERTED"|"+CPIN: SIM ABSENT"|"+CPIN: SIM_ABSENT") SIM_STATE="SIM not inserted" ;;
		*EMPTY_EUICC*) SIM_STATE="eSIM has no profile";;
		*) SIM_STATE=$(echo "$T" | cut -f2 -d: | xargs);;
	esac
fi

T=$(echo "$O" | awk -F[,\ ] '/^\+CME ERROR:/ {print $0;exit}')
if [ -n "$T" ]; then
	CME_CODE=$(printf '%s' "$T" | sed -n 's/^+CME ERROR:[[:space:]]*\([0-9][0-9]*\).*/\1/p')
	case "$CME_CODE" in
		10) SIM_STATE="SIM not inserted";;
		11) SIM_STATE="SIM PIN required";;
		12) SIM_STATE="SIM PUK required";;
		13) SIM_STATE="SIM failure";;
		14) SIM_STATE="SIM busy";;
		15) SIM_STATE="SIM wrong";;
		17) SIM_STATE="SIM PIN2 required";;
		18) SIM_STATE="SIM PUK2 required";;
		"") SIM_STATE=$(echo "$T" | cut -f2 -d: | xargs);;
	esac
fi

eval $(echo "$O" | busybox awk -F[,] '/^\+CREG:[[:space:]]*[0-9][[:space:]]*,[[:space:]]*[0-9][0-9]?[[:space:]]*(,|$)/ {gsub(/[[:space:]"]+/,"");printf "T=\"%d\";LAC_HEX=\"%X\";CID_HEX=\"%X\";LAC_DEC=\"%d\";CID_DEC=\"%d\";MODE_NUM=\"%d\"", $2, "0x"$3, "0x"$4, "0x"$3, "0x"$4, $5; exit}')
case "$T" in
	0*) REG="0";;
	1*) REG="1";;
	2*) REG="2";;
	3*) REG="3";;
	5*) REG="5";;
	6*) REG="6";;
	7*) REG="7";;
	*) REG="";;
esac

REG_CS="$REG"
case "$REG" in
	0|2|3|4|6|7|'')
	CEREG_STAT=$(echo "$O" | busybox awk -F[,] '/^\+CEREG:[[:space:]]*[0-9][[:space:]]*,[[:space:]]*[0-9][0-9]?[[:space:]]*(,|$)/{gsub(/[[:space:]"]+/,"");print $2;exit}')
	case "$CEREG_STAT" in
		1) REG="1";;
		5) REG="5";;
	esac
	;;
esac

[ -n "$REG" ] || REG="$SIM_STATE"
if [ -n "$_lt_serv" ]; then
	case "$(jsonfilter -s "$_lt_serv" -e '@.registration' 2>/dev/null):$(jsonfilter -s "$_lt_serv" -e '@.roaming' 2>/dev/null)" in
		registered:true) REG=5 ;;
		registered:*) REG=1 ;;
		searching:*) REG=2 ;;
		registration_denied:*) REG=3 ;;
		not_registered:*) REG=0 ;;
	esac
	case "$(jsonfilter -s "$_lt_serv" -e '@.radio_interface[0]' 2>/dev/null)" in
		lte) MODE_NUM=7 ;;
		umts) MODE_NUM=2 ;;
	esac
fi

if [ -z "$MODE_NUM" ] || [ "x$MODE_NUM" == "x0" ]; then
	MODE_NUM=$(echo "$O" | awk -F[,] '/^\+COPS: [0-9],2/ {print $4;exit}' | xargs)
fi
if [ -z "$MODE_NUM" ] || [ "x$MODE_NUM" = "x0" ]; then
	_ceact=$(echo "$O" | tr -d '\r' | awk -F, '/^\+CEREG: *[0-9]+, *[15] *,/ {gsub(/[^0-9]/,"",$5); print $5; exit}')
	case "$_ceact" in [0-9]|1[0-9]) MODE_NUM="$_ceact" ;; esac
fi
case "$MODE_NUM" in
	2*) MODE="UMTS";;
	3*) MODE="EDGE";;
	4*) MODE="HSDPA";;
	5*) MODE="HSUPA";;
	6*) MODE="HSPA";;
	7*) MODE="LTE";;
	 *) MODE="-";;
esac

TAC=$(echo "$O" | awk -F[,] '/^\+CEREG:[[:space:]]*[0-9][[:space:]]*,[[:space:]]*[0-9][0-9]?[[:space:]]*(,|$)/ {printf "%s", toupper($3); exit}' | sed 's/[^A-F0-9]//g')
if [ "x$TAC" != "x" ]; then
	TAC_HEX="$TAC"
	TAC_DEC=$(printf %d 0x$TAC 2>/dev/null)
else
	TAC="-"
	TAC_HEX="-"
fi

# A HiLink modem (device=192.168.x.x in old configs) is polled by hilink.sh through kind=hilink above;
# When set, DEVICE is an AT port.
_STKEY=$(tty_usbpath "$DEVICE" 2>/dev/null | tr -d '\n' | tr -c 'A-Za-z0-9' '_')
[ -n "$_STKEY" ] || _STKEY=$(printf '%s' "${_POLL_AM:-$(uci -q get 5gmodem.@5gmodem[0].active_modem 2>/dev/null)}" | tr -c 'A-Za-z0-9' '_')
[ -n "$_STKEY" ] || _STKEY="$(basename "$DEVICE" 2>/dev/null)"
STATIC_CACHE="/tmp/5gmodem/static_$_STKEY${_USB_GEN:+_$_USB_GEN}"
case "$REG" in
	5|7|10)
		_sim_mcc=$(printf '%s' "$SIMID" | cut -c1-3)
		case "$_sim_mcc" in
			''|*[!0-9]*) : ;;
			*)
				if [ -n "$COPS_MCC" ] && [ "$COPS_MCC" = "$_sim_mcc" ]; then
					case "$REG" in
						5)  REG=1 ;;
						7)  REG=6 ;;
						10) REG=9 ;;
					esac
					# once per network, not on every poll: the line used to flood the system log
					_nr_m="/tmp/5gmodem/natroam_$_STKEY"
					if [ "$(cat "$_nr_m" 2>/dev/null)" != "$COPS_NUM" ]; then
						printf '%s' "$COPS_NUM" > "$_nr_m" 2>/dev/null
						logger -t 5gmodem "network $COPS_NUM is in the same country as the SIM ($_sim_mcc) - not showing roaming"
					fi
				fi
				;;
		esac
		;;
esac

_PREV_IMSI=$(cat "${STATIC_CACHE}.imsi" 2>/dev/null)
if [ -n "$SIMID" ] && [ "$_PREV_IMSI" != "$SIMID" ]; then
	rm -f "${STATIC_CACHE}"_* 2>/dev/null
	printf '%s' "$SIMID" > "${STATIC_CACHE}.imsi"
fi
if [ -z "$SIMID" ] && [ -e "${STATIC_CACHE}.imsi" ]; then
	case "$SIM_STATE" in
		*[Nn][Oo][Tt]\ [Ii][Nn][Ss][Ee][Rr][Tt]*)
			rm -f "${STATIC_CACHE}_cmd_CIMI" "${STATIC_CACHE}_cmd_CCID" "${STATIC_CACHE}_cmd_ICCID" \
				"${STATIC_CACHE}_cmd_QCCID" "${STATIC_CACHE}_iccid" "${STATIC_CACHE}_ccid" \
				"${STATIC_CACHE}.imsi" 2>/dev/null ;;
	esac
fi

if [ -n "$SIMID" ]; then
	_apn_sec="$_hl_sec"
	[ -n "$(uci -q get "5gmodem.$_apn_sec" 2>/dev/null)" ] || _apn_sec=""
	if [ -n "$_apn_sec" ] \
	   && [ "$(uci -q get "5gmodem.$_apn_sec.apn_mode")" != "manual" ] \
	   && [ "$(uci -q get "5gmodem.$_apn_sec.apn_imsi")" != "$SIMID" ]; then
		_SIM_IF=$(uci -q get "5gmodem.$_apn_sec.network" 2>/dev/null)
		[ -n "$_SIM_IF" ] || [ "$_POLL_AM" != "$_ACT_AM" ] || _SIM_IF=$(uci -q get 5gmodem.@5gmodem[0].network 2>/dev/null)
		_apn_stamp="/tmp/5gmodem/autoapn_$_apn_sec"
		_apn_wait=1
		[ -f "$_apn_stamp.gaveup" ] && _apn_wait=30
		[ "$(uci -q get "network.$_SIM_IF.proto" 2>/dev/null)" = ccmni ] && _SIM_IF=""
		if [ -n "$_SIM_IF" ] && { [ ! -f "$_apn_stamp" ] || [ -n "$(find "$_apn_stamp" -mmin +$_apn_wait 2>/dev/null)" ]; }; then
			: > "$_apn_stamp"
			logger -t 5gmodem "SIM change (IMSI) on $_SIM_IF - re-selecting the APN"
			rm -f "/tmp/5gmodem/slots_$_POLL_AM" "/tmp/5gmodem/slots_$_POLL_AM.t" 2>/dev/null
			( unset _AT_LOCK_HELD; eval "exec $AT_LOCK_FD>&-" 2>/dev/null
			  /usr/share/5gmodem/modemswitch.sh autoapn "$_SIM_IF" "$SIMID" ) \
				>/dev/null 2>&1 </dev/null &
		fi
	fi
fi
at_static() {
	[ -z "$_LT4220_MBIM$_LT4220_QMI$_LT4220_MM_QMI" ] || return 0
	_cf="${STATIC_CACHE}_$1"
	[ -s "$_cf" ] && { cat "$_cf"; return; }
	_out=$(sms_tool -d "$DEVICE" at "$2" 2>/dev/null)
	printf '%s' "$_out"
	if [ -n "$3" ]; then
		printf '%s' "$_out" | tr -d '\r' | grep -qE "$3" || return 0
	fi
	[ -n "$_out" ] && printf '%s' "$_out" > "$_cf"
	return 0
}

sanitize_string() {
	case "$1" in
		'') printf '%s\n' "-" ;;
		*[[:cntrl:]]*) printf '%s' "$1" | tr -d '\000-\037'; printf '\n' ;;
		*) printf '%s\n' "$1" ;;
	esac
}
sanitize_number() {
	case "$1" in
		'') printf '%s\n' "-" ;;
		*[[:cntrl:]]*) printf '%s' "$1" | tr -d '\000-\037'; printf '\n' ;;
		*) printf '%s\n' "$1" ;;
	esac
}

_sanv() {
	for _sv_n in "$@"; do
		eval "_sv=\$$_sv_n"
		case "$_sv" in
			'') _sv="-" ;;
			*[[:cntrl:]]*) _sv=$(printf '%s' "$_sv" | tr -d '\000-\037') ;;
		esac
		case "$_sv" in
			*\\*|*\"*) _sv=$(printf '%s' "$_sv" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g') ;;
		esac
		eval "_J_$_sv_n=\$_sv"
	done
}

conn_status_line() {
	[ "$CONN_TIME" = "-" ] || return 0
	[ -n "$1" ] || return 0
	logread 2>/dev/null | grep -F "netifd: $1 (" \
		| grep -vE "notify_proto|Command failed|Permission denied" \
		| tail -1 \
		| sed -e 's/.*netifd: '"$1"' ([0-9]*): *//' \
		      -e 's/^[a-zA-Z]*\[[0-9]*\] *//' \
		| tr -d '"\\' | head -c 160
}

_SNAP_PREPARED=""
_snap_prepare() {
	[ -n "$_SNAP_PREPARED" ] && return 0
	_SNAP_PREPARED=1

	_SN_VID=""; _SN_PID=""
	read -r _SN_VID 2>/dev/null < "/sys/bus/usb/devices/$_POLL_AM/idVendor"
	read -r _SN_PID 2>/dev/null < "/sys/bus/usb/devices/$_POLL_AM/idProduct"
	_SN_VIDPID="$_SN_VID:$_SN_PID"
	[ -n "$_SN_VID" ] || [ -z "$_POLL_AM" ] || _SN_VIDPID=$(uci -q get "5gmodem.$_hl_sec.vidpid")

	_SN_IFPROTO=$(uci -q get "network.$SEC.proto")
	_SN_APN=$(uci -q get "network.$SEC.apn")
	case "$_SN_IFPROTO" in
		modemmanager) _SN_PDK="iptype pdptype pdp" ;;
		*) _SN_PDK="pdptype pdp iptype" ;;
	esac
	_SN_PDP=""
	for _SN_K in $_SN_PDK; do
		_SN_PDP=$(uci -q get "network.$SEC.$_SN_K")
		[ -n "$_SN_PDP" ] && break
	done
	[ "$(uci -q get "network.$SEC.allow_roaming")" = "1" ] && _SN_ROAMOK=1 || _SN_ROAMOK=0

	pgrep ModemManager >/dev/null 2>&1 && _SN_MMRUN=1 || _SN_MMRUN=0

	_SN_KIND=$(uci -q get "5gmodem.$_hl_sec.kind")
	[ "$_SN_KIND" = "hilink" ] && _SN_ATDBG=1 || _SN_ATDBG=0
	_SN_ATNAT=0
	[ "$_SN_ATDBG" = 1 ] && usb_web_profile "$(uci -q get "5gmodem.$_hl_sec.vidpid")" && [ "$USB_WEB_API" = at ] && _SN_ATNAT=1

	_SN_MMX=$(uci -q get "5gmodem.$_hl_sec.mm_exclude")
	case "$_SN_MMX" in
		0|1) _SN_MMHID="$_SN_MMX" ;;
		*) [ "$_SN_IFPROTO" = modemmanager ] && _SN_MMHID=0 || _SN_MMHID=1 ;;
	esac

	_SN_USBENUM=0; _SN_USBFLAP=0
	if [ -n "$_POLL_AM" ]; then
		eval "$(dmesg 2>/dev/null | awk -v p="usb $_POLL_AM:" -v now="$(uptime_s)" '
			index($0, p " new ") { n++ }
			index($0, p " USB disconnect") {
				ts = $0; sub(/^\[[ \t]*/, "", ts); sub(/\..*/, "", ts)
				if (ts + 0 > now - 600) f++
			}
			END { printf "_SN_USBENUM=%d; _SN_USBFLAP=%d", n + 0, f + 0 }')"
	fi

	_SN_XMM=0
	if [ -f /lib/netifd/proto/xmm.sh ] \
	   && xmm_switch_ok "$_SN_VIDPID" "$(uci -q get "5gmodem.$_hl_sec.model")"; then
		_SN_XMM=1
	fi
}

emit_snapshot() {
_snap_prepare
_SN_PENDING=false
if [ "$SEC" = "$_SECST_FOR" ]; then
	case "$SECSTATUS" in *'"pending": true'*|*'"pending":true'*) _SN_PENDING=true ;; esac
fi
_SN_CONNST=$(conn_status_line "$SEC")
_SN_ALIAS=$(alias_for_path "$_POLL_AM")
_SN_CPORT="${DEVICE:-$_CPORT_MM}"
[ "$IS_ROAMING" = 1 ] && _SN_ROAM10=1 || _SN_ROAM10=0
COPS=$(operator_clean "$COPS"); HOME_OP=$(operator_clean "$HOME_OP")
_sanv _POLL_AM IPADDR IPADDR6 SEC CONN_TIME CT
_sanv CONN_TIME_SINCE RX TX MODEL _SN_VIDPID TEMP _SN_RX_BYTES _SN_TX_BYTES
_sanv THERM ANTPORTS RXDIV FW PROTO _SN_IFPROTO
_sanv _SN_APN _SN_PDP CSQ CSQ_PER COPS HOME_OP
_sanv HOME_MCC HOME_MNC PHONE COPS_MCC COPS_MNC LOC
_sanv MODE REG REG_CS SSIM NR_IMEI NR_IMSI
_sanv NR_ICCID LAC_DEC LAC_HEX TAC_DEC TAC_HEX T_HEX
_sanv T_DEC CID_DEC CID_HEX PCI EARFCN PBAND
_sanv S1BAND S1PCI S1EARFCN S2BAND S2PCI S2EARFCN
_sanv S3BAND S3PCI S3EARFCN S4BAND S4PCI S4EARFCN
_sanv S1STATE S2STATE S3STATE S4STATE S1RSRP S2RSRP
_sanv S3RSRP S4RSRP S1RSRQ S2RSRQ S3RSRQ S4RSRQ
_sanv S1SINR S2SINR S3SINR S4SINR
_sanv S1RSSI S2RSSI S3RSSI S4RSSI RI
_sanv PMIMO PMOD S1MIMO S1MOD S2MIMO S2MOD
_sanv S3MIMO S3MOD S4MIMO S4MOD BANDWIDTH ENBID ULCC
_sanv PATHLOSS TXPOWER TX_IDLE GPS_RADIO_LIMIT UECAT CQI VOLTE RSCP
_sanv MAXDL MAXUL AMBRDL AMBRUL QCI
_sanv ECIO RSRP RSRQ RSSI SINR _SN_CONNST
case "$REG" in 0|2|3|4) BS_DIST="" ;; esac
_sanv _SN_ALIAS _SN_CPORT BS_DIST TEMPS BATTERY BATTERY_CHG
_SN_SIMWAIT='"sim_state":"unknown","waiting_sim":false'
if [ -r "$RES/simwait.sh" ]; then
	. "$RES/simwait.sh"
	_SN_SIMWAIT=$(simwait_status "$SEC" "$REG" "${_cpin_ready:-$SIM_STATE}")
	_SN_SIMWAIT=${_SN_SIMWAIT#\{}
	_SN_SIMWAIT=${_SN_SIMWAIT%\}}
fi
# no comments inside this heredoc: they would end up in the JSON
cat <<EOF
{
"path":"${_J__POLL_AM}",
"ipaddr":"${_J_IPADDR}",
"ipaddr6":"${_J_IPADDR6}",
"iface":"${_J_SEC}",
"dial_pending":${_SN_PENDING},
"conn_time":"${_J_CONN_TIME}",
"conn_time_sec":"${_J_CT}",
"conn_time_since":"${_J_CONN_TIME_SINCE}",
"conn_status":"${_J__SN_CONNST}",
"rx":"${_J_RX}",
"tx":"${_J_TX}",
"rx_bytes":"${_J__SN_RX_BYTES}",
"tx_bytes":"${_J__SN_TX_BYTES}",
"modem":"${_J_MODEL}",
"alias":"${_J__SN_ALIAS}",
"vidpid":"${_J__SN_VIDPID}",
"mtemp":"${_J_TEMP}",
"temps":"${_J_TEMPS}",
"battery":"${_J_BATTERY}",
"battery_charging":"${_J_BATTERY_CHG}",
"mtherm":"${_J_THERM}",
"antports":"${_J_ANTPORTS}",
"rxdiv":"${_J_RXDIV}",
"firmware":"${_J_FW}",
"cport":"${_J__SN_CPORT}",
"protocol":"${_J_PROTO}",
"iface_proto":"${_J__SN_IFPROTO}",
"usb_enum":"$_SN_USBENUM",
"usb_flaps":"$_SN_USBFLAP",
"mm_running":"$_SN_MMRUN",
"mm_hidden":"$_SN_MMHID",
"xmm_capable":"$_SN_XMM",
"iface_apn":"${_J__SN_APN}",
"iface_pdptype":"${_J__SN_PDP}",
"csq":"${_J_CSQ}",
"signal":"${_J_CSQ_PER}",
"operator_name":"${_J_COPS}",
"home_operator":"${_J_HOME_OP}",
"home_mcc":"${_J_HOME_MCC}",
"home_mnc":"${_J_HOME_MNC}",
"roaming":"$_SN_ROAM10",
"phone":"${_J_PHONE}",
"operator_mcc":"${_J_COPS_MCC}",
"operator_mnc":"${_J_COPS_MNC}",
"location":"${_J_LOC}",
"mode":"${_J_MODE}",
"registration":"${_J_REG}",
$_SN_SIMWAIT,
"registration_cs":"${_J_REG_CS}",
"simslot":"${_J_SSIM}",
"allow_roaming":"$_SN_ROAMOK",
"no_at":"$_SN_NOAT",
"at_unavailable":"${_LT4220_MBIM:+1}",
"imei":"${_J_NR_IMEI}",
"device_generation":"$_SN_DEVICE_GEN",
"imsi":"${_J_NR_IMSI}",
"iccid":"${_J_NR_ICCID}",
"at_debug":"$_SN_ATDBG",
"at_native":"$_SN_ATNAT",
"lac_dec":"${_J_LAC_DEC}",
"lac_hex":"${_J_LAC_HEX}",
"tac_dec":"${_J_TAC_DEC}",
"tac_hex":"${_J_TAC_HEX}",
"tac_h":"${_J_T_HEX}",
"tac_d":"${_J_T_DEC}",
"cid_dec":"${_J_CID_DEC}",
"cid_hex":"${_J_CID_HEX}",
"pci":"${_J_PCI}",
"earfcn":"${_J_EARFCN}",
"pband":"${_J_PBAND}",
"s1band":"${_J_S1BAND}",
"s1pci":"${_J_S1PCI}",
"s1earfcn":"${_J_S1EARFCN}",
"s2band":"${_J_S2BAND}",
"s2pci":"${_J_S2PCI}",
"s2earfcn":"${_J_S2EARFCN}",
"s3band":"${_J_S3BAND}",
"s3pci":"${_J_S3PCI}",
"s3earfcn":"${_J_S3EARFCN}",
"s4band":"${_J_S4BAND}",
"s4pci":"${_J_S4PCI}",
"s4earfcn":"${_J_S4EARFCN}",
"s1state":"${_J_S1STATE}",
"s2state":"${_J_S2STATE}",
"s3state":"${_J_S3STATE}",
"s4state":"${_J_S4STATE}",
"s1rsrp":"${_J_S1RSRP}",
"s2rsrp":"${_J_S2RSRP}",
"s3rsrp":"${_J_S3RSRP}",
"s4rsrp":"${_J_S4RSRP}",
"s1rsrq":"${_J_S1RSRQ}",
"s2rsrq":"${_J_S2RSRQ}",
"s3rsrq":"${_J_S3RSRQ}",
"s4rsrq":"${_J_S4RSRQ}",
"s1sinr":"${_J_S1SINR}",
"s2sinr":"${_J_S2SINR}",
"s3sinr":"${_J_S3SINR}",
"s4sinr":"${_J_S4SINR}",
"s1rssi":"${_J_S1RSSI}",
"s2rssi":"${_J_S2RSSI}",
"s3rssi":"${_J_S3RSSI}",
"s4rssi":"${_J_S4RSSI}",
"pmimo":"${_J_PMIMO}",
"ulcc":"${_J_ULCC}",
"pmod":"${_J_PMOD}",
"s1mimo":"${_J_S1MIMO}",
"s1mod":"${_J_S1MOD}",
"s2mimo":"${_J_S2MIMO}",
"s2mod":"${_J_S2MOD}",
"s3mimo":"${_J_S3MIMO}",
"s3mod":"${_J_S3MOD}",
"s4mimo":"${_J_S4MIMO}",
"s4mod":"${_J_S4MOD}",
"age":"0",
"bandwidth":"${_J_BANDWIDTH}",
"enbid":"${_J_ENBID}",
"pathloss":"${_J_PATHLOSS}",
"bs_distance":"${_J_BS_DIST}",
"txpower":"${_J_TXPOWER}",
"tx_idle":"${_J_TX_IDLE}",
"gps_radio_limit":"${_J_GPS_RADIO_LIMIT}",
"uecat":"${_J_UECAT}",
"maxdl":"${_J_MAXDL}",
"maxul":"${_J_MAXUL}",
"ambrdl":"${_J_AMBRDL}",
"ambrul":"${_J_AMBRUL}",
"qci":"${_J_QCI}",
"cqi":"${_J_CQI}",
"ri":"${_J_RI}",
"volte":"${_J_VOLTE}",
"rscp":"${_J_RSCP}",
"ecio":"${_J_ECIO}",
"rsrp":"${_J_RSRP}",
"rsrq":"${_J_RSRQ}",
"rssi":"${_J_RSSI}",
"sinr":"${_J_SINR}",
"neighbors":[$NEIGHBORS]
}
EOF
}

if { [ ! -s "$CACHE" ] || ! _snapshot_owned; } && [ -n "$REG$CSQ" ] && [ -n "$DEVICE" ]; then
	_PTMP="$CACHE.p$$"
	emit_snapshot > "$_PTMP" 2>/dev/null
	if jsonfilter -i "$_PTMP" -e '@.registration' >/dev/null 2>&1; then
		_publish_snapshot "$_PTMP" partial
	else
		rm -f "$_PTMP"
	fi
	_SNAP_PREPARED=""
fi

_pf_proto=$(uci -q get "network.$SEC.proto")
if { [ "$_pf_proto" = modemmanager ] || [ -n "$_MM_OWNS" ]; } && [ -z "$REG" ] && command -v mmcli >/dev/null 2>&1; then
	_pf_mi=$(/usr/share/5gmodem/modemswitch.sh mmindex "$_POLL_AM" 2>/dev/null)
	if [ -n "$_pf_mi" ]; then
		_pf_k=$(mmcli -m "$_pf_mi" -K 2>/dev/null)
		_pfv() { _v=$(printf '%s\n' "$_pf_k" | grep -F "$1 " | head -1 | sed 's/^[^:]*:[[:space:]]*//'); [ "$_v" = "--" ] && _v=""; printf '%s' "$_v"; }
		case "$(_pfv "modem.3gpp.registration-state")" in
			home) REG=1 ;;
			roaming) REG=5 ;;
		esac
		[ -z "$COPS" ] && COPS=$(_pfv "modem.3gpp.operator-name")
		if [ -z "$DEVICE" ] && [ -z "$_CPORT_MM" ]; then
			_pf_pp=$(_pfv "modem.generic.primary-port")
			[ -n "$_pf_pp" ] && _CPORT_MM="/dev/$_pf_pp"
		fi
		if [ -z "$COPS_NUM" ]; then
			COPS_NUM=$(_pfv "modem.3gpp.operator-code" | tr -dc '0-9')
			if [ -n "$COPS_NUM" ]; then
				COPS_MCC=${COPS_NUM:0:3}
				COPS_MNC=${COPS_NUM:3:3}
			fi
		fi
		case "$COPS" in
			''|*[!0-9\ ]*) : ;;
			*)
				if [ -z "$COPS_NUM" ]; then
					COPS_NUM=$(printf '%s' "$COPS" | awk '
						NF == 2 && length($1) == 3 { print $1 $2; exit }
						NF == 2 && length($2) == 3 { print $2 $1; exit }
						NF == 1 && length($1) >= 5 { print $1; exit }')
					if [ -n "$COPS_NUM" ]; then
						COPS_MCC=${COPS_NUM:0:3}
						COPS_MNC=${COPS_NUM:3:3}
					fi
				fi
				if [ -n "$COPS_NUM" ]; then
					_pf_on=$(awk -F';' '/^'"$COPS_NUM"';/ {print $3; exit}' "$RES/mccmnc.dat" 2>/dev/null | tr -d '\r' | xargs)
					[ -n "$_pf_on" ] && COPS="$_pf_on"
					case "$LOC" in ''|-)
						_pf_lc=$(awk -F';' '/^'"$COPS_NUM"';/ {print $2; exit}' "$RES/mccmnc.dat" 2>/dev/null | tr -d '\r')
						[ -n "$_pf_lc" ] && LOC="$_pf_lc"
						;;
					esac
				fi
				;;
		esac
		_pf_act=$(_pfv "modem.generic.access-technologies.value[1]")
		if [ -z "$MODE_NUM" ] || [ "x$MODE_NUM" = "x0" ]; then
			case "$_pf_act" in
				*5gnr*) MODE_NUM=13 ;;
				*lte*)  MODE_NUM=7 ;;
				*umts*|*hsdpa*|*hsupa*|*hspa*) MODE_NUM=2 ;;
			esac
		fi
		if [ "$MODE" = "-" ] || [ -z "$MODE" ]; then
			case "$MODE_NUM" in
				13) MODE="5G NR" ;;
				7)  MODE="LTE" ;;
				2)  MODE="UMTS" ;;
			esac
		fi
	fi
fi

if [ -n "$_nas_port" ]; then
	RSSI=$(jsonfilter -s "$_lt_sig" -e '@.rssi' 2>/dev/null)
	RSRP=$(jsonfilter -s "$_lt_sig" -e '@.rsrp' 2>/dev/null)
	RSRQ=$(jsonfilter -s "$_lt_sig" -e '@.rsrq' 2>/dev/null)
	SINR=$(jsonfilter -s "$_lt_sig" -e '@.snr' 2>/dev/null)
elif [ -z "$_LT4220_MM_QMI" ] && [ -e /usr/bin/sms_tool ]; then
	REGOK=0
	[ "x$REG" == "x1" ] || [ "x$REG" == "x5" ] || [ "x$REG" == "x6" ] || [ "x$REG" == "x7" ] && REGOK=1
	if [ "$REGOK" = 0 ] && [ -n "$DEVICE" ]; then
		_r5=$(sms_tool -d "$DEVICE" at "AT+C5GREG?" 2>/dev/null | tr -d '\r' \
			| sed -n 's/^+C5GREG: *[0-9]*, *\([0-9]*\).*/\1/p' | head -1)
		case "$_r5" in 1|5) REG="$_r5"; REGOK=1 ;; esac
	fi
	if [ -n "$DEVICE" ]; then
		VIDPID=$(getdevicevendorproduct $DEVICE)
	elif soc_modem_node "$_POLL_AM" >/dev/null; then
		VIDPID="soc/$(soc_modem_vidpid | tr -d :)"
	elif [ -r "/sys/bus/usb/devices/$_POLL_AM/idVendor" ]; then
		VIDPID="usb/$(cat "/sys/bus/usb/devices/$_POLL_AM/idVendor")$(cat "/sys/bus/usb/devices/$_POLL_AM/idProduct")"
	else
		VIDPID=""
	fi
	if [ -z "$_LT4220_MBIM" ] && [ -n "$VIDPID" ]; then
		profile_link "$_POLL_AM" "$_pf_proto"
		profile_metrics "$VIDPID" "$MODEL" "$FW" "$PROFILE_PROTO" "$PROFILE_OWNER"
		if [ "$_metrics_probe" = compal ] && [ -z "$PROFILE_FAMILY" ] && [ -n "$_POLL_AM" ]; then
			. "$RES/iscompal.sh"
			if is_compal "$_POLL_AM" "$("$RES/modemswitch.sh" wdm "$_POLL_AM" 2>/dev/null)" "$DEVICE"; then
				profile_metrics "$VIDPID" "$MODEL" "$FW" "$PROFILE_PROTO" "$PROFILE_OWNER" "" compal
			else
				profile_metrics "$VIDPID" "$MODEL" "$FW" "$PROFILE_PROTO" "$PROFILE_OWNER" "" foxconn
			fi
		fi
		if [ -f "$RES/modem/$_metrics_handler" ]; then
			_SAVED_IFS="$IFS"
			case $(cat /tmp/sysinfo/board_name) in
				"zte,mf289f") . "$RES/modem/usb/19d21485" ;;
				*) . "$RES/modem/$_metrics_handler" ;;
			esac
			IFS="$_SAVED_IFS"
		fi
	fi
fi

for _ok_v in MODEL FW NR_IMEI NR_IMSI NR_ICCID PHONE; do
	strip_ok_var "$_ok_v"
done

_qmi_metric_read() {
	if [ -n "$_LT4220_MM_QMI" ]; then
		lt4220_qmi_read "$_POLL_AM" "$SEC" "$@" proxy
	elif [ -n "$_LT4220_QMI" ]; then
		lt4220_qmi_read "$_POLL_AM" "$SEC" "$@"
	else
		qmicli_p "$@"
	fi
}

_qmi_max_rates() {
	awk '
		/Max RX rate:/ && $NF ~ /^[0-9]+bps$/ { rx = $NF + 0 }
		/Max TX rate:/ && $NF ~ /^[0-9]+bps$/ { tx = $NF + 0 }
		END { if (rx > 0 && tx > 0) printf "%.0f %.0f", rx / 1000000, tx / 1000000 }
	'
}

_qmi_refresh() {
	_qr_k="$1"; _qr_w="$2"
	_qr_p="/tmp/5gmodem/qmi_$_qr_k"
	[ -c "$_qr_w" ] || return 0

	_qr_rf=$(_qmi_metric_read "$_qr_w" --nas-get-rf-band-info 2>/dev/null)
	_qr_bw=$(printf '%s\n' "$_qr_rf" | sed -n "s/.*Bandwidth: *'\([0-9]*\)'.*/\1/p" | head -1)
	[ -z "$_qr_bw" ] && _qr_bw=$(printf '%s\n' "$_qr_rf" | sed -n "s/.*Bandwidth: *'wcdma-\([0-9]*\)'.*/\1/p" | head -1)
	[ -n "$_qr_bw" ] && _qr_bw="$_qr_bw MHz"
	_qr_b3=$(printf '%s\n' "$_qr_rf" | sed -n "s/.*Active Band Class: *'\(wcdma-[a-z0-9-]*\)'.*/\1/p" | head -1)
	_qr_u3=""
	[ -n "$_qr_b3" ] && _qr_u3=$(printf '%s\n' "$_qr_rf" | sed -n "s/.*Active Channel: *'\([0-9]*\)'.*/\1/p" | head -1)
	_qr_txraw=$(_qmi_metric_read "$_qr_w" --nas-get-tx-rx-info=lte 2>/dev/null)
	_qr_tx=$(printf '%s\n' "$_qr_txraw" \
		| awk '/^TX:/{f=1} f && /Power:/ {gsub(/[^0-9.-]/,"",$2); print $2; exit}')
	_qr_ant=$(printf '%s\n' "$_qr_txraw" | awk '
		/^RX Chain/ { if (t == "yes" && r != "") emit(); n = 0 + substr($3, 1, 1); t = ""; r = ""; q = "" }
		/Radio tuned:/ { t = ($0 ~ /yes/) ? "yes" : "" }
		/RSRP:/ { gsub(/[^0-9.-]/, "", $2); r = $2; if (r + 0 > 0) r = -r }
		/ECIO:/ { gsub(/[^0-9.-]/, "", $2); q = $2; if (q + 0 > 0) q = -q }
		function emit() { if (r + 0 > -160 && r + 0 < -20) { out = out (out == "" ? "" : " ") n ":" r ":" q; ok++ } }
		END { if (t == "yes" && r != "") emit(); printf "%s", out }
	')
	_qr_rxd=""
	_qr_an=$(printf '%s' "$_qr_ant" | wc -w)
	_qr_live=$(printf '%s' "$_qr_ant" | tr ' ' '\n' | awk -F: '$2 + 0 > -130' | wc -l)
	case "$_qr_an:$_qr_live" in
		*:2)       _qr_rxd="2rx" ;;
		*:3|*:4)   _qr_rxd="4rx" ;;
		[2-4]:1)   _qr_rxd="noant" ;;
	esac
	[ -n "$_qr_tx" ] && _qr_tx="$_qr_tx dBm"

	_qr_si=$(_qmi_metric_read "$_qr_w" --nas-get-signal-info 2>/dev/null)
	_qr_sig=$(printf '%s\n' "$_qr_si" | awk '
		/^LTE:/ { f=1; next }
		/^[A-Z0-9]+:/ { f=0 }
		f && /RSSI:/ { if (match($0, /-?[0-9.]+/)) rssi = substr($0, RSTART, RLENGTH) }
		f && /RSRQ:/ { if (match($0, /-?[0-9.]+/)) rsrq = substr($0, RSTART, RLENGTH) }
		f && /RSRP:/ { if (match($0, /-?[0-9.]+/)) rsrp = substr($0, RSTART, RLENGTH) }
		f && /SNR:/  { if (match($0, /-?[0-9.]+/)) snr  = substr($0, RSTART, RLENGTH) }
		END { if (rsrp != "" || rssi != "") printf "%s|%s|%s|%s", rssi, rsrq, rsrp, snr }
	')
	_qr_lte=$(printf '%s\n' "$_qr_rf" | awk "
		/Active Band Class: *'eutran-/ { if (match(\$0, /eutran-[0-9]+/)) b = substr(\$0, RSTART + 7, RLENGTH - 7) }
		/Active Channel:/ { if (b != \"\" && c == \"\") { if (match(\$0, /[0-9]+/)) c = substr(\$0, RSTART, RLENGTH) } }
		END { if (b != \"\") printf \"%s|%s\", b, c }
	")
	_qr_cai=$(_qmi_metric_read "$_qr_w" --nas-get-lte-cphy-ca-info 2>/dev/null)
	_qr_ca=$(printf '%s\n' "$_qr_cai" | awk '
		function flushs() {
			if (m == "P" && b != "") out = b "," ch
			else if (m == "S" && b != "" && st == "a") out = out "|" b "," ch
			b = ""; ch = ""; st = ""
		}
		/^Primary Cell Info/  { flushs(); m = "P"; next }
		/^Secondary Cell/     { flushs(); m = "S"; next }
		/RX Channel:/  { if (match($0, /[0-9]+/)) ch = substr($0, RSTART, RLENGTH); next }
		/LTE Band:/    { if (match($0, /eutran-[0-9]+/)) b = substr($0, RSTART + 7, RLENGTH - 7); next }
		/State:/       { if ($0 ~ /\047activated/) st = "a"; next }
		END { flushs(); printf "%s", out }
	')
	_qr_cl=$(_qmi_metric_read "$_qr_w" --nas-get-cell-location-info 2>/dev/null)
	_qr_anchor=$(printf '%s\n' "$_qr_cl" | awk -v distance_only=1 -f "$RES/qmi-lte-cells.awk" -)
	_qr_dist=${_qr_anchor##*|}
	_qr_cell=$(printf '%s\n' "$_qr_cl" | awk '
		/^Intrafrequency LTE Info/ { f=1; next }
		/^[^ \t]/ { f=0 }
		f && /Tracking Area Code:/ { if (match($0, /[0-9]+/)) tac = substr($0, RSTART, RLENGTH) }
		f && /Global Cell ID:/     { if (match($0, /[0-9]+/)) cid = substr($0, RSTART, RLENGTH) }
		END { if (tac != "" || cid != "") printf "%s|%s", tac, cid }
	')
	_qr_3g=$(printf '%s\n' "$_qr_cl" | awk '
		/^UMTS Info/ { f=1; next }
		/^[^ \t]/    { f=0 }
		f && /Location Area Code:/    { if (match($0, /[0-9]+/)) lac = substr($0, RSTART, RLENGTH) }
		f && /Primary Scrambling Code:/ { if (match($0, /[0-9]+/)) psc = substr($0, RSTART, RLENGTH) }
		f && /RSCP:/ { if (match($0, /-?[0-9.]+/)) rscp = substr($0, RSTART, RLENGTH) }
		f && /ECIO:/ { if (match($0, /-?[0-9.]+/)) ecio = substr($0, RSTART, RLENGTH) }
		END { if (rscp != "" || psc != "") printf "%s|%s|%s|%s", rscp, ecio, psc, lac }
	')
	if [ "$PROFILE_MBIM_NAS" = 1 ] && [ -r "$RES/qmi-lte-cells.awk" ]; then
		_qr_nb=$(printf '%s\n' "$_qr_cl" | awk -f "$RES/qmi-lte-cells.awk" "$RES/lte-earfcn.tsv" -)
	else
		_qr_nb=$(printf '%s\n' "$_qr_cl" | awk '
		function emit() {
			if (pci == "") return
			printf "%s{\"band\":\"%s\",\"earfcn\":\"%s\",\"pci\":\"%s\",\"rsrp\":\"%s\",\"rsrq\":\"%s\",\"rssi\":\"%s\",\"serving\":%s}",
				(n++ ? "," : ""), band, earfcn, pci, rsrp, rsrq, rssi,
				((sec == "intra" && pci == serv) ? "1" : "0")
			pci = ""
		}
		/^Intrafrequency LTE Info/ { emit(); sec = "intra"; next }
		/^Interfrequency LTE Info/ { emit(); sec = "inter"; next }
		/^[^ \t]/               { emit(); sec = "" }
		sec == ""               { next }
		/EUTRA Absolute RF Channel Number/ {
			emit()
			if (match($0, /[0-9]+/)) earfcn = substr($0, RSTART, RLENGTH)
			band = ""
			if (match($0, /E-UTRA band [0-9]+/)) band = substr($0, RSTART + 12, RLENGTH - 12)
			next
		}
		/Serving Cell ID/  { if (match($0, /[0-9]+/)) serv = substr($0, RSTART, RLENGTH); next }
		/Physical Cell ID/ {
			emit()
			if (match($0, /[0-9]+/)) pci = substr($0, RSTART, RLENGTH)
			rsrp = ""; rsrq = ""; rssi = ""
			next
		}
		/RSRQ:/ { if (match($0, /-?[0-9.]+/)) rsrq = substr($0, RSTART, RLENGTH); next }
		/RSRP:/ { if (match($0, /-?[0-9.]+/)) rsrp = substr($0, RSTART, RLENGTH); next }
		/RSSI:/ { if (match($0, /-?[0-9.]+/)) rssi = substr($0, RSTART, RLENGTH); next }
		END { emit() }
	')
	fi

	printf '%s' "$_qr_ca" > "$_qr_p.ca.tmp" && mv "$_qr_p.ca.tmp" "$_qr_p.ca"
	printf '%s' "$_qr_nb" > "$_qr_p.nb.tmp" && mv "$_qr_p.nb.tmp" "$_qr_p.nb"
	printf '%s' "$_qr_bw" > "$_qr_p.bw.tmp" && mv "$_qr_p.bw.tmp" "$_qr_p.bw"
	printf '%s' "$_qr_tx" > "$_qr_p.tx.tmp" && mv "$_qr_p.tx.tmp" "$_qr_p.tx"
	printf '%s' "$_qr_ant" > "$_qr_p.ant.tmp" && mv "$_qr_p.ant.tmp" "$_qr_p.ant"
	printf '%s' "$_qr_rxd" > "$_qr_p.rxd.tmp" && mv "$_qr_p.rxd.tmp" "$_qr_p.rxd"
	printf '%s' "$_qr_b3" > "$_qr_p.b3g.tmp" && mv "$_qr_p.b3g.tmp" "$_qr_p.b3g"
	printf '%s' "$_qr_u3" > "$_qr_p.u3g.tmp" && mv "$_qr_p.u3g.tmp" "$_qr_p.u3g"
	printf '%s' "$_qr_3g" > "$_qr_p.c3g.tmp" && mv "$_qr_p.c3g.tmp" "$_qr_p.c3g"
	printf '%s' "$_qr_sig" > "$_qr_p.sig.tmp" && mv "$_qr_p.sig.tmp" "$_qr_p.sig"
	printf '%s' "$_qr_lte" > "$_qr_p.lte.tmp" && mv "$_qr_p.lte.tmp" "$_qr_p.lte"
	printf '%s' "$_qr_cell" > "$_qr_p.cell.tmp" && mv "$_qr_p.cell.tmp" "$_qr_p.cell"
	if [ -n "$_LT4220_QMI$_LT4220_MM_QMI" ]; then
		_qr_temp=$(_qmi_metric_read "$_qr_w" --temperature 2>/dev/null)
		if [ "$_qr_temp" -ge -40 ] 2>/dev/null && [ "$_qr_temp" -le 125 ] 2>/dev/null; then
			printf '%s\n' "$_qr_temp" > "$_qr_p.temp.tmp" && mv "$_qr_p.temp.tmp" "$_qr_p.temp"
		else
			rm -f "$_qr_p.temp"
		fi
		if [ -z "$(find "$_qr_p.rate" -mmin -5 2>/dev/null)" ]; then
			_qr_rate=$(_qmi_metric_read "$_qr_w" --wds-get-channel-rates 2>/dev/null | _qmi_max_rates)
			printf '%s\n' "$_qr_rate" > "$_qr_p.rate.tmp" && mv "$_qr_p.rate.tmp" "$_qr_p.rate"
		fi
	fi
	# Keep the last reading in idle mode only for the same LTE anchor.
	_qr_key="${_qr_cell:-|}|${_qr_anchor%|*}"
	if [ -n "$_qr_dist" ]; then
		printf '%s|%s\n' "$_qr_key" "$_qr_dist" > "$_qr_p.dist.tmp" && mv "$_qr_p.dist.tmp" "$_qr_p.dist"
	elif [ -z "$_qr_cell" ] || [ -z "$_qr_anchor" ] || [ "$(cut -d'|' -f1-4 "$_qr_p.dist" 2>/dev/null)" != "$_qr_key" ]; then
		rm -f "$_qr_p.dist"
	fi
	if [ -z "$(find "$_qr_p.ntz" -mmin -10 2>/dev/null)" ]; then
		_qr_tz=$(_qmi_metric_read "$_qr_w" --nas-get-network-time 2>/dev/null | awk -F"'" '
			/Timezone Offset:/ { tz = $2 }
			END { if (tz ~ /^-?[0-9]+$/) print tz }')
		printf '%s' "$_qr_tz" > "$_qr_p.ntz.tmp" && mv "$_qr_p.ntz.tmp" "$_qr_p.ntz"
	fi
	cut -d. -f1 /proc/uptime > "$_qr_p.t.tmp" && mv "$_qr_p.t.tmp" "$_qr_p.t"
}

_ATCA_TTL=20
_ATCA_NEG=600
_at_ca_supplement() {
	[ -n "$_CA_FROM_PROFILE" ] && return 0
	case "$S1BAND" in ''|-) : ;; *) return 0 ;; esac
	[ -n "$DEVICE" ] && [ -c "$DEVICE" ] || return 0
	[ "$REGOK" = "1" ] || return 0
	case "$MODE" in
		*GSM*|*GPRS*|*EDGE*|*UMTS*|*WCDMA*|*HSPA*|*HSDPA*|*HSUPA*|*2G*|*3G*) return 0 ;;
	esac
	_ac_p="/tmp/5gmodem/atca_$_MKEY"
	_ac_now=$(uptime_s)
	_ac_ts=$(cat "$_ac_p.t" 2>/dev/null)
	case "$_ac_ts" in ''|*[!0-9]*) _ac_ts=0 ;; esac
	if [ "$(( _ac_now - _ac_ts ))" -lt "$_ATCA_TTL" ]; then
		_ac_l=$(cat "$_ac_p" 2>/dev/null)
	else
		_ac_ng=$(cat "$_ac_p.no" 2>/dev/null)
		case "$_ac_ng" in ''|*[!0-9]*) _ac_ng="" ;; esac
		if [ -n "$_ac_ng" ] && [ "$(( _ac_now - _ac_ng ))" -lt "$_ATCA_NEG" ]; then
			return 0
		fi
		_ac_o=$(sms_tool -d "$DEVICE" at "AT^CA_INFO?" 2>/dev/null)
		case "$_ac_o" in
			*"Band is"*)
				_ac_l=$(printf '%s\n' "$_ac_o" | awk '
					/Band is/ {
						if (!match($0, /Band is [A-Za-z0-9_]+/)) next
						t = substr($0, RSTART + 8, RLENGTH - 8)
						bw = ""
						if (match($0, /Band_width is [0-9.]+/)) bw = substr($0, RSTART + 14, RLENGTH - 14)
						printf "%s%s,%s", (n++ ? " " : ""), t, bw
					}
				')
				;;
			*)
				_ac_o=$(sms_tool -d "$DEVICE" at "AT#CAINFOEXT?" 2>/dev/null)
				case "$_ac_o" in
					*BandClass:*) : ;;
					*) printf '%s' "$_ac_now" > "$_ac_p.no" 2>/dev/null; return 0 ;;
				esac
				_ac_l=$(printf '%s\n' "$_ac_o" | awk '
					function eband(c) {
						if (c <= 0) return 0
						if (c <= 599) return 1
						if (c <= 1199) return 2
						if (c <= 1949) return 3
						if (c <= 2399) return 4
						if (c <= 2649) return 5
						if (c <= 2749) return 6
						if (c <= 3449) return 7
						if (c <= 3799) return 8
						if (c <= 4149) return 9
						if (c <= 4749) return 10
						if (c <= 4949) return 11
						if (c >= 5010 && c <= 5179) return 12
						if (c >= 5180 && c <= 5279) return 13
						if (c >= 5280 && c <= 5379) return 14
						if (c >= 5730 && c <= 5849) return 17
						if (c >= 5850 && c <= 5999) return 18
						if (c >= 6000 && c <= 6149) return 19
						if (c >= 6150 && c <= 6449) return 20
						if (c >= 6450 && c <= 6599) return 21
						if (c >= 6600 && c <= 7399) return 22
						if (c >= 7500 && c <= 7699) return 23
						if (c >= 7700 && c <= 8039) return 24
						if (c >= 8040 && c <= 8689) return 25
						if (c >= 8690 && c <= 9039) return 26
						if (c >= 9040 && c <= 9209) return 27
						if (c >= 9210 && c <= 9659) return 28
						if (c >= 9660 && c <= 9769) return 29
						if (c >= 9770 && c <= 9869) return 30
						if (c >= 9870 && c <= 9919) return 31
						if (c >= 9920 && c <= 10359) return 32
						if (c >= 36000 && c <= 36199) return 33
						if (c >= 36200 && c <= 36349) return 34
						if (c >= 36350 && c <= 36949) return 35
						if (c >= 36950 && c <= 37549) return 36
						if (c >= 37550 && c <= 37749) return 37
						if (c >= 37750 && c <= 38249) return 38
						if (c >= 38250 && c <= 38649) return 39
						if (c >= 38650 && c <= 39649) return 40
						if (c >= 39650 && c <= 41589) return 41
						if (c >= 41590 && c <= 43589) return 42
						if (c >= 43590 && c <= 45589) return 43
						if (c >= 45590 && c <= 46589) return 44
						if (c >= 46590 && c <= 46789) return 45
						if (c >= 46790 && c <= 54539) return 46
						if (c >= 54540 && c <= 55239) return 47
						if (c >= 55240 && c <= 56739) return 48
						if (c >= 66436 && c <= 67335) return 66
						if (c >= 67536 && c <= 67835) return 67
						if (c >= 67836 && c <= 68335) return 68
						if (c >= 68586 && c <= 68935) return 71
						return 0
					}
					function ebw(v) {
						if (v == 0) return "1.4"
						if (v == 1) return "3"
						if (v == 2) return "5"
						if (v == 3) return "10"
						if (v == 4) return "15"
						if (v == 5) return "20"
						return ""
					}
					/^#CAINFOEXT:/ { rat = ($0 ~ /LTE/) ? "LTE" : ""; next }
					rat == "LTE" && /BandClass:/ {
						if ($0 ~ /^[ ]*SCC/ && match($0, /STATE:[ ]*[0-9]+/) && substr($0, RSTART + 6, RLENGTH - 6) + 0 != 2) next
						if (!match($0, /BandClass:[ ]*[0-9]+/)) next
						bc = substr($0, RSTART + 10, RLENGTH - 10) + 0
						ch = 0
						if (match($0, /RX_CH:[ ]*[0-9]+/)) ch = substr($0, RSTART + 6, RLENGTH - 6) + 0
						b = eband(ch)
						if (b == 0) b = bc - 119
						if (b <= 0) next
						bw = ""
						if (match($0, /DL_BW:[ ]*[0-9]+/)) bw = ebw(substr($0, RSTART + 6, RLENGTH - 6) + 0)
						printf "%sLTE_B%d,%s", (n++ ? " " : ""), b, bw
					}
				')
				;;
		esac
		[ -n "$_ac_l" ] || { printf '%s' "$_ac_now" > "$_ac_p.no" 2>/dev/null; return 0; }
		rm -f "$_ac_p.no" 2>/dev/null
		printf '%s' "$_ac_l" > "$_ac_p" 2>/dev/null
		printf '%s' "$_ac_now" > "$_ac_p.t" 2>/dev/null
	fi
	[ -n "$_ac_l" ] || return 0
	_ac_i=0
	for _ac_c in $_ac_l; do
		_ac_t="${_ac_c%%,*}"
		_ac_bw="${_ac_c#*,}"
		case "$_ac_bw" in *.0) _ac_bw="${_ac_bw%.0}" ;; esac
		_ac_b=""
		case "$_ac_t" in
			LTE_B[0-9]*)  _ac_b=$(band4g "${_ac_t#LTE_B}") ;;
			NR5G_N[0-9]*) _ac_b=$(band5g "${_ac_t#NR5G_N}") ;;
			NR_N[0-9]*)   _ac_b=$(band5g "${_ac_t#NR_N}") ;;
		esac
		[ -n "$_ac_b" ] || continue
		[ -n "$_ac_bw" ] && _ac_b="$_ac_b @$_ac_bw MHz"
		if [ "$_ac_i" = 0 ]; then
			case "$PBAND" in ''|-) PBAND="$_ac_b" ;; esac
		else
			case "$_ac_i" in
				1) case "$S1BAND" in ''|-) S1BAND="$_ac_b"; S1STATE="activated" ;; esac ;;
				2) case "$S2BAND" in ''|-) S2BAND="$_ac_b"; S2STATE="activated" ;; esac ;;
				3) case "$S3BAND" in ''|-) S3BAND="$_ac_b"; S3STATE="activated" ;; esac ;;
				4) case "$S4BAND" in ''|-) S4BAND="$_ac_b"; S4STATE="activated" ;; esac ;;
			esac
		fi
		_ac_i=$((_ac_i + 1))
	done
	return 0
}

_poll_chan_free() {
	[ -n "$_POLL_AM" ] || return 0
	[ "$_POLL_AM" = "$(_active_path)" ] && return 0
	_pcf_if=$(uci -q get "5gmodem.$_hl_sec.network" 2>/dev/null)
	[ -n "$_pcf_if" ] || return 0
	proto_in direct "$(uci -q get "network.$_pcf_if.proto" 2>/dev/null)" || return 0
	case "$(ubus call "network.interface.$_pcf_if" status 2>/dev/null)" in
		*'"up": true'*|*'"pending": true'*) return 1 ;;
	esac
	_pcf_dev=$(uci -q get "network.$_pcf_if.device" 2>/dev/null)
	[ -n "$_pcf_dev" ] || return 0
	pgrep -f "uqmi .*$_pcf_dev" >/dev/null 2>&1 && return 1
	pgrep -f "umbim .*$_pcf_dev" >/dev/null 2>&1 && return 1
	return 0
}

_QS_TTL=25
_QS_STALE=300
# Optional Basic Connect Extensions fallback. Query only an existing MBIM
# proxy and explicitly match the USB instance. Do not start a second owner.
_mbim_supplement() {
	local wdm node gen file now then ch pci rp rq cid tac rows bn saved dist
	case "$MODE" in LTE*|4G*) ;; *) return ;; esac
	case "$IFPROTO" in modemmanager|mbimp) ;; *) return ;; esac
	[ -n "$_POLL_AM" ] && [ -n "$_MKEY" ] && command -v mbimcli >/dev/null || return
	case ":$RSRP:$RSRQ:$PCI:$EARFCN:" in *:-:*|*::*) ;; *) [ -z "$NEIGHBORS" ] || return ;; esac
	grep -q ' @mbim-proxy$' /proc/net/unix || return
	wdm=$("$RES/modemswitch.sh" wdm "$_POLL_AM")
	case "$wdm" in /dev/cdc-wdm[0-9]*) ;; *) return ;; esac
	[ -c "$wdm" ] || return
	node="/sys/class/usbmisc/${wdm##*/}/device"
	[ "$(basename "$(readlink -f "$node/driver")")" = cdc_mbim ] || return
	[ "$(readlink -f "$node/..")" = "$(readlink -f "/sys/bus/usb/devices/$_POLL_AM")" ] || return
	read -r gen < "$node/../devnum" || return
	file="/tmp/5gmodem/mbim-cell-$_MKEY-$gen"
	now=$(uptime_s)
	then=$(cat "$file.time" 2>/dev/null)
	case "$then" in ''|*[!0-9]*) then=-200 ;; esac
	if [ $((now-then)) -ge 120 ] || { [ -s "$file" ] && [ $((now-then)) -ge 15 ]; }; then
		echo "$now" > "$file.time"
		(
			LC_ALL=C sh /usr/share/5gmodem/mbim-client.sh -p -d "$wdm" --ms-query-base-stations-info > "$file.raw" &
			pid=$!
			for second in 1 2 3 4 5; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
			kill "$pid" 2>/dev/null
			if wait "$pid"; then
				awk -f "$RES/qmi-lte-cells.awk" "$RES/lte-earfcn.tsv" - < "$file.raw" > "$file.new"
				if [ -s "$file.new" ]; then
					{ echo "$now"; cat "$file.new"; } > "$file.ready"
					mv "$file.ready" "$file"
				else
					rm -f "$file"
				fi
			else
				rm -f "$file"
			fi
			rm -f "$file.raw" "$file.new"
		) </dev/null >/dev/null 2>&1 8>&- 9>&- &
	fi
	[ -s "$file" ] || return
	{ read -r saved && rows=$(cat); } < "$file" || return
	case "$saved" in ''|*[!0-9]*) return ;; esac
	[ "$now" -ge "$saved" ] && [ $((now-saved)) -le 20 ] || return
	ch=$(jsonfilter -s "[$rows]" -e '@[0].earfcn') || return
	pci=$(jsonfilter -s "[$rows]" -e '@[0].pci') || return
	cid=$(jsonfilter -s "[$rows]" -e '@[0].id')
	case "$EARFCN" in ''|-|"$ch") ;; *) return ;; esac
	case "$PCI" in ''|-|"$pci") ;; *) return ;; esac
	case "$CID_DEC" in ''|-|0|"$cid") ;; *) [ -z "$cid" ] || return ;; esac
	case "$RSRP" in ''|-) rp=$(jsonfilter -s "[$rows]" -e '@[0].rsrp'); [ -z "$rp" ] || RSRP="$rp" ;; esac
	case "$RSRQ" in ''|-) rq=$(jsonfilter -s "[$rows]" -e '@[0].rsrq'); [ -z "$rq" ] || RSRQ="$rq" ;; esac
	case "$CID_DEC" in ''|-|0) [ -z "$cid" ] || { CID_DEC=$cid; CID_HEX=$(printf '%X' "$cid"); } ;; esac
	case "$TAC" in ''|-) tac=$(jsonfilter -s "[$rows]" -e '@[0].tac'); [ -z "$tac" ] || TAC=$(printf '%X' "$tac") ;; esac
	if [ -z "$BS_DIST" ]; then
		dist=$(jsonfilter -s "[$rows]" -e '@[0].bs_distance' 2>/dev/null)
		case "$dist" in ''|*[!0-9]*) ;; *) BS_DIST=$dist ;; esac
	fi
	EARFCN=$ch
	PCI=$pci
	case "$PBAND" in ''|-) bn=$(earfcn2band "$ch"); [ -z "$bn" ] || PBAND=$(band4g "$bn") ;; esac
	case "$MODE" in LTE|4G|LTE-A) [ -z "$PBAND" ] || MODE="$MODE | $PBAND" ;; esac
	case "$ENBID" in ''|-) [ -z "$cid" ] || [ "$cid" -le 255 ] || ENBID=$((cid / 256)) ;; esac
	case "$NEIGHBORS" in ''|'-'|'[]') NEIGHBORS="$rows" ;; esac
}

_qmi_supplement() {
	local _QMI8916_PORT="$_BAM_QMI"
	command -v qmicli >/dev/null 2>&1 || return 0
	if [ -n "$_LT4220_QMI$_LT4220_MM_QMI" ]; then
		_QS_WDM="${_LT4220_QMI:-$_LT4220_MM_QMI}"
		lt4220_qmi_online "$SEC" "$_QS_WDM" "${_LT4220_MM_QMI:+proxy}" || return 0
		_QS_P="/tmp/5gmodem/qmi_$_MKEY"
		_QS_MT=$(cat "$_QS_P.t" 2>/dev/null)
		case "$_QS_MT" in ''|*[!0-9]*) _QS_MT=0 ;; esac
		_QS_AGE=$(( $(uptime_s) - _QS_MT ))
		[ "$_QS_AGE" -ge 0 ] && [ "$_QS_AGE" -lt "$_QS_STALE" ] && _qmi_fill
		_qmi_kick
		return 0
	fi
	_QS_WDM=""
	if [ -n "$_POLL_AM" ]; then
		[ -n "$_own_rec" ] || _own_rec=$("$RES/listmodems.sh" 2>/dev/null)
		for _qs_w in $(printf '%s' "$_own_rec" | jsonfilter -e "@[@.path=\"$_POLL_AM\"].wdm[*]" 2>/dev/null); do
			case "$_qs_w" in /dev/wwan*at*) continue ;; esac
			_QS_WDM="$_qs_w"; break
		done
	fi
	[ -c "$_QS_WDM" ] || return 0

	qmi_channel_free || return 0
	[ -n "$_BAM_QMI" ] || _poll_chan_free || return 0
	_QS_P="/tmp/5gmodem/qmi_$_MKEY"

	if [ -z "$MAXDL" ]; then
		_QS_IM=$(uci -q get "5gmodem.$_hl_sec.imei" 2>/dev/null | tr -cd '0-9')
		_QS_MR="/tmp/5gmodem/maxrate4_$_QS_IM"
		if [ -n "$_QS_IM" ] && [ -s "$_QS_MR" ]; then
			read -r MAXDL MAXUL < "$_QS_MR"
		elif [ -n "$_QS_IM" ]; then
			case "$MODE" in LTE*|5G*|NR*) _QS_RQ=1 ;; *) _QS_RQ="" ;; esac
			if [ -n "$_QS_RQ" ]; then
				_QS_RT=$(qmicli_p "$_QS_WDM" --wds-get-channel-rates 2>/dev/null | _qmi_max_rates)
				case "$_QS_RT" in
					[0-9]*' '[0-9]*)
						MAXDL="${_QS_RT%% *}"; MAXUL="${_QS_RT##* }"
						printf '%s %s\n' "$MAXDL" "$MAXUL" > "$_QS_MR" 2>/dev/null ;;
				esac
			fi
		fi
	fi

	_QS_MT=$(cat "$_QS_P.t" 2>/dev/null)
	case "$_QS_MT" in ''|*[!0-9]*) _QS_MT=0 ;; esac
	_QS_AGE=$(( $(uptime_s) - _QS_MT ))
	if [ "$_QS_AGE" -ge 0 ] && [ "$_QS_AGE" -lt "$_QS_STALE" ]; then
		_qmi_fill
	fi
	_qmi_kick
}

_qmi_neighbors() {
	[ -s "$_QS_P.nb" ] || return 0
	_qn_nb=$(cat "$_QS_P.nb")
	if [ -z "$NEIGHBORS" ]; then
		NEIGHBORS="$_qn_nb"
	elif [ "$PROFILE_MBIM_NAS" = 1 ]; then
		# The AT profile has no neighbour RSSI. Prefer the richer QMI sample
		# only while its serving cell still matches the current AT reading.
		_qn_serv=$(printf '%s' "$_qn_nb" | tr '}' '\n' \
			| sed -n 's/.*"earfcn":"\([0-9][0-9]*\)".*"pci":"\([0-9][0-9]*\)".*"serving":1.*/\1:\2/p' | head -1)
		[ "$_qn_serv" = "$EARFCN:$PCI" ] && NEIGHBORS="$_qn_nb"
	fi
	return 0
}

_profile_lte_serving() {
	local serving ch pci bn
	serving=$(printf '%s' "$NEIGHBORS" | tr '}' '\n' | sed -n '/"serving":1/p' | head -1)
	ch=$(printf '%s' "$serving" | sed -n 's/.*"earfcn":"\([0-9]*\)".*/\1/p')
	pci=$(printf '%s' "$serving" | sed -n 's/.*"pci":"\([0-9]*\)".*/\1/p')
	[ -n "$ch" ] && [ -n "$pci" ] || return 0
	case "$EARFCN" in ''|-|"$ch") ;; *) return 0 ;; esac
	case "$PCI" in ''|-|"$pci") ;; *) return 0 ;; esac
	EARFCN=$ch
	PCI=$pci
	case "$PBAND" in
		''|-) bn=$(earfcn2band "$ch"); [ -z "$bn" ] || PBAND=$(band4g "$bn") ;;
	esac
	case "$MODE" in LTE|4G|LTE-A) [ -z "$PBAND" ] || MODE="$MODE | $PBAND" ;; esac
	return 0
}

_qmi_distance() {
	local tac cid ch pci meters
	[ -z "$BS_DIST" ] && [ -s "$_QS_P.dist" ] || return 0
	case "$MODE" in LTE*|4G*|*NSA*|*5G*4G*) ;; *) return 0 ;; esac
	IFS='|' read -r tac cid ch pci meters < "$_QS_P.dist" || return 0
	case "$meters" in ''|*[!0-9]*) return 0 ;; esac
	case "$CID_DEC" in ''|-|0|"$cid") ;; *) return 0 ;; esac
	case "$TAC_DEC" in ''|-|"$tac") ;; *) return 0 ;; esac
	case "$EARFCN" in ''|-|"$ch") ;; *) return 0 ;; esac
	case "$PCI" in ''|-|"$pci") ;; *) return 0 ;; esac
	[ "$meters" -gt 0 ] && [ "$meters" -le 100200 ] && BS_DIST=$meters
	return 0
}

_qmi_fill() {
	case "$MODE" in
		UMTS*|WCDMA*|HSDPA*|HSUPA*|HSPA*|3G*) : ;;
		*)
			if [ -s "$_QS_P.b3g" ]; then
				: > "$_QS_P.b3g"; : > "$_QS_P.u3g"; : > "$_QS_P.bw"; : > "$_QS_P.c3g"
				rm -f "$_QS_P.t" 2>/dev/null
			fi ;;
	esac

	_qmi_neighbors
	if [ "$PROFILE_MBIM_NAS" = 1 ]; then
		case "$MODE" in
			LTE*|4G*) _profile_lte_serving ;;
		esac
	fi
	if [ -n "$_LT4220_QMI$_LT4220_MM_QMI" ] && [ -s "$_QS_P.temp" ]; then
		TEMP="$(cat "$_QS_P.temp") &deg;C"
	fi
	if [ -n "$_LT4220_QMI$_LT4220_MM_QMI" ] && [ -z "$MAXDL" ] && [ -s "$_QS_P.rate" ]; then
		read -r MAXDL MAXUL < "$_QS_P.rate"
	fi
	{ [ -z "$ANTPORTS" ] || [ "$_CP_AT_ANT" = 1 ]; } && [ -s "$_QS_P.ant" ] && ANTPORTS=$(cat "$_QS_P.ant")
	{ [ -z "$RXDIV" ] || [ "$_CP_AT_ANT" = 1 ]; } && [ -s "$_QS_P.rxd" ] && RXDIV=$(cat "$_QS_P.rxd")
	if [ -s "$_QS_P.ca" ]; then
		_qs_ca=$(cat "$_QS_P.ca")
		case "$_qs_ca" in
			[0-9]*) : ;;
			*) _qs_ca="" ;;
		esac
		_qs_i=0
		IFS='|'
		for _qs_cc in $_qs_ca; do
			_qs_b="${_qs_cc%%,*}"; _qs_c="${_qs_cc#*,}"
			_qs_eb=$(earfcn2band "$_qs_c")
			[ -n "$_qs_eb" ] && _qs_b="$_qs_eb"
			[ -n "$_qs_b" ] || continue
			if [ "$_qs_i" = 0 ]; then
				case "$PBAND" in ''|-) PBAND="B$_qs_b" ;; esac
				case "$EARFCN" in ''|-|0) EARFCN="$_qs_c" ;; esac
			else
				case "$_qs_i" in
					1) case "$S1BAND" in ''|-) S1BAND="B$_qs_b"; S1EARFCN="$_qs_c" ;; esac ;;
					2) case "$S2BAND" in ''|-) S2BAND="B$_qs_b"; S2EARFCN="$_qs_c" ;; esac ;;
					3) case "$S3BAND" in ''|-) S3BAND="B$_qs_b"; S3EARFCN="$_qs_c" ;; esac ;;
					4) case "$S4BAND" in ''|-) S4BAND="B$_qs_b"; S4EARFCN="$_qs_c" ;; esac ;;
				esac
			fi
			_qs_i=$((_qs_i + 1))
		done
		unset IFS
	fi
	case "$PCI" in ''|-)
		[ -n "$NEIGHBORS" ] && PCI=$(printf '%s' "$NEIGHBORS" \
			| sed -n 's/.*"pci":"\([0-9]*\)"[^}]*"serving":1.*/\1/p' | head -1)
		;;
	esac
	if [ -n "$NEIGHBORS" ]; then
		for _sc_i in 1 2 3 4; do
			eval _sc_pci=\$S${_sc_i}PCI
			eval _sc_ear=\$S${_sc_i}EARFCN
			eval _sc_rsrp=\$S${_sc_i}RSRP
			[ -n "$_sc_pci" ] && [ -n "$_sc_ear" ] || continue
			case "$_sc_rsrp" in ''|-) : ;; *) continue ;; esac
			_sc_rec=$(printf '%s' "$NEIGHBORS" | tr '}' '\n' \
				| grep "\"earfcn\":\"$_sc_ear\"" | grep "\"pci\":\"$_sc_pci\"" | head -1)
			[ -n "$_sc_rec" ] || continue
			_sc_p=$(printf '%s' "$_sc_rec" | sed -n 's/.*"rsrp":"\([^"]*\)".*/\1/p')
			_sc_q=$(printf '%s' "$_sc_rec" | sed -n 's/.*"rsrq":"\([^"]*\)".*/\1/p')
			[ -n "$_sc_p" ] && eval S${_sc_i}RSRP=\$_sc_p
			[ -n "$_sc_q" ] && eval S${_sc_i}RSRQ=\$_sc_q
		done
	fi
	if [ -s "$_QS_P.sig" ]; then
		_QS_S=$(cat "$_QS_P.sig")
		_s_rssi=${_QS_S%%|*}; _s_r=${_QS_S#*|}
		_s_rsrq=${_s_r%%|*};  _s_r=${_s_r#*|}
		_s_rsrp=${_s_r%%|*};  _s_snr=${_s_r##*|}
		case "$RSSI" in ''|-) [ -n "$_s_rssi" ] && RSSI="$_s_rssi" ;; esac
		case "$RSRQ" in ''|-) [ -n "$_s_rsrq" ] && RSRQ="$_s_rsrq" ;; esac
		case "$RSRP" in ''|-) [ -n "$_s_rsrp" ] && RSRP="$_s_rsrp" ;; esac
		case "$SINR" in ''|-) [ -n "$_s_snr" ] && SINR="$_s_snr" ;; esac
		# QMI SINR overrides the AT value on purpose, see docs/subsystems/polling.md#qmi-supplement
		[ -n "$_s_snr" ] && SINR="$_s_snr"
	fi
	if [ -s "$_QS_P.lte" ]; then
		_QS_L=$(cat "$_QS_P.lte")
		_l_band=${_QS_L%%|*}; _l_earfcn=${_QS_L##*|}
		_l_eb=$(earfcn2band "$_l_earfcn")
		[ -n "$_l_eb" ] && _l_band="$_l_eb"
		case "$PBAND" in ''|-)
			[ -n "$_l_band" ] && PBAND=$(band4g "$_l_band")
			;;
		esac
		case "$EARFCN" in ''|-|0) [ -n "$_l_earfcn" ] && EARFCN="$_l_earfcn" ;; esac
		case "$MODE" in
			LTE|LTE-A|4G) [ -n "$PBAND" ] && MODE="$MODE | $PBAND" ;;
		esac
	fi
	if [ -s "$_QS_P.cell" ]; then
		_QS_C=$(cat "$_QS_P.cell")
		_c_tac=${_QS_C%%|*}; _c_cid=${_QS_C##*|}
		case "$TAC_DEC" in ''|-)
			if [ -n "$_c_tac" ]; then
				TAC_DEC="$_c_tac"; TAC_HEX=$(printf '%X' "$_c_tac" 2>/dev/null)
			fi ;;
		esac
		case "$CID_DEC" in ''|-|0)
			if [ -n "$_c_cid" ]; then
				CID_DEC="$_c_cid"; CID_HEX=$(printf '%X' "$_c_cid" 2>/dev/null)
			fi ;;
		esac
	fi
	case "$BANDWIDTH" in ''|-) [ -s "$_QS_P.bw" ] && BANDWIDTH=$(cat "$_QS_P.bw") ;; esac
	case "$TXPOWER"  in ''|-) [ "$TX_IDLE" != 1 ] && [ -s "$_QS_P.tx" ] && TXPOWER=$(cat "$_QS_P.tx") ;; esac
	_qmi_distance
	case "$MODE" in
		UMTS*|WCDMA*|HSDPA*|HSUPA*|HSPA*|3G*)
			_QS_B3C=$(cat "$_QS_P.b3g" 2>/dev/null)
			_QS_U3C=$(cat "$_QS_P.u3g" 2>/dev/null)
			if [ -z "$_QS_B3C" ] && qmi_channel_free; then
				_QS_RF=$(qmicli_p "$_QS_WDM" --nas-get-rf-band-info 2>/dev/null)
				_QS_B3C=$(printf '%s\n' "$_QS_RF" | sed -n "s/.*Active Band Class: *'\(wcdma-[a-z0-9-]*\)'.*/\1/p" | head -1)
				if [ -n "$_QS_B3C" ]; then
					_QS_U3C=$(printf '%s\n' "$_QS_RF" | sed -n "s/.*Active Channel: *'\([0-9]*\)'.*/\1/p" | head -1)
					_QS_BW3=$(printf '%s\n' "$_QS_RF" | sed -n "s/.*Bandwidth: *'wcdma-\([0-9]*\)'.*/\1 MHz/p" | head -1)
					[ -n "$_QS_BW3" ] && BANDWIDTH="$_QS_BW3"
					printf '%s' "$_QS_B3C" > "$_QS_P.b3g" 2>/dev/null
					printf '%s' "$_QS_U3C" > "$_QS_P.u3g" 2>/dev/null
					[ -n "$_QS_BW3" ] && printf '%s' "$_QS_BW3" > "$_QS_P.bw" 2>/dev/null
				fi
			fi
			if [ -n "$_QS_B3C" ]; then
				_QS_B3=$(band3g "$_QS_B3C")
				if [ -n "$_QS_B3" ]; then
					case "$PBAND" in ''|-) PBAND="$_QS_B3" ;; esac
					case "$MODE" in *"|"*) : ;; *) MODE="$MODE | $_QS_B3" ;; esac
				fi
			fi
			case "$EARFCN" in ''|-) [ -n "$_QS_U3C" ] && EARFCN="$_QS_U3C" ;; esac
			_QS_C3=$(cat "$_QS_P.c3g" 2>/dev/null)
			if [ -z "$_QS_C3" ] && [ -n "$_QS_B3C" ]; then
				_QS_C3=$(qmicli_p "$_QS_WDM" --nas-get-cell-location-info 2>/dev/null | awk '
					/^UMTS Info/ { f=1; next }
					/^[^ \t]/    { f=0 }
					f && /Location Area Code:/      { if (match($0, /[0-9]+/)) lac = substr($0, RSTART, RLENGTH) }
					f && /Primary Scrambling Code:/ { if (match($0, /[0-9]+/)) psc = substr($0, RSTART, RLENGTH) }
					f && /RSCP:/ { if (match($0, /-?[0-9.]+/)) rscp = substr($0, RSTART, RLENGTH) }
					f && /ECIO:/ { if (match($0, /-?[0-9.]+/)) ecio = substr($0, RSTART, RLENGTH) }
					END { if (rscp != "" || psc != "") printf "%s|%s|%s|%s", rscp, ecio, psc, lac }
				')
				[ -n "$_QS_C3" ] && printf '%s' "$_QS_C3" > "$_QS_P.c3g" 2>/dev/null
			fi
			if [ -n "$_QS_C3" ]; then
				_c3_rscp=${_QS_C3%%|*}; _c3_r=${_QS_C3#*|}
				_c3_ecio=${_c3_r%%|*};  _c3_r=${_c3_r#*|}
				_c3_psc=${_c3_r%%|*};   _c3_lac=${_c3_r##*|}
				case "$RSCP" in ''|-) [ -n "$_c3_rscp" ] && RSCP="$_c3_rscp" ;; esac
				case "$ECIO" in ''|-) [ -n "$_c3_ecio" ] && ECIO="$_c3_ecio" ;; esac
				case "$PCI"  in ''|-) [ -n "$_c3_psc" ] && PCI="$_c3_psc" ;; esac
				case "$LAC_DEC" in ''|-)
					if [ -n "$_c3_lac" ]; then
						LAC_DEC="$_c3_lac"
						LAC_HEX=$(printf '%X' "$_c3_lac" 2>/dev/null)
					fi ;;
				esac
				case "$RSSI" in ''|-) [ -n "$_c3_rscp" ] && RSSI="$_c3_rscp" ;; esac
			fi
			;;
	esac

	return 0
}

_qmi_kick() {
	_QS_MT=$(cat "$_QS_P.t" 2>/dev/null)
	case "$_QS_MT" in ''|*[!0-9]*) _QS_MT=0 ;; esac
	_QS_NOW=$(uptime_s)
	[ "$(( _QS_NOW - _QS_MT ))" -lt "$_QS_TTL" ] && return 0

	_QS_LS=$(cat "$_QS_P.q" 2>/dev/null)
	case "$_QS_LS" in ''|*[!0-9]*) _QS_LS=0 ;; esac
	[ "$(( _QS_NOW - _QS_LS ))" -lt 5 ] && return 0
	echo "$_QS_NOW" > "$_QS_P.q"

	( _qmi_refresh "$_MKEY" "$_QS_WDM" >/dev/null 2>&1 </dev/null 8>&- 9>&- & ) >/dev/null 2>&1
	return 0
}

case "$ENBID" in
	''|-)
		case "$MODE" in
			*LTE*|*5G*)
				case "$CID_DEC" in
					''|0|*[!0-9]*) ;;
					*) [ "$CID_DEC" -gt 255 ] && ENBID=$((CID_DEC / 256)) ;;
				esac
				;;
		esac
		;;
esac

[ -n "$_LT4220_MBIM" ] || _qmi_supplement
_at_ca_supplement

# second pass: under ModemManager the CID only arrives from _qmi_supplement
case "$ENBID" in
	''|-)
		case "$MODE" in
			*LTE*|*5G*)
				case "$CID_DEC" in
					''|*[!0-9]*) ;;
					*) [ "$CID_DEC" -gt 255 ] && ENBID=$((CID_DEC / 256)) ;;
				esac
				;;
		esac
		;;
esac

if [ "$SEC" = "$_SECST_FOR" ]; then
	IFSTAT="$SECSTATUS"
else
	IFSTAT=$(ifstatus "$SEC" 2>/dev/null)
fi
L3DEV=$(echo "$IFSTAT" | awk -F\" '/l3_device/ {print $4; exit}')
IPADDR=""
IPADDR6=""
if [ -n "$L3DEV" ]; then
	IPADDR=$(ip -4 addr show dev "$L3DEV" 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | grep -v '^127\.' | head -1)
	IPADDR6=$(ip -6 addr show dev "$L3DEV" scope global 2>/dev/null | awk '/inet6 /{print $2}' | cut -d/ -f1 | head -1)
fi
[ -z "$IPADDR" ]  && IPADDR=$(echo "$IFSTAT" | grep -A4 '"ipv4-address"' | sed -n 's/.*"address": *"\([^"]*\)".*/\1/p' | head -1)
[ -z "$IPADDR" ]  && IPADDR=$(ifstatus "${SEC}_4" 2>/dev/null | grep -A4 '"ipv4-address"' | sed -n 's/.*"address": *"\([^"]*\)".*/\1/p' | head -1)
[ -z "$IPADDR6" ] && IPADDR6=$(echo "$IFSTAT" | grep -A4 '"ipv6-address"' | sed -n 's/.*"address": *"\([^"]*\)".*/\1/p' | head -1)
[ -z "$IPADDR6" ] && IPADDR6=$(ifstatus "${SEC}_6" 2>/dev/null | grep -A4 '"ipv6-address"' | sed -n 's/.*"address": *"\([^"]*\)".*/\1/p' | head -1)

if [ "$(uci -q get "5gmodem.$_hl_sec.kind")" = "hilink" ] && [ -n "$DEVICE" ]; then
	_wan=$(sms_tool -d "$DEVICE" at "AT+CGPADDR" 2>/dev/null | tr -d '\r' \
		| sed -n 's/^+CGPADDR: *[0-9]*, *//p' | tr ',' '\n' | tr -d '" ' | grep -E '^[0-9]{1,3}([.][0-9]{1,3}){3}$' | grep -v '^0\.0\.0\.0$' | head -1)
	[ -n "$_wan" ] && IPADDR="$_wan"
fi

IFPROTO=$(uci -q get "network.$SEC.proto")
if [ -n "$IFPROTO" ]; then
	PROTO="$IFPROTO"
elif [ -n "$_POLL_AM" ] && [ -d "/sys/bus/usb/devices/$_POLL_AM" ]; then
	_usb_proto=$(usb_data_proto "$_POLL_AM")
	[ -z "$_usb_proto" ] || PROTO="$_usb_proto"
fi

VISITED_COPS="$COPS"
HOME_MCC=""; HOME_MNC=""; HOME_OP=""
if [ -n "$SIMID" ] && [ "${#SIMID}" -ge 5 ]; then
	HOME_MCC="${SIMID:0:3}"
	_hm3="${SIMID:3:3}"
	_hm2="${SIMID:3:2}"
	_hm_r=$(awk -F';' -v a="${HOME_MCC}${_hm3}" -v b="${HOME_MCC}${_hm2}" '
		$1 "" == a "" && !fa { fa = 1; na = $3 }
		$1 "" == b "" && !fb { fb = 1; nb = $3 }
		END { gsub(/\r/, "", na); gsub(/\r/, "", nb); if (fa) printf "3;%s", na; else printf "2;%s", nb }' "$RES/mccmnc.dat" 2>/dev/null)
	case "$_hm_r" in
		3\;*) HOME_MNC="$_hm3" ;;
		*)    HOME_MNC="$_hm2" ;;
	esac
	HOME_OP="${_hm_r#?;}"
fi
[ -n "$SPN_NAME" ] && HOME_OP="$SPN_NAME"

IS_ROAMING=0
case "$REG" in 5|7|10) IS_ROAMING=1 ;; esac

if [ "$IS_ROAMING" = "1" ]; then
	COPS="$VISITED_COPS"
else
	[ -n "$SPN_NAME" ] && COPS="$SPN_NAME"
	_ob=$(opname_brand "$SIMID") && COPS="$_ob"
	_brand_apn=$(uci -q get "network.$SEC.apn")
	_ob=$(opname_by_apn "$_brand_apn") && COPS="$_ob"
	HOME_OP=""
fi

if { [ "$IFPROTO" = modemmanager ] || [ -n "$_MM_OWNS" ]; } && command -v mmcli >/dev/null 2>&1; then
	_MI="$_pf_mi"
	[ -n "$_MI" ] || _MI=$(/usr/share/5gmodem/modemswitch.sh mmindex "$_POLL_AM" 2>/dev/null)
	if [ -n "$_MI" ]; then
		_MK=$(mmcli -m "$_MI" -K 2>/dev/null)
		_mmv() { _v=$(printf '%s\n' "$_MK" | grep -F "$1 " | head -1 | sed 's/^[^:]*:[[:space:]]*//'); [ "$_v" = "--" ] && _v=""; printf '%s' "$_v"; }
		[ -z "$COPS" ]    && COPS=$(_mmv "modem.3gpp.operator-name")
		[ -z "$CSQ_PER" ] && [ -z "$RSRP" ] && CSQ_PER=$(_mmv "modem.generic.signal-quality.value")
		if [ -z "$REG" ]; then
			case "$(_mmv "modem.3gpp.registration-state")" in
				home)             REG=1 ;;
				searching)        REG=2 ;;
				denied)           REG=3 ;;
				roaming)          REG=5 ;;
				home-sms-only)    REG=6 ;;
				roaming-sms-only) REG=7 ;;
				idle)             REG=0 ;;
			esac
		fi
		case "$REG" in ''|-|0|2|3|4)
			case "$(_mmv "modem.generic.state"):$(_mmv "modem.generic.state-failed-reason"):$(_mmv "modem.generic.unlock-required")" in
				failed:sim-missing:*) REG="SIM not inserted" ;;
				failed:sim-error:*)   REG="SIM failure" ;;
				locked:*:sim-pin)     REG="SIM PIN required" ;;
				locked:*:sim-puk)     REG="SIM PUK required" ;;
			esac
		;; esac
		[ -z "$MODE" ]    && MODE=$(_mmv "modem.generic.access-technologies.value[1]" | tr 'a-z' 'A-Z')
		[ -z "$MODEL" ]   && MODEL=$(uci -q get "5gmodem.$_hl_sec.model")
		[ -z "$MODEL" ]   && MODEL=$(model_alias "$(_mmv "modem.generic.model")")
		[ -z "$IMEI" ]    && IMEI=$(_mmv "modem.3gpp.imei")
		if [ -z "$FW" ]; then
			_fwraw=$(_mmv "modem.generic.revision")
			FW=$(printf '%s' "$_fwraw" | sed 's/\\n/\n/g' | head -1 | xargs)
			_fwtail=$(printf '%s' "$_fwraw" | sed 's/\\n/\n/g' | sed -n '2p' \
				| awk '{print $1}' | grep -xE '[0-9]+' || true)
			[ -n "$_fwtail" ] && FW="$FW.$_fwtail"
		fi
		case "$FW" in ''|--) FW="" ;; esac
		if [ -z "$FW" ] && [ -n "$IMEI" ]; then
			_fwc="/tmp/5gmodem/fw_$IMEI"
			if [ -s "$_fwc" ]; then
				read -r FW < "$_fwc"
			else
				_fw_w=$(/usr/share/5gmodem/modemswitch.sh wdm "$_POLL_AM" 2>/dev/null)
				if [ -c "$_fw_w" ] && _poll_chan_free; then
					FW=$(qmicli_p "$_fw_w" --dms-get-software-version 2>/dev/null \
						| sed -n "s/.*Software version: *'\{0,1\}\([^']*\)'\{0,1\}\$/\1/p" | head -1 | xargs)
					[ -n "$FW" ] && printf '%s\n' "$FW" > "$_fwc"
				fi
			fi
		fi
		if [ -z "$NR_IMSI" ] || [ -z "$NR_ICCID" ]; then
			_mm_simp=$(_mmv "modem.generic.sim")
			if [ -n "$_mm_simp" ]; then
				_mm_simk=$(mmcli -i "${_mm_simp##*/}" -K 2>/dev/null)
				if [ -z "$NR_IMSI" ]; then
					NR_IMSI=$(printf '%s\n' "$_mm_simk" | sed -n 's/^sim\.properties\.imsi *: *//p' | head -1)
					[ "$NR_IMSI" = "--" ] && NR_IMSI=""
				fi
				if [ -z "$NR_ICCID" ]; then
					NR_ICCID=$(printf '%s\n' "$_mm_simk" | sed -n 's/^sim\.properties\.iccid *: *//p' | head -1)
					[ "$NR_ICCID" = "--" ] && NR_ICCID=""
				fi
			fi
		fi
		if [ "$IS_ROAMING" != "1" ]; then
			_ob_mm=$(opname_brand "${SIMID:-$NR_IMSI}") && COPS="$_ob_mm"
			_ob_mm=$(opname_by_apn "$_brand_apn") && COPS="$_ob_mm"
		fi
	fi
fi

# Use only information already read from this SIM. Never replace the visited
# network or use its PLMN to infer a virtual operator.
_brand_id=${SIMID:-$NR_IMSI}
case "$_brand_id" in
	302*|31[0-6]*|40[45]*|505*)
		_brand_spn="$SPN_NAME"
		_brand_gid=""
		if [ -n "$_mm_simk" ]; then
			_brand_gid=$(printf '%s\n' "$_mm_simk" | sed -n 's/^sim\.properties\.gid1 *: *//p')
			[ -n "$_brand_spn" ] || _brand_spn=$(printf '%s\n' "$_mm_simk" | sed -n 's/^sim\.properties\.operator-name *: *//p')
		fi
		_brand_name=$(printf '%s\t%s\t%s\t%s\n' "${_brand_id:0:8}" "$_brand_spn" "$_brand_gid" "$_brand_apn" |
			awk -f "$RES/operator-brand.awk" - "$RES/operator-brands.list" 2>/dev/null)
		if [ -n "$_brand_name" ]; then
			if [ "$IS_ROAMING" = 1 ]; then HOME_OP="$_brand_name"; else COPS="$_brand_name"; fi
		fi ;;
esac

# IFPROTO and the primary MM readings must already be known.
_mbim_supplement
if [ -z "$PHONE" ] && command -v mmcli >/dev/null 2>&1; then
	if [ -z "$_MI" ]; then
		_MK=""
		mm_owns_path "$_POLL_AM" && _MI=$(/usr/share/5gmodem/modemswitch.sh mmindex "$_POLL_AM" 2>/dev/null)
	fi
	if [ -n "$_MI" ]; then
		[ -n "$_MK" ] || _MK=$(mmcli -m "$_MI" -K 2>/dev/null)
		PHONE=$(printf '%s\n' "$_MK" \
			| sed -n 's/^modem\.generic\.own-numbers[^:]*:[[:space:]]*//p' \
			| tr -d ' ' | grep -E '^[+]?[0-9]{5,}$' | head -1)
	fi
fi

# Discard log streams before logging, alias lookup or JSON serialization.
model_text_ok "$MODEL" || MODEL=""
# A late answer to somebody else's command (an SMS storage query, say) read as the model name:
# such a line must not reach the page, the name comes from the modem record instead.
case "$MODEL" in
	AT[+^\$]*|at[+^\$]*|*' AT+'*|+[A-Z][A-Z]*:*|*' +'[A-Z][A-Z]*:*)
		[ -f /tmp/5gmodem/model_echo.logged ] || {
			logger -t 5gmodem "model \"$MODEL\" looks like an AT echo - ignored"
			: > /tmp/5gmodem/model_echo.logged 2>/dev/null
		}
		MODEL="" ;;
esac
if [ -n "$_LT4220_MBIM$_LT4220_QMI$_LT4220_MM_QMI" ]; then
	MODEL="HP lt4220"
elif [ -z "$MODEL" ] && [ -n "$_POLL_AM" ]; then
	[ -n "$_own_rec" ] || _own_rec=$("$RES/listmodems.sh" 2>/dev/null)
	MODEL=$(printf '%s' "$_own_rec" \
		| jsonfilter -e "@[@.path=\"$_POLL_AM\"].model" 2>/dev/null | head -1)
fi

AMP_SEC=""
_amp="$_POLL_AM"
[ -n "$_amp" ] && AMP_SEC="$_hl_sec"
model_text_ok "$MODEL" || MODEL=""
if [ -n "$MODEL" ] && [ -n "$AMP_SEC" ] \
   && ! _model_vendor_ok "$MODEL" "$(uci -q get "5gmodem.$AMP_SEC.vidpid")"; then
	logger -t 5gmodem "model \"$MODEL\" is not from vendor $(uci -q get "5gmodem.$AMP_SEC.vidpid") - not writing it to the profile"
	MODEL=""
fi
[ -z "$MODEL" ] || [ -z "$_POLL_AM" ] || [ -n "$_own_rec" ] || _own_rec=$("$RES/listmodems.sh" 2>/dev/null)
if [ -z "$_LT4220_MBIM" ] && [ -n "$MODEL" ] && [ -n "$_POLL_AM" ] \
   && ! printf '%s' "$_own_rec" \
	| jsonfilter -e "@[@.path=\"$_POLL_AM\"].tty[0]" -e "@[@.path=\"$_POLL_AM\"].wdm[0]" 2>/dev/null \
	| grep -q .; then
	MODEL=""
fi
if [ -n "$MODEL" ] && [ -n "$AMP_SEC" ]; then
	MODEL=$(model_refine "$MODEL" "$(uci -q get "5gmodem.$AMP_SEC.product")")
fi
[ -n "$MODEL" ] && MODEL=$(model_alias "$MODEL" "$VIDPID")
if [ -n "$MODEL" ] && [ -n "$DEVICE" ] \
   && [ "$(tty_usbpath "$DEVICE" 2>/dev/null)" != "$_POLL_AM" ]; then
	logger -t 5gmodem "port $DEVICE does not belong to the polled modem ${_POLL_AM:-?} - model \"$MODEL\" not recorded"
	MODEL=""
fi
if [ -n "$MODEL" ] && [ -n "$AMP_SEC" ] && _model_sane "$MODEL"; then
	[ "$(uci -q get "5gmodem.$AMP_SEC.model")" = "$MODEL" ] \
	&& [ "$(uci -q get "5gmodem.$AMP_SEC.model_vp")" = "$(uci -q get "5gmodem.$AMP_SEC.vidpid")" ] || {
		_mo=$(uci -q get "5gmodem.$AMP_SEC.model")
		[ -n "$_mo" ] && [ "$(uci -q get "5gmodem.$AMP_SEC.product")" = "$_mo" ] \
			&& uci -q set "5gmodem.$AMP_SEC.product=$MODEL"
		uci -q set "5gmodem.$AMP_SEC.model=$MODEL"
		uci -q set "5gmodem.$AMP_SEC.model_vp=$(uci -q get "5gmodem.$AMP_SEC.vidpid")"
		uci -q commit 5gmodem
	}
fi

if [ -z "$NR_IMEI" ] || [ "$NR_IMEI" = "-" ]; then
	NR_IMEI=$(at_static imei "AT+CGSN" '^[0-9]{14,16}$' 2>/dev/null | tr -d '\r' \
		| grep -oE '^[0-9]{14,16}$' | head -1)
fi
case "$NR_IMEI" in
	''|*[!0-9]*) NR_IMEI="" ;;
esac
if [ -z "$NR_IMEI" ] || [ "$NR_IMEI" = "-" ]; then
	case "$IMEI" in
		''|*[!0-9]*) : ;;
		*) NR_IMEI="$IMEI" ;;
	esac
fi

case "$NR_IMSI" in
	''|*[!0-9]*) NR_IMSI="" ;;
esac

if [ -z "$NR_IMSI" ] || [ "$NR_IMSI" = "-" ]; then
	case "$SIMID" in
		''|*[!0-9]*) : ;;
		*) NR_IMSI="$SIMID" ;;
	esac
fi

if [ -z "$NR_ICCID" ] || [ "$NR_ICCID" = "-" ]; then
	NR_ICCID=$(at_static iccid "AT+ICCID" '[0-9]{18,22}' 2>/dev/null | tr -d '\r' \
		| grep -oE '[0-9]{18,22}' | head -1)
	[ -n "$NR_ICCID" ] || NR_ICCID=$(at_static ccid "AT+CCID" '[0-9]{18,22}' 2>/dev/null \
		| tr -d '\r' | grep -oE '[0-9]{18,22}' | head -1)
fi

case "$NR_ICCID" in
	*[Ff]) NR_ICCID=$(printf '%s' "$NR_ICCID" | sed 's/[Ff]*$//') ;;
esac

if [ -z "$SSIM" ] || [ "$SSIM" = "-" ]; then
	_slot_c="/tmp/5gmodem/slot_$_STKEY"
	_slot_age=""
	if [ -s "$_slot_c" ]; then
		_slot_t=$(cat "${_slot_c}.t" 2>/dev/null)
		case "$_slot_t" in
			''|*[!0-9]*) : ;;
			*) _slot_age=$(( $(uptime_s) - _slot_t )) ;;
		esac
	fi
	if [ -n "$_slot_age" ] && [ "$_slot_age" -ge 0 ] && [ "$_slot_age" -lt 60 ]; then
		SSIM=$(cat "$_slot_c" 2>/dev/null)
	elif [ "$_POLL_AM" != "$_ACT_AM" ]; then
		# simslot.sh only knows the active modem, see docs/subsystems/polling.md#identity
		:
	else
		_slot_v=$("$RES/simslot.sh" status 2>/dev/null \
			| jsonfilter -e '@.active' 2>/dev/null)
		case "$_slot_v" in
			''|*[!0-9]*) : ;;
			*) SSIM="$_slot_v"
			   printf '%s' "$_slot_v" > "$_slot_c" 2>/dev/null
			   uptime_s > "${_slot_c}.t" 2>/dev/null ;;
		esac
	fi
fi

_STAMP_PATH=$(tty_usbpath "$DEVICE" 2>/dev/null)
if [ -n "$DEVICE" ] && [ "$_STAMP_PATH" != "$_POLL_AM" ]; then
	logger -t 5gmodem "port $DEVICE belongs to ${_STAMP_PATH:-an unknown device}, not to the polled modem ${_POLL_AM:-?} - IMEI not recorded"
	NR_IMEI=""
fi
if [ -n "$AMP_SEC" ] && [ -n "$NR_IMEI" ] && [ "$(_active_path)" = "$_POLL_AM" ]; then
	case "$NR_IMEI" in
		*[!0-9]*|'') : ;;
		*)
			_foreign=""
			for _fs in $(uci show 5gmodem 2>/dev/null | sed -n "s/^5gmodem\.\(m_[^.]*\)\.imei='$NR_IMEI'\$/\1/p"); do
				[ "$_fs" = "$AMP_SEC" ] && continue
				_fsp=$(uci -q get "5gmodem.$_fs.path")
				[ -n "$_fsp" ] && [ -e "/sys/bus/usb/devices/$_fsp" ] && { _foreign="$_fsp"; break; }
			done
			if [ -n "$_foreign" ]; then
				logger -t 5gmodem "IMEI $NR_IMEI belongs to present modem $_foreign - not writing it into section $AMP_SEC"
				NR_IMEI=""
			fi
			_old_imei=$(uci -q get "5gmodem.$AMP_SEC.imei")
			_own_if=$(uci -q get "5gmodem.$AMP_SEC.network")
			_stamp_owner=""
			[ -z "$_own_if" ] || _stamp_owner=$(uci -q get "network.$_own_if.modem_imei")
			# Only autosetup may move a profile. Avoid scanning network on every poll.
			if [ "$_old_imei" != "$NR_IMEI" ] || { [ -n "$_own_if" ] && [ -z "$_stamp_owner" ]; }; then
				_other_owner=$(iface_for_imei "$NR_IMEI")
				[ -z "$_other_owner" ] || [ "$_other_owner" = "$_own_if" ] || NR_IMEI=""
			fi
			if [ -z "$NR_IMEI" ]; then
				:
			elif [ -z "$_old_imei" ]; then
				uci -q set "5gmodem.$AMP_SEC.imei=$NR_IMEI"
				uci -q commit 5gmodem
			elif [ "$_old_imei" != "$NR_IMEI" ]; then
				logger -t 5gmodem "modem swap on $(uci -q get 5gmodem.@5gmodem[0].active_modem): IMEI $_old_imei -> $NR_IMEI, settings may belong to the previous modem"
				uci -q set "5gmodem.$AMP_SEC.imei_prev=$_old_imei"
				uci -q set "5gmodem.$AMP_SEC.imei=$NR_IMEI"
				uci -q set "5gmodem.$AMP_SEC.imei_changed=1"
				uci -q commit 5gmodem
			fi
			if [ -n "$NR_IMEI" ] && [ -n "$_own_if" ] && [ -z "$_stamp_owner" ] \
			   && [ "$(uci -q get "network.$_own_if.modem_path")" = "$_POLL_AM" ] \
			   && [ -z "$(uci -q get "network.$_own_if.modem_imei")" ]; then
				note_foreign_uci network "poll: IMEI stamp"
				uci -q set "network.$_own_if.modem_imei=$NR_IMEI"
				uci -q commit network
			fi
			;;
	esac
fi

op_cache_iface() {
	if [ -z "$DEVICE" ]; then
		_oci_p="${_POLL_AM:-$(uci -q get 5gmodem.@5gmodem[0].active_modem)}"
		[ -n "$_oci_p" ] || return 0
		_oci_s=$(secname "$_oci_p")
		uci -q get "5gmodem.$_oci_s.network"
		return
	fi
	_n=$(readlink -f "/sys/class/tty/$(basename "$DEVICE")/device" 2>/dev/null)
	while [ -n "$_n" ] && [ "$_n" != "/" ] && [ ! -f "$_n/idVendor" ]; do _n="${_n%/*}"; done
	[ -f "$_n/idVendor" ] || { printf '%s' "$SEC"; return; }
	_s=$(uci -q show 5gmodem 2>/dev/null \
		| sed -n "s/^5gmodem\.\(m_[^.]*\)\.path='$(basename "$_n")'\$/\1/p" | head -1)
	[ -n "$_s" ] || { printf '%s' "$SEC"; return; }
	uci -q get "5gmodem.$_s.network"
}
_OPNAME="$COPS"
[ "$IS_ROAMING" = "1" ] && [ -n "$HOME_OP" ] && _OPNAME="$HOME_OP"
_OPNAME=$(operator_clean "$_OPNAME")
if [ -n "$SEC" ] && [ -n "$_OPNAME" ] && ! echo "$_OPNAME" | grep -qE '^[0-9 ]*$'; then
	OPIF=$(op_cache_iface)
	[ -n "$OPIF" ] && printf '%s' "$_OPNAME" > "/tmp/5gmodem/op_$OPIF" 2>/dev/null
fi

if [ -z "$CSQ" ] && [ -n "$RSSI" ]; then
	_csq_r=${RSSI%%.*}
	case "$_csq_r" in
		-[0-9]*)
			if [ "$_csq_r" -ge -51 ] 2>/dev/null; then
				CSQ=31
			elif [ "$_csq_r" -ge -113 ] 2>/dev/null; then
				CSQ=$(( (_csq_r + 113) / 2 ))
			else
				CSQ=0
			fi
			[ -z "$CSQ_PER" ] && CSQ_PER=$(( CSQ * 100 / 31 )) ;;
	esac
fi

AMBRDL=""; AMBRUL=""; QCI=""
if [ -n "$DEVICE" ] && [ "$REGOK" = 1 ]; then
	_AM_F="/tmp/5gmodem/ambr_$_MKEY"
	_AM_T=0; _AM_IP=""
	[ -s "$_AM_F" ] && read -r _AM_T _AM_IP AMBRDL AMBRUL QCI < "$_AM_F"
	case "$_AM_T" in ''|*[!0-9]*) _AM_T=0 ;; esac
	if [ "$_AM_IP" != "${IPADDR:--}" ] || [ $(( $(uptime_s) - _AM_T )) -ge 300 ]; then
		AMBRDL=""; AMBRUL=""; QCI=""
		if [ "${_RM520:-0}" = 1 ]; then
			_AM_APN=$(uci -q get "network.$SEC.apn")
			read -r AMBRDL AMBRUL <<-EOF
			$(_rm520_ambr "$_AM_APN")
			EOF
		fi
		if [ -z "$AMBRDL" ]; then
			for _AM_C in $(sms_tool -d "$DEVICE" at "AT+CGACT?" 2>/dev/null | tr -d '\r' \
				| sed -n 's/^+CGACT: *\([0-9]*\), *1.*/\1/p' | head -3); do
				_AM_R=$(sms_tool -d "$DEVICE" at "AT+CGEQOSRDP=$_AM_C" 2>/dev/null | tr -d '\r' \
					| sed -n 's/^+CGEQOSRDP: *//p' | head -1)
				_AM_V=$(printf '%s' "$_AM_R" | awk -F, '{ gsub(/[ "]/, "")
					if ($7 ~ /^[0-9]+$/ && $8 ~ /^[0-9]+$/ && $7 > 0 && $7 < 100000000)
						printf "%.0f %.0f %s", $7 / 1000, $8 / 1000, $2 }')
				[ -n "$_AM_V" ] || continue
				read -r _AM_D _AM_U _AM_Q <<-EOF
				$_AM_V
				EOF
				if [ -z "$AMBRDL" ] || [ "$_AM_D" -gt "$AMBRDL" ]; then
					AMBRDL="$_AM_D"; AMBRUL="$_AM_U"; QCI="$_AM_Q"
				fi
			done
		fi
		printf '%s %s %s %s %s\n' "$(uptime_s)" "${IPADDR:--}" "${AMBRDL:--}" "${AMBRUL:--}" "${QCI:--}" > "$_AM_F" 2>/dev/null
	fi
	[ "$AMBRDL" = "-" ] && AMBRDL=""
	[ "$AMBRUL" = "-" ] && AMBRUL=""
	[ "$QCI" = "-" ] && QCI=""
fi

_sig_pct=$(sig_percent "$MODE" "$RSRP" "$RSRQ" "$SINR" "$RSCP" "$ECIO" "$RSSI")
[ -n "$_sig_pct" ] && CSQ_PER="$_sig_pct"

_TMP="$CACHE.$$"
emit_snapshot > "$_TMP"

if [ -s "$_TMP" ] && jsonfilter -i "$_TMP" -e '@.modem' >/dev/null 2>&1; then
	_publish_snapshot "$_TMP" at
	serve_cache 0
else
	_snapshot_current && cat "$_TMP" 2>/dev/null
	rm -f "$_TMP"
fi
exit 0
