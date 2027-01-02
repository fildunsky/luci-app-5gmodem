#!/bin/sh

#
# (c) 2022-2024 Cezary Jackiewicz <cezary@eko.one.pl>
#
# (c) 2022-2024 modified by Rafał Wabik - IceG - From eko.one.pl forum
#

# the json cache lock is a mkdir in here: without the dir that loop never ends
[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

if [ "$1" = mtk-package-needed ]; then
	. /usr/share/5gmodem/lib.sh
	if mtk_soc_modem && [ ! -x /usr/share/5gmodem/mtk/usock-armv7 ]; then
		echo 1
	else
		echo 0
	fi
	exit 0
fi

# for=<usb path>, anywhere in the arguments: the modem this call is about. The page sends it with
# every write, so the write lands on the modem it shows even when uci active_modem is another one.
for _fa in "$@"; do
	shift
	case "$_fa" in
		for=*)
			case "${_fa#for=}" in
				''|*[!0-9A-Za-z.:_-]*) : ;;
				*) BANDS_ACTIVE_MODEM="${_fa#for=}" ;;
			esac ;;
		*) set -- "$@" "$_fa" ;;
	esac
done

if [ "$1" = fg360ca ]; then
	[ "$BANDS_ACTIVE_MODEM" = ccci ] && [ "$#" = 2 ] || exit 1
	case "$2" in status|0|1) exec /bin/sh /usr/share/5gmodem/fg360-ca.sh "$2" ;; *) exit 1 ;; esac
fi

case "$1" in
	json|jsonrefresh|mgmtinfo|mgmtjson|nratjson|getmode|getsupportedmodes|getcelllock|getcelllock5g|applyresult|imsjson|txpowerjson)
		case "$2" in
			'') : ;;
			*[!0-9A-Za-z.:_-]*) : ;;   # letters too: SoC and PCI modem paths (ccci, *.remoteproc, hex)
			*) BANDS_ACTIVE_MODEM="$2" ;;
		esac ;;
esac

case "$1" in
	setcelllock|setcelllock5g|setbands*|setall|setmode|setmodemm|set5gmode|mmsetbands)
		if [ "$CELL_TRIAL_OWNER" != 1 ] && [ -n "$BANDS_ACTIVE_MODEM" ] &&
		   [ -d "/tmp/5gmodem/trial-$BANDS_ACTIVE_MODEM/running" ]; then
			echo "Cell trial in progress"
			exit 1
		fi ;;
esac

if [ "$1" = celltrial ]; then
	[ -n "$BANDS_ACTIVE_MODEM" ] || exit 1
	shift
	case "$BANDS_ACTIVE_MODEM" in
		*[!0-9.-]*) ;;
		*) if [ -s "/etc/5gmodem-private/usb/m_$(printf '%s' "$BANDS_ACTIVE_MODEM" | tr '.-' '__').json" ]; then
			exec /usr/share/5gmodem/openstick.sh "$BANDS_ACTIVE_MODEM" native celltrial "$@"
		fi ;;
	esac
	exec /bin/sh /usr/share/5gmodem/cell-trial.sh openwrt "$BANDS_ACTIVE_MODEM" "$@"
fi

if [ "$1" = "mmsetbands" ]; then
	[ -n "$2" ] || { echo "no bands"; exit 1; }
	[ -n "$3" ] || { echo "no modem index"; exit 1; }
	case "$3" in ''|*[!0-9]*) echo "bad index"; exit 1 ;; esac
	command -v mmcli >/dev/null 2>&1 || { echo "no mmcli"; exit 1; }
	case "$2" in
		*[!a-zA-Z0-9\|-]*) echo "bad bands"; exit 1 ;;
	esac
	case "$2" in
		\|*|*\|) echo "bad bands"; exit 1 ;;
		*\|\|*)  echo "bad bands"; exit 1 ;;
	esac
	_mb_w=""
	for _mb_d in /dev/cdc-wdm*; do [ -e "$_mb_d" ] && { _mb_w="$_mb_d"; break; }; done
	if [ -n "$_mb_w" ]; then
		exec 7>"/var/lock/5gmodem_qmi_${_mb_w##*/}.lock" 2>/dev/null
		_mb_i=0
		while [ "$_mb_i" -lt 20 ]; do
			flock -n 7 2>/dev/null && break
			sleep 1
			_mb_i=$((_mb_i + 1))
		done
	fi
	logger -t 5gmodem "bands: applying via MM ($2)"
	# MM can answer success and keep the old list when the modem is re-probing (a reconnect by
	# the watchdog): read the list back and try once more before reporting success
	_mb_cb() { mmcli -m "$1" -K 2>/dev/null | sed -n 's/^modem\.generic\.current-bands\.value\[[0-9]*\] *: *//p' | sort -u | tr '\n' ' '; }
	_mb_want=$(printf '%s' "$2" | tr '|' '\n' | sort -u | tr '\n' ' ')
	# only "the list did not move" counts as not applied: the modem may drop a band it lacks
	_mb_old=$(_mb_cb "$3")
	_mb_try=0
	while :; do
		if [ -n "$BANDS_ACTIVE_MODEM" ] &&
		   [ "$(/usr/share/5gmodem/modemswitch.sh mmindex "$BANDS_ACTIVE_MODEM" 2>/dev/null)" != "$3" ]; then
			echo "selected modem changed"
			exit 1
		fi
		_mb_out=$(mmcli -m "$3" --set-current-bands="$2" 2>&1)
		_mb_rc=$?
		[ "$_mb_rc" = 0 ] || break
		[ "$2" = any ] && break
		[ -n "$_mb_old" ] && [ "$_mb_old" != "$_mb_want" ] || break
		sleep 1
		_mb_cur=$(_mb_cb "$3")
		[ -n "$_mb_cur" ] && [ "$_mb_cur" = "$_mb_old" ] || break
		_mb_try=$((_mb_try + 1))
		if [ "$_mb_try" -gt 1 ]; then
			logger -t 5gmodem "bands: MM kept the old list after two writes (now: $_mb_cur)"
			_mb_out="the modem kept its previous bands ($_mb_cur) - try again once it has settled"
			_mb_rc=3
			break
		fi
		sleep 3
	done
	printf '%s\n' "$_mb_out"
	exec 7>&- 2>/dev/null
	exit "$_mb_rc"
fi

active_modem() {
	[ -n "$BANDS_ACTIVE_MODEM" ] && { printf '%s\n' "$BANDS_ACTIVE_MODEM"; return 0; }
	uci -q get 5gmodem.@5gmodem[0].active_modem
}

# The USSD port can differ from the profile's control port. Both must
# still belong to the same attachment after a wait in the AT queue.
_bands_ussd_current() {
	[ -n "$USSD_AT_INSTANCE" ] || return 0
	[ -n "$BANDS_ACTIVE_MODEM" ] && [ "${USSD_AT_INSTANCE%%/*}" = "$BANDS_ACTIVE_MODEM" ] &&
		[ "$(at_attachment_id "$USSD_AT_PORT")" = "$USSD_AT_INSTANCE" ] &&
		{ [ -z "$1" ] || [ "$(tty_usbpath "$1")" = "$BANDS_ACTIVE_MODEM" ]; }
}
if [ -n "$USSD_AT_INSTANCE" ]; then
	. /usr/share/5gmodem/lib.sh
	AT_REQUIRE_LOCK=1
	_bands_ussd_current || exit 1
fi

# Forward LuCI's exact operation only to an enrolled host advertising native
# controls. A failed write must never fall through to a second driver.
case "$1" in
	mgmtjson|json|jsonrefresh|getmode|applyresult|setmode|setall)
		_usb_target=$(active_modem)
		case "$_usb_target" in
			''|*[!0-9.-]*) ;;
			*) if [ -s "/etc/5gmodem-private/usb/m_$(printf '%s' "$_usb_target" | tr '.-' '__').json" ]; then
				_usb_native() {
					case "$1" in setmode|setall) ;; *) set -- "$1" ;; esac
					/usr/share/5gmodem/openstick.sh "$_usb_target" native "$@"
				}
				_usb_native "$@" && exit 0
				[ "$?" = 3 ] || exit 1
			fi ;;
		esac ;;
esac

if [ "$(active_modem)" = ccci ] && ( . /usr/share/5gmodem/lib.sh; fg360_native ccci ); then
	case "$1" in
		json|jsonrefresh|mgmtinfo|mgmtjson|applyresult|getbands|getsupportedbands|getbands2g|getsupportedbands2g|getbands3g|getsupportedbands3g|\
		getbands5gnsa|getbands5gsa|getsupportedbands5gnsa|getsupportedbands5gsa|\
		getmode|getsupportedmodes|get5gmode|getcelllock|getcelllock5g|imsjson|txpowerjson|settxpower|\
		setall|setbands|setbands2g|setbands3g|setbands5gnsa|setbands5gsa|setmode|setmodelive|set5gmode|setcelllock|setcelllock5g)
			. /usr/share/5gmodem/lib.sh
			if fg360_telstra; then
				exec /bin/sh /usr/share/5gmodem/fg360-telstra-bands.sh "$@"
			fi
			exec /bin/sh /usr/share/5gmodem/fg360-bands.sh "$@" ;;
		*) exit 1 ;;
	esac
fi

# The global options (network, at_port) and detect.sh describe uci active_modem: no fallback to
# them when the call names another modem.
_sel_is_active() {
	[ -z "$BANDS_ACTIVE_MODEM" ] \
		|| [ "$BANDS_ACTIVE_MODEM" = "$(uci -q get 5gmodem.@5gmodem[0].active_modem)" ]
}
_global_opt() {
	_sel_is_active || return 0
	uci -q get "5gmodem.@5gmodem[0].$1"
}

_persist_bands() {
	[ "$CELL_TRIAL_OWNER" != 1 ] || return 0
	_pb_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
	[ "$_pb_sec" != "m_" ] || return 0
	# remembered so a write the modem rejects can be taken back (_unpersist_bands)
	_PB_KEY="$1"; _PB_PREV=$(uci -q get "5gmodem.$_pb_sec.save_band$1"); _PB_SET=1
	case "$2" in
		default|'') uci -q delete "5gmodem.$_pb_sec.save_band$1" 2>/dev/null ;;
		*)          uci -q set "5gmodem.$_pb_sec.save_band$1=$2" ;;
	esac
	uci -q commit 5gmodem
	_pb_if=$(uci -q get "5gmodem.$_pb_sec.network")
	[ -n "$_pb_if" ] && : > "/tmp/5gmodem/bandrestore_$_pb_if" 2>/dev/null
}

# A list the modem did not take must not be saved: the boot and ifup restore would
# write it again, so the old choice comes back after a reboot (field report, FM350).
_unpersist_bands() {
	[ "$_PB_SET" = 1 ] || return 0
	_PB_SET=""
	_ub_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
	[ "$_ub_sec" != "m_" ] || return 0
	if [ -n "$_PB_PREV" ]; then
		uci -q set "5gmodem.$_ub_sec.save_band$_PB_KEY=$_PB_PREV"
	else
		uci -q delete "5gmodem.$_ub_sec.save_band$_PB_KEY" 2>/dev/null
	fi
	uci -q commit 5gmodem
	logger -t 5gmodem "bands: the rejected list was not saved (save_band$_PB_KEY kept as before)"
}

_persist_mode() {
	_pm_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
	[ "$_pm_sec" != "m_" ] || return 0
	case "$1" in
		'') uci -q delete "5gmodem.$_pm_sec.save_mode" 2>/dev/null ;;
		*)  uci -q set "5gmodem.$_pm_sec.save_mode=$1" ;;
	esac
	uci -q commit 5gmodem
	_pm_if=$(uci -q get "5gmodem.$_pm_sec.network")
	[ -n "$_pm_if" ] && : > "/tmp/5gmodem/bandrestore_$_pm_if" 2>/dev/null
}

# Uplink CA (AT^ULCA) is lost on a modem restart on some firmware, so the owner's choice is
# kept in uci and put back by restorebands. Turning it on needs a new attach (the network
# learns the UE capability there), not a modem reboot: a reboot is what dropped it again.
_persist_ulca() {
	_pu_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
	[ "$_pu_sec" != "m_" ] || return 0
	if [ "$1" = 1 ]; then uci -q set "5gmodem.$_pu_sec.save_ulca=1"; else uci -q delete "5gmodem.$_pu_sec.save_ulca" 2>/dev/null; fi
	uci -q commit 5gmodem
}
_cfun_cycle() {
	[ -n "$_DEVICE" ] || return 0
	sms_tool -d "$_DEVICE" at "AT+CFUN=4" >/dev/null 2>&1
	sleep 3
	_cf_n=0
	while [ "$_cf_n" -lt 3 ]; do
		_cf_n=$((_cf_n + 1))
		sms_tool -d "$_DEVICE" at "AT+CFUN=1" >/dev/null 2>&1
		sleep 2
		case "$(sms_tool -d "$_DEVICE" at "AT+CFUN?" 2>/dev/null)" in *"+CFUN: 1"*) break ;; esac
	done
	# the radio is on again: "mobile.sh tick" re-applies airplane mode when it is set
	rm -f /tmp/5gmodem/airplane.applied 2>/dev/null
}

hextobands() {
	BANDS=""
	HHEX=""
	HEX="$1"
	case "${HEX#0x}" in
		''|*[!0-9A-Fa-f]*) echo ""; return 0 ;;
	esac
	LEN=${#HEX}
	if [ $LEN -gt 18 ]; then
		CNT=$((LEN - 16))
		HHEX=${HEX:0:CNT}
		HEX="0x"${HEX:CNT}
	fi

	# plain loops: no seq fork on every band read
	B=0
	while [ $B -lt 64 ]; do
		POW=$((2 ** $B))
		T=$((HEX&$POW))
		[ "x$T" = "x$POW" ] && BANDS="${BANDS}$((B + 1)) "
		B=$((B + 1))
	done
	if [ -n "$HHEX" ]; then
		B=0
		while [ $B -lt 64 ]; do
			POW=$((2 ** $B))
			T=$((HHEX&$POW))
			[ "x$T" = "x$POW" ] && BANDS="${BANDS}$((B + 1 + 64)) "
			B=$((B + 1))
		done
	fi
	echo "$BANDS"
}

bandstohex() {
	BANDS="$1"
	SUM=0
	HSUM=0
	for BAND in $BANDS; do
		case $BAND in
			''|0|*[!0-9]*) continue ;;
		esac
		if [ $BAND -gt 64 ]; then
			B=$((BAND - 1 - 64))
			POW=$((2 ** $B))
			HSUM=$((HSUM | POW))
		else
			B=$((BAND - 1))
			POW=$((2 ** $B))
			SUM=$((SUM | POW))
		fi
	done
	if [ $HSUM -eq 0 ]; then
		HEX=$(printf '%x' $SUM)
	else
		HEX=$(printf '%x%016x' $HSUM $SUM)
	fi
	echo "$HEX"
}

# The *_set forms fill _BTXT without a subshell: the json build runs them once per band.
_bandtxt_set() {
	_BTXT=""
	BAND=$1

	case "$BAND" in
	"1") _BTXT=" $BAND: FDD 2100 MHz";;
	"2") _BTXT=" $BAND: FDD 1900 MHz";;
	"3") _BTXT=" $BAND: FDD 1800 MHz";;
	"4") _BTXT=" $BAND: FDD 1700/2100 MHz";;
	"5") _BTXT=" $BAND: FDD  850 MHz";;
	"7") _BTXT=" $BAND: FDD 2600 MHz";;
	"8") _BTXT=" $BAND: FDD  900 MHz";;
	"11") _BTXT="$BAND: FDD 1500 MHz";;
	"12") _BTXT="$BAND: FDD  700 MHz";;
	"13") _BTXT="$BAND: FDD  700 MHz";;
	"14") _BTXT="$BAND: FDD  700 MHz";;
	"17") _BTXT="$BAND: FDD  700 MHz";;
	"18") _BTXT="$BAND: FDD  850 MHz";;
	"19") _BTXT="$BAND: FDD  850 MHz";;
	"20") _BTXT="$BAND: FDD  800 MHz";;
	"21") _BTXT="$BAND: FDD 1500 MHz";;
	"24") _BTXT="$BAND: FDD 1600 MHz";;
	"25") _BTXT="$BAND: FDD 1900 MHz";;
	"26") _BTXT="$BAND: FDD  850 MHz";;
	"28") _BTXT="$BAND: FDD  700 MHz";;
	"29") _BTXT="$BAND: SDL  700 MHz";;
	"30") _BTXT="$BAND: FDD 2300 MHz";;
	"31") _BTXT="$BAND: FDD  450 MHz";;
	"32") _BTXT="$BAND: SDL 1500 MHz";;
	"34") _BTXT="$BAND: TDD 2000 MHz";;
	"37") _BTXT="$BAND: TDD 1900 MHz";;
	"38") _BTXT="$BAND: TDD 2600 MHz";;
	"39") _BTXT="$BAND: TDD 1900 MHz";;
	"40") _BTXT="$BAND: TDD 2300 MHz";;
	"41") _BTXT="$BAND: TDD 2500 MHz";;
	"42") _BTXT="$BAND: TDD 3500 MHz";;
	"43") _BTXT="$BAND: TDD 3700 MHz";;
	"46") _BTXT="$BAND: LAA 5200 MHz";;
	"47") _BTXT="$BAND: TDD 5900 MHz";;
	"48") _BTXT="$BAND: TDD 3500 MHz";;
	"50") _BTXT="$BAND: TDD 1500 MHz";;
	"51") _BTXT="$BAND: TDD 1500 MHz";;
	"53") _BTXT="$BAND: TDD 2400 MHz";;
	"54") _BTXT="$BAND: TDD 1600 MHz";;
	"65") _BTXT="$BAND: FDD 2100 MHz";;
	"66") _BTXT="$BAND: FDD 1700/2100 MHz";;
	"67") _BTXT="$BAND: SDL  700 MHz";;
	"69") _BTXT="$BAND: SDL 2600 MHz";;
	"70") _BTXT="$BAND: FDD 1700/2000 MHz";;
	"71") _BTXT="$BAND: FDD  600 MHz";;
	"72") _BTXT="$BAND: FDD  450 MHz";;
	"73") _BTXT="$BAND: FDD  450 MHz";;
	"74") _BTXT="$BAND: FDD 1500 MHz";;
	"75") _BTXT="$BAND: SDL 1500 MHz";;
	"76") _BTXT="$BAND: SDL 1500 MHz";;
	"85") _BTXT="$BAND: FDD  700 MHz";;
	"87") _BTXT="$BAND: FDD  410 MHz";;
	"88") _BTXT="$BAND: FDD  410 MHz";;
	"103") _BTXT="$BAND: FDD  700 MHz";;
	"106") _BTXT="$BAND: FDD  900 MHz";;
	esac
}
bandtxt() {
	_bandtxt_set "$1"
	[ -z "$_BTXT" ] || echo "$_BTXT"
}

