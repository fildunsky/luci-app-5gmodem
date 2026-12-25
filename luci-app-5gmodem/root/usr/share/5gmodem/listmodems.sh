#!/bin/sh

CACHE=/tmp/5gmodem/listmodems.cache
STAMP=/tmp/5gmodem/listmodems.stamp
TTL=8

uptime_s() {
	IFS=' ' read -r _us _ < /proc/uptime
	printf '%s\n' "${_us%%.*}"
}

if [ "$1" = "--refresh" ]; then
	rm -f "$CACHE" "$STAMP"
elif [ -s "$CACHE" ]; then
	IFS=' ' read -r _now _ < /proc/uptime; _now="${_now%%.*}"
	_then=""; read -r _then 2>/dev/null < "$STAMP"
	case "$_then" in ''|*[!0-9]*) _then="" ;; esac
	if [ -n "$_then" ] && [ "$((_now - _then))" -ge 0 ] && [ "$((_now - _then))" -lt "$TTL" ]; then
		cat "$CACHE"
		exit 0
	fi
fi

esc() {
	case "$1" in
		*\\*|*\"*) echo "$1" | sed 's/\\/\\\\/g; s/"/\\"/g' ;;
		*) echo "$1" ;;
	esac
}

[ -r /usr/share/5gmodem/lib.sh ] && . /usr/share/5gmodem/lib.sh
[ -r /usr/share/5gmodem/notmodem.sh ] && . /usr/share/5gmodem/notmodem.sh

owner_node() {
	b="${1##*/}"
	p=$(readlink -f "/sys/class/tty/$b/device" 2>/dev/null)
	[ -n "$p" ] || p=$(readlink -f "/sys/class/usbmisc/$b/device" 2>/dev/null)
	[ -n "$p" ] || p=$(readlink -f "/sys/class/net/$b/device" 2>/dev/null)
	while [ -n "$p" ] && [ "$p" != "/" ] && [ ! -f "$p/idVendor" ]; do p="${p%/*}"; done
	[ -f "$p/idVendor" ] && echo "$p"
}

NODES=""
NCNT=0
NL='
'
PORTREC=""
SKIPNODES=""
for t in /dev/ttyUSB* /dev/ttyACM* /dev/cdc-wdm* /dev/wwan*; do
	[ -e "$t" ] || continue
	n=$(owner_node "$t")
	[ -n "$n" ] || continue

	idx=""
	i=1
	for known in $NODES; do
		[ "$known" = "$n" ] && { idx=$i; break; }
		i=$((i + 1))
	done
	if [ -z "$idx" ]; then
		case " $SKIPNODES " in *" $n "*) continue ;; esac
		if command -v android_phone_path >/dev/null 2>&1 && android_phone_path "${n##*/}"; then
			SKIPNODES="$SKIPNODES $n"
			continue
		fi
		if command -v usb_is_modem >/dev/null 2>&1 && ! usb_is_modem "$n"; then
			SKIPNODES="$SKIPNODES $n"
			continue
		fi
		NCNT=$((NCNT + 1)); idx=$NCNT
		NODES="$NODES $n"
	fi

	case "$t" in
		/dev/ttyUSB*|/dev/ttyACM*) PORTREC="${PORTREC}${idx} tty ${t}${NL}" ;;
		*)                         PORTREC="${PORTREC}${idx} wdm ${t}${NL}" ;;
	esac
done

