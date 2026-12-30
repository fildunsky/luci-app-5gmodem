# Data only. Never source a modem parser to discover its capabilities.
# Arguments: key, model, revision, physical protocol, owner, product, family, optional field.
profile_resolve() {
	local dir="${_catalog_dir:-/usr/share/5gmodem/modem}"
	LC_ALL=C CAT_KEY="$1" CAT_MODEL="${2-}" CAT_REV="${3-}" CAT_PROTO="${4-}" CAT_OWNER="${5-}" \
		CAT_PRODUCT="${6-}" CAT_FAMILY="${7-}" CAT_FIELD="${8-}" awk -f "$dir/resolve.awk" "$dir/catalog.tsv"
}

# Accept a USB VID:PID or an explicit bus/key. Legacy callers of quirks.sh
# also pass the native SoC and PCI IDs without bus information.
profile_get() {
	local key dir="${_catalog_dir:-/usr/share/5gmodem/modem}"
	case "$1" in
		????:????)
			key="${1%:*}${1#*:}"
			case "$key" in *[!0-9a-f]*) return 1 ;; esac
			if [ -f "$dir/pci/$key" ]; then key=pci/$key
			elif [ -f "$dir/soc/$key" ]; then key=soc/$key
			else key=usb/$key; fi ;;
		usb/*|pci/*|soc/*) key=$1 ;;
		*) return 1 ;;
	esac
	profile_resolve "$key" "${3-}" "" "${4-}" "${5-}" "${6-}" "${7-}" "${2-}"
}

# Installation and USB maintenance use only unconditional exact IDs.
profile_usb_ids() {
	local dir="${_catalog_dir:-/usr/share/5gmodem/modem}"
	LC_ALL=C awk -v flag="$1" '
		$1 ~ /^usb\/[0-9a-f]+$/ && length($1)==12 && $2=="-" {
			for (i=3; i<=NF; i++) if ($i==flag) {
				print substr($1,5,4) ":" substr($1,9,4)
				break
			}
		}' "$dir/catalog.tsv"
}

# Get one property from an already resolved snapshot, without eval.
profile_field() {
	local line
	while IFS= read -r line; do
		case "$line" in "$2="*) printf '%s\n' "${line#*=}"; return 0 ;; esac
	done <<EOF
$1
EOF
	return 1
}

# Netifd names the owner instead of the physical protocol for managed links.
# Resolve its actual transport on this device only. Never take another WDM.
profile_link() {
	local node drv
	PROFILE_PROTO=$2 PROFILE_OWNER=direct
	case "${2-}" in
		mbimp) PROFILE_OWNER=mm; PROFILE_PROTO=mbim ;;
		modemmanager)
			PROFILE_OWNER=mm PROFILE_PROTO=
			for node in /sys/bus/usb/devices/"$1":*/usbmisc/cdc-wdm*; do
				[ -e "$node" ] || continue
				drv=$(readlink "${node%/usbmisc/*}/driver" 2>/dev/null)
				case "${drv##*/}" in
					cdc_mbim) PROFILE_PROTO=mbim; break ;;
					qmi_wwan|qmi_wwan_[qfs]) PROFILE_PROTO=qmi; break ;;
				esac
			done ;;
		'') PROFILE_OWNER= ;;
	esac
}

# A poll uses one snapshot even when several capabilities are needed.
profile_metrics() {
	local snapshot key value
	_metrics_handler=$1 _metrics_probe= PROFILE_FAMILY= PROFILE_MBIM_NAS= PROFILE_TS_SENSORS=
	snapshot=$(profile_resolve "$@") || return 1
	while IFS='=' read -r key value; do
		case "$key" in
			metrics) _metrics_handler=$value ;;
			probe) _metrics_probe=$value ;;
			family) PROFILE_FAMILY=$value ;;
			PROFILE_MBIM_NAS) PROFILE_MBIM_NAS=$value ;;
			PROFILE_TS_SENSORS) PROFILE_TS_SENSORS=$value ;;
		esac
	done <<EOF
$snapshot
EOF
}

# Shared OEM IDs require the complete descriptor signature. FOX2 has
# only one safe tty even during partial enumeration.
_fox_descriptor() {
	local c s p
	read -r c < "$1/bInterfaceClass" && read -r s < "$1/bInterfaceSubClass" &&
		read -r p < "$1/bInterfaceProtocol" && [ "$c/$s/$p" = "$2" ]
}