_bandtxt5g_set() {
	_BTXT=""
	BAND=$1

	case "$BAND" in
	"1") _BTXT=" $BAND: FDD 2100 MHz";;
	"2") _BTXT=" $BAND: FDD 1900 MHz";;
	"3") _BTXT=" $BAND: FDD 1800 MHz";;
	"5") _BTXT=" $BAND: FDD  850 MHz";;
	"7") _BTXT=" $BAND: FDD 2600 MHz";;
	"8") _BTXT=" $BAND: FDD  900 MHz";;
	"12") _BTXT="$BAND: FDD  700 MHz";;
	"13") _BTXT="$BAND: FDD  700 MHz";;
	"14") _BTXT="$BAND: FDD  700 MHz";;
	"18") _BTXT="$BAND: FDD  850 MHz";;
	"20") _BTXT="$BAND: FDD  800 MHz";;
	"24") _BTXT="$BAND: FDD 1600 MHz";;
	"25") _BTXT="$BAND: FDD 1900 MHz";;
	"26") _BTXT="$BAND: FDD  850 MHz";;
	"28") _BTXT="$BAND: FDD  700 MHz";;
	"29") _BTXT="$BAND: SDL  700 MHz";;
	"30") _BTXT="$BAND: TDD 2300 MHz";;
	"34") _BTXT="$BAND: TDD 2100 MHz";;
	"38") _BTXT="$BAND: TDD 2600 MHz";;
	"39") _BTXT="$BAND: TDD 1900 MHz";;
	"40") _BTXT="$BAND: TDD 2300 MHz";;
	"41") _BTXT="$BAND: TDD 2500 MHz";;
	"46") _BTXT="$BAND: NR-U 5200 MHz";;
	"47") _BTXT="$BAND: TDD 5900 MHz";;
	"48") _BTXT="$BAND: TDD 3500 MHz";;
	"50") _BTXT="$BAND: TDD 1500 MHz";;
	"51") _BTXT="$BAND: TDD 1500 MHz";;
	"53") _BTXT="$BAND: TDD 2400 MHz";;
	"54") _BTXT="$BAND: TDD 1600 MHz";;
	"65") _BTXT="$BAND: FDD 2100 MHz";;
	"66") _BTXT="$BAND: FDD 1700/2100 MHz";;
	"67") _BTXT="$BAND: SDL  700 MHz";;
	"70") _BTXT="$BAND: FDD 2000 MHz";;
	"71") _BTXT="$BAND: FDD  600 MHz";;
	"74") _BTXT="$BAND: FDD 1500 MHz";;
	"75") _BTXT="$BAND: SDL 1500 MHz";;
	"76") _BTXT="$BAND: SDL 1500 MHz";;
	"77") _BTXT="$BAND: TDD 3700 MHz";;
	"78") _BTXT="$BAND: TDD 3500 MHz";;
	"79") _BTXT="$BAND: TDD 4700 MHz";;
	"80") _BTXT="$BAND: SUL 1800 MHz";;
	"81") _BTXT="$BAND: SUL  900 MHz";;
	"82") _BTXT="$BAND: SUL  800 MHz";;
	"83") _BTXT="$BAND: SUL  700 MHz";;
	"84") _BTXT="$BAND: SUL 2100 MHz";;
	"85") _BTXT="$BAND: FDD  700 MHz";;
	"86") _BTXT="$BAND: SUL 1700 MHz";;
	"89") _BTXT="$BAND: SUL  850 MHz";;
	"90") _BTXT="$BAND: TDD 2500 MHz";;
	"91") _BTXT="$BAND: FDD  800/1500 MHz";;
	"92") _BTXT="$BAND: FDD  800/1500 MHz";;
	"93") _BTXT="$BAND: FDD  900/1500 MHz";;
	"94") _BTXT="$BAND: FDD  900/1500 MHz";;
	"95") _BTXT="$BAND: SUL 2100 MHz";;
	"96") _BTXT="$BAND: TDD 6000 MHz";;
	"97") _BTXT="$BAND: SUL 2300 MHz";;
	"98") _BTXT="$BAND: SUL 1900 MHz";;
	"99") _BTXT="$BAND: SUL 1600 MHz)";;
	"100") _BTXT="$BAND: FDD  900 MHz";;
	"101") _BTXT="$BAND: TDD 1900 MHz";;
	"102") _BTXT="$BAND: TDD 6200 MHz";;
	"104") _BTXT="$BAND: TDD 6700 MHz";;
	"105") _BTXT="$BAND: FDD  600 MHz";;
	"257") _BTXT="$BAND: 28 GHz";;
	"258") _BTXT="$BAND: 26 GHz";;
	"259") _BTXT="$BAND: 41 GHz";;
	"260") _BTXT="$BAND: 39 GHz";;
	"261") _BTXT="$BAND: 28 GHz";;
	"262") _BTXT="$BAND: 47 GHz";;
	"263") _BTXT="$BAND: 60 GHz";;
	esac
}
bandtxt5g() {
	_bandtxt5g_set "$1"
	[ -z "$_BTXT" ] || echo "$_BTXT"
}

_DEVICE=""
_PROFILE_LOADED=""
_DEFAULT_LTE_BANDS=""
_DEFAULT_5GNSA_BANDS=""
_DEFAULT_5GSA_BANDS=""

getinfo() {
	echo "Unsupported"
}

getsupportedbands() {
	echo "Unsupported"
}

getsupportedbandsext() {
	T=$(getsupportedbands)
	[ "x$T" = "xUnsupported" ] && return
	for BAND in $T; do
		bandtxt "$BAND"
	done
}

getbands() {
	echo "Unsupported"
}

getbandsext() {
	T=$(getbands)
	[ "x$T" = "xUnsupported" ] && return
	for BAND in $T; do
		bandtxt "$BAND"
	done
}

setbands() {
	echo "Unsupported"
}

getsupportedbands5gnsa() {
	echo "Unsupported"
}

getsupportedbandsext5gnsa() {
	T=$(getsupportedbands5gnsa)
	[ "x$T" = "xUnsupported" ] && return
	for BAND in $T; do
		bandtxt5g "$BAND"
	done
}

getbands5gnsa() {
	echo "Unsupported"
}

getbandsext5gnsa() {
	T=$(getbands5gnsa)
	[ "x$T" = "xUnsupported" ] && return
	for BAND in $T; do
		bandtxt5g "$BAND"
	done
}

setbands5gnsa() {
	echo "Unsupported"
}

getsupportedbands5gsa() {
	echo "Unsupported"
}

getsupportedbandsext5gsa() {
	T=$(getsupportedbands5gsa)
	[ "x$T" = "xUnsupported" ] && return
	for BAND in $T; do
		bandtxt5g "$BAND"
	done
}

getbands5gsa() {
	echo "Unsupported"
}

getbandsext5gsa() {
	T=$(getbands5gsa)
	[ "x$T" = "xUnsupported" ] && return
	for BAND in $T; do
		bandtxt5g "$BAND"
	done
}

setbands5gsa() {
	echo "Unsupported"
}

getsupportedmodes() {
	echo "Unsupported"
}

getmode() {
	echo "Unsupported"
}

setmode() {
	echo "Unsupported"
}

bands3g_style() {
	echo "combo"
}

getsupportedbands3g() {
	echo "Unsupported"
}

getbands3g() {
	echo "Unsupported"
}

setbands3g() {
	echo "Unsupported"
}

getsupportedbands2g() {
	echo "Unsupported"
}
getbands2g() {
	echo "Unsupported"
}
setbands2g() {
	echo "Unsupported"
}

getcelllock() {
	echo "Unsupported"
}

setcelllock() {
	echo "Unsupported"
}

getcelllock5g() {
	echo "Unsupported"
}

setcelllock5g() {
	echo "Unsupported"
}

get5gmode() {
	echo "Unsupported"
}

set5gmode() {
	echo "Unsupported"
}

_celllock_effective() {
	if [ "$CELL_TRIAL_OWNER" = 1 ]; then
		[ "$_CELLLOCK_WRITEONLY" != 1 ] || { echo Unsupported; return; }
		getcelllock
		return
	fi
	_cle_now=$(getcelllock)
	[ "$_CELLLOCK_READBACK" != 1 ] && [ "$_cle_now" = "off" ] || { printf '%s\n' "$_cle_now"; return 0; }
	_cle_sec=$(active_modem | sed 's/[^A-Za-z0-9]/_/g')
	[ -n "$_cle_sec" ] || { printf '%s\n' "$_cle_now"; return 0; }
	case "$(uci -q get "5gmodem.m_$_cle_sec.celllock")" in
		arfcn\ *|cell\ *) printf '%s remembered\n' "$(uci -q get "5gmodem.m_$_cle_sec.celllock")"; return 0 ;;
	esac
	if [ "$_CELLLOCK_WRITEONLY" = "1" ]; then
		printf 'off unlockable\n'
		return 0
	fi
	printf '%s\n' "$_cle_now"
}

_celllock_write() {
	local reply rc wanted actual
	case "$1" in
		off) wanted=off ;;
		cell) wanted="cell $2 $3" ;;
		arfcn) wanted="arfcn $2" ;;
		*) return 1 ;;
	esac
	if [ "$CELL_TRIAL_OWNER" = 1 ]; then
		[ "$_CELLLOCK_WRITEONLY" != 1 ] || return 1
		case "$1" in
			off) [ "$(getcelllock)" = "$CELL_TRIAL_EXPECTED" ] || return 1 ;;
			*) [ "$(getcelllock)" = off ] || return 1 ;;
		esac
	fi
	# A watchdog request may refer to a lock that was since changed outside LuCI.
	if [ -n "$_release_expected" ]; then
		[ "$wanted" = off ] && [ "$(getcelllock)" = "$_release_expected" ] || return 1
	fi
	reply=$(setcelllock "$@" 2>/dev/null)
	rc=$?
	_bands_flush
	case "$reply" in *Unsupported*|*ERROR*) rc=1 ;; esac
	if [ "$rc" != 0 ]; then
		logger -t 5gmodem "celllock: write failed, keeping previous choice"
		return 1
	fi
	if [ "$_CELLLOCK_READBACK" = 1 ]; then
		actual=$(getcelllock 2>/dev/null)
		if [ "$actual" != "$wanted" ]; then
			logger -t 5gmodem "celllock: modem did not confirm the requested lock"
			# The radio can be temporarily unavailable after an accepted write.
			# Allow recovery, but never save the request as an active lock.
			[ "$_CELLLOCK_EARFCN_ONLY" != 1 ] || return 1
			case "$actual" in ''|Unsupported) return 0 ;; *) return 1 ;; esac
		fi
	fi
	# Trials check fresh reads after reconnect and never replace the user's saved lock.
	[ "$CELL_TRIAL_OWNER" != 1 ] || return 0
	[ -n "$_bs_am" ] || return 0
	if [ "$wanted" = off ]; then
		uci -q delete "5gmodem.$_bs_sec.celllock" 2>/dev/null
	else
		uci -q set "5gmodem.$_bs_sec.celllock=$wanted"
	fi
	uci -q commit 5gmodem
	return 0
}

_celllock_remembered() {
	_clr_sec=$(active_modem | sed 's/[^A-Za-z0-9]/_/g')
	[ -n "$_clr_sec" ] || { echo "Unsupported"; return 0; }
	_clr_v=$(uci -q get "5gmodem.m_$_clr_sec.celllock")
	case "$_clr_v" in
		arfcn\ *|cell\ *) printf '%s remembered\n' "$_clr_v" ;;
		*) if [ "$_CELLLOCK_WRITEONLY" = "1" ]; then echo "off unlockable"; else echo "Unsupported"; fi ;;
	esac
}

_live_or_unsupported() {
	if [ "$_PORT_OK" = "1" ]; then "$@"; else echo "Unsupported"; fi
}

# Claim the reconnect while the write still holds the AT lock. A later write
# to the same modem supersedes a worker waiting for registration.
_ri_claim() {
	[ -n "$_bs_am" ] || return 1
	_ri_token="/tmp/5gmodem/reconnect.$_bs_sec"
	_ri_gen=""
	case "$_AVIDPID:$PROFILE_PROTO:$_sbg_how" in
		0e8d712[67]:fibocom:mode)
			read -r _ri_gen 2>/dev/null < "/sys/bus/usb/devices/$_bs_am/devnum" || return 1 ;;
	esac
	read -r _ri_owner _ < /proc/self/stat
	printf '%s\n' "$_ri_owner" > "$_ri_token" || return 1
	_ri_if=$(uci -q get "5gmodem.$_bs_sec.network")
	case "$_ri_if" in ''|*[!A-Za-z0-9_-]*) _ri_if=""; return 1 ;; esac
	: > "/tmp/5gmodem/bandrestore_$_ri_if" 2>/dev/null
}

_ri_current() {
	local owner
	read -r owner < "$_ri_token" && [ "$owner" = "$_ri_owner" ]
}

_ri_bound() {
	local path
	if [ -n "$_ri_gen" ]; then
		[ "$(cat "/sys/bus/usb/devices/$_bs_am/devnum")" = "$_ri_gen" ] &&
			[ "$(tty_usbpath "$_DEVICE")" = "$_bs_am" ] &&
			[ "$(uci -q get "network.$_ri_if.proto")" = fibocom ] || return 1
	fi
	[ "$(uci -q get "5gmodem.$_bs_sec.network")" = "$_ri_if" ] || return 1
	path=$(uci -q get "network.$_ri_if.modem_path")
	[ -z "$path" ] || [ "$path" = "$_bs_am" ]
}

# Numeric mode IDs are profile-specific (e.g. 4 can mean NR or UMTS+LTE).
_ri_domains() {
	local entry label modes
	modes=$(getsupportedmodes 2>/dev/null)
	for entry in $modes; do
		[ "${entry%%:*}" = "$1" ] && label=${entry#*:}
	done
	case "$label" in
		2G|3G|2G+3G) echo CGREG ;;
		4G) echo CEREG ;;
		5G) echo C5GREG ;;
		4G+5G) echo 'CEREG C5GREG' ;;
		*)
			case "$label" in ''|Auto) label="$modes" ;; esac
			local domains=CEREG
			case "$label" in *3G*|*2G*) domains="$domains CGREG" ;; esac
			case "$label" in *5G*) domains="$domains C5GREG" ;; esac
			echo "$domains" ;;
	esac
}

_ri_registered() {
	local domain reply
	for domain in $_ri_checks; do
		_ri_current || return 1
		reply=$(at_query "$_DEVICE" "AT+$domain?" 5 3 2>/dev/null) || return 1
		# A query reports <n>,<stat>. Ignore echoes, unrelated URCs and 10/11.
		printf '%s\n' "$reply" | tr -d '\r' | grep -Eq "^\\+$domain:[[:space:]]*[0-9]+,[[:space:]]*[15]([[:space:]]*,|[[:space:]]*$)" && return 0
	done
	return 1
}

_ri_cycle() (
	# If another worker already started teardown it will also bring the link
	# back. Never leave it down when another request arrives during the pause.
	flock -n 6 || return 0
	_ri_bound && _ri_current || return 0
	if [ -n "$_ri_gen" ]; then
		# Keep sessionwatch from starting a parallel repair during verification.
		read -r now _ < /proc/uptime
		printf '%s\n' "${now%%.*}" > "/tmp/5gmodem/sw_last_$_ri_if"
	fi
	ubus call "network.interface.$_ri_if" down >/dev/null 2>&1
	sleep 3
	_ri_bound || return 0
	[ "$(uci -q get "network.$_ri_if.auto")" = 0 ] && return 0
	ubus call "network.interface.$_ri_if" up >/dev/null 2>&1 || ifup "$_ri_if" >/dev/null 2>&1
)

# CGACT can be empty on a working FM350. Only a persistent mismatch
# between CID 1 and this specific netdev warrants one extra reconnect.
_ri_fm_status() {
	local st
	_ri_current && _ri_bound && [ ! -e /tmp/5gmodem/standby ] &&
		[ ! -e "/tmp/5gmodem/simwait/$_ri_if" ] &&
		[ "$(uci -q get "network.$_ri_if.auto")" != 0 ] &&
		[ "$(uci -q get "network.$_ri_if.disabled")" != 1 ] &&
		[ -z "$(uci -q changes network)" ] || return 1
	st=$(ifstatus "$_ri_if") || return 1
	[ "$(printf '%s' "$st" | jsonfilter -e '@.proto' -e '@.autostart')" = "fibocom
true" ] || return 1
	[ "$(printf '%s' "$st" | jsonfilter -e '@.pending')" != true ] || return 2
	[ "$(printf '%s' "$st" | jsonfilter -e '@.up')" = true ] || return 1
	dev=$(printf '%s' "$st" | jsonfilter -e '@.l3_device')
	case "$dev" in ''|*[!0-9A-Za-z._-]*) return 1 ;; esac
	case "$(readlink -f "/sys/class/net/$dev/device")" in
		*/"$_bs_am"/"$_bs_am":*) ;; *) return 1 ;;
	esac
	ip=$(printf '%s' "$st" | jsonfilter -e '@["ipv4-address"][0].address')
	[ -n "$ip" ] || return 2
}

_ri_fm_check() {
	local dev ip n=0 previous="" retried="" addr host targets sample tries tcp
	targets=$(uci -q get 5gmodem.health.targets)
	while [ "$n" -lt 8 ]; do
		n=$((n + 1))
		sleep 5
		_ri_fm_status || { [ "$?" = 2 ] || return 0; previous=""; continue; }
		tries=0
		for host in ${targets:-77.88.8.8 1.1.1.1}; do
			case "$host" in ''|*[!0-9.]*) continue ;; esac
			tries=$((tries + 1))
			[ "$tries" -le 2 ] || break
			if ping -I "$dev" -c 1 -W 2 "$host" >/dev/null 2>&1; then
				logger -t 5gmodem "bands: $_ri_if ping confirmed after mode change"
				return 0
			fi
			# As in health.sh, accept a TCP handshake even if TLS fails.
			command -v curl >/dev/null || continue
			tcp=$(curl -q -4 -s -m 3 --noproxy '*' --interface "if!$dev" -o /dev/null -w '%{time_connect}' "https://$host/" 2>/dev/null)
			case "$tcp" in ''|0|0.000000) continue ;; esac
			logger -t 5gmodem "bands: $_ri_if TCP confirmed after mode change"
			return 0
		done
		[ "$tries" -gt 0 ] || return 0
		_ri_current && _ri_bound || return 0
		addr=$(at_query "$_DEVICE" 'AT+CGPADDR=1' 5 nowait 2>/dev/null |
			tr -d '" \r' | sed -n 's/^+CGPADDR:1,\([0-9.]*\)\(,.*\)\{0,1\}$/\1/p' | head -1)
		printf '%s\n' "$addr" | grep -Eq '^[0-9]{1,3}([.][0-9]{1,3}){3}$' || { previous=""; continue; }
		[ "$addr" != "$ip" ] || { previous=""; continue; }
		sample="$dev/$ip/$addr"
		if [ "$sample" = "$previous" ] && [ -z "$retried" ]; then
			_ri_fm_status && [ "$sample" = "$dev/$ip/$addr" ] || return 0
			# A stale IPv4 address does not justify taking down IPv6.
			if ip -6 addr show dev "$dev" scope global 2>/dev/null |
				grep 'inet6 .*scope global' | grep -qvE 'tentative|dadfailed'; then
				logger -t 5gmodem "bands: $_ri_if IPv4 mismatch, preserving IPv6"
				return 0
			fi
			logger -t 5gmodem "bands: $_ri_if still has a stale address, retrying once"
			_ri_cycle 6>"/tmp/5gmodem/reconnect.$_bs_sec.lock"
			retried=1
			previous=""
		else
			previous="$sample"
		fi
	done
	logger -t 5gmodem "bands: $_ri_if traffic unconfirmed after mode change"
}