for _wpt in /sys/class/wwan/*; do
	[ -e "$_wpt/device" ] || continue
	_wnode="/dev/${_wpt##*/}"
	[ -c "$_wnode" ] || continue
	_wdev=$(readlink -f "$_wpt/device" 2>/dev/null)
	_wpci=""
	while [ -n "$_wdev" ] && [ "$_wdev" != "/" ] && [ "$_wdev" != "/sys" ]; do
		[ -f "$_wdev/idVendor" ] && break
		if [ -e "/sys/bus/pci/devices/${_wdev##*/}" ]; then _wpci="$_wdev"; break; fi
		if [ -d "$_wdev/remoteproc" ]; then _wpci="$_wdev"; break; fi
		_wdev="${_wdev%/*}"
	done
	[ -n "$_wpci" ] || continue

	idx=""
	i=1
	for known in $NODES; do
		[ "$known" = "$_wpci" ] && { idx=$i; break; }
		i=$((i + 1))
	done
	if [ -z "$idx" ]; then
		NCNT=$((NCNT + 1)); idx=$NCNT
		NODES="$NODES $_wpci"
	fi
	# by the port type: AT is a tty, MBIM/QMI are control channels; diagnostic and flashing
	# ports (QCDM, FIREHOSE, FASTBOOT, XMMRPC...) are neither and used to be taken as one
	_wtype=$(cat "$_wpt/type" 2>/dev/null | tr 'a-z' 'A-Z')
	case "$_wtype:${_wpt##*/}" in
		AT:*|:*at*)            PORTREC="${PORTREC}${idx} tty ${_wnode}${NL}" ;;
		MBIM:*|QMI:*|:*)       PORTREC="${PORTREC}${idx} wdm ${_wnode}${NL}" ;;
	esac
done

# PCIe modems: the data netdev sits under another MHI channel than the control ports
if command -v pci_data_netdev >/dev/null 2>&1; then
	_pi=0
	for _pnode in $NODES; do
		_pi=$((_pi + 1))
		[ -e "/sys/bus/pci/devices/${_pnode##*/}" ] || continue
		_pnet=$(pci_data_netdev "${_pnode##*/}")
		[ -n "$_pnet" ] && PORTREC="${PORTREC}${_pi} net ${_pnet}${NL}"
	done
fi

_lm_fg360=""
if command -v fg360_native >/dev/null 2>&1 && fg360_native; then
	_lm_fg360=1
	NCNT=$((NCNT + 1))
	NODES="$NODES /sys/kernel/ccci"
	_fg_net=$(fg360_native_netdev "$(fg360_native_iface ccci)")
	[ -n "$_fg_net" ] && PORTREC="${PORTREC}${NCNT} net ${_fg_net}${NL}"
elif [ -e /dev/ttyMTK0 ] && command -v soc_modem_node >/dev/null 2>&1 && soc_modem_node ccci >/dev/null; then
	NCNT=$((NCNT + 1))
	NODES="$NODES /sys/kernel/ccci"
	PORTREC="${PORTREC}${NCNT} tty /dev/ttyMTK0${NL}"
	[ -d /sys/class/net/ccmni0 ] && PORTREC="${PORTREC}${NCNT} net ccmni0${NL}"
fi