_fox_layout() {
	local cfg base count
	read -r cfg < "$1/bConfigurationValue" || return 1
	base="$1/${1##*/}:$cfg"
	if [ "$2" = FOX ]; then
		read -r count < "$1/bNumInterfaces" && [ "$count" = 7 ] &&
			_fox_descriptor "$base.4" ff/ff/60 && _fox_descriptor "$base.5" ff/ff/30 &&
			_fox_descriptor "$base.6" ff/42/01 && _fox_descriptor "$base.2" ff/ff/40 || return 1
	fi
	if _fox_descriptor "$base.2" ff/ff/40; then echo CNADGDD; else echo DDDDDDD; fi
}

# One letter per USB interface, in bInterfaceNumber order. Never infer a
# serial role from the tty suffix or from an alias to another modem parser.
profile_at_layout() {
	local usb="/sys/bus/usb/devices/$1" vid pid layout cfg count i=0 cls rest
	case "$1" in ''|*[!0-9.-]*) return 1 ;; esac
	read -r vid < "$usb/idVendor" || return 1
	read -r pid < "$usb/idProduct" || return 1
	layout=$(profile_get "usb/$vid$pid" at_layout)
	case "$layout" in
		RXM)
			read -r cfg < "$usb/bConfigurationValue" || return 1
			read -r count < "$usb/bNumInterfaces" && [ "$count" = 7 ] || return 1
			# DIAG, ADB, DUN, NMEA, QMI, storage, DPL. Only DUN accepts AT.
			local base="$usb/$1:$cfg"
			for cls in ff/ff/30 ff/42/01 ff/00/00 ff/00/00 ff/ff/ff 08/06/50 ff/ff/ff; do
				_fox_descriptor "$base.$i" "$cls" || return 1
				i=$((i + 1))
			done
			echo QXAGXXX; return 0 ;;
		FOX2) _fox_layout "$usb" FOX2 || echo DDDDDDD; return 0 ;;
		FOX) _fox_layout "$usb" FOX; return $? ;;
	esac
	[ -n "$layout" ] || return 1
	read -r cfg < "$usb/bConfigurationValue" || return 1
	read -r count < "$usb/bNumInterfaces" || return 1
	[ "$count" = "${#layout}" ] || return 1
	rest=$layout
	while [ -n "$rest" ]; do
		read -r cls < "$usb/$1:$cfg.$i/bInterfaceClass" || return 1
		case "${rest%"${rest#?}"}:$cls" in
			C:02|C:e0|N:0a|[ADGMLQ]:ff|X:*) ;;
			*) return 1 ;;
		esac
		rest=${rest#?}
		i=$((i + 1))
	done
	printf '%s\n' "$layout"
}

profile_at_role() {
	local node num layout="$2"
	node=$(readlink -f "/sys/class/tty/${3##*/}/device") || return 1
	[ -f "$node/bInterfaceNumber" ] || node=${node%/*}
	[ "${node%/*}" = "$(readlink -f "/sys/bus/usb/devices/$1")" ] || return 1
	read -r num < "$node/bInterfaceNumber" || return 1
	case "$num" in 0[0-9]) num=${num#0} ;; *) return 1 ;; esac
	while [ "$num" -gt 0 ]; do layout=${layout#?}; num=$((num - 1)); done
	printf '%s\n' "${layout%"${layout#?}"}"
}

# Unknown layouts retain their original ordering. Never offer diagnostic,
# GNSS or log channels to the automatic scanner on a recognised layout.
profile_at_candidates() {
	local path="$1" layout tty primary="" secondary=""
	shift
	layout=$(profile_at_layout "$path" 2>/dev/null) || { echo "$*"; return; }
	for tty in "$@"; do
		case "$(profile_at_role "$path" "$layout" "$tty" 2>/dev/null)" in
			A) primary="$primary $tty" ;;
			M) secondary="$secondary $tty" ;;
		esac
	done
	echo "$primary$secondary"
}

profile_at_blocked() {
	local layout
	case "$2" in /dev/ttyUSB*) ;; *) return 1 ;; esac
	layout=$(profile_at_layout "$1" 2>/dev/null) || return 1
	case "$layout" in
		CNADGDD|DDDDDDD|QXAGXXX)
			[ "$(profile_at_role "$1" "$layout" "$2" 2>/dev/null)" != A ]; return $? ;;
	esac
	case "$(profile_at_role "$1" "$layout" "$2" 2>/dev/null)" in
		D|G|L|Q) return 0 ;;
	esac
	return 1
}