_reconnect_iface() {
	[ -n "$_ri_token" ] || _ri_claim || return 0
	[ -z "$_AT_LOCK_HELD" ] || at_unlock
	[ -n "$_ri_if" ] && _ri_current || return 0
	_ri_checks=${1:-$(_ri_domains "$_ri_mode")}
	_ri_n=0
	_ri_t0=$(cut -d. -f1 /proc/uptime 2>/dev/null)
	case "$_ri_t0" in ''|*[!0-9]*) _ri_t0=0 ;; esac
	while [ "$_ri_n" -lt 40 ]; do
		[ -z "$_ri_gen" ] || _ri_bound || return 0
		_ri_registered && break
		_ri_current || return 0
		sleep 2
		_ri_n=$((_ri_n + 1))
		_ri_t1=$(cut -d. -f1 /proc/uptime 2>/dev/null)
		case "$_ri_t1" in ''|*[!0-9]*) _ri_t1="$_ri_t0" ;; esac
		[ "$((_ri_t1 - _ri_t0))" -ge 80 ] && break
	done
	# targeted down+up instead of ifup: see docs/subsystems/bands.md#reconnect-after-a-radio-cycle
	_ri_cycle 6>"/tmp/5gmodem/reconnect.$_bs_sec.lock"
	[ -z "$_ri_gen" ] || _ri_fm_check
	if [ "$_ri_n" -gt 0 ] && [ "$1" = CEREG ] && _ri_current; then
		AT_QUERY_RAW=1 at_query "$_DEVICE" AT 3 2 2>/dev/null | grep -qw OK ||
			logger -t 5gmodem "cell-lock: no AT response after locking, check the modem if it does not recover"
	fi
}

# A live AT write can detach WDS without dropping the USB carrier or
# invalidating a DHCP lease. Only consult the clients already held by netifd.
_ri_wds_session() {
	local st dev node c4 c6
	_ri_current && _ri_bound || return 1
	[ ! -e /tmp/5gmodem/standby ] && [ ! -e "/tmp/5gmodem/simwait/$_ri_if" ] || return 1
	[ "$(uci -q get "network.$_ri_if.auto")" != 0 ] || return 1
	[ "$(uci -q get "network.$_ri_if.disabled")" != 1 ] || return 1
	[ "$(uci -q get "network.$_ri_if.proto")" = "$PROFILE_PROTO" ] || return 1
	dev=$(uci -q get "network.$_ri_if.device")
	case "${dev#/dev/cdc-wdm}" in ''|*[!0-9]*) return 1 ;; esac
	for node in /sys/bus/usb/devices/"$_bs_am":*/usbmisc/"${dev##*/}"; do
		[ -d "$node" ] && break
	done
	[ -d "$node" ] && [ -c "$dev" ] || return 1
	st=$(ifstatus "$_ri_if" 2>/dev/null) || return 1
	[ "$(printf '%s' "$st" | jsonfilter -e '@.proto' -e '@.up' -e '@.pending' -e '@.autostart')" = "$PROFILE_PROTO
true
false
true" ] || return 1
	c4=$(printf '%s' "$st" | jsonfilter -e '@.data.cid_4' 2>/dev/null)
	c6=$(printf '%s' "$st" | jsonfilter -e '@.data.cid_6' 2>/dev/null)
	case "$c4$c6" in ''|*[!0-9]*) return 1 ;; esac
	printf '%s %s %s\n' "$dev" "$c4" "$c6"
}

_ri_wds_recover() {
	local session cid answer delay
	case "$PROFILE_PROTO:$PROFILE_OWNER" in qmi:direct|qmiraw:direct) ;; *) return 0 ;; esac
	_ri_claim || return 0
	[ -z "$_AT_LOCK_HELD" ] || at_unlock
	session=$(_ri_wds_session) || return 0
	set -- $session
	[ "$#" -ge 2 ] || return 0
	for delay in 3 2; do
		sleep "$delay"
		[ "$(_ri_wds_session)" = "$session" ] || return 0
		for cid in "$2" "$3"; do
			[ -n "$cid" ] || continue
			answer=$(uqmi -s -d "$1" -t 2000 --set-client-id "wds,$cid" --get-data-status 2>/dev/null) || return 0
			case "$answer" in '"disconnected"'|disconnected) ;; *) return 0 ;; esac
		done
	done
	[ "$(_ri_wds_session)" = "$session" ] || return 0
	logger -t 5gmodem "bands: $_ri_if lost its QMI data session after a radio change, reconnecting"
	_ri_cycle 6>"/tmp/5gmodem/reconnect.$_bs_sec.lock"
}

_bands_live() {
	case "$_BANDS_APPLY_LIVE" in 1|reconnect) return 0 ;; *) return 1 ;; esac
}
_bands_kick() {
	if [ "$_BANDS_APPLY_LIVE" = 1 ] && [ "$_BAND_RECOVERY" = wds ]; then
		_ri_wds_recover
	fi
	[ -n "$_MBIMP_IFACE" ] && : > "/tmp/5gmodem/${_MBIMP_KIND:-mbimp}-keeper.$_MBIMP_IFACE.kick"
}
_bands_after_write() {
	_bands_kick
	if [ "$_BANDS_APPLY_LIVE" = reconnect ]; then
		_reconnect_iface
		return
	fi
	[ -z "$_AT_LOCK_HELD" ] || at_unlock
	[ "$_BANDS_APPLY_LIVE" = 1 ] || /usr/share/5gmodem/reboot_modem.sh soft ${BANDS_ACTIVE_MODEM:+"for=$BANDS_ACTIVE_MODEM"}
}
_bands_flush() {
	rm -f /tmp/5gmodem/bands_* 2>/dev/null
}
_bands_qmi_mode() {
	[ "$1:$2" = mode:setmode ] && [ "$(profile_get "usb/$_AVIDPID" mode_via "" qmi direct "$_APROD")" = uqmi ] || return 2
	[ -n "$_bs_am" ] && [ "$_AMP" = "$_bs_am" ] || return 2
	_qm_if=$(uci -q get "5gmodem.$_bs_sec.network")
	case "$_qm_if" in ''|*[!A-Za-z0-9_]*) return 2 ;; esac
	[ "$(uci -q get "network.$_qm_if.proto")" = qmi ] || return 2
	[ "$(uci -q get "network.$_qm_if.modem_path")" = "$_bs_am" ] || return 2
	uqmi --help 2>&1 | grep -q 'Available modes:.*5gnr' || return 2
	case "$3" in
		0) _qm_modes=all ;;
		1) _qm_modes=umts ;;
		2) _qm_modes=lte ;;
		3) _qm_modes=lte,5gnr ;;
		4) _qm_modes=5gnr ;;
		*) echo "Unsupported mode"; return 1 ;;
	esac
	_qm_pending=$(uci changes network) || return 1
	[ -z "$_qm_pending" ] || { echo "Apply pending network changes first"; return 1; }
	_qm_old=$(uci -q get "network.$_qm_if.modes")
	if ! uci -q set "network.$_qm_if.modes=$_qm_modes" || ! uci -q commit network; then
		uci -q revert "network.$_qm_if.modes"
		echo "Failed to save QMI mode"
		return 1
	fi
	BANDS_ACTIVE_MODEM="$_bs_am" _persist_mode "$3"
	_bands_flush
	at_unlock
	if ! ubus call network reload >/dev/null 2>&1; then
		echo "Failed to reload QMI interface; mode saved, retry applying it"
		return 1
	fi
	if [ "$_qm_old" = "$_qm_modes" ]; then
		ubus call "network.interface.$_qm_if" down >/dev/null 2>&1 &&
			ubus call "network.interface.$_qm_if" up >/dev/null 2>&1 || {
				echo "Failed to restart QMI interface; mode saved, retry applying it"
				return 1
			}
	fi
	return 0
}

# Some writers return 1 when the modem already holds the list (nothing written):
# that is not a rejection, so the saved choice stays.
_bands_same_now() {
	case "$1" in
		setbands)      _bsn_g=getbands;      _bsn_s=getsupportedbands ;;
		setbands5gnsa) _bsn_g=getbands5gnsa; _bsn_s=getsupportedbands5gnsa ;;
		setbands5gsa)  _bsn_g=getbands5gsa;  _bsn_s=getsupportedbands5gsa ;;
		*) return 1 ;;
	esac
	if [ "$2" = default ]; then _bsn_w=$("$_bsn_s" 2>/dev/null); else _bsn_w="$2"; fi
	_bsn_w=$(echo "$_bsn_w" | sed 's/:[^ ,]*//g' | tr ' ,' '\n\n' | grep -E '^[0-9]+$' | sort -n | uniq | tr '\n' ' ')
	_bsn_h=$("$_bsn_g" 2>/dev/null | sed 's/:[^ ,]*//g' | tr ' ,' '\n\n' | grep -E '^[0-9]+$' | sort -n | uniq | tr '\n' ' ')
	[ -n "$_bsn_h" ] && [ "$_bsn_h" = "$_bsn_w" ]
}

_bands_set_bg() {
	_bands_qmi_mode "$@"
	_sbg_qmi=$?
	[ "$_sbg_qmi" = 2 ] || return "$_sbg_qmi"
	(
		BANDS_ACTIVE_MODEM="$_bs_am"
		_sbg_how="$1"; shift
		case "$_sbg_how" in
			band)      _band_write "$@" || _bands_same_now "$@" || _unpersist_bands ;;
			after)     "$@" && { _bands_flush; _bands_after_write; } ;;
			mode)      "$@" && { _ri_mode="$2"; _persist_mode "$2"; _bands_flush; _bands_after_write; } ;;
			reconnect) "$@"; _bands_flush; _reconnect_iface ;;
			ulca)      "$@" && { _persist_ulca 1; _cfun_cycle; _bands_flush; _reconnect_iface; } ;;
			*)         "$@" ;;
		esac
		_bands_flush
	) >/dev/null 2>&1 </dev/null &
}

getcaenabled() {
	echo "Unsupported"
}

setcaenabled() {
	echo "Unsupported"; return 1
}

get256qam() {
	echo "Unsupported"
}

set256qam() {
	echo "Unsupported"
}

getulca() {
	echo "Unsupported"
}

setulca() {
	echo "Unsupported"
}

getantports() {
	echo "Unsupported"
}

case "$1" in restorebands) _bands_flush ;; esac

# mgmtjson = mgmtinfo, plus the vendor band data under "bands" when the source is
# vendor, so the page polls once. Without MM proto mgmtinfo is always vendor, so it
# is skipped. Band data comes from a normal "json" run and goes through its cache.
if [ "$1" = "mgmtjson" ]; then
	if [ "$(uci -q get "network.$(uci -q get "5gmodem.m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g').network").proto")" = modemmanager ] \
	   && command -v mmcli >/dev/null 2>&1; then
		_mj_o=$("$0" mgmtinfo ${BANDS_ACTIVE_MODEM:+"$BANDS_ACTIVE_MODEM"} 2>/dev/null)
		case "$_mj_o" in
			*'"source":"vendor"'*) : ;;
			*) printf '%s\n' "$_mj_o"; exit 0 ;;
		esac
	fi
	_mj_o=$("$0" json ${BANDS_ACTIVE_MODEM:+"$BANDS_ACTIVE_MODEM"} 2>/dev/null)
	# not JSON (port busy text): no "bands", the page asks json itself as before
	case "$_mj_o" in
		'{'*'}') printf '{"source":"vendor","bands":%s}\n' "$_mj_o" ;;
		*)       echo '{"source":"vendor"}' ;;
	esac
	exit 0
fi

_BJ_REFRESH=""; _BJ_FORCE=""
if [ "$1" = "jsonrefresh" ]; then
	if [ -n "$_BJ_INNER" ]; then _BJ_REFRESH=1; else _BJ_FORCE=1; fi
	set -- json
fi
if [ "$1" = "json" ]; then
	_BJAM=$(active_modem)
	# The bridge already caches status per USB device, gateway and login.
	# A missing lease, a busy request or a login in progress says nothing
	# about band support. Never reuse the five-minute AT cache here.
	if [ -d "/sys/bus/usb/devices/$_BJAM" ] &&
	   ( . /usr/share/5gmodem/lib.sh; openstick_netdev "/sys/bus/usb/devices/$_BJAM" >/dev/null ); then
		/usr/share/5gmodem/openstick.sh "$_BJAM" bands || echo '{"pending":1}'
		exit 0
	fi
fi
if [ "$1" = "json" ] && [ -z "$_BJ_REFRESH" ]; then
	_BJF="/tmp/5gmodem/bands_$_BJAM"
	_BJT=$(cat "$_BJF.t" 2>/dev/null)
	case "$_BJT" in ''|*[!0-9]*) _BJT="" ;; esac
	_BJIF=$(uci -q get "5gmodem.m_$(echo "$_BJAM" | sed 's/[^A-Za-z0-9]/_/g').network" 2>/dev/null)
	[ -n "$_BJIF" ] || _BJIF=$(_global_opt network 2>/dev/null)
	_BJP=$(uci -q get "network.$_BJIF.proto" 2>/dev/null)
	_BJMDL=$(uci -q get "5gmodem.m_$(echo "$_BJAM" | sed 's/[^A-Za-z0-9]/_/g').model" 2>/dev/null)
	_BJCM=$(cat "$_BJF.m" 2>/dev/null)
	_BJTTL=300
	if [ "$_BJP" = "mbimp" ] && grep -q '"readonly": *1' "$_BJF" 2>/dev/null; then
		_BJTTL=15
	fi
	grep -Eq '"(nolive|retry3g)": *1' "$_BJF" 2>/dev/null && _BJTTL=15
	_bj_idok() {
		[ -s "$_BJF" ] && [ "$_BJP" = "$(cat "$_BJF.p" 2>/dev/null)" ] \
		   && { _bjc=$(cat "$_BJF.m" 2>/dev/null); [ -z "$_BJMDL" ] || [ -z "$_bjc" ] || [ "$_BJMDL" = "$_bjc" ]; }
	}
	if [ -z "$_BJ_FORCE" ] && [ -s "$_BJF" ] && [ -n "$_BJT" ] \
	   && [ "$_BJP" = "$(cat "$_BJF.p" 2>/dev/null)" ] \
	   && { [ -z "$_BJMDL" ] || [ -z "$_BJCM" ] || [ "$_BJMDL" = "$_BJCM" ]; } \
	   && [ "$(( $(cut -d. -f1 /proc/uptime) - _BJT ))" -lt "$_BJTTL" ]; then
		cat "$_BJF"
		exit 0
	fi
	_bj_t0=$(cut -d. -f1 /proc/uptime)
	while ! mkdir "$_BJF.lk" 2>/dev/null; do
		_bj_now=$(cut -d. -f1 /proc/uptime)
		_bj_lt=$(cat "$_BJF.lk/t" 2>/dev/null)
		case "$_bj_lt" in ''|*[!0-9]*) _bj_lt="$_bj_now" ;; esac
		if [ $((_bj_now - _bj_lt)) -ge 120 ]; then rm -rf "$_BJF.lk"; continue; fi
		if [ ! -d "$_BJF.lk" ] && [ $((_bj_now - _bj_t0)) -lt 20 ]; then
			_bj_ct=$(cat "$_BJF.t" 2>/dev/null)
			case "$_bj_ct" in ''|*[!0-9]*) _bj_ct=0 ;; esac
			[ "$_bj_ct" -ge "$_bj_t0" ] && _bj_idok && { cat "$_BJF"; exit 0; }
			continue
		fi
		if [ $((_bj_now - _bj_t0)) -ge 20 ]; then
			if _bj_idok; then cat "$_BJF"; else echo '{}'; fi
			exit 0
		fi
		sleep 1
	done
	cut -d. -f1 /proc/uptime > "$_BJF.lk/t"
	trap 'rm -rf "$_BJF.lk"' EXIT
	trap 'exit 143' INT TERM HUP
	# rc 3: the port was busy and the inner run gave back the old cache; do not stamp it as fresh
	_o=$(_BJ_INNER=1 "$0" jsonrefresh ${BANDS_ACTIVE_MODEM:+"$BANDS_ACTIVE_MODEM"} 2>/dev/null)
	_bj_rc=$?
	_BJAM2=$(active_modem)
	case "$_o" in
		'{'*) if [ "$_BJAM2" = "$_BJAM" ] && [ "$_bj_rc" != 3 ]; then
		          printf '%s\n' "$_o" > "$_BJF.tmp" && mv "$_BJF.tmp" "$_BJF"
		          cut -d. -f1 /proc/uptime > "$_BJF.t"
		          printf '%s\n' "$_BJP" > "$_BJF.p"
		          printf '%s\n' "$_BJMDL" > "$_BJF.m"
		      fi
		      printf '%s\n' "$_o" ;;
		*)    printf '%s\n' "$_o" ;;
	esac
	exit 0
fi

_sa_resfile() {
	printf '/tmp/5gmodem/bandapply_%s.res\n' "$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
}
_sa_islist() {
	case "$1" in
		default) return 0 ;;
		''|*[!0-9\ ]*) return 1 ;;
	esac
	case "$1" in *[0-9]*) return 0 ;; esac
	return 1
}
_sa_bad() {
	logger -t 5gmodem "bands: invalid setall argument - rejected"
	echo "bad arguments"
	exit 2
}
_sa_res_write() {
	_srw_f=$(_sa_resfile)
	if [ "$1" != "running" ]; then
		case "$(cat "$_srw_f" 2>/dev/null)" in
			*"\"id\":\"$_SA_ID\""*) : ;;
			*) return 0 ;;
		esac
	fi
	printf '{"id":"%s","state":"%s","takeover":%s,"applied":[%s],"failed":[%s]}\n' \
		"$_SA_ID" "$1" "${_SA_TAKEOVER:-0}" "$_SA_OKJ" "$_SA_FAILJ" > "$_srw_f.tmp" 2>/dev/null \
		&& mv "$_srw_f.tmp" "$_srw_f" 2>/dev/null
}
_sa_fail_add() {
	_SA_FAILJ="${_SA_FAILJ}${_SA_FAILJ:+,}{\"what\":\"$1\",\"why\":\"$2\",\"arg\":\"$3\"}"
}
if [ "$1" = "applyresult" ]; then
	_ar_f=$(_sa_resfile)
	if [ -s "$_ar_f" ]; then cat "$_ar_f"; else echo '{"state":"none"}'; fi
	exit 0
fi
if [ "$1" = "setall" ]; then
	_SA_MODE=""; _SA_LTE=""; _SA_NSA=""; _SA_SA=""; _SA_3G=""; _SA_2G=""
	_SA_OKJ=""; _SA_FAILJ=""; _SA_TAKEOVER=0
	_SA_ID="$$"
	shift
	for _sa_a in "$@"; do
		case "$_sa_a" in *=*) : ;; *) _sa_bad ;; esac
		_sa_k="${_sa_a%%=*}"; _sa_v="${_sa_a#*=}"
		case "$_sa_k" in
			mode)
				case "$_sa_v" in *[!0-9]*) _sa_bad ;; esac
				_SA_MODE="$_sa_v" ;;
			lte|nsa|sa|3g|2g)
				if [ -n "$_sa_v" ]; then _sa_islist "$_sa_v" || _sa_bad; fi
				case "$_sa_k" in
					lte) _SA_LTE="$_sa_v" ;;
					nsa) _SA_NSA="$_sa_v" ;;
					sa)  _SA_SA="$_sa_v" ;;
					3g)  _SA_3G="$_sa_v" ;;
					2g)  _SA_2G="$_sa_v" ;;
				esac ;;
			*) _sa_bad ;;
		esac
	done
	set -- setall
	if [ -z "$_SA_MODE$_SA_LTE$_SA_NSA$_SA_SA$_SA_3G$_SA_2G" ]; then
		echo "nothing to apply"
		exit 2
	fi
fi