# Serial ports can appear before or after Ethernet on a composite stick.
# Attach its data interface to the same record, even when AT was found first.
web_net_candidate() {
	local _if _class
	usb_web_link "${1##*/}" && [ "$USB_WEB_NET" = "$2" ] || return 1
	command -v is_not_modem >/dev/null 2>&1 && is_not_modem "$USB_WEB_ID" && return 1
	[ -n "$USB_WEB_EXACT" ] && return 0
	for _if in "$1"/*:*; do
		read -r _class 2>/dev/null < "$_if/bInterfaceClass" || continue
		[ "$_class" = ff ] && return 1
	done
	return 0
}

for _nd in /sys/class/net/*; do
	[ -e "$_nd/device" ] || continue
	_dev=$(readlink -f "$_nd/device" 2>/dev/null)
	while [ -n "$_dev" ] && [ -n "${_dev%/}" ] && [ "$_dev" != "/" ] && [ ! -f "$_dev/idVendor" ]; do _dev="${_dev%/*}"; done
	[ -f "$_dev/idVendor" ] || continue
	if command -v usb_web_link >/dev/null 2>&1 && web_net_candidate "$_dev" "${_nd##*/}"; then
		idx=1
		for known in $NODES; do
			[ "$known" = "$_dev" ] && break
			idx=$((idx + 1))
		done
		if [ "$idx" -gt "$NCNT" ]; then
			NCNT=$idx
			NODES="$NODES $_dev"
		fi
		PORTREC="${PORTREC}${idx} net ${USB_WEB_NET}${NL}"
		continue
	fi
	case " $NODES " in *" $_dev "*) continue ;; esac
	_tskip=0
	if ! { command -v android_phone_path >/dev/null 2>&1 && android_phone_path "${_dev##*/}"; }; then
		for _tp in "$_dev"/*:*/ttyUSB* "$_dev"/*:*/tty/tty* "$_dev"/*:*/usbmisc/*; do
			[ -e "$_tp" ] && { _tskip=1; break; }
		done
	fi
	[ "$_tskip" = 1 ] && continue
	if command -v openstick_netdev >/dev/null 2>&1 &&
	   _tether_openstick=$(openstick_netdev "$_dev"); then
		NCNT=$((NCNT + 1))
		NODES="$NODES $_dev"
		PORTREC="${PORTREC}${NCNT} net $_tether_openstick${NL}"
		continue
	fi
	_tkm=0
	command -v known_modem_path >/dev/null 2>&1 && known_modem_path "${_dev##*/}" && _tkm=1
	_trndis=0
	for _if in "$_dev"/*:*; do
		[ -f "$_if/bInterfaceClass" ] || continue
		case "$(cat "$_if/bInterfaceClass" 2>/dev/null)/$(cat "$_if/bInterfaceSubClass" 2>/dev/null)/$(cat "$_if/bInterfaceProtocol" 2>/dev/null)" in
			ef/04/01|e0/01/03) _trndis=1; break ;;
			02/0d/*|02/06/*) _trndis=2 ;;
		esac
	done
	if [ "$_trndis" = 2 ]; then
		_trndis=$_tkm
		read -r _tcv < "$_dev/idVendor"
		command -v tether_cdc_vid >/dev/null 2>&1 && tether_cdc_vid "$_tcv" && _trndis=1
	fi
	[ "$_trndis" = 1 ] || continue
	NCNT=$((NCNT + 1))
	NODES="$NODES $_dev"
	PORTREC="${PORTREC}${NCNT} net $(basename "$_nd")${NL}"
done

command -v is_iphone >/dev/null 2>&1 && for _ad in /sys/bus/usb/devices/*; do
	case "${_ad##*/}" in *:*|usb*) continue ;; esac
	[ -f "$_ad/idVendor" ] || continue
	read -r _adv < "$_ad/idVendor"
	[ "$_adv" = 05ac ] || continue
	is_iphone "${_ad##*/}" || continue
	_adr=$(readlink -f "$_ad" 2>/dev/null)
	[ -n "$_adr" ] || continue
	case " $NODES " in *" $_adr "*) continue ;; esac
	NCNT=$((NCNT + 1))
	NODES="$NODES $_adr"
	_adn=$(iphone_netdev "${_ad##*/}")
	[ -n "$_adn" ] && PORTREC="${PORTREC}${NCNT} net ${_adn}${NL}"
done

