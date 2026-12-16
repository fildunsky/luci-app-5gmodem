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