_bs_am=$(active_modem)
_bs_sec="m_$(echo "$_bs_am" | sed 's/[^A-Za-z0-9]/_/g')"
_bs_at=$(uci -q get "5gmodem.$_bs_sec.at_port")
if [ -n "$_bs_am" ] &&
   ( . /usr/share/5gmodem/lib.sh; openstick_netdev "/sys/bus/usb/devices/$_bs_am" >/dev/null ); then
	_bs_openstick=/usr/share/5gmodem/openstick.sh
	case "$1" in
		getmode)
			"$_bs_openstick" "$_bs_am" bands | jsonfilter -e '@.currentmode' ;;
		getsupportedmodes)
			_bs_modes=$("$_bs_openstick" "$_bs_am" bands) || exit 1
			_bs_ids=$(printf '%s\n' "$_bs_modes" | jsonfilter -e '@.modes[*].id')
			for _bs_i in 1:Auto 8:2G 2:3G 4:4G; do
				printf '%s\n' "$_bs_ids" | grep -qxF "${_bs_i%%:*}" && printf '%s ' "$_bs_i"
			done
			echo ;;
		setmode)
			"$_bs_openstick" "$_bs_am" setmode "$2" >/dev/null || exit 1
			_bands_flush
			echo ok ;;
		setall)
			_sa_res_write running
			[ -z "$_SA_2G" ] || _sa_fail_add 2g unsupported ""
			[ -z "$_SA_NSA" ] || _sa_fail_add nsa unsupported ""
			[ -z "$_SA_SA" ] || _sa_fail_add sa unsupported ""
			if [ -n "$_SA_MODE" ]; then
				if "$_bs_openstick" "$_bs_am" setmode "$_SA_MODE" >/dev/null; then
					_SA_OKJ='"mode"'
					_bands_flush
				else
					_sa_fail_add mode rejected ""
				fi
			fi
			if [ -n "$_SA_LTE$_SA_3G" ]; then
				if "$_bs_openstick" "$_bs_am" setbands "$_SA_LTE" "$_SA_3G" >/dev/null; then
					[ -z "$_SA_LTE" ] || _SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"lte\""
					[ -z "$_SA_3G" ] || _SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"3g\""
				else
					[ -z "$_SA_LTE" ] || _sa_fail_add lte rejected ""
					[ -z "$_SA_3G" ] || _sa_fail_add 3g rejected ""
				fi
				_bands_flush
			fi
			_sa_res_write done
			cat "$(_sa_resfile)" ;;
		applyresult) [ ! -f "$(_sa_resfile)" ] || cat "$(_sa_resfile)" ;;
		*) exit 1 ;;
	esac
	exit $?
fi
if [ "$_bs_am" = mt60 ] && [ -d /sys/class/net/ccmni0 ] \
   && [ -x /usr/share/5gmodem/mt60-bands.sh ]; then
	_bs_native=/usr/share/5gmodem/mt60-bands.sh
	case "$1" in
		setall|setbands|setbands2g|setbands3g)
			_bs_lock=/tmp/5gmodem/mt60-band-write
			mkdir "$_bs_lock" 2>/dev/null || { echo "Modem configuration is busy"; exit 1; }
			trap 'rmdir "$_bs_lock"' EXIT
			trap 'exit 143' INT TERM HUP ;;
	esac
	case "$1" in
		json|getbands|getsupportedbands|getbands2g|getbands3g|getsupportedbands2g|getsupportedbands3g) exec "$_bs_native" "$1" ;;
		setbands|setbands2g|setbands3g)
			"$_bs_native" "$1" "$2" >/dev/null || exit 1
			_bands_flush
			echo ok; exit 0 ;;
		setall)
			_sa_res_write running
			if [ -n "$_SA_LTE" ]; then
				if "$_bs_native" setbands "$_SA_LTE"; then _SA_OKJ='"lte"'
				else _sa_fail_add lte rejected ""; fi
			fi
			[ -z "$_SA_MODE" ] || _sa_fail_add mode unsupported ""
			[ -z "$_SA_NSA" ] || _sa_fail_add nsa unsupported ""
			[ -z "$_SA_SA" ] || _sa_fail_add sa unsupported ""
			if [ -n "$_SA_2G$_SA_3G" ]; then
				if _native_result=$("$_bs_native" legacy "$_SA_2G" "$_SA_3G"); then
					[ -z "$_SA_2G" ] || _SA_OKJ="${_SA_OKJ:+$_SA_OKJ,}\"2g\""
					[ -z "$_SA_3G" ] || _SA_OKJ="${_SA_OKJ:+$_SA_OKJ,}\"3g\""
				else
					_native_error=$(printf '%s' "$_native_result" | jsonfilter -e '@.error' 2>/dev/null)
					case "$_native_error" in restore_not_confirmed|write_not_confirmed|radio_unavailable|invalid_bands|expired) ;; *) _native_error=rejected ;; esac
					[ -z "$_SA_2G" ] || _sa_fail_add 2g "$_native_error" ""
					[ -z "$_SA_3G" ] || _sa_fail_add 3g "$_native_error" ""
				fi
			fi
			_bands_flush
			_sa_res_write done
			cat "$(_sa_resfile)" 2>/dev/null
			exit 0 ;;
		mgmtinfo) echo '{"source":"vendor"}'; exit 0 ;;
		*) echo "Unsupported"; exit 0 ;;
	esac
fi
_mtk_rat_json() {
	_mrj=$("$_HL" "${3:-mtkbands}$1" "$2" 2>/dev/null)
	_mrj_s=${_mrj%%|*}
	[ -n "$_mrj_s" ] || return 0
	printf ', "supported%s": [' "$1"
	_f=1
	for _b in $_mrj_s; do
		[ "$_f" = 1 ] || printf ','
		_f=0
		printf '{"band":%s}' "$_b"
	done
	printf '], "enabled%s": [%s]' "$1" "$(echo ${_mrj#*|} | tr ' ' ',')"
}
if [ -n "$_bs_am" ] && [ "$(uci -q get "5gmodem.$_bs_sec.kind")" = tether ] \
   && ( . /usr/share/5gmodem/lib.sh 2>/dev/null; android_tether_path "$_bs_am" ) && [ -f /usr/share/5gmodem/android.sh ]; then
	# Android phone over USB: network mode and bands of the active data SIM (see docs/modems/android-phones.md).
	RES=/usr/share/5gmodem
	. "$RES/android.sh"
	if android_legacy_usb "$_bs_am"; then
		case "$1" in
			json)
				if _bs_mode=$("$RES/hilink.sh" msmweb mode "$_bs_am"); then
					printf '{"source":"vendor","nobandctl":1,"currentmode":"%s","modes":[{"id":"1","label":"Auto"},{"id":"4","label":"4G"},{"id":"2","label":"3G"}]}\n' "$_bs_mode"
				else
					echo '{"nolive":1,"nobandctl":1}'
				fi ;;
			mgmtinfo) echo '{"source":"vendor"}' ;;
			getsupportedmodes) echo '1:Auto 4:4G 2:3G' ;;
			getmode) "$RES/hilink.sh" msmweb mode "$_bs_am" ;;
			setmode)
				if "$RES/hilink.sh" msmweb setmode "$_bs_am" "$2"; then
					_bands_flush; echo ok
				else
					echo 'Network mode change failed'; exit 1
				fi ;;
			restorebands) ;;
			*) exit 1 ;;
		esac
		exit $?
	fi
	_bs_amodel=$(uci -q get "5gmodem.$_bs_sec.model" | tr -d '\\"\r\n')
	case "$1" in
		# No answer without USB debugging; nolive keeps it cached for seconds, so bands show up soon after it is allowed.
		json)              android_radio_json "$_bs_am" "$_bs_amodel" || echo '{"nolive":1,"needadb":1}'; exit 0 ;;
		mgmtinfo)          echo '{"source":"vendor"}'; exit 0 ;;
		getsupportedmodes) echo "1:Auto 8:2G 2:3G 4:4G 20:4G/5G"; exit 0 ;;
		getmode)           android_radio_json "$_bs_am" "" | jsonfilter -e '@.currentmode'; exit 0 ;;
		restorebands)      exit 0 ;;
		setmode)
			case "$2" in ''|*[!0-9]*) echo "bad mode"; exit 2 ;; esac
			_bs_out=$(android_set_mode "$_bs_am" "$2") && { _bands_flush; echo ok; exit 0; }
			_bands_flush
			printf '%s\n' "$(printf '%s' "$_bs_out" | jsonfilter -e '@.error' 2>/dev/null)"
			exit 1 ;;
		setall)
			if [ -n "$_SA_LTE$_SA_NSA$_SA_3G$_SA_2G" ]; then
				android_set_bands "$_bs_am" "$_SA_LTE" "$_SA_NSA" "$_SA_3G" "$_SA_2G"
				_sa_rc=$?
				for _sa_k in lte nsa 3g 2g; do
					case "$_sa_k" in lte) _sa_v=$_SA_LTE ;; nsa) _sa_v=$_SA_NSA ;; 3g) _sa_v=$_SA_3G ;; 2g) _sa_v=$_SA_2G ;; esac
					[ -n "$_sa_v" ] || continue
					case "$_sa_rc" in
						0) _SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"$_sa_k\"" ;;
						2) _sa_fail_add "$_sa_k" badband "" ;;
						*) _sa_fail_add "$_sa_k" rejected "" ;;
					esac
				done
			fi
			[ -z "$_SA_SA" ] || _sa_fail_add sa unsupported ""
			if [ -n "$_SA_MODE" ]; then
				if android_set_mode "$_bs_am" "$_SA_MODE" >/dev/null; then
					_SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"mode\""
				else
					_sa_fail_add mode rejected ""
				fi
			fi
			_bands_flush
			_sa_res_write running
			_sa_res_write done
			cat "$(_sa_resfile)" 2>/dev/null
			exit 0 ;;
		*)                 echo "Unsupported"; exit 0 ;;
	esac
fi
if [ "$_bs_am" = ccci ]; then
	_HL=/usr/share/5gmodem/hilink.sh
	case "$1" in
		json)
			_bs_mb=$("$_HL" mtkbands ccci 2>/dev/null)
			printf '{ "modem": "%s", "currentmode": "%s", "modes": [' \
				"$(uci -q get "5gmodem.$_bs_sec.model" | tr -d '\\"\r\n')" \
				"$("$_HL" mtkgetmode ccci 2>/dev/null | tr -cd '0-9')"
			printf '{"id":"1","label":"Auto"},{"id":"8","label":"2G"},{"id":"2","label":"3G"},{"id":"4","label":"4G"}'
			if [ -n "$_bs_mb" ]; then
				printf '], "supported": ['
				_f=1
				for _b in ${_bs_mb%%|*}; do
					[ "$_f" = 1 ] || printf ','
					_f=0
					printf '{"band":%s,"txt":"B%s"}' "$_b" "$_b"
				done
				printf '], "enabled": [%s]' "$(echo ${_bs_mb#*|} | tr ' ' ',')"
				_mtk_rat_json 3g ccci
				_mtk_rat_json 2g ccci
				printf ' }\n'
			else
				_bs_np=""
				[ -x /usr/share/5gmodem/mtk/usock-armv7 ] || _bs_np=', "needpkg": "5gmodem-mtk-at"'
				printf '], "supported": [ ], "enabled": [ ], "nobandctl": 1%s }\n' "$_bs_np"
			fi
			exit 0 ;;
		getbands)          _bs_mb=$("$_HL" mtkbands ccci); echo "${_bs_mb#*|}"; exit 0 ;;
		getsupportedbands) _bs_mb=$("$_HL" mtkbands ccci); echo "${_bs_mb%%|*}"; exit 0 ;;
		setbands)          "$_HL" mtksetbands "$2" ccci; _bands_flush; exit 0 ;;
		getmode)           "$_HL" mtkgetmode ccci; exit 0 ;;
		getsupportedmodes) echo "1:Auto 8:2G 2:3G 4:4G"; exit 0 ;;
		setmode)           "$_HL" mtksetmode "$2" ccci; _bands_flush; exit 0 ;;
		setbands3g)        "$_HL" mtksetbands3g "$2" ccci; _bands_flush; exit 0 ;;
		setbands2g)        "$_HL" mtksetbands2g "$2" ccci; _bands_flush; exit 0 ;;
		setall)
			_sa_z() {
				case "$("$_HL" "$2" "$3" ccci 2>/dev/null)" in
					*'"success":true'*) _SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"$1\"" ;;
					*) _sa_fail_add "$1" rejected "" ;;
				esac
			}
			[ -z "$_SA_MODE" ] || _sa_z mode mtksetmode "$_SA_MODE"
			[ -z "$_SA_LTE" ] || _sa_z lte mtksetbands "$_SA_LTE"
			[ -z "$_SA_3G" ] || _sa_z 3g mtksetbands3g "$_SA_3G"
			[ -z "$_SA_2G" ] || _sa_z 2g mtksetbands2g "$_SA_2G"
			[ -z "$_SA_NSA" ] || _sa_fail_add nsa unsupported ""
			[ -z "$_SA_SA" ] || _sa_fail_add sa unsupported ""
			_bands_flush
			_sa_res_write running
			_sa_res_write done
			cat "$(_sa_resfile)" 2>/dev/null
			exit 0 ;;
		mgmtinfo)          echo '{"source":"vendor"}'; exit 0 ;;
		*)                 echo "Unsupported"; exit 0 ;;
	esac
fi
. /usr/share/5gmodem/atlock.sh
. /usr/share/5gmodem/modem/catalog.sh
_bs_lock_wait=15
case "$1:$2" in
	restorebands:prepare-fm350) _bs_lock_wait=2 ;;
	restorebands:retry-fm350) _bs_lock_wait=5 ;;
esac
if [ -n "$_bs_at" ] && ! at_lock "$_bs_at" "$_bs_lock_wait" && [ "$(uci -q get "5gmodem.$_bs_sec.kind")" != hilink ]; then
	case "$1" in
		mgmtinfo|getsupportedmodes|applyresult) : ;;
		restorebands)
			case "$2" in prepare-fm350|retry-fm350) exit 4 ;; esac
			profile_at_blocked "$_bs_am" "$_bs_at" && exit 4
			at_lock "$_bs_at" 45 || logger -t 5gmodem "bands: port $_bs_at still busy, restoring bands without the queue" ;;
		json)
			_bs_cf="/tmp/5gmodem/bands_$_bs_am"
			[ -s "$_bs_cf" ] && { cat "$_bs_cf"; [ -n "$_BJ_INNER" ] && exit 3; exit 0; }
			echo "AT port $_bs_at is busy"
			exit 1 ;;
		*)
			echo "AT port $_bs_at is busy, try again later"
			exit 1 ;;
	esac
fi
_bands_hilink_api() {
	local api
	api=$(uci -q get "5gmodem.$_bs_sec.hl_api")
	[ -z "$api" ] || { printf '%s' "$api"; return 0; }
	[ -z "$_bs_at" ] || return 0
	[ "$(uci -q get "5gmodem.$_bs_sec.kind")" = hilink ] || return 0
	# Older configurations may lack the API classification although metrics work.
	case "$_bs_web" in
		mt60) printf zte ;;
		zte|yota-zte) /usr/share/5gmodem/hilink.sh probe "$_bs_am" 2>/dev/null | jsonfilter -e '@.classify' 2>/dev/null ;;
	esac
}
_bs_web=""
if [ -n "$_bs_am" ] && [ "$(uci -q get "5gmodem.$_bs_sec.kind")" = hilink ]; then
	_bs_web=$(
		. /usr/share/5gmodem/lib.sh
		usb_web_profile "$(uci -q get "5gmodem.$_bs_sec.vidpid")" "$(uci -q get "5gmodem.$_bs_sec.product")" && printf '%s' "$USB_WEB_API"
	)
fi
_bs_hl_api=$(_bands_hilink_api)
if [ -n "$_bs_am" ] && [ -z "$_bs_at" ] && [ "$(uci -q get "5gmodem.$_bs_sec.kind")" = hilink ] \
   && [ "$_bs_hl_api" = zte ]; then
	_HL=/usr/share/5gmodem/hilink.sh
	_bs_mtk=""; _bs_zrat=""; _bs_bandget=""; _bs_bandset=""
	case "$(profile_get "$(uci -q get "5gmodem.$_bs_sec.vidpid")" web_radio)" in
		mtk)
			if ( . /usr/share/5gmodem/lib.sh; olax_mt60_usb "$_bs_am" ); then
				_bs_bandget=mt60bands; _bs_bandset=mt60setbands
			else
				_bs_mtk=1; _bs_bandget=mtkbands; _bs_bandset=mtksetbands
			fi ;;
	esac
	if [ -z "$_bs_bandget" ]; then
		_bs_zrat=1; _bs_bandget=ztebands; _bs_bandset=ztesetbands
	fi
	# The band lock fields alone do not describe the available RATs.
	_bs_no_gsm=""
	if [ -n "$_bs_zrat" ]; then
		case "$(uci -q get "5gmodem.$_bs_sec.model")" in *MF79RU*) _bs_no_gsm=1 ;; esac
	fi
	case "$1" in
		json)
			_bs_mb=""; [ -n "$_bs_bandget" ] && _bs_mb=$("$_HL" "$_bs_bandget" "$_bs_am" 2>/dev/null)
			printf '{ "modem": "%s", "currentmode": "%s", "modes": [' \
				"$(uci -q get "5gmodem.$_bs_sec.model" | tr -d '\\"\r\n')" \
				"$("$_HL" zgetmode "$_bs_am" 2>/dev/null | tr -cd '0-9')"
			if [ -n "$_bs_no_gsm" ]; then
				printf '{"id":"1","label":"Auto"},{"id":"2","label":"3G"},{"id":"4","label":"4G"}'
			else
				printf '{"id":"1","label":"Auto"},{"id":"8","label":"2G"},{"id":"2","label":"3G"},{"id":"4","label":"4G"}'
			fi
			if [ -n "$_bs_mb" ]; then
				printf '], "supported": ['
				_f=1
				for _b in ${_bs_mb%%|*}; do
					[ "$_f" = 1 ] || printf ','
					_f=0
					printf '{"band":%s,"txt":"B%s"}' "$_b" "$_b"
				done
				printf '], "enabled": [%s]' "$(echo ${_bs_mb#*|} | tr ' ' ',')"
				[ -z "$_bs_mtk" ] || { _mtk_rat_json 3g "$_bs_am"; _mtk_rat_json 2g "$_bs_am"; }
				[ -z "$_bs_zrat" ] || _mtk_rat_json 3g "$_bs_am" ztebands
				printf ' }\n'
			else
				_bs_np=""
				[ -n "$_bs_mtk" ] && [ ! -x /usr/share/5gmodem/mtk/usock-armv7 ] && _bs_np=', "needpkg": "5gmodem-mtk-at"'
				printf '], "supported": [ ], "enabled": [ ], "nobandctl": 1%s }\n' "$_bs_np"
			fi
			exit 0 ;;
		getbands)          [ -n "$_bs_bandget" ] && { _bs_mb=$("$_HL" "$_bs_bandget" "$_bs_am"); echo "${_bs_mb#*|}"; }; exit 0 ;;
		getsupportedbands) [ -n "$_bs_bandget" ] && { _bs_mb=$("$_HL" "$_bs_bandget" "$_bs_am"); echo "${_bs_mb%%|*}"; }; exit 0 ;;
		setbands)
			[ -n "$_bs_bandset" ] || { _bands_flush; exit 0; }
			"$_HL" "$_bs_bandset" "$2" "$_bs_am" || { [ "$_bs_bandset" = mtksetbands ] || exit 1; }
			_bands_flush; exit 0 ;;
		getmode)           "$_HL" zgetmode "$_bs_am"; exit 0 ;;
		getsupportedmodes) if [ -n "$_bs_no_gsm" ]; then echo "1:Auto 2:3G 4:4G"; else echo "1:Auto 8:2G 2:3G 4:4G"; fi; exit 0 ;;
		setmode)           "$_HL" zsetmode "$2" "$_bs_am"; _bands_flush; exit 0 ;;
		setbands3g)
			if [ -n "$_bs_mtk" ]; then "$_HL" mtksetbands3g "$2" "$_bs_am"
			elif [ -n "$_bs_zrat" ]; then "$_HL" ztesetbands3g "$2" "$_bs_am" || exit 1; fi
			_bands_flush; exit 0 ;;
		setbands2g)        [ -n "$_bs_mtk" ] && "$_HL" mtksetbands2g "$2" "$_bs_am"; _bands_flush; exit 0 ;;
		setall)
			_sa_z() {
				case "$("$_HL" "$2" "$3" "$_bs_am" 2>/dev/null)" in
					*'"success":true'*) _SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"$1\"" ;;
					*) _sa_fail_add "$1" rejected "" ;;
				esac
			}
			[ -z "$_SA_MODE" ] || _sa_z mode zsetmode "$_SA_MODE"
			if [ -n "$_SA_LTE" ]; then
				if [ -n "$_bs_bandset" ]; then _sa_z lte "$_bs_bandset" "$_SA_LTE"; else _sa_fail_add lte unsupported ""; fi
			fi
			if [ -n "$_SA_3G" ]; then
				if [ -n "$_bs_mtk" ]; then _sa_z 3g mtksetbands3g "$_SA_3G"; elif [ -n "$_bs_zrat" ]; then _sa_z 3g ztesetbands3g "$_SA_3G"; else _sa_fail_add 3g unsupported ""; fi
			fi
			if [ -n "$_SA_2G" ]; then
				if [ -n "$_bs_mtk" ]; then _sa_z 2g mtksetbands2g "$_SA_2G"; else _sa_fail_add 2g unsupported ""; fi
			fi
			[ -z "$_SA_NSA" ] || _sa_fail_add nsa unsupported ""
			[ -z "$_SA_SA" ] || _sa_fail_add sa unsupported ""
			_bands_flush
			_sa_res_write running
			_sa_res_write done
			cat "$(_sa_resfile)" 2>/dev/null
			exit 0 ;;
		mgmtinfo)          echo '{"source":"vendor"}'; exit 0 ;;
		*)                 echo "Unsupported"; exit 0 ;;
	esac