_UCISNAP=$(uci -q show 5gmodem 2>/dev/null)
# path and vidpid of every saved modem section in one pass over the snapshot, not two uci calls per section
while IFS='|' read -r _ts _tp _tsv; do
	[ -n "$_ts" ] || continue
	case "$_tp" in *-*) ;; *) continue ;; esac
	_td=$(readlink -f "/sys/bus/usb/devices/$_tp" 2>/dev/null)
	[ -n "$_td" ] && [ -f "$_td/idVendor" ] || continue
	case " $NODES " in *" $_td "*) continue ;; esac
	_tsv="${_tsv%%:*}"
	[ -n "$_tsv" ] && [ "$(cat "$_td/idVendor" 2>/dev/null)" = "$_tsv" ] || continue
	_tn=""
	for _ti in /sys/bus/usb/devices/"$_tp":*/net/*; do
		[ -e "$_ti" ] && { _tn=$(basename "$_ti"); break; }
	done
	[ -n "$_tn" ] || continue
	NCNT=$((NCNT + 1))
	NODES="$NODES $_td"
	PORTREC="${PORTREC}${NCNT} net ${_tn}${NL}"
done <<TETHER_EOF
$(printf '%s\n' "$_UCISNAP" | awk -F= -v q="'" '
	/^5gmodem\.m_[^.=]*=modem$/ { o[++n] = substr($1, 9); next }
	/^5gmodem\.m_[^.=]*\.(path|vidpid)=/ {
		k = substr($1, 9); v = substr($0, length($1) + 2)
		if (substr(v, 1, 1) == q) v = substr(v, 2)
		if (substr(v, length(v), 1) == q) v = substr(v, 1, length(v) - 1)
		split(k, a, "."); val[a[1] "." a[2]] = v
	}
	END { for (i = 1; i <= n; i++) print o[i] "|" val[o[i] ".path"] "|" val[o[i] ".vidpid"] }')
TETHER_EOF

_ALIASMAP=$(printf '%s\n' "$_UCISNAP" | awk -F"[.=]" '
	/\.alias_imei=/ { gsub(/^.|.$/, "", $NF); imei[$2] = $NF; next }
	/\.alias=/       { line = $0; sub(/^[^=]*=/, "", line); gsub(/^.|.$/, "", line); nm[$2] = line }
	END { for (s in nm) if (nm[s] != "" && imei[s] != "") printf "%s\t%s\n", imei[s], nm[s] }')
_IMEIS_PRESENT=""
for _n in $NODES; do
	_p=$(basename "$_n")
	_s="m_$(echo "$_p" | sed 's/[^A-Za-z0-9]/_/g')"
	_im=$(printf '%s\n' "$_UCISNAP" | sed -n "s/^5gmodem\.$_s\.imei='\(.*\)'\$/\1/p" | head -1)
	[ -n "$_im" ] && _IMEIS_PRESENT="$_IMEIS_PRESENT$_im
"
done

OUT=""
if [ -d /sys/class/net/ccmni0 ] && [ "$(uci -q get 5gmodem.m_mt60.vidpid)" = '0e8d:2004' ]; then
	_mt60_snapshot=/tmp/mt60-radio/metrics.json
	_mt60_op=""
	_mt60_at=$(jsonfilter -i "$_mt60_snapshot" -e '@.sampled_uptime' 2>/dev/null)
	case "$_mt60_at" in
		''|*[!0-9]*) ;;
		*)
			_mt60_age=$(( $(uptime_s) - _mt60_at ))
			if [ "$_mt60_age" -ge 0 ] && [ "$_mt60_age" -le 18 ]; then
				_mt60_op=$(jsonfilter -i "$_mt60_snapshot" -e '@.operator' 2>/dev/null | tr -d '\000-\037\177')
			fi
			;;
	esac
	OUT='{"path":"mt60","vidpid":"0e8d:2004","product":"t60_extchg_k62","model":"OLAX MT60","sim_icon":true,"tty":[],"wdm":[],"net":["ccmni0","ccmni1"],"operator":"'"$(esc "$_mt60_op")"'"}'
fi
i=0
for n in $NODES; do
	i=$((i + 1))
	path=$(basename "$n")
	vid=$(cat "$n/idVendor" 2>/dev/null)
	pid=$(cat "$n/idProduct" 2>/dev/null)
	if [ -z "$vid" ] && [ -f "$n/vendor" ] && [ -f "$n/device" ]; then
		vid=$(cat "$n/vendor" 2>/dev/null); vid="${vid#0x}"
		pid=$(cat "$n/device" 2>/dev/null); pid="${pid#0x}"
	fi
	_soc=""
	_native=""
	if [ "$path" = ccci ] && [ "$_lm_fg360" = 1 ]; then
		_native=1
		_soc=1
	elif [ -z "$vid" ] && { [ -d "$n/remoteproc" ] || [ "$n" = /sys/kernel/ccci ]; } && command -v soc_modem_vidpid >/dev/null 2>&1; then
		_soc=1
		vid=$(soc_modem_vidpid); pid="${vid#*:}"; vid="${vid%%:*}"
	fi
	vp="$vid:$pid"
	[ -n "$_native" ] && vp=""
	prod=$(esc "$(cat "$n/product" 2>/dev/null)")
	[ -n "$_soc" ] && prod=$(esc "$(soc_modem_model "$path")")
	ttys=""; wdms=""; nets=""
	while read -r _ri _rt _rp; do
		[ "$_ri" = "$i" ] || continue
		case "$_rt" in
			tty) ttys="${ttys}${ttys:+,}\"$_rp\"" ;;
			wdm) wdms="${wdms}${wdms:+,}\"$_rp\"" ;;
			net) nets="${nets}${nets:+,}\"$_rp\"" ;;
		esac
	done <<PORTREC_EOF
$PORTREC
PORTREC_EOF
	_sec="m_$(echo "$path" | sed 's/[^A-Za-z0-9]/_/g')"
	model=$(uci -q get "5gmodem.$_sec.model" 2>/dev/null)
	if command -v model_text_ok >/dev/null 2>&1; then model_text_ok "$model" || model=""; fi
	case "$model" in
		*OK*) command -v at_strip_ok >/dev/null 2>&1 && model=$(at_strip_ok "$model") ;;
	esac
	[ -n "$model" ] && model=$(model_alias "$model" "$vp")
	if [ -n "$model" ] && command -v _model_vendor_ok >/dev/null 2>&1 \
	   && ! _model_vendor_ok "$model" "$vid:$pid"; then
		model=""
	fi
	_mv=$(uci -q get "5gmodem.$_sec.model_vp" 2>/dev/null)
	# A phone changes its product id when USB debugging is switched; its saved model holds while the vendor is the same.
	if [ -n "$_mv" ] && [ "$_mv" != "$vid:$pid" ] \
	   && ! { [ "${_mv%%:*}" = "$vid" ] && command -v android_vid >/dev/null 2>&1 && android_vid "$vid"; }; then
		model=""
	fi
	if [ -z "$model" ]; then
		_prodraw=$(cat "$n/product" 2>/dev/null)
		model=$(model_alias "$_prodraw" "$vp" product)

		case "$_prodraw" in
			*Generic\ Mobile\ Broadband*|*HSUSB\ Device*|*Mobile\ Broadband\ Adapter*)
				model=$(profile_get "$vp" generic_label)
				[ -n "$model" ] || model="$vid:$pid"
				;;
		esac
	fi
	[ -z "$model" ] && [ -n "$_soc" ] && model="$prod"
	[ -n "$_native" ] && model="$prod"
	[ -z "$model" ] && [ -n "$vid" ] && [ ! -f "$n/product" ] && model="$vid:$pid"
	model=$(esc "$model")
	_opname=""
	_opif=$(uci -q get "5gmodem.$_sec.network" 2>/dev/null)
	[ -n "$_opif" ] && [ -s "/tmp/5gmodem/op_$_opif" ] && \
		_opname=$(esc "$(cat "/tmp/5gmodem/op_$_opif" 2>/dev/null | tr -d '\n')")
	[ -z "$_opname" ] && [ -n "$_opif" ] && [ -s "/tmp/5gmodem/netpri_op_$_opif" ] && \
		_opname=$(esc "$(cat "/tmp/5gmodem/netpri_op_$_opif" 2>/dev/null | tr -d '\n')")
	_opplmn=""
	_opmetrics="/tmp/5gmodem/metrics_$(snap_key "$path").json"
	if [ -s "$_opmetrics" ]; then
		_opvisited=$(esc "$(jsonfilter -i "$_opmetrics" -e '@.operator_name' 2>/dev/null)")
		case "$_opvisited" in -|--) _opvisited="" ;; esac
		# A cached home brand can outlive the SIM that supplied it.
		if [ -n "$_opname" ] && [ -z "$_opvisited" ]; then
			case "$(jsonfilter -i "$_opmetrics" -e '@.registration' 2>/dev/null)" in
				"SIM not inserted"|"SIM failure") _opname="" ;;
			esac
		fi
		[ -n "$_opname" ] || _opname="$_opvisited"
		# When the cached tab name denotes a different home brand, keep it independent
		# of the visited network code.
		if [ -z "$_opname" ] || [ "$_opname" = "$_opvisited" ]; then
			_opplmn=$(jsonfilter -i "$_opmetrics" -e '@.operator_mcc' -e '@.operator_mnc' 2>/dev/null | tr -d '\n')
		elif [ "$_opname" = "$(esc "$(jsonfilter -i "$_opmetrics" -e '@.home_operator' 2>/dev/null)")" ]; then
			_opplmn=$(jsonfilter -i "$_opmetrics" -e '@.home_mcc' -e '@.home_mnc' 2>/dev/null | tr -d '\n')
		fi
		case "$_opplmn" in *[!0-9]*) _opplmn="" ;; esac
	fi
	[ -n "$OUT" ] && OUT="$OUT,"
	_alias=""
	_myimei=$(uci -q get "5gmodem.$_sec.imei" 2>/dev/null)
	if [ -n "$_myimei" ] && [ "$(printf '%s\n' "$_IMEIS_PRESENT" | grep -c "^$_myimei\$")" = 1 ]; then
		_alias=$(printf '%s\n' "$_ALIASMAP" | sed -n "s/^$_myimei	//p" | head -1)
	fi
	if [ -z "$_alias" ]; then
		_seca=$(printf '%s\n' "$_UCISNAP" | sed -n "s/^5gmodem\.$_sec\.alias='\(.*\)'\$/\1/p" | head -1)
		if [ -n "$_seca" ]; then
			_secam=$(printf '%s\n' "$_UCISNAP" | sed -n "s/^5gmodem\.$_sec\.alias_imei='\(.*\)'\$/\1/p" | head -1)
			if [ -z "$_secam" ] || [ "$_secam" = "$_myimei" ]; then
				_alias="$_seca"
			fi
		fi
	fi
	_alias=$(esc "$_alias")
	_tx=""
	if [ "$vp" = 18d1:d001 ] && command -v openstick_netdev >/dev/null 2>&1 && openstick_netdev "$n" >/dev/null; then
		model="AI OpenStick"
		_tx=',"tether":"router","tether_state":"ready"'
	elif [ -n "$_native" ]; then
		_tx=',"backend":"fg360","sim_icon":true'
	elif [ "$vid" = 05ac ] && command -v is_iphone >/dev/null 2>&1 && is_iphone "$path"; then
		_tx=",\"tether\":\"iphone\",\"tether_state\":\"$(iphone_state "$path")\""
	else
		case "$_UCISNAP" in
			*"5gmodem.$_sec.kind='tether'"*)
				if ! { command -v known_modem_path >/dev/null 2>&1 && known_modem_path "$path"; }; then
					_txs=ready; [ -n "$nets" ] || _txs=no_netdev
					_txo=phone; command -v tether_os >/dev/null 2>&1 && _txo=$(tether_os "$path")
					_tx=",\"tether\":\"$_txo\",\"tether_state\":\"$_txs\""
				fi ;;
		esac
	fi
	OUT="$OUT{\"path\":\"$path\",\"vidpid\":\"$vp\",\"product\":\"$prod\",\"model\":\"$model\",\"alias\":\"$_alias\",\"serial\":\"$(esc "$(serial_of "$n")")\",\"operator\":\"$_opname\",\"operator_plmn\":\"$_opplmn\",\"tty\":[$ttys],\"wdm\":[$wdms],\"net\":[$nets]$_tx}"
done
OUT="[$OUT]"

printf '%s\n' "$OUT" > "$CACHE.tmp.$$" 2>/dev/null && mv "$CACHE.tmp.$$" "$CACHE" 2>/dev/null
uptime_s > "$STAMP" 2>/dev/null

printf '%s\n' "$OUT"