fi
if [ -n "$_bs_am" ] && [ "$(uci -q get "5gmodem.$_bs_sec.kind")" = "hilink" ] \
   && ! case "$_bs_web" in zte|yota-zte|at) true ;; *) false ;; esac \
   && [ "$_bs_hl_api" != zte ]; then
	_HL=/usr/share/5gmodem/hilink.sh
	_bs_full=$(uci -q get "5gmodem.$_bs_sec.band_full")
	if [ -z "$_bs_full" ] && [ -n "$_bs_at" ] && [ -c "$_bs_at" ]; then
		_bs_full=$(RES="/usr/share/5gmodem/modemband"; . "$RES/$(uci -q get "5gmodem.$_bs_sec.vidpid" | tr -d ':')" 2>/dev/null; _DEVICE="$_bs_at"; getsupportedbands 2>/dev/null)
		[ -n "$_bs_full" ] && { uci -q set "5gmodem.$_bs_sec.band_full=$_bs_full"; uci -q commit 5gmodem; }
	fi
	[ -n "$_bs_full" ] || [ "$_bs_web" != asr ] \
		|| _bs_full=$("$_HL" supbands "$_bs_am" 2>/dev/null)
	_en=$("$_HL" getbands "$_bs_am" 2>/dev/null)
	_sup="$_bs_full"; [ -n "$_sup" ] || _sup="$_en"
	case "$1" in
		json)
			_cm=$("$_HL" getmode "$_bs_am" 2>/dev/null)
			_sup3g=$("$_HL" supbands3g "$_bs_am" 2>/dev/null)
			_en3g=""; [ -n "$_sup3g" ] && _en3g=$("$_HL" getbands3g "$_bs_am" 2>/dev/null)
			_sup2g=$("$_HL" supbands2g "$_bs_am" 2>/dev/null)
			_en2g=""; [ -n "$_sup2g" ] && _en2g=$("$_HL" getbands2g "$_bs_am" 2>/dev/null)
			_bs_mdl=$(uci -q get "5gmodem.$_bs_sec.model" | tr -d '\\"\r\n')
			_cm=$(printf '%s' "$_cm" | tr -d '\\"\r\n')
			printf '{ "modem": "%s", "currentmode": "%s", "modes": [' \
				"$_bs_mdl" "$_cm"
			printf '{"id":"1","label":"Auto"},{"id":"8","label":"2G"},{"id":"2","label":"3G"},{"id":"4","label":"4G"}'
			printf '], "supported": ['
			_f=1
			for _b in $_sup; do
				[ "$_f" = 1 ] || printf ','
				_f=0
				printf '{"band":%s,"txt":"B%s"}' "$_b" "$_b"
			done
			printf '], "enabled": [%s]' "$(echo $_en | tr ' ' ',')"
			if [ -n "$_sup3g" ]; then
				printf ', "supported3g": ['
				_f3=1
				for _b in $_sup3g; do
					[ "$_f3" = 1 ] || printf ','
					_f3=0
					printf '{"band":%s}' "$_b"
				done
				printf '], "enabled3g": [%s]' "$(echo $_en3g | tr ' ' ',')"
			fi
			if [ -n "$_sup2g" ]; then
				printf ', "supported2g": ['
				_f2=1
				for _b in $_sup2g; do
					[ "$_f2" = 1 ] || printf ','
					_f2=0
					printf '{"band":%s}' "$_b"
				done
				printf '], "enabled2g": [%s]' "$(echo $_en2g | tr ' ' ',')"
			fi
			printf ' }\n'
			exit 0 ;;
		getbands)          echo "$_en"; exit 0 ;;
		getsupportedbands) echo "$_sup"; exit 0 ;;
		getmode)           "$_HL" getmode "$_bs_am"; exit 0 ;;
		getsupportedmodes) echo "1:Auto 8:2G 2:3G 4:4G"; exit 0 ;;
		setbands)
			"$_HL" setbands "$2" "$_bs_am"
			( unset _AT_LOCK_HELD; sleep 8; /usr/share/5gmodem/modemswitch.sh autosetup "$_bs_am" ) >/dev/null 2>&1 </dev/null 8>&- &
			exit 0 ;;
		setmode)
			"$_HL" setmode "$2" "$_bs_am"
			( unset _AT_LOCK_HELD; sleep 8; /usr/share/5gmodem/modemswitch.sh autosetup "$_bs_am" ) >/dev/null 2>&1 </dev/null 8>&- &
			exit 0 ;;
		setbands3g)
			"$_HL" setbands3g "$2" "$_bs_am"
			( unset _AT_LOCK_HELD; sleep 8; /usr/share/5gmodem/modemswitch.sh autosetup "$_bs_am" ) >/dev/null 2>&1 </dev/null 8>&- &
			exit 0 ;;
		setbands2g)
			"$_HL" setbands2g "$2" "$_bs_am"
			( unset _AT_LOCK_HELD; sleep 8; /usr/share/5gmodem/modemswitch.sh autosetup "$_bs_am" ) >/dev/null 2>&1 </dev/null 8>&- &
			exit 0 ;;
		setall)
			_sa_hl() {
				case "$("$_HL" "$2" "$3" "$_bs_am" 2>/dev/null)" in
					*'"success":true'*) _SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"$1\"" ;;
					*) _sa_fail_add "$1" rejected "" ;;
				esac
			}
			[ -z "$_SA_MODE" ] || _sa_hl mode setmode "$_SA_MODE"
			[ -z "$_SA_LTE" ] || _sa_hl lte setbands "$_SA_LTE"
			[ -z "$_SA_3G" ] || _sa_hl 3g setbands3g "$_SA_3G"
			[ -z "$_SA_2G" ] || _sa_hl 2g setbands2g "$_SA_2G"
			[ -z "$_SA_NSA" ] || _sa_fail_add nsa unsupported ""
			[ -z "$_SA_SA" ] || _sa_fail_add sa unsupported ""
			_sa_res_write running
			_sa_res_write done
			cat "$(_sa_resfile)" 2>/dev/null
			( unset _AT_LOCK_HELD; sleep 8; /usr/share/5gmodem/modemswitch.sh autosetup "$_bs_am" ) >/dev/null 2>&1 </dev/null 8>&- &
			sleep 1
			exit 0 ;;
		mgmtinfo)
			echo '{"source":"vendor"}'; exit 0 ;;
		*) echo "Unsupported"; exit 0 ;;
	esac
fi

RES="/usr/share/5gmodem/modemband"

_AMP="$_bs_am"
_AVIDPID=""; _APROD=""
if [ -n "$_AMP" ]; then
	_AREG=$(/usr/share/5gmodem/registry.sh path "$_AMP" 2>/dev/null)
	_AVIDPID=$(printf '%s' "$_AREG" | jsonfilter -e '@.vidpid' 2>/dev/null | tr -d ':')
	_APROD=$(printf '%s' "$_AREG" | jsonfilter -e '@.product' 2>/dev/null | head -1)
	case "$_AVIDPID" in *[!a-f0-9]*) _AVIDPID="" ;; esac
fi

# Probe only after acquiring the selected port and checking its actual owner.
# Profiles may reset _DEVICE when sourced. Preserve the verified port.
_band_load() {
	local _saved_device="$_DEVICE" _saved_ifs="$IFS"
	case "$1" in ''|*[!0-9a-zA-Z_.-]*|.*) return 1 ;; esac
	[ -f "$RES/$1" ] || return 1
	. "$RES/$1"
	IFS="$_saved_ifs"
	[ -z "$_saved_device" ] || _DEVICE="$_saved_device"
	_BAND_RECOVERY=$(profile_field "$_band_profile" band_recovery)
	case "$(profile_field "$_band_profile" band_access)" in read) _BAND_READONLY=1 ;; esac
	case "$(profile_field "$_band_profile" band_via)" in mmcli) _BAND_VIA=mmcli ;; esac
	_PROFILE_LOADED=1
}

_band_identity() {
	sms_tool -d "$_DEVICE" at "$1" 2>/dev/null | tr -d '\r' \
		| grep -vE '^(AT|OK|ERROR|\+(CME|CMS) ERROR|$)' | head -1
}

_band_resolve() {
	_band_profile=$(profile_resolve "$_band_key" "$1" "$2" "$PROFILE_PROTO" "$PROFILE_OWNER" "$_APROD" "$3")
	_found=$(profile_field "$_band_profile" bands)
}

_band_variant() {
	local model rev
	if [ "$_PORT_OK" = 1 ] && [ -n "$_DEVICE" ] && [ "$_AT_LOCK_HELD" = "${_DEVICE##*/}" ]; then
		command -v tty_no_at >/dev/null 2>&1 || . /usr/share/5gmodem/noatports.sh
		if ! tty_no_at "$_DEVICE"; then
			model=$(_band_identity AT+CGMM)
			_band_resolve "$model"
			if [ -n "$model" ] && { [ -z "$(profile_field "$_band_profile" variant)" ] ||
			   [ "$(profile_field "$_band_profile" short_model)" = 1 ]; }; then
				rev=$(_band_identity AT+CGMR)
				_band_resolve "$model" "$rev"
			fi
		fi
	fi
	# A generic sibling is also model-specific. Do not write to it just
	# because the selected port was busy or the identity query failed.
	if [ -z "$model" ] || ! _band_load "$_found"; then
		_PORT_OK=0; _DEVICE=""
	fi
}

# Older installations can lack a selected registry entry. Never mix a
# port from one device with the first matching profile on a different bus.
_band_single_usb() {
	local node vid pid code profile found product
	for node in /sys/bus/usb/devices/[0-9]*; do
		[ -r "$node/idVendor" ] && [ -r "$node/idProduct" ] || continue
		read -r vid < "$node/idVendor" || continue
		read -r pid < "$node/idProduct" || continue
		code="$vid$pid"
		product=
		[ ! -r "$node/product" ] || read -r product < "$node/product"
		profile=$(profile_resolve "usb/$code" "" "" "" "" "$product") || return 1
		case "$profile" in *bands=*|*variants=*) ;; *) [ -f "$RES/$code" ] || continue ;; esac
		[ -z "$found" ] || return 1
		found="${node##*/}"
		_AVIDPID=$code _APROD=$product
	done
	[ -n "$found" ] || return 1
	_AMP=$found
}

[ -n "$_AMP" ] || _band_single_usb
_band_pending=
if [ -n "$_AMP" ]; then
	_band_key="usb/$_AVIDPID"
	if [ -d "/sys/bus/pci/devices/${_AMP##*/}" ]; then
		_ASUB=$(cat "/sys/bus/pci/devices/${_AMP##*/}/subsystem_vendor" 2>/dev/null)
		_ASUB=${_ASUB#0x}
		_band_key="pci/$_AVIDPID"
		if [ -n "$_ASUB" ] && { [ -e "$RES/${_AVIDPID}_$_ASUB" ] || [ -n "$(profile_get "pci/${_AVIDPID}_$_ASUB" bands)" ]; }; then
			_band_key="${_band_key}_$_ASUB"
		fi
	else
		case "$_AMP" in ccci|*remoteproc*) _band_key="soc/$_AVIDPID" ;; esac
	fi
	profile_link "$_AMP" "$(printf '%s' "$_AREG" | jsonfilter -e '@.proto' 2>/dev/null)"
	_band_resolve
	if [ -n "$_found" ] && [ "$(profile_field "$_band_profile" probe)" = compal ] &&
	   [ "$(profile_field "$_band_profile" family)" != compal ]; then
		. /usr/share/5gmodem/iscompal.sh
		if is_compal "$_AMP"; then _band_resolve "" "" compal
		else _band_resolve "" "" foxconn; fi
	fi
	if [ -n "$(profile_field "$_band_profile" variants)" ] && [ -z "$(profile_field "$_band_profile" variant)" ]; then
		_band_pending=1
	else
		# Preserve standalone local profiles, without selecting regional siblings by glob.
		_band_load "${_found:-$_AVIDPID}"
	fi
fi

# After a reset the USB device may exist before its serial nodes. Retry
# discovery only, never a write, and never borrow another modem's port.
_band_wait_usb_at() {
	local node="/sys/bus/usb/devices/$_AMP" num port attempt=0 iface proto rc
	iface=$(uci -q get "5gmodem.$_bs_sec.network")
	proto=$(uci -q get "network.$iface.proto")
	case "$proto" in modemmanager|mbimp) . /usr/share/5gmodem/quirks.sh ;; esac
	read -r num < "$node/devnum" || return 1
	[ "$(cat "$node/idVendor")$(cat "$node/idProduct")" = "$_AVIDPID" ] || return 1
	port="$1"
	while [ "$attempt" -le 20 ]; do
		attempt=$((attempt + 1))
		if [ "$attempt" != 1 ]; then
			sleep 1
			port=$(uci -q get "5gmodem.$_bs_sec.at_port")
			[ -c "$port" ] || port=$(/usr/share/5gmodem/registry.sh path "$_AMP" | jsonfilter -e '@.at_port')
		fi
		[ "$(cat "$node/devnum")" = "$num" ] || return 1
		[ -c "$port" ] || continue
		[ "$( . /usr/share/5gmodem/lib.sh; tty_usbpath "$port")" = "$_AMP" ] || continue
		pgrep -f "gcom .*-d *$port" >/dev/null 2>&1 && continue
		# The tty can already exist while MM is reconnecting after a soft reset.
		case "$proto" in
			modemmanager|mbimp)
				mm_at_allowed "$_AMP" "$_bs_sec" >/dev/null
				rc=$?
				[ "$rc" = 1 ] && continue
				[ "$rc" = 0 ] || [ "$rc" = 2 ] || return 1 ;;
		esac
		[ "$(cat "$node/devnum")" = "$num" ] || return 1
		printf '%s\n' "$port"
		return 0
	done
	return 1
}

if [ -n "$_PROFILE_LOADED$_band_pending" ]; then
	_ATP=$(printf '%s' "$_AREG" | jsonfilter -e '@.at_port' 2>/dev/null)
	[ -n "$_ATP" ] || _ATP="$_bs_at"
	[ -n "$_ATP" ] || _ATP="$USSD_AT_PORT"
	if [ "$_LTE_VERIFIED_WRITE" = 1 ] && [ -n "$_bs_am" ] &&
	   { [ "$1" = setbands ] || [ -n "$_SA_LTE" ]; }; then
		case "$_AMP" in
			[0-9]*-[0-9]*)
				# Do not hold the AT queue while waiting for the dialer.
				_sdx_gen=$(cat "/sys/bus/usb/devices/$_AMP/devnum") || exit 1
				at_unlock
				_ATP=$(_band_wait_usb_at "$_ATP") || { echo '{"error":"port not found"}'; exit 1; }
				_bs_at=""
				;;
		esac
	fi
	if [ -z "$_ATP" ] && [ "$(printf '%s' "$_AREG" | jsonfilter -e '@.active' 2>/dev/null)" = "true" ]; then
		_ATP=$(uci -q get 5gmodem.@5gmodem[0].at_port)
		[ -n "$_ATP" ] || _ATP=$(/usr/share/5gmodem/detect.sh 2>/dev/null)
	fi
	case "$_ATP" in
		/dev/*) [ -e "$_ATP" ] && _DEVICE="$_ATP" ;;
	esac
fi

if [ -n "$_DEVICE" ] && [ "$_DEVICE" != "$_bs_at" ]; then
	if [ "$1:$2" = restorebands:prepare-fm350 ] && [ -n "$_AT_LOCK_HELD" ]; then
		# This lock may belong to the parent dialer. Retry with the resolved port on ifup.
		exit 4
	fi
	at_unlock
	if ! at_lock "$_DEVICE" "$_bs_lock_wait"; then
		case "$1:$2" in
			restorebands:retry-fm350) exit 4 ;;
			getmode:*|getcelllock*:*|set*) echo "AT port $_DEVICE is busy, try again later"; exit 1 ;;
		esac
	fi
fi

if [ -n "$_sdx_gen" ] && [ "$(cat "/sys/bus/usb/devices/$_AMP/devnum")" != "$_sdx_gen" ]; then
	echo '{"error":"modem changed"}'
	exit 1
fi
_bands_ussd_current "$_DEVICE" || exit 1
_PORT_OK=0
[ -n "$_DEVICE" ] && [ -e "$_DEVICE" ] && _PORT_OK=1
if [ "$_PORT_OK" = 1 ] && pgrep -f "gcom .*-d *$_DEVICE" >/dev/null 2>&1; then
	_PORT_OK=0
fi

_NOAT_STATIC=""
if [ "$_PORT_OK" = 1 ]; then
	if [ "$(uci -q get "5gmodem.$_bs_sec.no_at" 2>/dev/null)" = "1" ]; then
		_NOAT_STATIC=1
		_PORT_OK=0
	else
		_bo_if=$(uci -q get "5gmodem.$_bs_sec.network")
		[ -n "$_bo_if" ] || _bo_if=$(_global_opt network)
		_bo_proto=$(uci -q get "network.$_bo_if.proto" 2>/dev/null)
		if [ "$_bo_proto" != "modemmanager" ] && [ "$_bo_proto" != "mbimp" ] \
		   && pgrep -f '/usr/sbin/ModemManager' >/dev/null 2>&1; then
			_bo_c="/tmp/5gmodem/mmowns_$(echo "$_bs_am" | sed 's/[^A-Za-z0-9]/_/g')"
			if [ -s "$_bo_c" ] && [ -n "$(find "$_bo_c" -mmin -1 2>/dev/null)" ]; then
				_bo_v=$(cat "$_bo_c" 2>/dev/null)
			else
				_bo_v=$(/usr/share/5gmodem/modemswitch.sh mmindex "$_bs_am" 2>/dev/null)
				_bo_v="${_bo_v:-none}"
				printf '%s\n' "$_bo_v" > "$_bo_c" 2>/dev/null
			fi
			[ -n "$_bo_v" ] && [ "$_bo_v" != "none" ] && _PORT_OK=0
		fi
		_MM_AT_STATIC=""
		if [ "$_PORT_OK" = 1 ] \
		   && { [ "$_bo_proto" = "modemmanager" ] || [ "$_bo_proto" = "mbimp" ]; }; then
			. /usr/share/5gmodem/quirks.sh 2>/dev/null
			mm_at_allowed "$_bs_am" "$_bs_sec"
			case "$?" in
				0)
					if [ -n "$MM_AT_PORT" ] && [ "$MM_AT_PORT" != "$_DEVICE" ]; then
						_DEVICE="$MM_AT_PORT"
						at_unlock
						at_lock "$_DEVICE" 15 || _PORT_OK=0
					fi ;;
				2) _MM_AT_STATIC=1; _PORT_OK=0 ;;
				*) _PORT_OK=0 ;;
			esac
		fi
	fi
fi

_bands_ussd_current "$_DEVICE" || exit 1
[ -z "$_band_pending" ] || _band_variant
if [ -n "$_band_profile" ] && [ "$(profile_field "$_band_profile" band_fallback)" = lt4220 ] && [ -n "$_PROFILE_LOADED" ]; then
	. /usr/share/5gmodem/lib.sh
	_lt_band_iface=$(uci -q get "5gmodem.$_bs_sec.network")
	_lt_band_port=$(lt4220_qmi_port "$_bs_am" "$_lt_band_iface")
	if [ -n "$_lt_band_port" ] && command -v qmicli >/dev/null 2>&1 \
	   && { [ "$_PORT_OK" != 1 ] || ! /usr/share/5gmodem/atprobe.sh "$_DEVICE" model; }; then
		_LT4220_BAND_QMI=$_lt_band_port
		_PORT_OK=1
		_BAND_READONLY=1
		_BAND_NO_TAKEOVER=1
		case "$1" in
			set*) echo '{"error":"AT port unavailable"}'; exit 1 ;;
		esac
		_LT4220_BAND_CAP=$(lt4220_qmi_read "$_bs_am" "$_lt_band_iface" "$_lt_band_port" --dms-get-band-capabilities)
		_LT4220_BAND_PREF=$(lt4220_qmi_read "$_bs_am" "$_lt_band_iface" "$_lt_band_port" --nas-get-system-selection-preference)
	fi
fi

if [ "$_BAND_VIA" = "mmcli" ]; then
	_IFACE=$(uci -q get "5gmodem.$_bs_sec.network")
	[ -n "$_IFACE" ] || _IFACE=$(_global_opt network)
	_bs_ipr=$(uci -q get "network.$_IFACE.proto" 2>/dev/null)
	_BAND_NO_TAKEOVER=""
	if [ -n "$_MM8916_PATH" ] && [ -z "$_MMIDX" ]; then
		# Direct QMI supports mode changes, never band-mask writes or
		# temporary MM takeover. Reject stale pages before persisting masks.
		_BAND_NO_TAKEOVER=1
		case "$1" in
			setbands*) echo "Band selection is read-only."; exit 1 ;;
			setall)
				if [ -n "$_SA_LTE$_SA_3G$_SA_2G$_SA_NSA$_SA_SA" ]; then
					echo "Band selection is read-only."; exit 1
				fi ;;
		esac
	fi
	if [ "$_bs_ipr" = "mbimp" ]; then
		_BAND_NO_TAKEOVER=1
		_BANDS_APPLY_LIVE=1
		_MBIMP_IFACE="$_IFACE"
		_MBIMP_KIND="$_bs_ipr"
		if [ -n "$_MMIDX" ] && mmcli -m "$_MMIDX" -K >/dev/null 2>&1; then
			_bs_ipr="modemmanager"
		fi
	fi
	if [ "$_bs_ipr" != "modemmanager" ]; then
		_BAND_READONLY=1
		_PORT_OK=0
		[ -c "$_QWDM" ] && command -v qmicli >/dev/null 2>&1 && _PORT_OK=1
	else
		_PORT_OK=0
		[ -n "$_MMIDX" ] && mmcli -m "$_MMIDX" -K >/dev/null 2>&1 && _PORT_OK=1
	fi
fi

if [ "$_BAND_VIA" = "mmcli" ] && [ -n "$_bs_at$_DEVICE" ]; then
	at_unlock
fi

if [ "$1" = "celllockrelease" ]; then
	_clg_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
	_clg_saved=$(uci -q get "5gmodem.$_clg_sec.celllock")
	case "$_clg_saved" in
		arfcn\ *|cell\ *) : ;;
		*) echo "not remembered"; exit 0 ;;
	esac
	[ "$_CELLLOCK_WRITEONLY" = "1" ] && { echo "writeonly"; exit 0; }
	[ -n "$_PROFILE_LOADED" ] || { echo "Unsupported"; exit 0; }
	if [ "$_CELLLOCK_EARFCN_ONLY" = 1 ]; then
		# The watchdog must not erase a later, manually changed preference.
		_dw_guard=$_clg_saved
	elif [ "$_CELLLOCK_READBACK" = 1 ]; then
		_release_expected=$_clg_saved
	fi
	set -- setcelllock off
fi

if [ "x$1" != "xjson" ]; then
	case "$1" in
		getsupported*) : ;;
		mgmtinfo) : ;;
		setmodemm) : ;;
		set*)
			[ -n "$_MM_AT_STATIC$_NOAT_STATIC" ] && [ -n "$_DEVICE" ] && [ -c "$_DEVICE" ] && _PORT_OK=1
			if [ "$_PORT_OK" != "1" ]; then
				echo '{"error":"port not found"}'
				exit 1
			fi
			;;
		*)
			if [ "$_PORT_OK" != "1" ]; then
				echo "Port not found, quitting..."
				exit 0
			fi
			;;
	esac
fi

# Some IDs span incompatible command families. Keep the identification
# only for this invocation, after the port has been selected and locked.
if [ "$_BAND_IDENTIFY_FIRST" = 1 ] && [ "$_PORT_OK" = 1 ]; then
	case "$1" in
		json|restorebands|setbands*|setmode|setmodelive|setall) bands_read_snapshot ;;
	esac
fi

_needs_mm_takeover() {
	command -v ModemManager >/dev/null 2>&1 || return 1
	[ "$(uci -q get 5gmodem.@5gmodem[0].band_takeover 2>/dev/null)" != "0" ] || return 1
	[ "$_BAND_NO_TAKEOVER" = "1" ] && return 1
	[ "$_BAND_VIA" = "mmcli" ] && [ "$_BAND_READONLY" = "1" ]
}

_mt_traffic_ok() {
	_mtt_dev=$(ubus call "network.interface.$_mt_if" status 2>/dev/null \
		| jsonfilter -e '@.l3_device' 2>/dev/null)
	[ -n "$_mtt_dev" ] || return 0
	_mtt_t=$(uci -q get 5gmodem.health.targets 2>/dev/null)
	[ -n "$_mtt_t" ] || _mtt_t="77.88.8.8 1.1.1.1"
	for _mtt_h in $_mtt_t; do
		ping -I "$_mtt_dev" -c 1 -W 2 "$_mtt_h" >/dev/null 2>&1 && return 0
	done
	command -v curl >/dev/null 2>&1 || return 1
	for _mtt_h in $(uci -q get 5gmodem.health.restricted_targets || echo 77.88.55.242 5.255.255.242); do
		curl -sk -m 4 --interface "if!$_mtt_dev" -o /dev/null "https://$_mtt_h/" 2>/dev/null && return 0
	done
	return 1
}

_mm_takeover_run() {
	_R=/usr/share/5gmodem
	_mt_op="$1"; _mt_list="$2"
	_mt_path="$_bs_am"
	_mt_if=$(uci -q get "5gmodem.$_bs_sec.network" 2>/dev/null)
	[ -n "$_mt_if" ] || _mt_if=$(_global_opt network 2>/dev/null)
	logger -t 5gmodem "band-set: temporary MM takeover for $_mt_path (iface $_mt_if): $_mt_op $_mt_list"
	[ -n "$_mt_if" ] && ifdown "$_mt_if" 2>/dev/null
	"$_R/mm-inhibit.sh" pause "$_mt_path" 2>/dev/null
	"$_R/mmneed.sh" apply >/dev/null 2>&1
	_mt_idx=""; _mt_i=0
	while [ "$_mt_i" -lt 40 ]; do
		_mt_idx=$("$_R/modemswitch.sh" mmindex "$(active_modem)" 2>/dev/null)
		[ -n "$_mt_idx" ] && mmcli -m "$_mt_idx" -K >/dev/null 2>&1 && break
		sleep 3; _mt_i=$((_mt_i + 1))
	done
	if [ -n "$_mt_idx" ]; then
		mmcli -m "$_mt_idx" --enable >/dev/null 2>&1
		sleep 2
		_MMIDX="$_mt_idx"
		"$_mt_op" "$_mt_list"
	else
		logger -t 5gmodem "band-set: MM did not see $_mt_path in time - change cancelled"
	fi
	"$_R/mm-inhibit.sh" resume "$_mt_path" 2>/dev/null
	"$_R/mmneed.sh" apply now >/dev/null 2>&1
	_mt_i=0
	while [ "$_mt_i" -lt 20 ]; do
		mmcli -L 2>/dev/null | grep -q "/Modem/" || break
		sleep 3; _mt_i=$((_mt_i + 1))
	done
	if [ -n "$_mt_if" ]; then
		ifup "$_mt_if" 2>/dev/null
		_mt_i=0
		while [ "$_mt_i" -lt 9 ]; do
			sleep 4
			ubus call "network.interface.$_mt_if" status 2>/dev/null | grep -q '"up": true' && break
			[ "$_mt_i" = 3 ] && { ifdown "$_mt_if" 2>/dev/null; sleep 2; ifup "$_mt_if" 2>/dev/null; }
			_mt_i=$((_mt_i + 1))
		done
		_mt_i=0; _mt_ok=""
		while [ "$_mt_i" -lt 4 ]; do
			_mt_traffic_ok && { _mt_ok=1; break; }
			sleep 5; _mt_i=$((_mt_i + 1))
		done
		if [ -z "$_mt_ok" ]; then
			logger -t 5gmodem "band-set: $_mt_if is up but passes no traffic (zombie session) - bouncing it"
			ifdown "$_mt_if" 2>/dev/null; sleep 2; ifup "$_mt_if" 2>/dev/null
			_mt_i=0
			while [ "$_mt_i" -lt 9 ]; do
				sleep 4
				_mt_traffic_ok && break
				_mt_i=$((_mt_i + 1))
			done
		fi
	fi
	logger -t 5gmodem "band-set: MM takeover finished, $_mt_if is up"
}

_BW_TOK=/tmp/5gmodem/bandapply_$_bs_sec.tok
_BW_PEND=/tmp/5gmodem/bandapply_$_bs_sec.pending
_bw_serial_lock() {
	_bsl_f=/var/lock/5gmodem_bandwrite.lock
	[ -d /var/lock ] || _bsl_f=/tmp/5gmodem/bandwrite.lock
	touch "$_bsl_f" 2>/dev/null || return 0
	exec 7>"$_bsl_f"
	_bsl_n=0
	while [ "$_bsl_n" -lt 150 ]; do
		flock -n 7 2>/dev/null && return 0
		sleep 2
		_bsl_n=$((_bsl_n + 1))
	done
	return 0
}
_bw_serial_unlock() {
	flock -u 7 2>/dev/null
	exec 7>&- 2>/dev/null
	return 0
}
_band_write() {
	if _needs_mm_takeover; then
		_bw_serial_lock
		_mm_takeover_run "$1" "$2"
		_bw_serial_unlock
		return
	fi
	read -r _bw_me _ < /proc/self/stat
	_bw_serial_lock
	echo "$_bw_me" > "$_BW_TOK"
	"$1" "$2" && : > "$_BW_PEND"
	_bw_serial_unlock
	_bands_flush
	[ -f "$_BW_PEND" ] || return 1
	_bw_sr=""
	[ -f "/tmp/5gmodem/selfreset.$$" ] && { _bw_sr=1; rm -f "/tmp/5gmodem/selfreset.$$"; }
	if [ "$_BANDS_APPLY_LIVE" = 1 ] || [ -n "$_bw_sr" ]; then
		rm -f "$_BW_PEND"
		_bands_kick
		return 0
	fi
	if [ "$_BANDS_APPLY_LIVE" = reconnect ]; then
		_ri_mode=$(getmode 2>/dev/null)
		_ri_claim
	fi
	at_unlock
	sleep 5
	[ "$(cat "$_BW_TOK" 2>/dev/null)" = "$_bw_me" ] || return 0
	rm -f "$_BW_PEND" "$_BW_TOK"
	_bands_after_write
	# the write itself went through: a failed reconnect must not un-save the list
	return 0
}

. /usr/share/5gmodem/lib.sh 2>/dev/null

_mm_vals() {
	printf '%s\n' "$1" | sed -n "s/^modem\.generic\.$2\.value\[[0-9]*\][[:space:]]*:[[:space:]]*//p"
}

_mm_qmi_dev() {
	_mqd=$(_mm_vals "$1" ports | sed -n 's/ (qmi)$//p' | head -1)
	[ -n "$_mqd" ] && [ -c "/dev/$_mqd" ] && echo "/dev/$_mqd"
}

_mm_narrowed() {
	[ "$(_mm_vals "$1" supported-modes | wc -l)" = 1 ] && [ "$(_mm_vals "$1" supported-capabilities | wc -l)" -gt 1 ]
}

_ssp_tech() {
	case "$1" in
		gsm) echo 2g ;;
		umts) echo 3g ;;
		lte) echo 4g ;;
		5gnr) echo 5g ;;
	esac
}

_ssp_read() {
	_sr_o=$(qmicli_p "$1" --nas-get-system-selection-preference) || return 1
	_sr_m=$(printf '%s\n' "$_sr_o" | sed -n "s/.*Mode preference: '\(.*\)'.*/\1/p" | tr -d ',')
	_sr_a=$(printf '%s\n' "$_sr_o" | sed -n "s/.*Acquisition order preference: '\(.*\)'.*/\1/p" | tr -d ',')
	_sr_set=""
	for _sr_t in $_sr_m; do
		_sr_x=$(_ssp_tech "$_sr_t")
		[ -n "$_sr_x" ] && _sr_set="$_sr_set $_sr_x"
	done
	_sr_set=$(echo $_sr_set | tr ' ' '\n' | sort | tr '\n' '|' | sed 's/|$//')
	[ -n "$_sr_set" ] || return 1
	_sr_p="none"
	case "$_sr_set" in
		*'|'*)
			for _sr_t in $_sr_a; do
				_sr_x=$(_ssp_tech "$_sr_t")
				case "|$_sr_set|" in
					*"|$_sr_x|"*) [ -n "$_sr_x" ] && { _sr_p="$_sr_x"; break; } ;;
				esac
			done ;;
	esac
	echo "$_sr_set:$_sr_p"
}

_ssp_write() {
	_sw_arg=""
	for _sw_t in "$3" 4g 5g 3g 2g; do
		case "|$2|" in *"|$_sw_t|"*) ;; *) continue ;; esac
		case "$_sw_t" in
			2g) _sw_q=gsm ;;
			3g) _sw_q=umts ;;
			4g) _sw_q=lte ;;
			5g) _sw_q=5gnr ;;
		esac
		case "|$_sw_arg|" in *"|$_sw_q|"*) continue ;; esac
		_sw_arg="$_sw_arg${_sw_arg:+|}$_sw_q"
	done
	[ -n "$_sw_arg" ] || return 1
	logger -t 5gmodem "setmodemm: QMI mode preference '$_sw_arg' on $1"
	qmicli_p "$1" "--nas-set-system-selection-preference=$_sw_arg" | grep -q "set successfully" || return 1
	_sw_want=$(echo "$2" | tr '|' '\n' | sort | tr '\n' '|' | sed 's/|$//')
	[ "$(_ssp_read "$1" | cut -d: -f1)" = "$_sw_want" ]
}
if command -v is_num >/dev/null 2>&1; then
	case "$1" in
		setbands|setbands5gnsa|setbands5gsa|setbands3g|setbands2g)
			if [ "$2" != "default" ] && ! is_numlist "$2"; then
				logger -t 5gmodem "bands: invalid band list for $1 - rejected"
				echo "bad bands"; exit 2
			fi
			if [ "$2" != "default" ] && command -v getsupportedbands >/dev/null 2>&1; then
				case "$1" in
					setbands)      _bsup=$(getsupportedbands 2>/dev/null) ;;
					setbands5gnsa) _bsup=$(getsupportedbands5gnsa 2>/dev/null) ;;
					setbands5gsa)  _bsup=$(getsupportedbands5gsa 2>/dev/null) ;;
					setbands3g)    _bsup=$(getsupportedbands3g 2>/dev/null) ;;
					setbands2g)    _bsup=$(getsupportedbands2g 2>/dev/null) ;;
				esac
				case "$_bsup" in
					''|Unsupported*) : ;;
					*)
						for _bwant in $2; do
							_bok=0
							for _bhave in $_bsup; do
								[ "${_bhave%%:*}" = "$_bwant" ] && { _bok=1; break; }
							done
							if [ "$_bok" != 1 ]; then
								logger -t 5gmodem "bands: band $_bwant is not supported by the modem ($1)"
								echo "band $_bwant not supported"; exit 2
							fi
						done ;;
				esac
			fi ;;
		set5gmode)
			if [ "$2" != "full" ]; then
				logger -t 5gmodem "bands: invalid 5G mode for $1 - rejected"
				echo "bad mode"; exit 2
			fi ;;
		setmode|setmodelive)
			if ! is_num "$2"; then
				logger -t 5gmodem "bands: invalid mode number for $1 - rejected"
				echo "bad mode"; exit 2
			fi ;;
		setcelllock)
			case "$2" in
				off) : ;;
				cell)  is_num "$3" && is_num "$4" || { logger -t 5gmodem "bands: invalid cell lock arguments - rejected"; echo "bad cell"; exit 2; } ;;
				arfcn) is_num "$3" || { logger -t 5gmodem "bands: invalid arfcn - rejected"; echo "bad arfcn"; exit 2; } ;;
				*) logger -t 5gmodem "bands: unknown cell lock mode - rejected"; echo "bad lock"; exit 2 ;;
			esac ;;
	esac
fi

if [ "$1" = "setall" ]; then
	_sa_check() {
		case "$3" in ''|Unsupported*) return 0 ;; esac
		for _bwant in $2; do
			_bok=0
			for _bhave in $3; do
				[ "${_bhave%%:*}" = "$_bwant" ] && { _bok=1; break; }
			done
			if [ "$_bok" != 1 ]; then
				logger -t 5gmodem "bands: band $_bwant is not supported by the modem (setall $1)"
				_sa_fail_add "$1" badband "$_bwant"
				return 1
			fi
		done
		return 0
	}
	case "$_SA_LTE" in ''|default) : ;; *) _sa_check lte "$_SA_LTE" "$(getsupportedbands 2>/dev/null)" || _SA_LTE="" ;; esac
	case "$_SA_NSA" in ''|default) : ;; *) _sa_check nsa "$_SA_NSA" "$(getsupportedbands5gnsa 2>/dev/null)" || _SA_NSA="" ;; esac
	case "$_SA_SA" in ''|default) : ;; *) _sa_check sa "$_SA_SA" "$(getsupportedbands5gsa 2>/dev/null)" || _SA_SA="" ;; esac
	case "$_SA_3G" in ''|default) : ;; *) _sa_check 3g "$_SA_3G" "$(getsupportedbands3g 2>/dev/null)" || _SA_3G="" ;; esac
	case "$_SA_2G" in ''|default) : ;; *) _sa_check 2g "$_SA_2G" "$(getsupportedbands2g 2>/dev/null)" || _SA_2G="" ;; esac
	if [ -z "$_SA_MODE$_SA_LTE$_SA_NSA$_SA_SA$_SA_3G$_SA_2G" ]; then
		_sa_res_write running
		_sa_res_write done
		cat "$(_sa_resfile)" 2>/dev/null
		exit 2
	fi
fi

case $1 in
	"getinfo")
		getinfo
		;;
	"getsupportedbands")
		getsupportedbands
		;;
	"getsupportedbandsext")
		getsupportedbandsext
		;;
	"getbands")
		getbands
		;;
	"getbandsext")
		getbandsext
		;;
	"setbands")
		if [ "$_LTE_VERIFIED_WRITE" = 1 ]; then
			# Report the verified result to CLI callers as well as setall.
			_sdx_write() {
				setbands "$1" || return 1
				_persist_bands "" "$1"
				_sdx_confirmed=1
			}
			_sdx_confirmed=
			_band_write _sdx_write "$2"
			[ "$_sdx_confirmed" = 1 ] || { echo "LTE selection not confirmed"; exit 1; }
		else
			[ -n "$2" ] && { _persist_bands "" "$2"; _bands_set_bg band setbands "$2"; }
		fi
		;;
	"setall")
		_sa_norm() { echo "$1" | sed 's/:[^ ,]*//g' | tr ' ,' '\n\n' | grep -E '^[0-9]+$' | sort -n | uniq | tr '\n' ' ' | sed 's/ *$//'; }
		_sa_same() {
			case "$1" in
				mode) _ss_want="$2"; _ss_have=$(getmode 2>/dev/null | head -1 | tr -d ' \r') ;;
				lte)  _ss_g=getbands; _ss_s=getsupportedbands ;;
				nsa)  _ss_g=getbands5gnsa; _ss_s=getsupportedbands5gnsa ;;
				sa)   _ss_g=getbands5gsa; _ss_s=getsupportedbands5gsa ;;
				3g)   _ss_g=getbands3g; _ss_s=getsupportedbands3g ;;
				2g)   _ss_g=getbands2g; _ss_s=getsupportedbands2g ;;
			esac
			if [ "$1" != "mode" ]; then
				if [ "$2" = "default" ]; then _ss_want=$(_sa_norm "$("$_ss_s" 2>/dev/null)"); else _ss_want=$(_sa_norm "$2"); fi
				_ss_have=$(_sa_norm "$("$_ss_g" 2>/dev/null)")
			fi
			[ -n "$_ss_have" ] && [ "$_ss_have" = "$_ss_want" ]
		}
		_sa_one() {
			_so_out=$("$2" "$3" 2>&1)
			_so_rc=$?
			case "$_so_out" in
				*Unsupported*) _sa_fail_add "$1" unsupported ""; return 1 ;;
			esac
			if [ "$_so_rc" != 0 ] &&
			   ! { [ "$1" = lte ] && [ "$_LTE_VERIFIED_WRITE" = 1 ]; } &&
			   ! { [ "$1" = mode ] && [ "$_QMI8916_OK" = 1 ]; } &&
			   _sa_same "$1" "$3"; then
				_SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"$1\""
				return 1
			fi
			if [ "$_so_rc" != 0 ]; then
				_so_d=$(printf '%s' "$_so_out" | tr -d '\r' | grep -v '^$' | tail -1 | tr -cd 'A-Za-z0-9 .,:_()/+-' | cut -c1-120)
				logger -t 5gmodem "bands: setall $1 was not applied (rc=$_so_rc) $_so_d"
				_sa_fail_add "$1" rejected "$_so_d"
				_sa_unsave "$1"
				return 1
			fi
			_SA_OKJ="${_SA_OKJ}${_SA_OKJ:+,}\"$1\""
			return 0
		}
		_sa_unsave() {
			case "$1" in
				lte) _su_k="";      _su_v="$_SA_PREV_LTE"; _su_n="$_SA_LTE" ;;
				nsa) _su_k=5gnsa;   _su_v="$_SA_PREV_NSA"; _su_n="$_SA_NSA" ;;
				sa)  _su_k=5gsa;    _su_v="$_SA_PREV_SA";  _su_n="$_SA_SA" ;;
				*)   return 0 ;;
			esac
			[ -n "$_su_n" ] && [ "$_sa_sec" != "m_" ] || return 0
			if [ -n "$_su_v" ]; then
				uci -q set "5gmodem.$_sa_sec.save_band$_su_k=$_su_v"
			else
				uci -q delete "5gmodem.$_sa_sec.save_band$_su_k" 2>/dev/null
			fi
			uci -q commit 5gmodem
		}
		_sa_apply() {
			_SA_RAN=1
			_sa_any=1
			if [ -n "$_SA_MODE" ] && _sa_one mode setmode "$_SA_MODE"; then
				_persist_mode "$_SA_MODE"
				_sa_any=0
			fi
			[ -z "$_SA_LTE" ] || { _sa_one lte setbands "$_SA_LTE" && _sa_any=0; }
			[ -z "$_SA_NSA" ] || { _sa_one nsa setbands5gnsa "$_SA_NSA" && _sa_any=0; }
			[ -z "$_SA_SA" ] || { _sa_one sa setbands5gsa "$_SA_SA" && _sa_any=0; }
			[ -z "$_SA_3G" ] || { _sa_one 3g setbands3g "$_SA_3G" && _sa_any=0; }
			[ -z "$_SA_2G" ] || { _sa_one 2g setbands2g "$_SA_2G" && _sa_any=0; }
			_sa_res_write settling
			return "$_sa_any"
		}
		_sa_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
		_SA_PREV_LTE=""; _SA_PREV_NSA=""; _SA_PREV_SA=""
		if [ "$_sa_sec" != "m_" ] && [ -n "$_SA_LTE$_SA_NSA$_SA_SA" ]; then
			_SA_PREV_LTE=$(uci -q get "5gmodem.$_sa_sec.save_band")
			_SA_PREV_NSA=$(uci -q get "5gmodem.$_sa_sec.save_band5gnsa")
			_SA_PREV_SA=$(uci -q get "5gmodem.$_sa_sec.save_band5gsa")
			for _sa_p in ":$_SA_LTE" "5gnsa:$_SA_NSA" "5gsa:$_SA_SA"; do
				_sa_pk="${_sa_p%%:*}"; _sa_pv="${_sa_p#*:}"
				case "$_sa_pv" in
					'') : ;;
					default) uci -q delete "5gmodem.$_sa_sec.save_band$_sa_pk" 2>/dev/null ;;
					*) uci -q set "5gmodem.$_sa_sec.save_band$_sa_pk=$_sa_pv" ;;
				esac
			done
			uci -q commit 5gmodem
			_sa_if=$(uci -q get "5gmodem.$_sa_sec.network")
			[ -n "$_sa_if" ] && : > "/tmp/5gmodem/bandrestore_$_sa_if" 2>/dev/null
		fi
		_needs_mm_takeover && _SA_TAKEOVER=1
		_sa_res_write running
		( BANDS_ACTIVE_MODEM="$_bs_am"; _SA_RAN=""
		  _band_write _sa_apply "mode=$_SA_MODE lte=$_SA_LTE nsa=$_SA_NSA sa=$_SA_SA 3g=$_SA_3G 2g=$_SA_2G"
		  if [ -z "$_SA_RAN" ]; then
			for _sa_w in "mode:$_SA_MODE" "lte:$_SA_LTE" "nsa:$_SA_NSA" "sa:$_SA_SA" "3g:$_SA_3G" "2g:$_SA_2G"; do
				[ -n "${_sa_w#*:}" ] && _sa_fail_add "${_sa_w%%:*}" mmtimeout ""
			done
		  fi
		  _bands_flush
		  _sa_res_write done
		) >/dev/null 2>&1 </dev/null &
		cat "$(_sa_resfile)" 2>/dev/null
		sleep 1
		;;
	"getsupportedbands5gnsa")
		getsupportedbands5gnsa
		;;
	"getsupportedbandsext5gnsa")
		getsupportedbandsext5gnsa
		;;
	"getbands5gnsa")
		getbands5gnsa
		;;
	"getbandsext5gnsa")
		getbandsext5gnsa
		;;
	"setbands5gnsa")
		[ -n "$2" ] && { _persist_bands 5gnsa "$2"; _bands_set_bg band setbands5gnsa "$2"; }
		;;
	"getsupportedbands5gsa")
		getsupportedbands5gsa
		;;
	"getsupportedbandsext5gsa")
		getsupportedbandsext5gsa
		;;
	"getbands5gsa")
		getbands5gsa
		;;
	"getbandsext5gsa")
		getbandsext5gsa
		;;
	"setbands5gsa")
		[ -n "$2" ] && { _persist_bands 5gsa "$2"; _bands_set_bg band setbands5gsa "$2"; }
		;;
	"nratjson")
		_na_s=$(getsupportedbands5gnsa 2>/dev/null)
		case "$_na_s" in ''|Unsupported) echo '{}'; exit 0 ;; esac
		_na_e=$(getbands5gnsa 2>/dev/null)
		printf '{"sup":[%s],"en":[%s]}\n' \
			"$(printf '%s' "$_na_s" | tr -c '0-9' '\n' | grep . | sort -nu | tr '\n' ',' | sed 's/,$//')" \
			"$(printf '%s' "$_na_e" | tr -c '0-9' '\n' | grep . | sort -nu | tr '\n' ',' | sed 's/,$//')"
		;;
	"mgmtinfo")
		_mi_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
		_mi_if=$(uci -q get "5gmodem.$_mi_sec.network")
		_mi_proto=$(uci -q get "network.$_mi_if.proto")
		if [ "$_mi_proto" != "modemmanager" ] || ! command -v mmcli >/dev/null 2>&1; then
			echo '{"source":"vendor"}'
			exit 0
		fi
		_mi_idx=$(/usr/share/5gmodem/modemswitch.sh mmindex "$(active_modem)" 2>/dev/null)
		_mi_k=""
		[ -n "$_mi_idx" ] && _mi_k=$(mmcli -m "$_mi_idx" -K 2>/dev/null)
		if [ -z "$_mi_k" ]; then
			echo '{"source":"mmcli","pending":1}'
			exit 0
		fi
		if ! printf '%s' "$_mi_k" | grep -q "supported-bands\.value"; then
			echo '{"source":"vendor"}'
			exit 0
		fi
		_mi_sup=$(printf '%s\n' "$_mi_k" | sed -n 's/^modem\.generic\.supported-bands\.value\[[0-9]*\][[:space:]]*:[[:space:]]*//p' | sort -u)
		_mi_cur=$(printf '%s\n' "$_mi_k" | sed -n 's/^modem\.generic\.current-bands\.value\[[0-9]*\][[:space:]]*:[[:space:]]*//p' | sort -u)
		_mi_arr() {
			printf '%s\n' "$1" | grep "^$2" | sed "s/^$2//" | sort -n | sed "s/^/$2/" \
				| sed 's/.*/"&"/' | tr '\n' ',' | sed 's/,$//'
		}
		_mi_modes=$(printf '%s\n' "$_mi_k" \
			| sed -n 's/^modem\.generic\.supported-modes\.value\[[0-9]*\][[:space:]]*:[[:space:]]*allowed: \([^;]*\); preferred: \(.*\)$/\1:\2/p' \
			| sed 's/, /|/g; s/.*/"&"/' | tr '\n' ',' | sed 's/,$//')
		_mi_curmode=$(printf '%s\n' "$_mi_k" \
			| sed -n 's/^modem\.generic\.current-modes[[:space:]]*:[[:space:]]*allowed: \([^;]*\); preferred: \(.*\)$/\1:\2/p' \
			| sed 's/, /|/g')
		if _mm_narrowed "$_mi_k"; then
			_mi_qd=$(_mm_qmi_dev "$_mi_k")
			[ -n "$_mi_qd" ] && _mi_ssp=$(_ssp_read "$_mi_qd") && _mi_curmode="$_mi_ssp"
		fi
		_mi_nrat=0
		if [ -z "$(_mi_arr "$_mi_sup" ngran-)" ] && [ "$_BAND_VIA" != "mmcli" ] && [ "$_PORT_OK" = "1" ] \
		   && command -v getbands5gnsa >/dev/null 2>&1; then
			case "$_mi_modes" in *5g*) _mi_nrat=1 ;; esac
		fi
		_mi_lock=""
		if [ "$_CELLLOCK_WRITEONLY" != 1 ] && [ "$_PORT_OK" = 1 ] && [ -n "$MM_AT_PORT" ]; then
			_mi_state=$(_celllock_effective)
			case "$_mi_state" in
				multi\ *\ readonly|unknown\ readonly)
					printf '%s\n' "$_mi_state" | grep -Eq '^(unknown|multi( [0-9]+ [0-9]+){2,32}) readonly$' &&
						_mi_lock=$(printf '"celllock":"%s",' "$_mi_state") ;;
				off|arfcn\ *|cell\ *)
					printf '%s\n' "$_mi_state" | grep -Eq '^(off|arfcn [0-9]+|cell [0-9]+ [0-9]+)( remembered)?$' || _mi_state=Unsupported
					_mi_only=1
					if [ -n "$_DW_PAIR_MODEL" ] && _dw_pair_fw "$(_dw_fw)"; then
						case "$_DW_PAIR_MODEL:$_mi_state" in 81e4:arfcn*) ;; *) _mi_only=0 ;; esac
					fi
					_mi_lock=$(printf '"celllock":"%s",' "$_mi_state")
					if [ "$_CELLLOCK_EARFCN_ONLY" = 1 ]; then _mi_lock="${_mi_lock}\"earfcn_only\":$_mi_only,"; fi ;;
			esac
		fi
		printf '{"source":"mmcli",%s"nrat":%s,"allowedmode":"%s","preferredmode":"%s","currentmode":"%s","modes":[%s],"sup3g":[%s],"cur3g":[%s],"sup4g":[%s],"cur4g":[%s],"sup5g":[%s],"cur5g":[%s],"other":[%s]}\n' \
			"$_mi_lock" "$_mi_nrat" \
			"$(uci -q get "network.$_mi_if.allowedmode")" \
			"$(uci -q get "network.$_mi_if.preferredmode")" \
			"$_mi_curmode" \
			"$_mi_modes" \
			"$(_mi_arr "$_mi_sup" utran-)"  "$(_mi_arr "$_mi_cur" utran-)" \
			"$(_mi_arr "$_mi_sup" eutran-)" "$(_mi_arr "$_mi_cur" eutran-)" \
			"$(_mi_arr "$_mi_sup" ngran-)"  "$(_mi_arr "$_mi_cur" ngran-)" \
			"$(printf '%s\n' "$_mi_cur" | grep -v '^$' | grep -vE '^(utran-|eutran-|ngran-)' | sed 's/.*/"&"/' | tr '\n' ',' | sed 's/,$//')"
		;;
	"setmodemm")
		_smm_if=$(uci -q get "5gmodem.$_bs_sec.network")
		logger -t 5gmodem "setmodemm: allowed='$2' preferred='$3' iface='$_smm_if'"
		[ -n "$_smm_if" ] || { echo '{"error":"no iface"}'; exit 0; }
		note_foreign_uci network "bands setmodemm"
		_smm_idx=$(/usr/share/5gmodem/modemswitch.sh mmindex "$_bs_am" 2>/dev/null)
		_smm_k=""
		[ -n "$_smm_idx" ] && _smm_k=$(mmcli -m "$_smm_idx" -K 2>/dev/null)
		_smm_dflt=""
		_smm_downed=""
		[ -z "$2" ] || [ "$2" = "default" ] && _smm_dflt=1
		_smm_fail() {
			echo '{"error":"the modem did not accept the mode"}'
			exit 0
		}
		[ -z "$_smm_dflt" ] || [ -n "$_smm_k" ] || _smm_fail
		if [ -n "$_smm_k" ]; then
			_smm_caps=$(_mm_vals "$_smm_k" supported-capabilities | tr ',' '\n' | tr -d ' ')
			_smm_b=$(_mm_vals "$_smm_k" supported-bands)
			_smm_all=""; _smm_top=""
			for _smm_t in 2g 3g 4g 5g; do
				case "$_smm_t" in
					2g) _smm_c=gsm-umts; _smm_re='^(egsm|dcs|pcs|g850|g450|g480|g750|g380|g410|g710|g810)$' ;;
					3g) _smm_c=gsm-umts; _smm_re='^utran-' ;;
					4g) _smm_c=lte; _smm_re='^eutran-' ;;
					5g) _smm_c=5gnr; _smm_re='^ngran-' ;;
				esac
				printf '%s\n' "$_smm_caps" | grep -qx "$_smm_c" || continue
				printf '%s\n' "$_smm_b" | grep -qE "$_smm_re" || continue
				_smm_all="$_smm_all${_smm_all:+|}$_smm_t"
				_smm_top="$_smm_t"
			done
			if _mm_narrowed "$_smm_k"; then
				_smm_qd=$(_mm_qmi_dev "$_smm_k")
				if [ -n "$_smm_qd" ]; then
					_smm_want="$2"; _smm_wp="$3"
					if [ -n "$_smm_dflt" ]; then
						_smm_want="$_smm_all"; _smm_wp=4g
					fi
					if _ssp_write "$_smm_qd" "$_smm_want" "$_smm_wp"; then
						uci -q delete "network.$_smm_if.allowedmode"
						uci -q delete "network.$_smm_if.preferredmode"
						uci -q commit network
						echo '{"result":"ok"}'
					else
						echo '{"error":"the modem did not accept the mode"}'
					fi
					exit 0
				fi
			elif [ -n "$_smm_dflt" ]; then
				_smm_now=$(printf '%s\n' "$_smm_k" | sed -n 's/^modem\.generic\.current-modes[[:space:]]*:[[:space:]]*allowed: \([^;]*\);.*/\1/p' | sed 's/, /|/g')
				[ -n "$_smm_now" ] || _smm_fail
				_smm_short=""
				for _smm_t in $(echo "$_smm_all" | tr '|' ' '); do
					case "|$_smm_now|" in *"|$_smm_t|"*) ;; *) _smm_short=1 ;; esac
				done
				if [ -n "$_smm_short" ]; then
					_smm_set_dflt() {
						if _mm_vals "$_smm_k" supported-modes | grep -qxF "allowed: $(echo "$_smm_all" | sed 's/|/, /g'); preferred: $_smm_top"; then
							mmcli -m "$_smm_idx" --set-allowed-modes="$_smm_all" --set-preferred-mode="$_smm_top"
						else
							mmcli -m "$_smm_idx" --set-allowed-modes=any
						fi
					}
					if ! _smm_err=$(_smm_set_dflt 2>&1); then
						case "$_smm_err" in
							*DeviceInUse*|*"Device in use"*|*"device in use"*) ;;
							*) _smm_fail ;;
						esac
						mm_iface_up_for "$_smm_if" "$_bs_am" "$_smm_k" || _smm_fail
						trap '[ -z "$_smm_downed" ] || ifup "$_smm_if" >/dev/null 2>&1' EXIT
						trap 'exit 143' INT TERM HUP
						_smm_downed=1
						ifdown "$_smm_if" >/dev/null 2>&1 || _smm_fail
						sleep 1
						[ "$(/usr/share/5gmodem/modemswitch.sh mmindex "$_bs_am" 2>/dev/null)" = "$_smm_idx" ] &&
							_smm_set_dflt >/dev/null 2>&1 || _smm_fail
					fi
				fi
			fi
		fi
		if [ -n "$_smm_dflt" ]; then
			uci -q delete "network.$_smm_if.allowedmode"
			uci -q delete "network.$_smm_if.preferredmode"
		else
			uci -q set "network.$_smm_if.allowedmode=$2"
			_smm_pref="$3"
			case "$2" in
				*"|"*)
					_smm_sup=""
					[ -n "$_smm_idx" ] && _smm_sup=$(mmcli -m "$_smm_idx" -K 2>/dev/null \
						| sed -n 's/^modem\.generic\.supported-modes\.value\[[0-9]*\][[:space:]]*:[[:space:]]*//p')
					if [ -n "$_smm_pref" ] && [ -n "$_smm_sup" ] \
					   && ! printf '%s\n' "$_smm_sup" | grep -qxF "allowed: $(echo "$2" | sed 's/|/, /g'); preferred: $_smm_pref"; then
						logger -t 5gmodem "setmodemm: the modem does not support preferred '$_smm_pref' with '$2' - using none"
						_smm_pref=""
					fi
					[ -n "$_smm_pref" ] || _smm_pref="none"
					;;
			esac
			if [ -n "$_smm_pref" ]; then
				uci -q set "network.$_smm_if.preferredmode=$_smm_pref"
			else
				uci -q delete "network.$_smm_if.preferredmode"
			fi
		fi
		uci -q commit network
		# reload, not down/up: see docs/subsystems/bands.md#modemmanager-network-mode
		( ubus call network reload; [ -z "$_smm_downed" ] || ifup "$_smm_if" ) >/dev/null 2>&1 </dev/null &
		[ -z "$_smm_downed" ] || trap - EXIT INT TERM HUP
		echo '{"result":"ok"}'
		;;
	"restorebands")
		_rb_sec="m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g')"
		_rb_changed=0; _rb_ulca=0; _rb_failed=0
		_rb_norm() { echo "$1" | tr ' ,' '\n\n' | grep -E '^[0-9]+$' | sort -n | uniq | tr '\n' ' ' | sed 's/ *$//'; }
		_rb_one() {
			_rb_saved=$(uci -q get "5gmodem.$_rb_sec.save_band$1")
			_rb_savedn=$(_rb_norm "$_rb_saved")
			[ -n "$_rb_savedn" ] || return 0
			_rb_curn=$(_rb_norm "$("$2" 2>/dev/null)")
			[ -n "$_rb_curn" ] || { _rb_failed=1; return 0; }
			[ "$_rb_savedn" = "$_rb_curn" ] && return 0
			if "$3" "$_rb_saved"; then
				_rb_changed=1
			else
				_rb_failed=1
			fi
		}
		if [ "$2" = prepare ]; then
			_pw=0
			while [ "$_pw" -lt 15 ]; do
				[ -n "$(_rb_norm "$(getbands 2>/dev/null)")" ] && break
				sleep 2; _pw=$((_pw + 1))
			done
		fi
		_rb_one ""     getbands       setbands
		_rb_one 5gnsa  getbands5gnsa  setbands5gnsa
		_rb_one 5gsa   getbands5gsa   setbands5gsa
		_rb_msaved=$(uci -q get "5gmodem.$_rb_sec.save_mode")
		if [ -n "$_rb_msaved" ]; then
			_rb_mcur=$(getmode 2>/dev/null | head -1 | tr -d ' \r')
			if [ -n "$_rb_mcur" ] && [ "$_rb_mcur" != "$_rb_msaved" ]; then
				setmode "$_rb_msaved" >/dev/null 2>&1 && _rb_changed=1
			fi
		fi
		if [ "$(uci -q get "5gmodem.$_rb_sec.save_ulca")" = 1 ] && [ "$(getulca 2>/dev/null)" = off ]; then
			if setulca on >/dev/null 2>&1; then
				logger -t 5gmodem "restorebands: uplink aggregation enabled again for $(active_modem)"
				_rb_ulca=1
			fi
		fi
		if [ "$2" = prepare-fm350 ] && [ "$_rb_failed" = 1 ]; then
			# Preserve the cold dial on a partial write and let ifup retry once.
			[ "$_rb_changed" != 1 ] || exit 5
			exit 4
		fi
		if [ "$2" = prepare ] || [ "$2" = prepare-fm350 ]; then
			if [ "$_rb_changed" = 1 ]; then
				logger -t 5gmodem "restorebands(prepare): mask written before dialing for $(active_modem)"
				exit 0
			fi
			exit 3
		fi
		if [ "$2" = retry-fm350 ] && [ "$_rb_failed" = 1 ]; then
			logger -t 5gmodem "restorebands: saved masks still unconfirmed after ifup for $(active_modem)"
		fi
		if [ "$_rb_changed" = 1 ]; then
			logger -t 5gmodem "restorebands: saved bands restored for $(active_modem)"
			if ! _bands_live || [ "$_rb_ulca" = 1 ]; then _cfun_cycle; fi
			_reconnect_iface
		elif [ "$_rb_ulca" = 1 ]; then
			_cfun_cycle
			_reconnect_iface
		fi
		;;
	"getsupportedmodes")
		getsupportedmodes
		;;
	"getmode")
		_bands_ussd_current "$_DEVICE" || exit 1
		getmode
		;;
	"setmode")
		if [ -n "$2" ]; then _bands_set_bg mode setmode "$2" || exit $?; fi
		;;
	"setmodelive")
		[ -n "$2" ] || { echo "no mode"; exit 2; }
		_bands_ussd_current "$_DEVICE" || exit 1
		if ! setmode "$2" >/dev/null 2>&1 && [ "$_QMI8916_OK" = 1 ]; then
			_bands_flush
			echo "fail"; exit 1
		fi
		_bands_flush
		_smv=0
		while [ "$_smv" -lt 3 ]; do
			_bands_ussd_current "$_DEVICE" || exit 1
			[ "$(getmode 2>/dev/null)" = "$2" ] && { echo "ok"; exit 0; }
			_smv=$((_smv + 1)); sleep 1
		done
		echo "fail"; exit 1
		;;
	"getsupportedbands3g")
		getsupportedbands3g
		;;
	"getbands3g")
		getbands3g
		;;
	"setbands3g")
		[ -n "$2" ] && _bands_set_bg after setbands3g "$2"
		;;
	"getsupportedbands2g")
		getsupportedbands2g
		;;
	"getbands2g")
		getbands2g
		;;
	"setbands2g")
		[ -n "$2" ] && _bands_set_bg after setbands2g "$2"
		;;
	"getcelllock")
		_celllock_effective
		;;
	"get5gmode")
		get5gmode
		;;
	"getcaenabled")
		getcaenabled
		;;
	"setcaenabled")
		case "$2" in
			0|1) _bands_set_bg plain setcaenabled "$2" ;;
		esac
		;;
	"get256qam")
		get256qam
		;;
	"set256qam")
		case "$2" in
			0|1) _bands_set_bg after set256qam "$2" ;;
		esac
		;;
	"getulca")
		getulca
		;;
	"setulca")
		case "$2" in
			on) _bands_set_bg ulca setulca on ;;
			# no command turns it off: this only stops putting it back after a restart
			forget) _persist_ulca 0; _bands_flush ;;
		esac
		;;
	"getcelllock5g")
		getcelllock5g
		;;
	"setcelllock5g")
		if [ -n "$2" ]; then
			( _cl5_out=$(setcelllock5g "$2" "$3" "$4" 2>/dev/null) || exit 1
			  case "$_cl5_out" in *Unsupported*|*ERROR*) exit 1 ;; esac
			  _bands_flush
			  _reconnect_iface "C5GREG CEREG"
			  _bands_flush
			) >/dev/null 2>&1 </dev/null &
		fi
		;;
	"set5gmode")
		[ -n "$2" ] && _bands_set_bg reconnect set5gmode "$2"
		;;
	"setcelllock")
		if [ "$_CELLLOCK_EARFCN_ONLY" = 1 ]; then
			[ -z "$_MM_AT_STATIC$_NOAT_STATIC" ] && [ "$_PORT_OK" = 1 ] || exit 1
			case "$_bo_proto" in modemmanager|mbimp) [ -n "$MM_AT_PORT" ] || exit 1 ;; esac
			_celllock_write "$2" "$3" "$4" || exit 1
			# EFS changes take effect at boot. Let USB hotplug reconnect.
			_reset=$(AT_QUERY_RAW=1 at_query "$_DEVICE" "AT+CFUN=1,1" 5 3) || exit 1
			case "$_reset" in *ERROR*) exit 1 ;; esac
			exit 0
		fi
		if [ -n "$2" ]; then
			( BANDS_ACTIVE_MODEM="$_bs_am"
			  # Some profiles always cycle CFUN, even when the lock was rejected.
			  _celllock_write "$2" "$3" "$4" || [ "$_CELLLOCK_CYCLE" = 1 ] || exit 1
			  if [ "$2" = off ]; then _reconnect_iface; else _reconnect_iface CEREG; fi
			  _bands_flush
			) >/dev/null 2>&1 </dev/null &
		fi
		;;
	"getantports")
		getantports
		;;
	"json")
		. /usr/share/libubox/jshn.sh
		json_init
		if [ "$_PORT_OK" = "1" ]; then
			json_add_string modem "$(getinfo)"
		else
			json_add_string modem "$(uci -q get "5gmodem.$_bs_sec.model")"
			[ -n "$_MM_AT_STATIC$_NOAT_STATIC" ] || json_add_int nolive 1
		fi
		if [ "$_BAND_READONLY" = "1" ]; then
			if _needs_mm_takeover; then
				json_add_int takeover 1
			else
				json_add_int readonly 1
				[ "$_BAND_MODE_WRITABLE" = "1" ] && json_add_int mode_writable 1
			fi
		fi
		[ -n "$_MM_AT_STATIC" ] && json_add_int mm_at_static 1
		[ -n "$_NOAT_STATIC" ] && json_add_int noat_static 1
		MODES=$(getsupportedmodes)
		if [ "x$MODES" != "xUnsupported" ]; then
			[ "$_PORT_OK" = "1" ] && json_add_string currentmode "$(getmode)"
			json_add_array modes
			for PAIR in $MODES; do
				json_add_object ""
				json_add_string id "${PAIR%%:*}"
				json_add_string label "${PAIR#*:}"
				json_close_object
			done
			json_close_array
		fi
		if [ "$_PORT_OK" = "1" ]; then CL=$(_celllock_effective); else CL=$(_celllock_remembered); fi
		if [ "x$CL" != "xUnsupported" ]; then
			json_add_string celllock "$CL"
			if [ "$_CELLLOCK_WRITEONLY" = 1 ]; then json_add_int cell_writeonly 1; fi
			if [ "$_CELLLOCK_EARFCN_ONLY" = 1 ]; then
				if [ -z "$_DW_PAIR_MODEL" ] || ! _dw_pair_fw "$(_dw_fw)"; then
					json_add_int earfcn_only 1
				else
					case "$_DW_PAIR_MODEL:$CL" in
						81e4:arfcn*) json_add_int earfcn_only 1 ;;
						*) json_add_int earfcn_only 0 ;;
					esac
				fi
			fi
		fi
		G5=$(_live_or_unsupported get5gmode)
		if [ "x$G5" != "xUnsupported" ]; then
			json_add_string mode5g "$G5"
		fi
		CAE=$(_live_or_unsupported getcaenabled)
		if [ "x$CAE" != "xUnsupported" ]; then
			json_add_string ca_enabled "$CAE"
			[ "$_CA_SWITCH" = 1 ] && json_add_string ca_switch 1
		fi
		CL5=$(_live_or_unsupported getcelllock5g)
		if [ "x$CL5" != "xUnsupported" ]; then
			json_add_string celllock5g "$CL5"
		fi
		Q256=$(_live_or_unsupported get256qam)
		if [ "x$Q256" != "xUnsupported" ]; then
			json_add_string qam256 "$Q256"
		fi
		ULCA=$(_live_or_unsupported getulca)
		if [ "x$ULCA" != "xUnsupported" ]; then
			json_add_string ulca "$ULCA"
			[ "$(uci -q get "5gmodem.m_$(active_modem | sed 's/[^A-Za-z0-9]/_/g').save_ulca")" = 1 ] && json_add_int ulca_saved 1
		fi
		if [ "$_PORT_OK" = "1" ] && [ "$_BAND_IDENTIFY_FIRST" != 1 ] && command -v bands_read_snapshot >/dev/null 2>&1; then
			bands_read_snapshot
		fi
		if [ "$_PORT_OK" = "1" ] && command -v bands_split_nr >/dev/null 2>&1 && bands_split_nr; then
			json_add_boolean split_nr 1
		fi
		json_add_array supported
		T=$(getsupportedbands)
		if [ "x$T" != "xUnsupported" ]; then
			for BAND in $T; do
				case "$BAND" in ''|*[!0-9]*) continue ;; esac
				json_add_object ""
				json_add_int band "$BAND"
				_bandtxt_set "$BAND"
				json_add_string txt "${_BTXT##*: }"
				json_close_object
			done
		fi
		json_close_array
		json_add_array enabled
		T=$([ "$_PORT_OK" = "1" ] && getbands)
		if [ -n "$T" ] && [ "x$T" != "xUnsupported" ]; then
			for BAND in $T; do
				case "$BAND" in ''|*[!0-9]*) continue ;; esac
				json_add_int "" "$BAND"
			done
		fi
		json_close_array

		if command -v bands3g_snapshot >/dev/null 2>&1; then
			if bands3g_snapshot; then T3="$_B3_SUPPORTED"; else T3=""; fi
			if [ -n "$_DEFAULT_3G_BANDS" ] && [ "$_PORT_OK" = 1 ]; then
				json_add_string capability3g "$_B3_ADVERTISED"
				json_add_string current_gw_band "$_B3_RAW"
				[ -n "$T3" ] || json_add_int retry3g 1
			fi
		else
			T3=$(getsupportedbands3g)
		fi
		if [ -n "$T3" ] && [ "x$T3" != "xUnsupported" ]; then
			if [ "$(bands3g_style)" = "mask" ]; then
				json_add_array supported3g
				for BAND in $T3; do
					case "$BAND" in ''|*[!0-9]*) continue ;; esac
					json_add_object ""
					json_add_int band "$BAND"
					json_close_object
				done
				json_close_array
				json_add_array enabled3g
				if [ "$_PORT_OK" = "1" ]; then
					for BAND in ${_B3_ENABLED:-$(getbands3g)}; do
						case "$BAND" in ''|*[!0-9]*) continue ;; esac
						json_add_int "" "$BAND"
					done
				fi
				json_close_array
			else
				json_add_array combos3g
				_OIFS="$IFS"; IFS='
'
				for LINE in $T3; do
					[ -n "$LINE" ] || continue
					json_add_object ""
					json_add_string id "${LINE%%:*}"
					json_add_string label "${LINE#*:}"
					json_close_object
				done
				IFS="$_OIFS"
				json_close_array
				[ "$_PORT_OK" = "1" ] && json_add_string current3g "$(getbands3g)"
			fi
		fi

		T2=$(getsupportedbands2g)
		if [ -n "$T2" ] && [ "x$T2" != "xUnsupported" ]; then
			json_add_array supported2g
			for BAND in $T2; do
				case "$BAND" in ''|*[!0-9]*) continue ;; esac
				json_add_object ""
				json_add_int band "$BAND"
				json_close_object
			done
			json_close_array
			json_add_array enabled2g
			if [ "$_PORT_OK" = "1" ]; then
				for BAND in $(getbands2g); do
					case "$BAND" in ''|*[!0-9]*) continue ;; esac
					json_add_int "" "$BAND"
				done
			fi
			json_close_array
		fi

		T=$(getsupportedbands5gnsa)
		if [ "x$T" != "xUnsupported" ]; then
			json_add_array supported5gnsa
			for BAND in $T; do
				case "$BAND" in ''|*[!0-9]*) continue ;; esac
				json_add_object ""
				json_add_int band "$BAND"
				_bandtxt5g_set "$BAND"
				json_add_string txt "${_BTXT##*: }"
				json_close_object
			done
			json_close_array
			json_add_array enabled5gnsa
			T=$([ "$_PORT_OK" = "1" ] && getbands5gnsa)
			if [ -n "$T" ] && [ "x$T" != "xUnsupported" ]; then
				for BAND in $T; do
					case "$BAND" in ''|*[!0-9]*) continue ;; esac
					json_add_int "" "$BAND"
				done
			fi
			json_close_array
		fi
		T=$(getsupportedbands5gsa)
		if [ "x$T" != "xUnsupported" ]; then
			json_add_array supported5gsa
			for BAND in $T; do
				case "$BAND" in ''|*[!0-9]*) continue ;; esac
				json_add_object ""
				json_add_int band "$BAND"
				_bandtxt5g_set "$BAND"
				json_add_string txt "${_BTXT##*: }"
				json_close_object
			done
			json_close_array
			json_add_array enabled5gsa
			T=$([ "$_PORT_OK" = "1" ] && getbands5gsa)
			if [ -n "$T" ] && [ "x$T" != "xUnsupported" ]; then
				for BAND in $T; do
					case "$BAND" in ''|*[!0-9]*) continue ;; esac
					json_add_int "" "$BAND"
				done
			fi
			json_close_array
		fi
		[ -n "$_BAND_RECONNECT_WARN" ] && json_add_boolean bandwarn 1
		[ -n "$_BAND_MODES_ONLY" ] && json_add_int nobandctl 1
		json_dump
		;;
	"help")
		echo "Available commands:"
		echo " $0 getinfo"
		echo " $0 json"
		echo " $0 help"
		echo ""
		echo "for LTE modem"
		echo " $0 getsupportedbands"
		echo " $0 getsupportedbandsext"
		echo " $0 getbands"
		echo " $0 getbandsext"
		echo " $0 setbands \"<band list>\""
		echo ""
		echo "for 5G NSA modem"
		echo " $0 getsupportedbands5gnsa"
		echo " $0 getsupportedbandsext5gnsa"
		echo " $0 getbands5gnsa"
		echo " $0 getbandsext5gnsa"
		echo " $0 setbands5gnsa \"<band list>\""
		echo ""
		echo "for 5G SA modem"
		echo " $0 getsupportedbands5gsa"
		echo " $0 getsupportedbandsext5gsa"
		echo " $0 getbands5gsa"
		echo " $0 getbandsext5gsa"
		echo " $0 setbands5gsa \"<band list>\""
		echo ""
		echo "several lists and the mode in one pass (one radio restart / one MM takeover)"
		echo " $0 setall [mode=<id>] [lte=\"<band list>\"|default] [nsa=...] [sa=...] [3g=...] [2g=...]"
		echo " $0 applyresult [<usb path>]"
		;;
	*)
		echo -n "Modem: "
		getinfo
		echo -n "Supported LTE bands: "
		getsupportedbands
		echo -n "Enabled LTE bands: "
		getbands
		echo ""
		getsupportedbandsext
		T=$(getsupportedbands5gnsa)
		if [ "x$T" != "xUnsupported" ]; then
			echo -n "Supported 5G NSA bands: "
			getsupportedbands5gnsa
			echo -n "Enabled 5G NSA bands: "
			getbands5gnsa
			echo ""
			getsupportedbandsext5gnsa
		fi
		T=$(getsupportedbands5gsa)
		if [ "x$T" != "xUnsupported" ]; then
			echo -n "Supported 5G SA bands: "
			getsupportedbands5gsa
			echo -n "Enabled 5G SA bands: "
			getbands5gsa
			echo ""
			getsupportedbandsext5gsa
		fi
		;;
esac

exit 0
