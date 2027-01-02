[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

[ ! -r /usr/share/5gmodem/modem/catalog.sh ] || . /usr/share/5gmodem/modem/catalog.sh

_proto_cls() {
	case "$1" in
		wdm)     _PCL="mbim|mbimp|qmi|qmiraw" ;;
		wdmdev)  _PCL="mbim|mbimp|qmi|qmiraw|ncm" ;;
		direct)  _PCL="qmi|qmiraw|mbim" ;;
		uqmi)    _PCL="qmi|qmiraw" ;;
		proxy)   _PCL="mbimp" ;;
		mm)      _PCL="modemmanager|mbimp" ;;
		nomm)    _PCL="qmi|qmiraw|mbim|xmm|ncm|atc|3g|wwan|ppp|fibocom" ;;
		at)      _PCL="fibocom|atc|xmm|ncm|3g|wwan" ;;
		serial)  _PCL="xmm|ncm|atc|3g|wwan|ppp" ;;
		dialtty) _PCL="xmm|atc" ;;
		own)     _PCL="fibocom|qmiraw|mbimp" ;;
		modem)   _PCL="mbim|mbimp|qmi|qmiraw|modemmanager|fibocom|atc|xmm|ncm|3g|wwan|ppp" ;;
		*)       _PCL="" ;;
	esac
}

proto_in() {
	[ -n "$2" ] || return 1
	_proto_cls "$1"
	case "|$_PCL|" in
		*"|$2|"*) return 0 ;;
	esac
	return 1
}

proto_re() {
	_proto_cls "$1"
	printf '%s\n' "$_PCL"
}

serial_valid() {
	_sv="$1"
	[ -n "$_sv" ] || return 1
	case "$_sv" in
		-|0|none|None|N/A) return 1 ;;
		0123456789ABCDEF|0123456789abcdef|2e6172c9) return 1 ;;
		*[!A-Za-z0-9._:-]*) return 1 ;;
	esac
	[ "${#_sv}" -ge 6 ] || return 1
	_sv1="${_sv%"${_sv#?}"}"
	case "$_sv" in
		*[!"$_sv1"]*) ;;
		*) return 1 ;;
	esac
	return 0
}

stub_serial_known() {
	[ -n "$1" ] || return 1
	case " $(uci -q get "5gmodem.@5gmodem[0].stub_serials" 2>/dev/null) " in
		*" $1 "*) return 0 ;;
	esac
	return 1
}

stub_serial_add() {
	[ -n "$1" ] || return 0
	stub_serial_known "$1" && return 0
	_ssa_l=$(uci -q get "5gmodem.@5gmodem[0].stub_serials" 2>/dev/null)
	uci -q set "5gmodem.@5gmodem[0].stub_serials=${_ssa_l:+$_ssa_l }$1"
	uci -q show 5gmodem 2>/dev/null | grep -F ".serial='$1'" \
		| sed -n "s/^5gmodem\.\(m_[^.]*\)\.serial=.*/\1/p" \
		| while read -r _ssa_s; do
			[ -n "$_ssa_s" ] && uci -q delete "5gmodem.$_ssa_s.serial"
		done
	uci -q commit 5gmodem
	logger -t 5gmodem "serial $1 is a batch value (seen on two devices) - no longer used as a modem identity"
	return 0
}

# sysfs reads with the read builtin: listmodems.sh walks every USB device here on each rebuild
_sysfs_line() {
	_SFL=""
	IFS= read -r _SFL 2>/dev/null < "$1"
	case "$_SFL" in *[[:cntrl:]]*) _SFL=$(printf '%s' "$_SFL" | tr -d '\r\n') ;; esac
}

serial_of() {
	_sysfs_line "$1/serial"; _so_s="$_SFL"
	serial_valid "$_so_s" || { printf ''; return 1; }
	stub_serial_known "$_so_s" && { printf ''; return 1; }
	_so_n=0
	for _so_d in /sys/bus/usb/devices/*; do
		[ -f "$_so_d/serial" ] || continue
		_sysfs_line "$_so_d/serial"
		[ "$_SFL" = "$_so_s" ] && _so_n=$((_so_n + 1))
	done
	[ "$_so_n" = 1 ] || { stub_serial_add "$_so_s"; printf ''; return 1; }
	printf '%s' "$_so_s"
}

# Compare the current enumeration with the one that produced the radio
# snapshot. On PCI the device directory changes on removal/re-enumeration.
modem_generation() {
	local gen
	case "$1" in
		????:??:??.?)
			gen=$(ls -idL "/sys/bus/pci/devices/$1" 2>/dev/null | awk '{print $1}') ;;
		''|*[!0-9.-]*) return 1 ;;
		*) read -r gen 2>/dev/null < "/sys/bus/usb/devices/$1/devnum" || return 1 ;;
	esac
	case "$gen" in ''|*[!0-9]*) return 1 ;; esac
	echo "$gen"
}

path_for_wdm() {
	local d
	d=$(readlink -f "/sys/class/usbmisc/$(basename "${1:-x}")/device" 2>/dev/null)
	while [ -n "$d" ] && [ "$d" != "/" ] && [ ! -f "$d/idVendor" ]; do d=$(dirname "$d"); done
	[ -f "$d/idVendor" ] && basename "$d"
}

usb_path_present() {
	[ -n "$1" ] || return 1
	[ -e "/sys/bus/usb/devices/$1" ] || [ -e "/sys/bus/pci/devices/${1##*/}" ] || soc_modem_node "$1" >/dev/null
}

# The same VID:PID may be present on several ports with different drivers.
# Only consider network endpoints of the selected physical device.
usb_data_proto() {
	local net driver proto found=""
	[ -n "$1" ] || return 1
	for net in "/sys/bus/usb/devices/$1":*/net/*; do
		[ -e "$net" ] || continue
		driver=$(readlink "${net%/net/*}/driver" 2>/dev/null)
		case "${driver##*/}" in
			qmi_wwan|qmi_wwan_[qfs]) proto=qmi ;;
			cdc_mbim) proto=mbim ;;
			cdc_ncm|huawei_cdc_ncm) proto=ncm ;;
			cdc_ether) proto=ecm ;;
			rndis_host) proto=rndis ;;
			*) continue ;;
		esac
		[ -z "$found" ] || [ "$found" = "$proto" ] || return 1
		found=$proto
	done
	[ -n "$found" ] && printf '%s\n' "$found"
}

# PCIe modems on the kernel's generic MHI driver. One controller can carry two data paths:
# mhi_net (channel IP_HW0, raw IP, driven over QMI) or mhi_wwan_mbim (IP_HW0_MBIM, driven over
# MBIM). The protocol follows the data endpoint that is really bound, not the order of the control
# ports: an MBIM control port alone does not mean there is an MBIM data channel.
# See docs/subsystems/interfaces.md#pcie-modems-on-generic-mhi.
_pci_root() {
	[ -n "$1" ] || return 1
	_pr=$(readlink -f "${PCI_SYSFS:-/sys}/bus/pci/devices/${1##*/}" 2>/dev/null)
	[ -n "$_pr" ] && [ -d "$_pr" ] && printf '%s' "$_pr"
}

# pci_data_netdev <pci address>: the single data netdev of the modem. IP_SW0 is the software
# side channel next to IP_HW0 and never carries the data call; a QMI mux parent is skipped in
# favour of its child. Several independent endpoints are ambiguous: nothing is printed.
pci_data_netdev() {
	_pdn_r=$(_pci_root "$1") || return 1
	_pdn_l=$(find "$_pdn_r" -name net -type d 2>/dev/null | while IFS= read -r _pdn_d; do
		for _pdn_e in "$_pdn_d"/*; do
			[ -e "$_pdn_e" ] || continue
			[ -d "$_pdn_e/net" ] && continue
			case "$_pdn_e" in */mhi*_IP_SW*/net/*) continue ;; esac
			printf '%s\n' "${_pdn_e##*/}"
		done
	done | sort -u)
	[ -n "$_pdn_l" ] || return 1
	[ "$(printf '%s\n' "$_pdn_l" | grep -c .)" = 1 ] || return 1
	case "$_pdn_l" in *[!A-Za-z0-9_.:-]*) return 1 ;; esac
	printf '%s' "$_pdn_l"
}

# pci_data_proto <pci address>: "qmi" or "mbim" by the bound data endpoint, empty when unknown
pci_data_proto() {
	_pdp_r=$(_pci_root "$1") || return 1
	_pdp_n=$(pci_data_netdev "$1")
	if [ -n "$_pdp_n" ]; then
		case "$(basename "$(readlink -f "${PCI_SYSFS:-/sys}/class/net/$_pdp_n/device/driver" 2>/dev/null)" 2>/dev/null)" in
			mhi_net) echo qmi; return 0 ;;
			mhi_wwan_mbim) echo mbim; return 0 ;;
		esac
	fi
	# a native WWAN link may hang off the controller, not off its channel
	for _pdp_c in "$_pdp_r"/mhi*/mhi*_IP_HW0_MBIM; do
		[ -e "$_pdp_c" ] || continue
		[ "$(basename "$(readlink -f "$_pdp_c/driver" 2>/dev/null)" 2>/dev/null)" = mhi_wwan_mbim ] && { echo mbim; return 0; }
	done
	return 1
}

# pci_ctl_node <pci address> <qmi|mbim|at>: the control port of that type under the same device
pci_ctl_node() {
	_pcn_r=$(_pci_root "$1") || return 1
	for _pcn_p in "${PCI_SYSFS:-/sys}"/class/wwan/*; do
		[ -e "$_pcn_p/device" ] || continue
		case "$(readlink -f "$_pcn_p/device" 2>/dev/null)/" in "$_pcn_r"/*) ;; *) continue ;; esac
		_pcn_t=$(cat "$_pcn_p/type" 2>/dev/null | tr 'A-Z' 'a-z')
		[ -n "$_pcn_t" ] || case "${_pcn_p##*/}" in
			*mbim*) _pcn_t=mbim ;; *qmi*) _pcn_t=qmi ;; *at*) _pcn_t=at ;;
		esac
		[ "$_pcn_t" = "$2" ] && { printf '/dev/%s' "${_pcn_p##*/}"; return 0; }
	done
	return 1
}

mtk_soc_modem() {
	[ -d /sys/kernel/ccci ] || return 1
	[ -S /dev/socket/rild-atci ] || { [ ! -d /dev/socket ] && [ -c /dev/ttyC0 ]; }
}

# The Telstra port owns wan via netifd and serializes MIPC in its wrappers.
# Do not probe a generic CCCI modem or fall back to a different WAN.
fg360_telstra() {
	[ "${1-ccci}" = ccci ] && [ -d /sys/kernel/ccci ] &&
		[ -r /lib/netifd/proto/telstra.sh ] && [ -x /usr/libexec/rpcd/telstra-cell ] &&
		[ "$(uci -q get network.wan.proto)" = telstra ]
}

fg360_native() {
	fg360_telstra "${1-ccci}" && return 0
	[ "${1-ccci}" = ccci ] && [ -d /sys/kernel/ccci ] &&
		[ -x /usr/bin/mipc_wan_cli ] && [ -r /lib/netifd/proto/mipc.sh ] &&
		grep -Fq 'FG360_STATUS_LIBRARY' /usr/libexec/fg360-mea-webui/fg360_api.lua 2>/dev/null
}

fg360_at() {
	if fg360_telstra; then
		case "$1" in
			AT+CGSN|AT+CIMI|AT+ICCID|AT+CCID|AT+CNUM|AT+CPMS\?|AT+CMGF\?|AT+CUSD\?|AT+CIREG\?|AT+EMMCHLCK\?|AT+E5GOPT\?|AT+EDMFAPP=6,3|AT+EDMFAPP=6,4|AT+EDMFAPP=6,9|AT+EDMFAPP=6,10|AT+C5GQOSRDP=1|AT+C5GQOSRDP=2)
				if [ -x /usr/share/5gmodem/fg360-mipc ]; then
					LD_LIBRARY_PATH=/opt/telstra/lib /usr/share/5gmodem/fg360-mipc "$1"
					return $?
				fi ;;
		esac
		TELSTRA_WAIT="${3:-8}" /usr/sbin/telstra-at "$1"
		return $?
	fi
	local helper=/usr/share/fg360-modem
	AT_TCP_TIMEOUT="${3:-8}" FG360_MODEM_LOCK_WAIT="${4:-8}" \
		"$helper/fg360_modem_lock.sh" --priority "${2:-normal}" -- \
		"$helper/fg360_at_debug.sh" 127.0.0.1:17171 "$1"
}

fg360_native_iface() {
	local iface
	fg360_native "${1-ccci}" || return 1
	if fg360_telstra || [ "$(uci -q get network.wan.proto)" = mipc ]; then
		echo wan
		return 0
	fi
	iface=$(uci -q show network | sed -n "s/^network\.\([A-Za-z0-9_][A-Za-z0-9_]*\)\.proto='\?mipc'\?\$/\1/p" |
		awk '$0 != "lan" && $0 != "loopback" && $0 != "wan6" { print; exit }')
	[ -n "$iface" ] && printf '%s\n' "$iface"
}

fg360_native_netdev() {
	local dev
	case "$1" in ''|*[!A-Za-z0-9_]*) return 1 ;; esac
	if fg360_telstra; then
		[ "$1" = wan ] || return 1
	else
		fg360_native && [ "$(uci -q get "network.$1.proto")" = mipc ] || return 1
	fi
	dev=$(ubus call "network.interface.$1" status 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null)
	case "$dev" in ccmni[0-9]*) ;; *) return 1 ;; esac
	case "${dev#ccmni}" in *[!0-9]*) return 1 ;; esac
	[ -d "/sys/class/net/$dev" ] && printf '%s\n' "$dev"
}

soc_modem_node() {
	if [ "$1" = ccci ]; then
		fg360_native "$1" || mtk_soc_modem || return 1
		echo /sys/kernel/ccci
		return 0
	fi
	_smn_d="/sys/bus/platform/devices/${1##*/}"
	[ -n "$1" ] && [ -d "$_smn_d/remoteproc" ] || return 1
	readlink -f "$_smn_d"
}

soc_modem_vidpid() {
	if mtk_soc_modem; then
		_smv_m=$(tr '\000' '\n' < /proc/device-tree/compatible 2>/dev/null | sed -n 's/^mediatek,[mM][tT]\([0-9]\{4\}\)$/\1/p' | head -1)
		[ -n "$_smv_m" ] || _smv_m=$(tr -d '\000' < /proc/device-tree/model 2>/dev/null | tr -cd '0-9' | cut -c1-4)
		[ -n "$_smv_m" ] || _smv_m=$(sed -n 's/^Hardware[^:]*: *[A-Za-z]*//p' /proc/cpuinfo 2>/dev/null | tr -cd '0-9' | cut -c1-4)
		printf '0e8d:%s\n' "${_smv_m:-0000}"
		return
	fi
	_smv_m=$(tr -cd '0-9' < /sys/devices/soc0/machine 2>/dev/null | cut -c1-4)
	printf '05c6:%s\n' "${_smv_m:-0000}"
}

soc_modem_model() {
	if [ "$1" = ccci ] && fg360_native "$1"; then
		echo 'Fibocom FG360'
		return 0
	fi
	if mtk_soc_modem; then
		_smm_m=$(tr -d '\000' < /proc/device-tree/model 2>/dev/null)
		[ -n "$_smm_m" ] || _smm_m=$(sed -n 's/^Hardware[^:]*: *//p' /proc/cpuinfo 2>/dev/null | head -1)
		printf 'MediaTek %s\n' "${_smm_m:-SoC}"
		return
	fi
	_smm_m=$(tr -d '\000' < /proc/device-tree/model 2>/dev/null | sed 's/ *4G Modem Stick$//; s/ *Modem Stick$//; s/ *4G Pocket Router$//')
	[ -n "$_smm_m" ] || _smm_m=$(cat /sys/devices/soc0/machine 2>/dev/null)
	printf '%s\n' "$_smm_m"
}

is_iphone() {
	_ii_d="/sys/bus/usb/devices/$1"
	[ -n "$1" ] && [ -f "$_ii_d/idVendor" ] || return 1
	read -r _ii_v < "$_ii_d/idVendor"
	[ "$_ii_v" = 05ac ] || return 1
	_ii_p=""
	[ -f "$_ii_d/idProduct" ] && read -r _ii_p < "$_ii_d/idProduct"
	case "$_ii_p" in 129[0-9a-f]|12a[0-9a-f]) return 0 ;; esac
	for _ii_i in "$_ii_d"/*:*/driver; do
		[ -e "$_ii_i" ] || continue
		case "$(readlink "$_ii_i" 2>/dev/null)" in */ipheth) return 0 ;; esac
	done
	return 1
}

iphone_netdev() {
	_in_f=""
	for _in_n in /sys/bus/usb/devices/"$1":*/net/*; do
		[ -e "$_in_n" ] || continue
		case "$(readlink "${_in_n%/net/*}/driver" 2>/dev/null)" in
			*/ipheth) echo "${_in_n##*/}"; return 0 ;;
		esac
		[ -n "$_in_f" ] || _in_f="${_in_n##*/}"
	done
	[ -n "$_in_f" ] || return 1
	echo "$_in_f"
}

usbmuxd_installed() {
	[ -x /usr/sbin/usbmuxd ] || command -v usbmuxd >/dev/null 2>&1
}

ipheth_available() {
	[ -d /sys/module/ipheth ] && return 0
	for _ia_k in /lib/modules/*/ipheth.ko; do
		[ -e "$_ia_k" ] && return 0
	done
	return 1
}

usbmuxd_ensure() {
	usbmuxd_installed || return 1
	pidof usbmuxd >/dev/null 2>&1 && return 0
	if [ -x /etc/init.d/usbmuxd ]; then
		/etc/init.d/usbmuxd start >/dev/null 2>&1
	else
		( exec 1000>&- 6>&- 7>&- 8>&- 9>&-; usbmuxd >/dev/null 2>&1 ) </dev/null &
	fi
	logger -t 5gmodem "iphone: usbmuxd was not running - started"
	return 0
}

iphone_paired() {
	[ -f "/sys/bus/usb/devices/$1/serial" ] || return 1
	read -r _ipp_s < "/sys/bus/usb/devices/$1/serial"
	for _ipp_f in /etc/lockdown/*.plist /var/lib/lockdown/*.plist; do
		[ -e "$_ipp_f" ] || continue
		_ipp_b="${_ipp_f##*/}"; _ipp_b="${_ipp_b%.plist}"
		[ "$(echo "$_ipp_b" | tr -d '-' | tr 'a-f' 'A-F')" = "$(echo "$_ipp_s" | tr -d '-' | tr 'a-f' 'A-F')" ] && return 0
	done
	return 1
}

iphone_state() {
	usbmuxd_installed || { echo no_usbmuxd; return 0; }
	ipheth_available || { echo no_driver; return 0; }
	_is_n=$(iphone_netdev "$1")
	_is_c=""
	if [ -n "$_is_n" ]; then
		_is_c=$(cat "/sys/class/net/$_is_n/carrier" 2>/dev/null)
		[ "$_is_c" = 1 ] && { echo ready; return 0; }
	fi
	iphone_paired "$1" || { echo need_trust; return 0; }
	echo no_hotspot
}

android_vid() {
	case "$1" in
		04e8|18d1|2717|22d9|2a70|2d95|0bb4|1004|22b8|17ef|0b05|0fce|054c|2a45|2ae5|2e04|2e17|\
		1ebf|2b4c|2b0e|2a96|1bbb|109b|0482|04dd|2970|1d9c|2a47|3360|271d|2c3f|10a9|1f53|2116|\
		24e3|2340|201e|1949|2a48|0502|339b|0a9d|04b7) return 0 ;;
	esac
	return 1
}

# True for a phone the router handles as an Android tether (SIM switching, network modes, SMS). The section's
# "tether=android" is written once at setup. A phone changes its USB composition, and with it the product id, whenever
# tethering or debugging is switched; that looks like a mode change of a modem and used to wipe the key, so while the key
# is missing the vendor of the live device decides.
android_tether_path() {
	_atp_sec="m_$(printf '%s' "$1" | sed 's/[^A-Za-z0-9]/_/g')"
	[ "$(uci -q get "5gmodem.$_atp_sec.kind")" = tether ] || return 1
	_atp_t=$(uci -q get "5gmodem.$_atp_sec.tether")
	[ "$_atp_t" = android ] && return 0
	[ "$_atp_t" = phone ] && legacy_android_usb "$1" && return 0
	[ -z "$_atp_t" ] && [ "$(tether_os "$1")" = android ]
}

# A phone of an Android vendor that shares its USB tethering (RNDIS). Some phones (Samsung) add a CDC-ACM "modem"
# port next to RNDIS: it is the phone's own service interface, not an AT modem of the router, so such a port must not
# turn the phone into a modem. Serial ports of the "option" kind (ttyUSB: diag/AT of a real baseband) still do.
android_phone_path() {
	[ -n "$1" ] && [ -f "/sys/bus/usb/devices/$1/idVendor" ] || return 1
	known_modem_path "$1" && return 1
	read -r _ap_v < "/sys/bus/usb/devices/$1/idVendor"
	android_vid "$_ap_v" || return 1
	_ap_rndis=""
	for _ap_i in "/sys/bus/usb/devices/$1":*; do
		[ -f "$_ap_i/bInterfaceClass" ] || continue
		case "$(cat "$_ap_i/bInterfaceClass" 2>/dev/null)/$(cat "$_ap_i/bInterfaceSubClass" 2>/dev/null)/$(cat "$_ap_i/bInterfaceProtocol" 2>/dev/null)" in
			ef/04/01|e0/01/03) _ap_rndis=1 ;;
		esac
		for _ap_t in "$_ap_i"/ttyUSB* "$_ap_i"/tty/ttyUSB*; do
			[ -e "$_ap_t" ] && return 1
		done
	done
	[ -n "$_ap_rndis" ]
}

# Shared with desktop/linux/web_modems.py. Exact IDs win over vendor fallbacks.
# The optional product guard distinguishes devices sharing a USB ID.
usb_web_profile() {
	local dir=/usr/share/5gmodem/modem row info product
	local _catalog_dir="$dir"
	USB_WEB_MODE= USB_WEB_API= USB_WEB_EXACT=
	case "$1" in ????:????) ;; *) return 1 ;; esac
	[ -r "$dir/catalog.tsv" ] || return 1
	command -v profile_resolve >/dev/null 2>&1 || . "$dir/catalog.sh"
	info=$(profile_resolve "usb/${1%:*}${1#*:}" "" "" "" "" "$2" "" web_rule)
	[ -n "$info" ] || return 1
	IFS=, read -r row USB_WEB_MODE USB_WEB_API product <<EOF
$info
EOF
	if [ -n "$product" ]; then
		case "$2" in
			""|*'/'*) ;;
			*) case "/$product/" in
				*"/$2/"*)
					if [ "$USB_WEB_API:$2" = mm200:Android ]; then
						USB_WEB_MODE=probe
					else
						[ "$row" != 1 ] || USB_WEB_EXACT=1
					fi
					return 0 ;;
			esac ;;
		esac
		USB_WEB_MODE= USB_WEB_API= USB_WEB_ID=
		return 1
	fi
	[ "$row" != 1 ] || USB_WEB_EXACT=1
	return 0
}

usb_web_path() {
	local node="/sys/bus/usb/devices/$1" vid pid product
	USB_WEB_ID= USB_WEB_MODE= USB_WEB_API= USB_WEB_EXACT=
	case "$1" in ''|*[!0-9.-]*) return 1 ;; esac
	read -r vid 2>/dev/null < "$node/idVendor" || return 1
	read -r pid 2>/dev/null < "$node/idProduct" || return 1
	read -r product 2>/dev/null < "$node/product" || product=""
	USB_WEB_ID="$vid:$pid"
	usb_web_profile "$USB_WEB_ID" "$product"
}

usb_has_wdm() {
	local port
	for port in /sys/bus/usb/devices/"$1":*/usbmisc/cdc-wdm*; do
		[ ! -e "$port" ] || return 0
	done
	return 1
}

# Resolve the live Ethernet interface independently of the order in which
# netdevs, AT ports and the cached modem list appeared.
usb_web_link() {
	local node="/sys/bus/usb/devices/$1" port driver
	USB_WEB_NET=
	usb_web_path "$1" || return 1
	usb_has_wdm "$1" && return 1
	case "$USB_WEB_MODE" in
		net|probe)
			for port in "$node"/*:*/ttyUSB* "$node"/*:*/tty/tty* "$node"/*:*/ttyACM*; do
				[ ! -e "$port" ] || return 1
			done ;;
	esac
	for port in "$node"/*:*/net/*; do
		[ -e "$port" ] || continue
		driver=$(readlink "${port%/net/*}/driver" 2>/dev/null)
		case "${driver##*/}" in
			rndis_host) ;;
			cdc_ether|cdc_ncm|huawei_cdc_ncm) [ "$USB_WEB_MODE" != rndis ] || continue ;;
			*) continue ;;
		esac
		USB_WEB_NET=${port##*/}
		return 0
	done
	return 1
}

known_modem_path() {
	local _catalog_dir=/usr/share/5gmodem/modem _km_product
	_km_d="/sys/bus/usb/devices/$1"
	[ -n "$1" ] && [ -f "$_km_d/idVendor" ] || return 1
	read -r _km_v < "$_km_d/idVendor"
	_km_p=""
	[ -f "$_km_d/idProduct" ] && read -r _km_p < "$_km_d/idProduct"
	[ -e "/usr/share/5gmodem/modem/usb/$_km_v$_km_p" ] && return 0
	case "$_km_v" in
		1e0e|2c7c|2cb7|1508|1bc7|1199|0f3d|413c|03f0|0489|105b|8087|1e2d|2dee|216f|2cd2|1286|1690|2020|33f8|1410|0af0|1c9e) return 0 ;;
	esac
	# RNDIS compositions can share a vendor with Android phones. Only
	# classify a conditional profile when this USB device matches it.
	[ -r "$_catalog_dir/catalog.sh" ] || return 1
	command -v profile_get >/dev/null 2>&1 || . "$_catalog_dir/catalog.sh"
	_km_product=$(cat "$_km_d/product" "$_km_d/manufacturer" 2>/dev/null)
	[ -n "$(profile_get "usb/$_km_v$_km_p" metrics "" "" "" "$_km_product")" ] && return 0
	usb_web_path "$1" && [ "$USB_WEB_EXACT" = 1 ]
}

usb_gadget_vid() {
	local _catalog_dir=/usr/share/5gmodem/modem
	case "$1" in ????) ;; *) return 1 ;; esac
	[ -r "$_catalog_dir/catalog.sh" ] || return 1
	command -v profile_resolve >/dev/null 2>&1 || . "$_catalog_dir/catalog.sh"
	[ "$(profile_resolve "vendor/$1" "" "" "" "" "" "" tether)" = router ]
}

tether_cdc_vid() {
	usb_gadget_vid "$1" && return 0
	case "$1" in 17ef|0b05|0502|1949|04b7) return 1 ;; esac
	android_vid "$1"
}

legacy_android_usb() {
	local node serial devnum inode key cache now saved result checked identity pending
	case "$1" in ''|*[!0-9.-]*) return 1 ;; esac
	node="/sys/bus/usb/devices/$1"
	[ "$(cat "$node/idVendor" 2>/dev/null):$(cat "$node/idProduct" 2>/dev/null)" = 05c6:9024 ] || return 1
	serial=$(cat "$node/serial" 2>/dev/null) || return 1
	case "$serial" in ''|*[!A-Za-z0-9._-]*) return 1 ;; esac
	devnum=$(cat "$node/devnum" 2>/dev/null) || return 1
	case "$devnum" in ''|*[!0-9]*) return 1 ;; esac
	inode=$(ls -diL "$node" 2>/dev/null | awk 'NR == 1 { print $1 }')
	case "$inode" in ''|*[!0-9]*) return 1 ;; esac
	key="$inode:$devnum:$serial"
	cache="/tmp/5gmodem/msm8916_identity_$1"
	read -r now _ < /proc/uptime || return 1
	now=${now%%.*}
	# Match the Android platform on this USB device. Recheck after re-enumeration or when ADB is authorized later.
	if read -r saved result checked 2>/dev/null < "$cache" && [ "$saved" = "$key" ]; then
		[ "$result" != yes ] || return 0
		case "$checked" in ''|*[!0-9]*) ;; *)
			[ "$now" -lt "$checked" ] || [ "$((now - checked))" -ge 5 ] || return 1 ;;
		esac
	fi
	result=no
	if identity=$(
		command -v android_usb_serial >/dev/null 2>&1 || . /usr/share/5gmodem/android.sh || exit 1
		[ "$(android_usb_serial "$1")" = "$serial" ] || exit 1
		android_adb -s "$serial" shell 'getprop ro.board.platform; getprop ro.build.version.sdk'
	) && [ "$(printf '%s' "$identity" | tr -d '\r')" = "$(printf 'msm8916\n19')" ]; then
		result=yes
	fi
	inode=$(ls -diL "$node" 2>/dev/null | awk 'NR == 1 { print $1 }')
	[ "$inode:$(cat "$node/devnum" 2>/dev/null):$(cat "$node/serial" 2>/dev/null)" = "$key" ] || return 1
	if read -r now _ < /proc/uptime && pending=$(mktemp "$cache.XXXXXX" 2>/dev/null); then
		printf '%s %s %s\n' "$key" "$result" "${now%%.*}" > "$pending" && mv -f "$pending" "$cache"
		rm -f "$pending"
	fi
	[ "$result" = yes ]
}

olax_mt60_usb() {
	usb_web_path "$1" && [ "$USB_WEB_API" = mt60 ]
}

ucode_fs_available() {
	ucode -e 'import { stdin } from "fs";' >/dev/null 2>&1
}

openstick_api_available() {
	[ -r "$RES/openstick-api.uc" ] && command -v curl >/dev/null 2>&1 && ucode_fs_available
}

openstick_netdev() {
	local node="$1" port iface driver net
	local vid path
	vid=$(cat "$node/idVendor" 2>/dev/null) || return 1
	path=${node##*/}
	if [ "$vid:$(cat "$node/idProduct" 2>/dev/null)" = 18d1:d001 ]; then
		[ "$(cat "$node/product" 2>/dev/null)" = "HandsomeMod Device" ] || return 1
	else
		[ "${2:-}" = enroll ] || [ -s "/etc/5gmodem-private/usb/m_$(printf '%s' "$path" | tr '.-' '__').json" ] || return 1
		usb_gadget_vid "$vid" || return 1
	fi
	for port in "$node"/*:*/ttyUSB* "$node"/*:*/ttyACM* "$node"/*:*/tty/tty* "$node"/*:*/usbmisc/cdc-wdm*; do
		[ ! -e "$port" ] || return 1
	done
	for iface in "$node"/*:*; do
		driver=$(readlink "$iface/driver" 2>/dev/null)
		case "${driver##*/}" in
			rndis_host|cdc_ether|cdc_ncm) ;;
			*) continue ;;
		esac
		for net in "$iface"/net/*; do
			[ -e "$net" ] || continue
			printf '%s\n' "${net##*/}"
			return 0
		done
	done
	return 1
}

tether_os() {
	if is_iphone "$1"; then echo iphone; return 0; fi
	if [ -n "$1" ] && [ -f "/sys/bus/usb/devices/$1/idVendor" ]; then
		read -r _to_v < "/sys/bus/usb/devices/$1/idVendor"
		if usb_gadget_vid "$_to_v" || { [ "$_to_v" = 18d1 ] && openstick_netdev "/sys/bus/usb/devices/$1" >/dev/null; }; then echo router
		elif android_vid "$_to_v" || legacy_android_usb "$1"; then echo android; else echo phone; fi
		return 0
	fi
	_to_s=$(uci -q get "5gmodem.$(secname "$1").tether")
	[ -n "$_to_s" ] && { echo "$_to_s"; return 0; }
	echo phone
}

purge_path_caches() {
	[ -n "$1" ] || return 0
	_ppc_k=$(snap_key "$1" 2>/dev/null)
	_ppc_k2=$(printf '%s' "$1" | tr -c 'A-Za-z0-9' '_')
	rm -f "/tmp/5gmodem/slots_$1" "/tmp/5gmodem/slots_$1.t" \
	      "/tmp/5gmodem/bands_$1" "/tmp/5gmodem/bands_$1.t" "/tmp/5gmodem/bands_$1.p" \
	      "/tmp/5gmodem/qmirecover_$(printf '%s' "$1" | tr -c 'A-Za-z0-9' _)" \
	      "/tmp/5gmodem/autoapn_m_$(printf '%s' "$1" | tr -c 'A-Za-z0-9' _)"* \
	      "/tmp/5gmodem/portok_$(snap_key "$1" 2>/dev/null)" 2>/dev/null
	[ -n "$_ppc_k" ] && rm -f \
		"/tmp/5gmodem/metrics_$_ppc_k.json" "/tmp/5gmodem/metrics_$_ppc_k.stamp" \
		"/tmp/5gmodem/hist_$_ppc_k" "/tmp/5gmodem/ambr_$_ppc_k" \
		"/tmp/5gmodem/slot_$_ppc_k" "/tmp/5gmodem/slot_$_ppc_k.t" \
		"/tmp/5gmodem/imei_none_$_ppc_k" \
		"/tmp/5gmodem/static_$_ppc_k"* "/tmp/5gmodem/qmi_$_ppc_k".* \
		"/tmp/5gmodem/atca_$_ppc_k" "/tmp/5gmodem/atca_$_ppc_k".* \
		"/tmp/5gmodem/hilink_metrics_$_ppc_k" "/tmp/5gmodem/hilink_metrics_$_ppc_k".* \
		"/tmp/5gmodem/atport_$_ppc_k" "/tmp/5gmodem/atport_$_ppc_k".neg 2>/dev/null
	[ -n "$_ppc_k2" ] && rm -f "/tmp/5gmodem/mmowns_$_ppc_k2" "/tmp/5gmodem/mmports_$_ppc_k2" 2>/dev/null
	[ -n "$_ppc_k2" ] && rm -f \
		"/tmp/5gmodem/metrics_$_ppc_k2.json" "/tmp/5gmodem/metrics_$_ppc_k2.stamp" \
		"/tmp/5gmodem/slot_$_ppc_k2" "/tmp/5gmodem/slot_$_ppc_k2.t" \
		"/tmp/5gmodem/imei_none_$_ppc_k2" \
		"/tmp/5gmodem/static_$_ppc_k2"* "/tmp/5gmodem/qmi_$_ppc_k2".* 2>/dev/null
	logger -t 5gmodem "caches for path $1 purged (a different modem is in the port)"
	return 0
}

utf8_fix() {
	LC_ALL=C awk '
		BEGIN { for (n = 1; n < 256; n++) o[sprintf("%c", n)] = n
			MK = sprintf("%c%cffff", 195, 191)     # junk marker: ÿ + "ffff"
			MKJ = sprintf("%cu00ffffff", 92) }     # same, JSON-escaped
		function cont(str, i,   b) { b = o[substr(str, i, 1)]; return (b >= 128 && b < 192) }
		function hx(s,   i, c, v, d) {
			v = 0
			for (i = 1; i <= length(s); i++) {
				d = index("0123456789abcdef", tolower(substr(s, i, 1))) - 1
				if (d < 0) return -1
				v = v * 16 + d
			}
			return v
		}
		{
			out = ""; i = 1; n = length($0)
			while (i <= n) {
				b = o[substr($0, i, 1)]
				if (b < 128)                       { out = out substr($0, i, 1); i += 1 }
				else if (b >= 194 && b <= 223 && i + 1 <= n && cont($0, i + 1)) { out = out substr($0, i, 2); i += 2 }
				else if (b >= 224 && b <= 239 && i + 2 <= n && cont($0, i + 1) && cont($0, i + 2)) { out = out substr($0, i, 3); i += 3 }
				else if (b >= 240 && b <= 244 && i + 3 <= n && cont($0, i + 1) && cont($0, i + 2) && cont($0, i + 3)) { out = out substr($0, i, 4); i += 4 }
				else { out = out sprintf("%c%c", 192 + int(b / 64), 128 + (b % 64)); i += 1 }
			}
			st = 1; p = index(substr(out, st), MK)
			while (p > 0) {
				ap = st + p - 1
				code = hx(substr(out, ap + 6, 2))
				if (code >= 128 && code <= 255) {
					out = substr(out, 1, ap - 1) sprintf("%c%c", 192 + int(code / 64), 128 + (code % 64)) substr(out, ap + 8)
					st = 1
				} else {
					st = ap + 6
				}
				p = index(substr(out, st), MK)
			}
			st = 1; p = index(substr(out, st), MKJ)
			while (p > 0) {
				ap = st + p - 1
				code = hx(substr(out, ap + 10, 2))
				if (code >= 128 && code <= 255) {
					out = substr(out, 1, ap - 1) sprintf("%cu00%02x", 92, code) substr(out, ap + 12)
					st = 1
				} else {
					st = ap + 10
				}
				p = index(substr(out, st), MKJ)
			}
			print out
		}
	'
}

note_foreign_uci() {
	_nf=$(uci changes "$1" 2>/dev/null | head -20)
	[ -n "$_nf" ] || return 0
	_nf_s="/tmp/5gmodem/foreign_uci.$1"
	_nf_h=$(printf '%s' "$_nf" | md5sum | cut -c1-32)
	[ "$(cat "$_nf_s" 2>/dev/null)" = "$_nf_h" ] && return 0
	mkdir -p /tmp/5gmodem 2>/dev/null
	printf '%s' "$_nf_h" > "$_nf_s" 2>/dev/null
	logger -t 5gmodem "$2: FOREIGN staged uci changes in $1 - committing them along: $(printf '%s' "$_nf" | tr '\n' '; ' | head -c 400)"
}

snap_key() {
	_sk=$(printf '%s\n' "$1" | tr -c 'A-Za-z0-9' '_')
	[ -n "$_sk" ] || _sk="none"
	printf '%s' "$_sk"
}

# sysfs changes before hotplug runs. The event also distinguishes USB
# re-enumerations that recycle a device number on the same physical port.
usb_attachment_id() {
	local n event=0
	read -r n 2>/dev/null < "$1/devnum" || return 1
	[ ! -f "$2" ] || read -r event < "$2" || return 1
	case "$n:$event" in :*|*:|*[!0-9:]*) return 1 ;; esac
	printf '%s-%s' "$n" "$event"
}

# A serial port name can be recycled while waiting for the AT queue. Include
# the node itself for ports without a USB device, and for driver rebinds.
at_attachment_id() {
	local path node gen=""
	[ -c "$1" ] || return 1
	node=$(ls -iL "$1" 2>/dev/null | awk '{print $1}')
	case "$node" in ''|*[!0-9]*) return 1 ;; esac
	path=$(tty_usbpath "$1" 2>/dev/null)
	case "$path" in
		[0-9]*-[0-9]*) gen=$(usb_attachment_id "/sys/bus/usb/devices/$path" "/tmp/5gmodem/usb_event_$(snap_key "$path")") || return 1 ;;
		????:??:??.?) gen=$(modem_generation "$path") || return 1 ;;
	esac
	printf '%s/%s/%s' "$path" "$gen" "$node"
}

sms_fwd_info() {
	_sfh_s=m_$(printf '%s' "$1" | sed 's/[^A-Za-z0-9]/_/g')
	SFI_MODEL=$(uci -q get "5gmodem.$_sfh_s.model")
	[ -n "$SFI_MODEL" ] || SFI_MODEL=$(uci -q get "5gmodem.$_sfh_s.product")
	_sfh_j="/tmp/5gmodem/metrics_$(snap_key "$1").json"
	SFI_PHONE=$(jsonfilter -e '@.phone' 2>/dev/null < "$_sfh_j")
	SFI_OP=$(jsonfilter -e '@.operator_name' 2>/dev/null < "$_sfh_j")
	case "$SFI_OP" in -|--) SFI_OP="" ;; esac
	case "$SFI_PHONE" in +[0-9]*|[0-9]*) ;; *) SFI_PHONE="" ;; esac
	SFI_HOST=$(uci -q get system.@system[0].hostname)
}

sms_fwd_head() {
	sms_fwd_info "$1"
	_sfh_o="SMS"
	[ -n "$2" ] && _sfh_o="$_sfh_o $2"
	_sfh_t="$SFI_OP${SFI_OP:+${SFI_PHONE:+ }}$SFI_PHONE"
	if [ -n "$_sfh_t" ]; then
		[ -n "$2" ] && _sfh_o="$_sfh_o →"
		_sfh_o="$_sfh_o $_sfh_t"
	fi
	[ -n "$SFI_HOST" ] && _sfh_o="$_sfh_o · $SFI_HOST"
	[ -n "$SFI_MODEL" ] && _sfh_o="$_sfh_o ($SFI_MODEL)"
	printf '%s' "$_sfh_o"
}

uptime_s() {
	IFS=' ' read -r _us _ < /proc/uptime
	printf '%s\n' "${_us%%.*}"
}

bg_at_off() {
	_bao_p="${1:-$(uci -q get 5gmodem.@5gmodem[0].active_modem)}"
	[ -n "$_bao_p" ] || return 1
	case "$_bao_p" in
		*.remoteproc)
			bam_qmi_port "$_bao_p" "$(uci -q get "5gmodem.$(secname "$_bao_p").network")" >/dev/null && return 0 ;;
	esac
	[ "$(uci -q get "5gmodem.$(secname "$_bao_p").no_at" 2>/dev/null)" = "1" ]
}

_SN_IN=""; _SN_OUT=""
secname() {
	if [ -n "$1" ] && [ "$1" = "$_SN_IN" ]; then
		printf '%s\n' "$_SN_OUT"
		return
	fi
	_SN_IN="$1"
	_sn_rest="$1"; _sn_acc=""
	while [ -n "$_sn_rest" ]; do
		_sn_tail="${_sn_rest#?}"
		_sn_ch="${_sn_rest%"$_sn_tail"}"
		case "$_sn_ch" in
			[A-Za-z0-9]) _sn_acc="$_sn_acc$_sn_ch" ;;
			*) _sn_acc="${_sn_acc}_" ;;
		esac
		_sn_rest="$_sn_tail"
	done
	_SN_OUT="m_$_sn_acc"
	printf '%s\n' "$_SN_OUT"
}

_UCI_NL='
'

# Line of snapshot $1 that starts with $2 (the first one, or the last one when $3 is set), minus that prefix, in _USL.
# A loop over lines on purpose: ${snap#*"key"} is quadratic in BusyBox ash and costs tens of
# milliseconds per lookup on a config of a few KB, more than the uci call the snapshot saves.
_uci_snap_line() {
	_USL=""; _usl_rc=1
	_usl_ifs="$IFS"; _usl_iset="${IFS+1}"; _usl_f=""
	case "$-" in *f*) _usl_f=1 ;; esac
	set -f; IFS="$_UCI_NL"
	for _usl_l in $1; do
		case "$_usl_l" in
			"$2"*) _USL="${_usl_l#"$2"}"; _usl_rc=0; [ -n "$3" ] || break ;;
		esac
	done
	if [ -n "$_usl_iset" ]; then IFS="$_usl_ifs"; else unset IFS; fi
	[ -n "$_usl_f" ] || set +f
	return "$_usl_rc"
}

_uci_snap_get() {
	_uci_snap_line "$1" "$2=" || return 0
	_usv="${_USL#\'}"
	printf '%s' "${_usv%\'}"
}

_UCI5G_SNAP=""
uci5g_snapshot() { _UCI5G_SNAP="$_UCI_NL$(uci -q show 5gmodem 2>/dev/null)"; }
_uci5g_dump() {
	[ -n "$_UCI5G_SNAP" ] && { printf '%s\n' "$_UCI5G_SNAP"; return; }
	uci -q show 5gmodem 2>/dev/null
}
uci5g_get() {
	if [ -n "$_UCI5G_SNAP" ]; then
		_uci_snap_get "$_UCI5G_SNAP" "5gmodem.$1.$2"
		return
	fi
	uci -q get "5gmodem.$1.$2" 2>/dev/null
}

uci_sec_snap() {
	printf '%s%s' "$_UCI_NL" "$(uci -q show "$1.$2" 2>/dev/null)"
}
uci_sec_val() {
	_uci_snap_line "$1" "$2.$3=" last || return 0
	_usv_v="${_USL#\'}"
	printf '%s' "${_usv_v%\'}"
}

_USEC_SEC=""; _USEC_SNAP=""
uci5g_sec_snapshot() {
	_USEC_SEC="$1"
	_USEC_SNAP=$(uci_sec_snap 5gmodem "$1")
}
uci5g_sec_get() {
	uci_sec_val "$_USEC_SNAP" "5gmodem.$_USEC_SEC" "$1"
}

_UCINET_SNAP=""
ucinet_snapshot() { _UCINET_SNAP="$_UCI_NL$(uci -q show network 2>/dev/null)"; }
ucinet_get() {
	if [ -n "$_UCINET_SNAP" ]; then
		_uci_snap_get "$_UCINET_SNAP" "network.$1.$2"
		return
	fi
	uci -q get "network.$1.$2" 2>/dev/null
}
ucinet_has() {
	if [ -n "$_UCINET_SNAP" ]; then
		case "$_UCINET_SNAP" in
			*"$_UCI_NL"network."$1"=*) return 0 ;;
			*) return 1 ;;
		esac
	fi
	uci -q get "network.$1" >/dev/null 2>&1
}

# A previous USB slot can still point at an interface now used by another
# modem. Keep one owner for recovery, session checks and priority cards.
uplink_modem_map() {
	_uci5g_dump | sed -n "s/^5gmodem\.\(m_[^.]*\)\.network='\?\([^']*\)'\?\$/\2=\1/p" | tr '\n' ' '
}

uplink_modem_owner() {
	local net="$1" entries="$2" present="$3" item sec path identity expected port
	local best=-1 score winner="" live="" any_live="" winner_live=""
	[ -n "$net" ] || return 1
	expected=$(ucinet_get "$net" modem_imei)
	port=$(ucinet_get "$net" modem_path)
	[ -n "$port" ] || port=$(ucinet_get "$net" usbpath)
	for item in $entries; do
		[ "${item%%=*}" = "$net" ] || continue
		sec=${item#*=}
		path=$(uci5g_get "$sec" path)
		[ -n "$path" ] && [ "$(uci5g_get "$sec" parked)" != 1 ] || continue
		live=""
		if [ -n "$present" ]; then
			case "$present" in *" $path "*) live=1 ;; esac
		elif usb_path_present "$path"; then live=1; fi
		[ -z "$live" ] || any_live=1
		score=0
		if [ -n "$expected" ]; then
			identity=$(uci5g_get "$sec" imei)
			[ -z "$identity" ] || [ "$identity" = "$expected" ] || continue
			[ -z "$identity" ] || score=2
		fi
		if [ -n "$port" ]; then
			if [ "$port" = "$path" ]; then score=$((score + 1))
			elif [ "$score" = 0 ] || usb_path_present "$port"; then continue
			fi
		fi
		[ -z "$live" ] || score=$((score + 4))
		if [ "$score" -gt "$best" ]; then
			best=$score; winner=$sec; winner_live=$live
		elif [ "$score" = "$best" ]; then winner=""
		fi
	done
	# Only a unique missing device may use the existing USB power fallback.
	[ -n "$winner" ] && [ "$winner_live" = "$any_live" ] || return 1
	printf '%s\n' "$winner"
}

sec_for_iface() {
	[ -n "$1" ] || return 1
	_uci5g_dump \
		| sed -n "s/^5gmodem\.\(m_[^.]*\)\.network='\?$1'\?\$/\1/p" \
		| head -1
}

imei_for_path() {
	[ -n "$1" ] || return 1
	uci -q get "5gmodem.$(secname "$1").imei"
}

iface_for_imei() {
	[ -n "$1" ] || return 1
	uci -q show network 2>/dev/null | grep -F ".modem_imei='$1'" \
		| sed -n "s/^network\.\([^.]*\)\.modem_imei=.*/\1/p" \
		| head -1
}

iface_owned_by() {
	[ -n "$1" ] || return 1
	local _ow_p _ow_i _ow_m _ow_cm
	_ow_p=$(uci -q get "network.$1.modem_path")
	[ -n "$_ow_p" ] || _ow_p=$(uci -q get "network.$1.usbpath")
	# Different modems can advertise the same factory MAC. This check is
	# also used to look for candidates. Only stamp an owner after adoption.
	if [ -n "$_ow_p" ] && [ "$_ow_p" != "$2" ] && usb_path_present "$_ow_p"; then
		return 1
	fi
	_ow_i=$(uci -q get "network.$1.modem_imei")
	if [ -z "$_ow_i" ]; then
		[ -z "$_ow_p" ] || [ "$_ow_p" = "$2" ]
		return $?
	fi
	[ "$_ow_i" = "$3" ] && return 0
	# A reused USB slot can expose the same factory MAC on a different unit.
	if [ -n "$3" ] && [ "$(uci -q get "network.$1.proto")" = modemmanager ]; then
		return 1
	fi
	_ow_m=$(uci -q get "network.$1.modem_mac")
	case "$_ow_m" in
		''|00:00:00:00:00:00|ff:ff:ff:ff:ff:ff) return 1 ;;
	esac
	_ow_cm=$(iface_hw_mac "$2")
	[ "$_ow_m" = "$_ow_cm" ]
}

stamp_iface_owner() {
	[ -n "$1" ] && [ -n "$2" ] || return 0
	note_foreign_uci network "stamp_iface_owner"
	uci -q set "network.$1.modem_path=$2" || return 1
	_si_u=$(uci -q get "network.$1.usbpath")
	if [ -n "$_si_u" ] && [ "$_si_u" != "$2" ]; then
		uci -q set "network.$1.usbpath=$2" || return 1
	fi
	_si_i="$3"
	[ -n "$_si_i" ] || _si_i=$(imei_for_path "$2")
	[ -n "$_si_i" ] && uci -q set "network.$1.modem_imei=$_si_i"
	_si_m=$(iface_hw_mac "$2")
	[ -n "$_si_m" ] && uci -q set "network.$1.modem_mac=$_si_m"
	uci -q commit network
}

iface_hw_mac() {
	[ -n "$1" ] || return 1
	for _hm in /sys/bus/usb/devices/"$1":*/net/*/address; do
		[ -f "$_hm" ] || continue
		_hm_v=$(cat "$_hm" 2>/dev/null | tr -d " \t\n")
		case "$_hm_v" in
			''|00:00:00:00:00:00|ff:ff:ff:ff:ff:ff) continue ;;
		esac
		printf '%s' "$_hm_v"
		return 0
	done
	return 1
}

iface_dialing() {
	[ "$(ubus call "network.interface.$1" status 2>/dev/null \
		| jsonfilter -e '@.pending' 2>/dev/null)" = true ]
}

iface_up_or_dialing() {
	ubus call "network.interface.$1" status 2>/dev/null \
		| jsonfilter -e '@.up' -e '@.pending' 2>/dev/null | grep -qx true
}

# A delayed recovery is valid only for the same enabled configuration.
# netifd itself clears autostart during our own down, so do not use that
# flag as evidence of a manual stop between down and the first up.
iface_recovery_id() {
	local config
	standby_active && return 1
	[ ! -f "/tmp/5gmodem/simwait/$1" ] || return 1
	config=$(uci -q show "network.$1") || return 1
	case "$config" in
		''|*"network.$1.disabled='1'"*|*"network.$1.auto='0'"*) return 1 ;;
	esac
	printf '%s' "$config"
}

iface_up() {
	local intent current delay
	[ -n "$1" ] || return 1
	intent=$(iface_recovery_id "$1") || return 1
	[ -z "$2" ] || [ "$intent" = "$2" ] || return 1
	printf '%s' "$(date +%s 2>/dev/null)" > "/tmp/5gmodem/fibo_cold_$1" 2>/dev/null
	standby_active && return 1
	ubus call network.interface down "{\"interface\":\"$1\"}" >/dev/null 2>&1
	for delay in 2 3; do
		sleep "$delay"
		current=$(iface_recovery_id "$1") || return 1
		[ "$current" = "$intent" ] || return 1
		iface_up_or_dialing "$1" && return 0
		standby_active && return 1
		ubus call network.interface up "{\"interface\":\"$1\"}" >/dev/null 2>&1
		[ "$delay" = 2 ] || break
		case "$(ubus call "network.interface.$1" status 2>/dev/null)" in
			*'"autostart": true'*|*'"autostart":true'*) return 0 ;;
		esac
	done
	return 0
}

remote_tele() {
	case "$1" in *[!0-9.]*|'') return 1 ;; esac
	case "${2:-}" in *[!a-zA-Z0-9_.-]*) return 1 ;; esac
	_rt_f="/tmp/5gmodem/rtele_$(echo "$1" | tr -c '0-9' '_')${2:+_$2}"
	_rt_now=$(uptime_s)
	_rt_t=$(cat "$_rt_f.t" 2>/dev/null)
	case "$_rt_t" in ''|*[!0-9]*) _rt_t=0 ;; esac
	_rt_ttl=10
	[ -s "$_rt_f" ] || _rt_ttl=60
	if [ "$_rt_t" -gt 0 ] && [ "$_rt_now" -ge "$_rt_t" ] && [ $((_rt_now - _rt_t)) -lt "$_rt_ttl" ]; then
		cat "$_rt_f" 2>/dev/null
		return 0
	fi
	mkdir -p /tmp/5gmodem
	if [ -n "${2:-}" ]; then
		_rt_b=$(curl -s -f --noproxy '*' --interface "$2" --max-time 3 "http://$1/cgi-bin/5gmodem-tele" 2>/dev/null)
	elif command -v curl >/dev/null 2>&1; then
		_rt_b=$(curl -s -f --max-time 3 "http://$1/cgi-bin/5gmodem-tele" 2>/dev/null)
	else
		_rt_b=$(wget -q -T 3 -O - "http://$1/cgi-bin/5gmodem-tele" 2>/dev/null)
	fi
	case "$_rt_b" in
		'{'*'}') printf '%s' "$_rt_b" | jsonfilter -e '@' >/dev/null 2>&1 || _rt_b="" ;;
		*) _rt_b="" ;;
	esac
	printf '%s' "$_rt_b" > "$_rt_f.tmp" && mv "$_rt_f.tmp" "$_rt_f"
	printf '%s\n' "$_rt_now" > "$_rt_f.t"
	printf '%s' "$_rt_b"
}

# OpenWrt 25.12.6 mbim.sh (umbim, commit 152b86e6ab) gives the network's DNS servers to the
# "<iface>_4"/"_6" child interfaces only when dhcp=1, so with the default dhcp=auto an MBIM link
# comes up with no resolver: probes by IP pass, names do not resolve (fixed on OpenWrt main by
# b556a45351, not in 25.12.6). Prints the servers the modem reported when the interface is in
# that state; empty when it is not (another proto, peerdns=0, DNS present, link down).
mbim_lost_dns() {
	_mld_if="$1"
	case "$_mld_if" in ''|*[!A-Za-z0-9_-]*) return 1 ;; esac
	_mld_c="/tmp/5gmodem/mbimdns.$_mld_if"
	[ "$(uci -q get "network.$_mld_if.proto")" = mbim ] || return 1
	[ "$(uci -q get "network.$_mld_if.peerdns")" = 0 ] && return 1
	_mld_gen=$(cat "$_mld_c.session" 2>/dev/null)
	_mld_st=$(ubus call "network.interface.$_mld_if" status 2>/dev/null) || return 1
	case "$_mld_st" in *'"up": true'*) ;; *) return 1 ;; esac
	# Use the same ownership rules as priorities and recovery. A stale
	# section may still point at an interface now used by a second modem.
	_mld_sec=$(uplink_modem_owner "$_mld_if" "$(uplink_modem_map)") || _mld_sec=""
	_mld_node=$(uci -q get "network.$_mld_if.device")
	_mld_path=$(uci -q get "network.$_mld_if.modem_path")
	_mld_key="v2:$_mld_gen:$_mld_sec:$_mld_node:$_mld_path"
	_mld_ip=-
	for _mld_n in "$_mld_if" "${_mld_if}_4" "${_mld_if}_6"; do
		if [ "$_mld_n" != "$_mld_if" ]; then
			_mld_st=$(ubus call "network.interface.$_mld_n" status 2>/dev/null) || continue
			[ -z "$(uci -q get "network.$_mld_n.proto")" ] || continue
		fi
		[ -n "$(printf '%s' "$_mld_st" | jsonfilter -e '@["dns-server"][*]' 2>/dev/null)" ] && return 1
		_mld_v4=$(printf '%s' "$_mld_st" | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null)
		_mld_v6=$(printf '%s' "$_mld_st" | jsonfilter -e '@["ipv6-address"][0].address' 2>/dev/null)
		[ -z "$_mld_v4" ] || _mld_ip="$_mld_v4"
		_mld_key="$_mld_key/$_mld_n:$_mld_v4:$_mld_v6"
	done
	# No ifup stamp yet (e.g. first install on a running router): do not
	# reuse a previous lease just because its address happens to match.
	if [ -n "$_mld_gen" ] && [ -s "$_mld_c" ]; then
		read -r _mld_ck _mld_cv < "$_mld_c"
		if [ "$_mld_ck" = "$_mld_key" ] && [ -n "$_mld_cv" ] && [ "$_mld_cv" != - ]; then
			[ "$(cat "$_mld_c.session" 2>/dev/null)" = "$_mld_gen" ] || return 1
			printf '%s' "$_mld_cv"
			return 0
		fi
	fi
	# the servers umbim printed while setting the link up: the last session of this interface
	_mld_ns=$(logread 2>/dev/null | grep -F "netifd: $_mld_if (" \
		| awk '/mbim\[[0-9]+\] Setting up/ { n = "" } /ipv[46]dnsserver:/ { n = n " " $NF } END { print n }')
	if [ -z "$(printf '%s' "$_mld_ns" | tr -d ' ')" ]; then
		# log rotated or disabled: ask the modem (the cdc-wdm node belongs to umbim, AT does not)
		[ -n "$_mld_sec" ] && [ "$(uci -q get "5gmodem.$_mld_sec.no_at")" != 1 ] || return 1
		_mld_at=$(uci -q get "5gmodem.$_mld_sec.at_port")
		_mld_owner=$(uci -q get "5gmodem.$_mld_sec.path")
		if [ -n "$_mld_path" ] && [ -n "$_mld_owner" ] && [ "$_mld_owner" != "$_mld_path" ]; then return 1; fi
		_mld_owner=${_mld_path:-$_mld_owner}
		# A disappearing tty can reappear under a different USB parent.
		local AT_PORT_INSTANCE="" AT_REQUIRE_LOCK=1
		case "$_mld_at" in
			/dev/ttyUSB*|/dev/ttyACM*)
				AT_PORT_INSTANCE=$(ls -i "$_mld_at" 2>/dev/null) || return 1
				[ -z "$_mld_owner" ] || [ "$(tty_usbpath "$_mld_at")" = "$_mld_owner" ] || return 1 ;;
		esac
		[ -n "$_mld_at" ] && _mld_ns=$(at_query "$_mld_at" 'AT+CGCONTRDP' 6 2>/dev/null \
			| awk -F, -v ip="$_mld_ip" '/^\+CGCONTRDP:/ {
				gsub(/"/, ""); s = $6 " " $7
				if (ip != "-" && index($4, ip ".") != 1) { if (any == "") any = s; next }
				print s; found = 1; exit }
				END { if (!found) print any }')
	fi
	_mld_v=$(for _mld_x in $_mld_ns; do
		case "$_mld_x" in
			0.0.0.0|*[!0-9.]*) ;;
			*.*.*.*) printf '%s\n' "$_mld_x" | grep -qE '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' && printf '%s\n' "$_mld_x" ;;
		esac
		case "$_mld_x" in
			*:*) printf '%s\n' "$_mld_x" | grep -qE '^[0-9A-Fa-f:]+$' && [ "$_mld_x" != "::" ] && printf '%s\n' "$_mld_x" ;;
		esac
	done | awk '!seen[$0]++' | head -4 | tr '\n' ' ')
	_mld_v=${_mld_v% }
	# The ifup event can precede usable diagnostics or an available AT port.
	# Cache successful lookups only so the child ifup or next watchdog round can retry.
	[ -n "$_mld_v" ] || return 1
	mkdir -p /tmp/5gmodem
	[ "$(cat "$_mld_c.session" 2>/dev/null)" = "$_mld_gen" ] || return 1
	if [ -n "$_mld_gen" ]; then
		_mld_tmp=$(mktemp "$_mld_c.XXXXXX") && {
			printf '%s %s\n' "$_mld_key" "$_mld_v" > "$_mld_tmp" && mv "$_mld_tmp" "$_mld_c" || rm -f "$_mld_tmp"
		}
	fi
	printf '%s' "$_mld_v"
}

# Puts the servers from mbim_lost_dns into resolv.conf.auto under "# Interface <iface>_4".
# netifd rewrites that file on every interface event, so the watchdog calls this every round.
mbim_dns_fix() {
	[ -n "$1" ] || return 1
	mkdir -p /tmp/5gmodem
	# hotplug of <iface> and <iface>_4 and the watchdog round can come at once: one writer
	( flock 8 || exit 1; _mbim_dns_fix_l "$1" ) 8>/tmp/5gmodem/mbimdns.lock
}

_mbim_dns_fix_l() {
	_mdf_f=/tmp/resolv.conf.d/resolv.conf.auto
	# netifd can leave the file absent when all interfaces lack DNS.
	[ "$(ucinet_get "$1" proto)" = mbim ] || return 1
	_mdf_v4="${1}_4"
	_mdf_v6="${1}_6"
	[ -z "$(ucinet_get "$_mdf_v4" proto)" ] || _mdf_v4=$1
	[ -z "$(ucinet_get "$_mdf_v6" proto)" ] || _mdf_v6=$1
	if [ -s "$_mdf_f" ] && awk -v iface="$1" -v v4="$_mdf_v4" -v v6="$_mdf_v6" '
		$1 == "#" && $2 == "Interface" { match_iface = ($3 == iface || $3 == v4 || $3 == v6) }
		match_iface && $1 == "nameserver" && NF >= 2 { found = 1; exit }
		END { exit !found }' "$_mdf_f"; then
		return 0
	fi
	_mdf_ns=$(mbim_lost_dns "$1") || return 1
	mkdir -p "${_mdf_f%/*}" || return 1
	{ printf '# Interface %s\n' "$_mdf_v4"; printf 'nameserver %s\n' $_mdf_ns; } >> "$_mdf_f" 2>/dev/null || return 1
	killall -HUP dnsmasq 2>/dev/null
	_mdf_m="/tmp/5gmodem/mbimdns.$1.logged"
	if [ "$(cat "$_mdf_m" 2>/dev/null)" != "$_mdf_ns" ]; then
		logger -t 5gmodem "$1: mbim.sh of this firmware left the link without DNS - using the servers the modem reported: $_mdf_ns"
		printf '%s' "$_mdf_ns" > "$_mdf_m"
	fi
	return 0
}

# sessionwatch and hotplug can observe the same failed MM disconnect as
# health.sh. Respect its outage budget even outside the watchdog process.
_mm_reset_allowed() {
	local dir=/tmp/5gmodem/health f status failures
	[ -d "$dir" ] || return 0
	[ ! -f "$dir/.hard_$1" ] || return 1
	for f in "$dir"/*; do
		[ -f "$f" ] && read -r status failures _ < "$f" || continue
		[ "$status" != up ] || return 1
		[ "$f" != "$dir/$1" ] || [ "$status:$failures" != down:0 ] || return 1
	done
	return 0
}

mm_ghost_bearer() {
	[ -n "$1" ] && [ -n "$2" ] || return 1
	command -v mmcli >/dev/null 2>&1 || return 1
	_gb_st=$(ifstatus "$1" 2>/dev/null) || return 1
	case "$_gb_st" in *'"up": true'*|*'"pending": true'*) return 1 ;; esac
	case "$_gb_st" in *'"DISCONNECT_FAILED"'*) ;; *) return 1 ;; esac
	[ "$(mmcli -m "$2" -K 2>/dev/null | sed -n 's/^modem\.generic\.state *: *//p' | head -1)" = connected ] || return 1
	_mm_reset_allowed "$1" || return 1
	_gb_f="/tmp/5gmodem/mmghost.$1"
	_gb_now=$(uptime_s)
	_gb_t=$(cat "$_gb_f" 2>/dev/null)
	case "$_gb_t" in ''|*[!0-9]*) _gb_t=0 ;; esac
	[ "$_gb_t" -gt 0 ] && [ "$_gb_now" -ge "$_gb_t" ] && [ $((_gb_now - _gb_t)) -lt 600 ] && return 2
	mkdir -p /tmp/5gmodem
	printf '%s\n' "$_gb_now" > "$_gb_f"
	if [ -d /tmp/5gmodem/health ]; then
		( set -C; : > "/tmp/5gmodem/health/.hard_$1" ) 2>/dev/null || return 2
	fi
	_gb_at=$(uci -q get "5gmodem.$(sec_for_iface "$1").at_port")
	logger -t 5gmodem "$1: ModemManager is stuck in 'connected' with a bearer the modem refuses to disconnect - resetting the modem"
	(
		mmcli -m "$2" --reset >/dev/null 2>&1 & _gb_p=$!
		( sleep 40; kill "$_gb_p" 2>/dev/null ) >/dev/null 2>&1 & _gb_w=$!
		wait "$_gb_p"; _gb_rc=$?
		kill "$_gb_w" 2>/dev/null
		if [ "$_gb_rc" != 0 ] && [ -n "$_gb_at" ] && [ -c "$_gb_at" ]; then
			logger -t 5gmodem "$1: mmcli --reset failed - rebooting the module over AT"
			/usr/share/5gmodem/reboot_modem.sh hard "$_gb_at"
		fi
	) >/dev/null 2>&1 </dev/null 9>&- &
	return 0
}

active_path() {
	uci5g_get "@5gmodem[0]" active_modem
}

active_sec() {
	_ap=$(active_path)
	[ -n "$_ap" ] || return 1
	secname "$_ap"
}

sim_spn_decode() {
	printf '%s\n' "$1" | LC_ALL=C awk -f "${RES:-/usr/share/5gmodem}/sim-spn.awk"
}

operator_clean() {
	case "$1" in
		*' '[Rr][Uu][Ss]) _oc=${1% *}; [ -n "$_oc" ] && printf '%s' "$_oc" || printf '%s' "$1" ;;
		*) printf '%s' "$1" ;;
	esac
}

opname_pretty() {
	_op_num=$(printf '%s' "$1" | tr -cd '0-9')
	_op_raw=$(printf '%s' "$2" | sed 's/^ *//;s/ *$//')
	[ -n "$_op_raw" ] && { operator_clean "$_op_raw"; return; }
	[ -n "$_op_num" ] || return
	awk -F';' '/^'"$_op_num"';/ {print $3}' /usr/share/5gmodem/mccmnc.dat 2>/dev/null \
		| head -1 | tr -d '\r' | sed 's/^ *//;s/ *$//'
}

opname_brand() {
	_ob_imsi=$(echo "$1" | tr -cd '0-9')
	[ "${#_ob_imsi}" -ge 5 ] || return 1
	_ob_f="/usr/share/5gmodem/apn.list"
	[ -f "$_ob_f" ] || return 1
	for _ob_len in 6 5; do
		_ob_p=$(printf '%s' "$_ob_imsi" | cut -c1-"$_ob_len")
		[ "${#_ob_p}" -eq "$_ob_len" ] || continue
		_ob_key="${_ob_p%${_ob_p#???}}-${_ob_p#???}"
		while IFS=: read -r _t _pat _val; do
			[ "$_t" = "opname" ] || continue
			[ "$_pat" = "$_ob_key" ] && [ -n "$_val" ] && { echo "$_val"; return 0; }
		done < "$_ob_f"
	done
	return 1
}

opname_by_apn() {
	_oa_a=$(printf '%s' "$1" | tr 'A-Z' 'a-z')
	[ -n "$_oa_a" ] || return 1
	_oa_f="/usr/share/5gmodem/apn.list"
	[ -f "$_oa_f" ] || return 1
	while IFS=: read -r _t _pat _val; do
		[ "$_t" = "opapn" ] && [ -n "$_pat" ] && [ -n "$_val" ] || continue
		case "$_oa_a" in $_pat) echo "$_val"; return 0 ;; esac
	done < "$_oa_f"
	return 1
}

model_text_ok() {
	[ "${#1}" -le 128 ] && [ -n "$1" ] || return 1
	case "$1" in *'�'*|*'
'*) return 1 ;; esac
	! printf '%s' "$1" | LC_ALL=C grep -q '[[:cntrl:]]'
}

_model_sane() {
	case "$1" in
		AT+*|AT^*|AT$*|at+*|at^*) return 1 ;;
		AT|AT[\ 0-9]*|at|at[\ 0-9]*) return 1 ;;
		*ERROR*|*error*) return 1 ;;
		*'?'*|*'='*|*'"'*) return 1 ;;
		*'#'*|*': '*) return 1 ;;
		+[A-Z]*|*' +'[A-Z]*) return 1 ;;
		'') return 1 ;;
	esac
	[ "${#1}" -ge 3 ] && [ "${#1}" -le 40 ] || return 1
	[ -z "$(printf '%s' "$1" | tr -d 'A-Za-z0-9 ._+/()-')" ] || return 1
	case "$1" in *[A-Za-z]*) return 0 ;; esac
	return 1
}
_vendor_by_vid() {
	case "$1" in
		0e8d:712*|2cb7:*) echo fibocom ;;
		12d1:*)        echo huawei ;;
		1bc7:*)        echo telit ;;
		2c7c:*)        echo quectel ;;
		19d2:*)        echo zte ;;
		# see docs/subsystems/device-detection.md#_vendor_by_vid-_model_vendor_ok
		1e2d:00b7) ;;
		1e2d:*)        echo cinterion ;;
		2dee:*)        echo meiglink ;;
		1e0e:*)        echo simcom ;;
	esac
}
xmm_switch_ok() {
	case "$1" in
		2cb7:*|8087:*|413c:*) [ "$(profile_get "$1" xmm_switch)" != 1 ] || return 0 ;;
		*) return 1 ;;
	esac
	case "$2" in
		*[Ll]8[56]0*) return 0 ;;
	esac
	return 1
}

_model_vendor_ok() {
	_mv_want=$(_vendor_by_vid "$2")
	[ -n "$_mv_want" ] || return 0
	_mv_syn="$_mv_want"
	case "$_mv_want" in
		cinterion)
			_mv_syn="cinterion thales gemalto"
			# Allow OEM labels without accepting a name from an unrelated port.
			case "$(profile_get "$2" at_layout)" in
				FOX|FOX2) _mv_syn="$_mv_syn dell foxconn" ;;
			esac ;;
	esac
	_mv_low=$(printf '%s' "$1" | tr 'A-Z' 'a-z')
	for _mv_a in $_mv_syn; do
		case "$_mv_low" in *"$_mv_a"*) return 0 ;; esac
	done
	for _mv_other in fibocom huawei telit quectel zte cinterion meiglink simcom \
	                 compal foxconn thales dell; do
		case " $_mv_syn " in *" $_mv_other "*) continue ;; esac
		case "$_mv_low" in *"$_mv_other"*) return 1 ;; esac
	done
	return 0
}

sig_percent() {
	awk -v mode="$1" -v rsrp="$2" -v rsrq="$3" -v sinr="$4" \
	    -v rscp="$5" -v ecio="$6" -v rssi="$7" \
	    -f /usr/share/5gmodem/signal-percent.awk </dev/null 2>/dev/null
}

at_dialer_busy() {
	[ -n "$1" ] || return 1
	pgrep -f "gcom .*-d *$1" >/dev/null 2>&1 && return 0
	pgrep -f "gcom -d *$1" >/dev/null 2>&1
}

dial_port_for_path() {
	[ -n "$1" ] || return 1
	if [ "$_DPP_IN" = "$1" ]; then
		printf '%s\n' "$_DPP_OUT"
		return 0
	fi
	_dpp_sec=$(secname "$1")
	_dpp_out=""
	_dpp_if=$(uci -q get "5gmodem.$_dpp_sec.network")
	if [ -n "$_dpp_if" ]; then
		proto_in dialtty "$(uci -q get "network.$_dpp_if.proto" 2>/dev/null)" \
			&& _dpp_out=$(uci -q get "network.$_dpp_if.device" 2>/dev/null)
	fi
	case "$_dpp_out" in /dev/*) : ;; *) _dpp_out="" ;; esac
	_DPP_IN="$1"; _DPP_OUT="$_dpp_out"
	printf '%s\n' "$_dpp_out"
}

tty_send_if() {
	_tpu_d=$(readlink -f "/sys/class/tty/${1##*/}/device" 2>/dev/null)
	[ -n "$_tpu_d" ] || return 1
	[ -f "$_tpu_d/bInterfaceNumber" ] || _tpu_d=${_tpu_d%/*}
	[ -f "$_tpu_d/bInterfaceNumber" ] || return 1
	_tpu_u=${_tpu_d%/*}
	_tpu_v=""; _tpu_pp=""; _tpu_n=""
	read -r _tpu_v 2>/dev/null < "$_tpu_u/idVendor"
	[ "$_tpu_v" = 0e8d ] || return 1
	read -r _tpu_pp 2>/dev/null < "$_tpu_u/idProduct"
	read -r _tpu_n 2>/dev/null < "$_tpu_d/bInterfaceNumber"
	case "$_tpu_v:$_tpu_pp:$_tpu_n" in
		0e8d:7127:06) _TPU_P=${_tpu_u##*/}; return 0 ;;
	esac
	return 1
}

tty_poll_unsafe() {
	tty_send_if "$1" || return 1
	_tpu_s=$(secname "$_TPU_P")
	[ "$(uci -q get "5gmodem.$_tpu_s.poll_send_ok")" = 1 ] && return 1
	[ -f "/tmp/5gmodem/pollsend_$_tpu_s" ] && return 1
	return 0
}

poll_send_mark() {
	_psm_s=$(secname "$1")
	[ "$(uci -q get "5gmodem.$_psm_s.poll_send_ok")" = 1 ] && return 0
	[ -f "/tmp/5gmodem/pollsend_$_psm_s" ] && return 0
	cut -d. -f1 /proc/uptime > "/tmp/5gmodem/pollsend_$_psm_s" 2>/dev/null
}

poll_send_settle() {
	tty_send_if "$2" || return 1
	_pss_f="/tmp/5gmodem/pollsend_$(secname "$1")"
	[ -f "$_pss_f" ] || return 1
	_pss_a=$(cat "$_pss_f" 2>/dev/null); _pss_n=$(cut -d. -f1 /proc/uptime 2>/dev/null)
	case "$_pss_a" in ''|*[!0-9]*) _pss_a=0 ;; esac
	case "$_pss_n" in ''|*[!0-9]*) return 1 ;; esac
	[ $((_pss_n - _pss_a)) -ge 120 ] || return 1
	for _pss_t in $(drop_dial_port "$1" $(/usr/share/5gmodem/listmodems.sh 2>/dev/null \
			| jsonfilter -e "@[@.path=\"$1\"].tty[*]" 2>/dev/null)); do
		tty_send_if "$_pss_t" && continue
		/usr/share/5gmodem/atprobe.sh "$_pss_t" model || continue
		rm -f "$_pss_f"
		return 0
	done
	if exec 6>/tmp/5gmodem/ucitx.lock 2>/dev/null && flock -n 6; then
		uci -q set "5gmodem.$(secname "$1").poll_send_ok=1"
		uci -q delete "5gmodem.$(secname "$1").poll_send_port"
		uci -q commit 5gmodem 2>/dev/null
		flock -u 6
		rm -f "$_pss_f"
	fi
	return 1
}

drop_dial_port() {
	_ddp_p="$1"; shift
	if command -v profile_at_candidates >/dev/null 2>&1; then
		set -- $(profile_at_candidates "$_ddp_p" "$@")
	fi
	_ddp_skip=$(dial_port_for_path "$_ddp_p")
	_ddp_out=""
	for _ddp_t in "$@"; do
		[ -n "$_ddp_skip" ] && [ "$_ddp_t" = "$_ddp_skip" ] && continue
		tty_poll_unsafe "$_ddp_t" && continue
		_ddp_out="$_ddp_out $_ddp_t"
	done
	if [ -z "$_ddp_out" ]; then
		# Never give the serial dialer back to a scanner on a known layout.
		[ -n "$_ddp_skip" ] && profile_at_layout "$_ddp_p" >/dev/null 2>&1 && return 0
		printf '%s\n' "$*"
		return 0
	fi
	printf '%s\n' "${_ddp_out# }"
}

# Match only a complete sysfs node. A remoteproc child adds ":<driver>",
# whereas colons are part of a PCI address.
mmk_val() {
	printf '%s\n' "$1" | sed -n "s/^$2 *: *//p" | head -1
}

mmk_imei() {
	_mki_v=$(mmk_val "$1" 'modem\.3gpp\.imei' | tr -cd '0-9')
	case "${#_mki_v}" in 14|15|16) echo "$_mki_v"; return 0 ;; esac
	_mki_v=$(mmk_val "$1" 'modem\.generic\.equipment-identifier' | tr -cd '0-9')
	case "${#_mki_v}" in 14|15|16) echo "$_mki_v"; return 0 ;; esac
	return 1
}

mm_auto_allowed() {
	local flag
	for flag in disabled modem_stale modem_parked modem_swapped; do
		[ "$2" = returning ] && [ "$flag" = modem_swapped ] && continue
		case "$(ucinet_get "$1" "$flag")" in 1|true|yes|on) return 1 ;; esac
	done
	case "$2" in manual|returning) return 0 ;; esac
	case "$(ucinet_get "$1" auto)" in ''|1|true|yes|on) return 0 ;; esac
	return 1
}

mm_path_matches() {
	local leaf="${1##*/}"
	[ -n "$2" ] || return 1
	case "$1" in /*) ;; *) return 1 ;; esac
	[ "$leaf" = "$2" ] && return 0
	case "$2" in *.remoteproc) [ "${leaf%%:*}" = "$2" ] ;; *) return 1 ;; esac
}

# Before a temporary disconnect verify both netifd's device and its live state.
mm_iface_up_for() {
	local iface="$1" path="$2" snapshot="$3" dev
	[ -n "$iface" ] && [ -n "$path" ] || return 1
	[ "$(uci -q get "network.$iface.proto")" = modemmanager ] || return 1
	dev=$(uci -q get "network.$iface.device")
	[ -n "$dev" ] || return 1
	mm_path_matches "$dev" "$path" ||
		[ "$dev" = "$(printf '%s\n' "$snapshot" | sed -n 's/^modem\.generic\.device *: *//p')" ] || return 1
	[ "$(ifstatus "$iface" 2>/dev/null | jsonfilter -e '@.up' 2>/dev/null)" = true ]
}

mm_owns_path() {
	[ -n "$1" ] || return 1
	pgrep -f '/usr/sbin/ModemManager' >/dev/null 2>&1 || return 1
	_mo_c="/tmp/5gmodem/mmowns_$(echo "$1" | sed 's/[^A-Za-z0-9]/_/g')"
	_mo_v=""
	if [ -s "$_mo_c" ] && [ -n "$(find "$_mo_c" -mmin -1 2>/dev/null)" ]; then
		read -r _mo_v 2>/dev/null < "$_mo_c"
	else
		_mo_old=$(cat "$_mo_c" 2>/dev/null)
		_mo_v=$(/usr/share/5gmodem/modemswitch.sh mmindex "$1" 2>/dev/null)
		_mo_v="${_mo_v:-none}"
		printf '%s\n' "$_mo_v" > "$_mo_c" 2>/dev/null
		if [ "$_mo_v" != "$_mo_old" ] && [ "$_mo_v" != "none" ]; then
			logger -t 5gmodem "modem $1 is registered in ModemManager (index $_mo_v) - leaving AT and the channel alone"
		fi
	fi
	[ -n "$_mo_v" ] && [ "$_mo_v" != "none" ]
}

mm_assembling() {
	[ -n "$1" ] || return 1
	pgrep -f '/usr/sbin/ModemManager' >/dev/null 2>&1 \
		|| /etc/init.d/modemmanager enabled 2>/dev/null || return 1
	_ma_if=$(uci -q get "5gmodem.$(secname "$1").network")
	[ -n "$_ma_if" ] || return 1
	[ "$(uci -q get "network.$_ma_if.proto")" = modemmanager ] || return 1
	! mm_owns_path "$1"
}

alias_for_path() {
	[ -n "$1" ] || return 0
	_af_sec=$(secname "$1")
	_af_snap=$(uci -q show 5gmodem 2>/dev/null)
	case "$_af_snap" in *".alias="*) : ;; *) return 0 ;; esac
	_af_im=$(printf '%s\n' "$_af_snap" \
		| sed -n "s/^5gmodem\.$_af_sec\.imei='\(.*\)'\$/\1/p" | head -1)
	if [ -n "$_af_im" ]; then
		_af_a=$(printf '%s\n' "$_af_snap" | awk -F"[.=]" -v im="$_af_im" '
			/\.alias_imei=/ { v = $NF; gsub(/^.|.$/, "", v); imei[$2] = v; next }
			/\.alias=/ { line = $0; sub(/^[^=]*=/, "", line); gsub(/^.|.$/, "", line); nm[$2] = line }
			END { for (s in nm) if (imei[s] == im && nm[s] != "") { print nm[s]; exit } }')
		[ -n "$_af_a" ] && { printf '%s\n' "$_af_a"; return 0; }
	fi
	_af_sa=$(printf '%s\n' "$_af_snap" \
		| sed -n "s/^5gmodem\.$_af_sec\.alias='\(.*\)'\$/\1/p" | head -1)
	[ -n "$_af_sa" ] || return 0
	_af_sm=$(printf '%s\n' "$_af_snap" \
		| sed -n "s/^5gmodem\.$_af_sec\.alias_imei='\(.*\)'\$/\1/p" | head -1)
	if [ -z "$_af_sm" ] || [ "$_af_sm" = "$_af_im" ]; then
		printf '%s\n' "$_af_sa"
	fi
}

tty_usbpath() {
	[ -n "$1" ] || return 1
	case "${1##*/}" in ttyMTK*) echo ccci; return 0 ;; esac
	_tp=""
	[ -e "/sys/class/wwan/${1##*/}" ] && _tp=$(readlink -f "/sys/class/wwan/${1##*/}/device" 2>/dev/null)
	if [ -n "$_tp" ]; then
		while [ -n "$_tp" ] && [ "$_tp" != /sys ]; do
			if [ -d "$_tp/remoteproc" ] || [ -e "/sys/bus/pci/devices/${_tp##*/}" ]; then
				echo "${_tp##*/}"; return 0
			fi
			[ ! -f "$_tp/idVendor" ] || { echo "${_tp##*/}"; return 0; }
			_tp=${_tp%/*}
		done
	fi
	_tp=$(readlink -f "/sys/class/tty/${1##*/}/device" 2>/dev/null) || return 1
	[ -n "$_tp" ] || return 1
	_tp=${_tp%/*}
	_tp=${_tp##*/}
	echo "${_tp%%:*}"
}

digits_of() {
	printf '%s' "$1" | tr -c '0-9' '\n' \
		| awk -v a="${2:-14}" -v b="${3:-20}" 'length($0) >= a && length($0) <= b { print; exit }'
}

at_strip_ok() {
	printf '%s' "$1" | sed \
		-e 's/[[:space:]][[:space:]]*OK[[:space:]]*$//' \
		-e 's/[[:space:]][[:space:]]*ERROR[[:space:]]*$//' \
		-e 's/^OK[[:space:]][[:space:]]*//' \
		-e 's/[[:space:]][[:space:]]*OK[[:space:]][[:space:]]*/ /g' \
		-e 's/^OK$//' \
		-e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//'
}

strip_ok_var() {
	eval "_so_v=\$$1"
	case "$_so_v" in
		*OK*) eval "$1=\$(at_strip_ok \"\$_so_v\")" ;;
	esac
}

model_alias() {
	local label
	if [ -n "${2:-}" ] && command -v profile_get >/dev/null 2>&1; then
		label=$(profile_get "$2" label "$1")
		if [ -n "$label" ]; then printf '%s\n' "$label" | tr '_' ' '; return; fi
	fi
	set -- "$(at_strip_ok "$1")" "${3:-}"
	case "$1" in
		*VOS_5G*|*RXMG1*|*SG500M2*) echo "Compal RXM-G1" ;;
		# every Samsung phone and tablet shares this USB tethering name; the model needs USB debugging
		SAMSUNG_Android) echo "Samsung Galaxy" ;;
		SIMCOM_*) echo "SIMCom ${1#SIMCOM_}" ;;
		SIMCOM\ *) echo "SIMCom ${1#SIMCOM }" ;;
		*DW5821e*[Ee][Ss][Ii][Mm]*) echo "Dell DW5821e eSIM" ;;
		*DW5821e*) echo "Dell DW5821e" ;;
		*\ Snapdragon\ *)
			case "$1:$2" in
				HP\ lt*|*:product) echo "${1%% Snapdragon *}" ;;
				*) echo "$1" ;;
			esac ;;
		L8[0-9]0*" LTE Module") echo "Fibocom ${1% LTE Module}" ;;
		*" LTE Module") echo "${1% LTE Module}" ;;
		*" Technologies Co.,Ltd. "*) echo "${1%% Technologies Co.,Ltd. *} ${1#* Technologies Co.,Ltd. }" ;;
		*) echo "$1" ;;
	esac
}

model_refine() {
	_mr_m="$1"; _mr_p="$2"
	[ -n "$_mr_m" ] || { printf '%s' "$_mr_m"; return 0; }
	[ -n "$_mr_p" ] || { printf '%s' "$_mr_m"; return 0; }
	_mr_last="${_mr_m##* }"
	[ -n "$_mr_last" ] || { printf '%s' "$_mr_m"; return 0; }
	case "$_mr_p" in
		"$_mr_last"[-_]*)
			_mr_suf="${_mr_p#$_mr_last}"
			case "$_mr_suf" in
				[-_][A-Za-z0-9]|[-_][A-Za-z0-9][A-Za-z0-9]|[-_][A-Za-z0-9][A-Za-z0-9][A-Za-z0-9])
					printf '%s%s' "$_mr_m" "$_mr_suf"; return 0 ;;
			esac ;;
	esac
	printf '%s' "$_mr_m"
	return 0
}

_qmi_target_iface() {
	_qti=""
	[ -n "$QMI_TARGET_PATH" ] && _qti=$(uci -q get "5gmodem.$(secname "$QMI_TARGET_PATH").network" 2>/dev/null)
	[ -n "$_qti" ] || _qti=$(uci -q get "5gmodem.$(active_sec 2>/dev/null).network" 2>/dev/null)
	[ -n "$_qti" ] || _qti=$(uci -q get 5gmodem.@5gmodem[0].network 2>/dev/null)
	printf '%s' "$_qti"
}

# Direct QMI has no per-reader receive queue. Only the MSM8916 GPS and
# band clients opt in, under qmicli_p's per-port lock. Recheck ownership
# after waiting for the lock, including the final direct invocation.
bam_qmi_port() {
	local path="$1" iface="$2" dev node
	case "$path" in *.remoteproc) ;; *) return 1 ;; esac
	[ -n "$iface" ] && [ "$(uci -q get "network.$iface.proto")" = qmiraw ] &&
		[ "$(uci -q get "network.$iface.modem_path")" = "$path" ] &&
		[ "$(soc_modem_vidpid)" = 05c6:8916 ] || return 1
	dev=$(uci -q get "network.$iface.device")
	case "$dev" in /dev/wwan*qmi*) ;; *) return 1 ;; esac
	node=$(soc_modem_node "$path") || return 1
	case "$(readlink -f "/sys/class/wwan/${dev##*/}/device")" in
		"$node"/wwan/*) [ -c "$dev" ] && printf '%s\n' "$dev" ;;
		*) return 1 ;;
	esac
}

_msm8916_qmi_free() {
	local path="$QMI_TARGET_PATH" dev="$_QMI8916_PORT" iface node status ids id ports owner
	case "$path" in *.remoteproc) ;; *) return 1 ;; esac
	printf '%s\n' "$dev" | grep -Eq '^/dev/wwan[0-9]+qmi[0-9]+$' || return 1
	[ -c "$dev" ] && [ "$(soc_modem_vidpid)" = 05c6:8916 ] || return 1
	node=$(soc_modem_node "$path") || return 1
	[ -n "$node" ] || return 1
	case "$(readlink -f "/sys/class/wwan/${dev##*/}/device")" in "$node"|"$node"/*) ;; *) return 1 ;; esac
	iface=$(uci -q get "5gmodem.$(secname "$path").network") || return 1
	[ -n "$iface" ] && [ "$iface" = "$(_qmi_target_iface)" ] || return 1
	case "$(uci -q get "network.$iface.proto")" in qmi|qmiraw) ;; *) return 1 ;; esac
		[ "$(uci -q get "network.$iface.device")" = "$dev" ] || return 1
	status=$(ubus call "network.interface.$iface" status 2>/dev/null) || return 1
	[ "$(jsonfilter -s "$status" -e '@.pending' 2>/dev/null)" = false ] || return 1
	if pidof ModemManager >/dev/null 2>&1; then
		ids=$(mmcli -L 2>/dev/null) || return 1
		for id in $(printf '%s\n' "$ids" | grep -oE '/Modem/[0-9]+' | cut -d/ -f3); do
			ports=$(mmcli -m "$id" -K 2>/dev/null) || return 1
			[ -n "$ports" ] || return 1
			for owner in $(printf '%s\n' "$ports" | sed -n 's/^modem\.generic\.\(physdev\|device\) *: *//p'); do
				mm_path_matches "$owner" "$path" && return 1
			done
			case "$ports" in *": ${dev##*/} ("*) return 1 ;; esac
		done
	fi
	pgrep -f "uqmi .*$dev" >/dev/null 2>&1 && return 1
	pgrep -f "umbim .*$dev" >/dev/null 2>&1 && return 1
	return 0
}

qmi_channel_free() {
	if [ -n "$_QMI8916_PORT" ]; then
		_msm8916_qmi_free
		return
	fi
	_qcf_if=$(_qmi_target_iface)
	[ -n "$_qcf_if" ] || return 0
	proto_in direct "$(uci -q get "network.$_qcf_if.proto" 2>/dev/null)" || return 0
	_qcf_st=$(ubus call "network.interface.$_qcf_if" status 2>/dev/null)
	case "$_qcf_st" in
		*'"up": true'*) return 1 ;;
		*'"pending": true'*) return 1 ;;
	esac
	_qcf_dev=$(uci -q get "network.$_qcf_if.device" 2>/dev/null)
	pgrep -f "uqmi .*$_qcf_dev" >/dev/null 2>&1 && return 1
	pgrep -f "umbim .*$_qcf_dev" >/dev/null 2>&1 && return 1
	return 0
}

lt4220_qmi_port() {
	local node="/sys/bus/usb/devices/$1" iface="$2" wdm
	[ "$(cat "$node/idVendor" 2>/dev/null):$(cat "$node/idProduct" 2>/dev/null):$(cat "$node/bNumConfigurations" 2>/dev/null)" = 03f0:0857:1 ] || return 1
	wdm=$(uci -q get "network.$iface.device")
	case "$(uci -q get "network.$iface.proto"):$wdm" in
		qmi:/dev/cdc-wdm*|qmiraw:/dev/cdc-wdm*) ;;
		*) return 1 ;;
	esac
	[ -d "$node:1.1/usbmisc/${wdm##*/}" ] && [ -c "$wdm" ] || return 1
	printf '%s\n' "$wdm"
}

lt4220_legacy_qmi_port() {
	local node="/sys/bus/usb/devices/$1" ctrl port
	[ "$(cat "$node/idVendor" 2>/dev/null):$(cat "$node/idProduct" 2>/dev/null):$(cat "$node/bConfigurationValue" 2>/dev/null):$(cat "$node/bNumConfigurations" 2>/dev/null)" = 03f0:0857:1:1 ] || return 1
	ctrl="$node:1.1"
	[ "$(basename "$(readlink "$ctrl/driver" 2>/dev/null)")" = qmi_wwan ] || return 1
	for port in "$ctrl"/usbmisc/cdc-wdm*; do
		[ -d "$port" ] && [ -c "/dev/${port##*/}" ] || continue
		printf '/dev/%s\n' "${port##*/}"
		return 0
	done
	return 1
}

lt4220_mm_qmi_port() {
	local node="/sys/bus/usb/devices/$1" iface="$2" configured
	[ "$(uci -q get "network.$iface.proto")" = modemmanager ] || return 1
	configured=$(uci -q get "network.$iface.device")
	[ -n "$configured" ] && [ "$(readlink -f "$node")" = "$(readlink -f "$configured")" ] || return 1
	lt4220_legacy_qmi_port "$1"
}

# This legacy USB composition works with direct NAS reads alongside an established
# uqmi data session. Keep those reads out of setup and disconnect.
lt4220_qmi_online() {
	local status
	status=$(ifstatus "$1" 2>/dev/null) || return 1
	[ "$(jsonfilter -s "$status" -e '@.up' -e '@.pending' 2>/dev/null)" = "true
false" ] || return 1
	case "$status" in *'"teardown": true'*) return 1 ;; esac
	if [ "${3:-}" = proxy ]; then
		awk '$4 == "00010000" && $8 == "@qmi-proxy" { found = 1 } END { exit !found }' /proc/net/unix
		return
	fi
	! pgrep -f "^(/sbin/|/usr/bin/)?(uqmi|qmicli) .* $2( |$)" >/dev/null 2>&1
}

lt4220_qmi_read() (
	local path="$1" iface="$2" wdm="$3" request="$4" transport="${5:-}" pid timer result
	case "$request" in
		--nas-get-rf-band-info|--nas-get-tx-rx-info=lte|--nas-get-signal-info) ;;
		--nas-get-lte-cphy-ca-info|--nas-get-cell-location-info|--nas-get-network-time) ;;
		--nas-get-system-selection-preference|--dms-get-band-capabilities|--wds-get-channel-rates|--temperature) ;;
		*) return 1 ;;
	esac
	if [ "$transport" = proxy ]; then
		[ "$(lt4220_mm_qmi_port "$path" "$iface")" = "$wdm" ] || return 1
	else
		[ "$(lt4220_qmi_port "$path" "$iface")" = "$wdm" ] || return 1
	fi
	{ exec 9>"/var/lock/5gmodem_qmi_${wdm##*/}.lock"; } 2>/dev/null || return 1
	flock -n 9 || return 1
	lt4220_qmi_online "$iface" "$wdm" "$transport" || return 1
	if [ "$request:$transport" = --temperature:proxy ]; then
		[ -r /usr/share/5gmodem/hp-qmi-connect.sh ] || return 1
		sh /usr/share/5gmodem/hp-qmi-connect.sh "$wdm" 2>&1 9>&- &
	elif [ "$request" = --temperature ]; then
		ucode /usr/share/5gmodem/hp-thermal.uc "$wdm" qmi 2>&1 9>&- &
	elif [ "$transport" = proxy ]; then
		qmicli -p -d "$wdm" "$request" 9>&- &
	else
		qmicli -d "$wdm" "$request" 9>&- &
	fi
	pid=$!
	( sleep 3 & child=$!; trap 'kill "$child" 2>/dev/null; exit' TERM; wait "$child"; kill "$pid" 2>/dev/null ) >&2 9>&- &
	timer=$!
	wait "$pid"; result=$?
	kill "$timer" 2>/dev/null
	wait "$timer" 2>/dev/null
	return "$result"
)

qmicli_p() {
	[ -z "$_QMI8916_PORT" ] || [ "$_QMI8916_PORT" = "$1" ] || return 1
	command -v qmicli >/dev/null 2>&1 || return 1
	command -v qmi_channel_free >/dev/null 2>&1 || return 1
	qmi_channel_free || return 1
	_qp_dev="$1"; shift
	[ -c "$_qp_dev" ] || return 1
	_qp_mb=""
	case "$(readlink -f "/sys/class/usbmisc/${_qp_dev##*/}/device/driver" 2>/dev/null)" in
		*/cdc_mbim) _qp_mb="--device-open-mbim" ;;
	esac
	_qp_if=$(_qmi_target_iface)
	_qp_proto=$(uci -q get "network.$_qp_if.proto" 2>/dev/null)
	_qp_direct=""
	if proto_in proxy "$_qp_proto"; then
		:
	elif [ "$_qp_proto" = "qmi" ]; then
		_qp_direct=1
	elif ! pgrep -f '/usr/sbin/ModemManager' >/dev/null 2>&1; then
		if [ -z "$_qp_if" ] || ! ubus call "network.interface.$_qp_if" status 2>/dev/null \
			| grep -q '"up": true'; then
			_qp_direct=1
		fi
	fi
	_qp_lk="/var/lock/5gmodem_qmi_${_qp_dev##*/}.lock"
	{ exec 9>"$_qp_lk"; } 2>/dev/null
	_qp_i=0
	while [ "$_qp_i" -lt 15 ]; do
		flock -n 9 2>/dev/null && break
		sleep 1
		_qp_i=$((_qp_i + 1))
	done
	if [ "$_qp_i" -ge 15 ] || { [ "$_qp_i" -gt 0 ] && ! qmi_channel_free; }; then
		{ exec 9>&-; } 2>/dev/null
		return 1
	fi
	_qp_bad="/tmp/5gmodem/qmiproxy_bad.${_qp_dev##*/}"
	_qp_now=$(cut -d. -f1 /proc/uptime)
	_qp_skip=""
	if [ -n "$_qp_direct" ] && [ -f "$_qp_bad" ]; then
		_qp_when=$(cat "$_qp_bad" 2>/dev/null)
		case "$_qp_when" in
			''|*[!0-9]*) rm -f "$_qp_bad" ;;
			*) [ $((_qp_now - _qp_when)) -lt 120 ] && _qp_skip=1 || rm -f "$_qp_bad" ;;
		esac
	fi
	_qp_o=$(mktemp /tmp/5gmodem/qmicli.XXXXXX 2>/dev/null) || _qp_o="/tmp/5gmodem/qmicli.$$.$(date +%s)"
	[ "$_qp_proto" = "qmi" ] && _qp_skip=1
	proto_in direct "$_qp_proto" && [ -n "$_qp_direct" ] && _qp_skip=1
	if [ -z "$_qp_skip" ]; then
		_qp_w=20; [ -n "$_qp_direct" ] && _qp_w=6
		if [ -n "$_qp_mb" ]; then
			sh /usr/share/5gmodem/mbim-client.sh --qmi -p -d "$_qp_dev" "$_qp_mb" "$@" > "$_qp_o" 2>/dev/null 7>&- 8>&- 9>&- &
		else
			qmicli -d "$_qp_dev" -p "$@" > "$_qp_o" 2>/dev/null 7>&- 8>&- 9>&- &
		fi
		_qp_pid=$!
		( exec >/dev/null 2>&1 7>&- 8>&- 9>&-; sleep "$_qp_w" & _qp_s=$!
		  trap 'kill $_qp_s 2>/dev/null; exit' TERM; wait $_qp_s; kill -9 "$_qp_pid" 2>/dev/null ) </dev/null &
		_qp_k=$!
		sleep_tick_init
		_qp_i=0; _qp_max=$(( (_qp_w + 1) * _TICKS_PER_SEC ))
		while kill -0 "$_qp_pid" 2>/dev/null && [ "$_qp_i" -lt "$_qp_max" ]; do
			_qp_i=$((_qp_i + 1)); sleep "$_SLEEP_TICK"
		done
		if kill -0 "$_qp_pid" 2>/dev/null; then _qp_rc=1; else wait "$_qp_pid" 2>/dev/null; _qp_rc=$?; fi
		kill "$_qp_k" 2>/dev/null; wait "$_qp_k" 2>/dev/null
		if [ -s "$_qp_o" ]; then
			rm -f "$_qp_bad"
		elif [ -n "$_qp_direct" ]; then
			printf '%s\n' "$_qp_now" > "$_qp_bad"
		fi
	fi
	if [ ! -s "$_qp_o" ] && [ -n "$_qp_direct" ] && qmi_channel_free; then
		qmicli -d "$_qp_dev" $_qp_mb "$@" > "$_qp_o" 2>/dev/null 7>&- 8>&- 9>&- &
		_qp_pid=$!
		( exec >/dev/null 2>&1 7>&- 8>&- 9>&-; sleep 20 & _qp_s=$!
		  trap 'kill $_qp_s 2>/dev/null; exit' TERM; wait $_qp_s; kill -9 "$_qp_pid" 2>/dev/null ) </dev/null &
		_qp_k=$!
		sleep_tick_init
		_qp_i=0; _qp_max2=$(( 21 * _TICKS_PER_SEC ))
		while kill -0 "$_qp_pid" 2>/dev/null && [ "$_qp_i" -lt "$_qp_max2" ]; do
			_qp_i=$((_qp_i + 1)); sleep "$_SLEEP_TICK"
		done
		if kill -0 "$_qp_pid" 2>/dev/null; then _qp_rc=1; else wait "$_qp_pid" 2>/dev/null; _qp_rc=$?; fi
		kill "$_qp_k" 2>/dev/null; wait "$_qp_k" 2>/dev/null
		[ -s "$_qp_o" ] && logger -t 5gmodem "qmi: proxy not responding - read directly from $_qp_dev"
	fi
	cat "$_qp_o" 2>/dev/null; rm -f "$_qp_o"
	{ exec 9>&-; } 2>/dev/null
	return "${_qp_rc:-0}"
}

is_num() {
	case "$1" in
		''|*[!0-9]*) return 1 ;;
		*) return 0 ;;
	esac
}

is_numlist() {
	[ -n "$1" ] || return 1
	case "$1" in
		*[!0-9\ ]*) return 1 ;;
	esac
	case "$1" in
		*[0-9]*) return 0 ;;
		*) return 1 ;;
	esac
}

is_devpath() {
	case "$1" in
		*..*|*[!A-Za-z0-9/._-]*) return 1 ;;
		/dev/ttyUSB[0-9]*|/dev/ttyACM[0-9]*|/dev/cdc-wdm[0-9]*|/dev/wwan[0-9]*|/dev/ttyMTK[0-9]*) return 0 ;;
		*) return 1 ;;
	esac
}

is_smsport() {
	is_devpath "$1" && return 0
	case "$1" in
		hilink) ;;
		*) printf '%s\n' "$1" | LC_ALL=C awk -F. '
			NF != 4 { exit 1 }
			{ for (i = 1; i <= 4; i++) if ($i !~ /^[0-9]+$/ || length($i) > 3 || $i > 255) exit 1 }' || return 1 ;;
	esac
	[ "$(uci -q get "5gmodem.$(secname "$(active_path)").kind")" = hilink ]
}

json_esc() {
	case "$1" in
		*\\*|*\"*|*[[:cntrl:]]*)
			printf '%s' "$1" | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g' ;;
		*) printf '%s' "$1" ;;
	esac
}

is_atcmd() {
	[ -n "$1" ] || return 1
	case "$1" in
		*'
'*) return 1 ;;
	esac
	case "$1" in
		*"$(printf '\r')"*) return 1 ;;
	esac
	[ -z "$(printf '%s' "$1" | tr -d 'A-Za-z0-9+?=",:;*#._ /()^$!%&@[]{}<>~|'"'"'-')" ]
}

_SLEEP_TICK=""
_TICKS_PER_SEC=1
sleep_tick_init() {
	[ -n "$_SLEEP_TICK" ] && return 0
	if (sleep 0.0) 2>/dev/null; then
		_SLEEP_TICK="0.1"; _TICKS_PER_SEC=10
	else
		_SLEEP_TICK="1"; _TICKS_PER_SEC=1
	fi
}

# AT_QUERY_RAW=1: the whole exchange with the final OK / ERROR line (sms_tool -D); without it
# sms_tool prints the echo and the data lines only, so success cannot be told from failure
at_query() {
	_aq_p="$1"; _aq_c="$2"; _aq_t="${3:-8}"
	[ -n "$_aq_p" ] && [ -c "$_aq_p" ] || return 1
	case "${_aq_p##*/}" in
		wwan*at*)
			command -v tty_no_at >/dev/null 2>&1 || . /usr/share/5gmodem/noatports.sh
			tty_no_at "$_aq_p" && return 1 ;;
	esac
	command -v sms_tool >/dev/null 2>&1 || return 1
	if command -v is_atcmd >/dev/null 2>&1 && ! is_atcmd "$_aq_c"; then
		logger -t 5gmodem "at_query: command rejected by validation"
		return 1
	fi
	[ -n "$AT_LOCK_FD" ] || . /usr/share/5gmodem/atlock.sh 2>/dev/null

	[ "$AT_REQUIRE_LOCK" != 1 ] || command -v at_lock >/dev/null 2>&1 || return 2
	_aq_mine=0
	if command -v at_lock >/dev/null 2>&1 \
	   && [ "$_AT_LOCK_HELD" != "${_aq_p##*/}" ]; then
		if at_lock "$_aq_p" "${4:-10}" 2>/dev/null; then
			_aq_mine=1
		else
			return 2
		fi
	fi

	if { [ -n "$AT_PORT_INSTANCE" ] && [ "$(ls -i "$_aq_p" 2>/dev/null)" != "$AT_PORT_INSTANCE" ]; } ||
	   { [ -n "$AT_TARGET_PATH" ] && [ "$(tty_usbpath "$_aq_p")" != "$AT_TARGET_PATH" ]; } ||
	   { [ -n "$AT_TARGET_DEVNUM" ] && [ "$(modem_generation "$AT_TARGET_PATH")" != "$AT_TARGET_DEVNUM" ]; }; then
		[ "$_aq_mine" != 1 ] || at_unlock
		echo "unknown port" >&2
		return 1
	fi
	_aq_o=$(mktemp /tmp/5gmodem/atq.XXXXXX 2>/dev/null) || _aq_o="/tmp/5gmodem/atq.$$.$(date +%s)"
	sleep_tick_init
	if [ "$_TICKS_PER_SEC" = 1 ]; then
		(
			# Ash saves temporary redirections on descriptors its forked shells can inherit.
			exec 7>&- 8>&- 9>&-
			( sms_tool ${AT_QUERY_RAW:+-D} -d "$_aq_p" at "$_aq_c" > "$_aq_o" 2>/dev/null </dev/null & _aq_x=$!
			  trap 'kill "$_aq_x" 2>/dev/null; exit' TERM; wait "$_aq_x"; echo d ) &
			_aq_child=$!
			( sleep "$_aq_t" </dev/null & _aq_x=$!; trap 'kill "$_aq_x" 2>/dev/null; exit' TERM
			  wait "$_aq_x"; kill "$_aq_child" 2>/dev/null; echo t ) &
			echo $! > "$_aq_o.s"
		) 2>/dev/null | ( exec 7>&- 8>&- 9>&-; read -r _aq_r )
		_aq_timer=$(cat "$_aq_o.s" 2>/dev/null)
		[ -z "$_aq_timer" ] || kill "$_aq_timer" 2>/dev/null
		rm -f "$_aq_o.s"
	else
		sms_tool ${AT_QUERY_RAW:+-D} -d "$_aq_p" at "$_aq_c" > "$_aq_o" 2>/dev/null </dev/null 7>&- 8>&- 9>&- &
		_aq_pid=$!
		( exec >/dev/null 2>&1 7>&- 8>&- 9>&-; sleep "$_aq_t" & _aq_s=$!
		  trap 'kill "$_aq_s" 2>/dev/null; exit' TERM; wait "$_aq_s"; kill "$_aq_pid" 2>/dev/null ) </dev/null & _aq_w=$!
		_aq_i=0; _aq_max=$(( (${_aq_t:-8} + 1) * _TICKS_PER_SEC ))
		while kill -0 "$_aq_pid" 2>/dev/null && [ "$_aq_i" -lt "$_aq_max" ]; do
			_aq_i=$((_aq_i + 1)); sleep "$_SLEEP_TICK" 7>&- 8>&- 9>&-
		done
		kill -0 "$_aq_pid" 2>/dev/null || wait "$_aq_pid" 2>/dev/null
		if kill -0 "$_aq_pid" 2>/dev/null; then
			command -v _at_recover >/dev/null 2>&1 && _at_recover "$_aq_p"
		fi
		kill "$_aq_w" 2>/dev/null; wait "$_aq_w" 2>/dev/null
	fi

	[ "$_aq_mine" = 1 ] && at_unlock 2>/dev/null
	tr -d '\r' 2>/dev/null < "$_aq_o"
	rm -f "$_aq_o"
	return 0
}

sms_cmd_key() {
	printf '%s|%s|%s' "$1" "$2" "$3" | md5sum | cut -c1-16
}

sms_card_id() {
	_sci=$(jsonfilter -e '@.iccid' < "/tmp/5gmodem/metrics_$(snap_key "$1").json" 2>/dev/null \
		| tr -cd '0-9')
	[ ${#_sci} -ge 10 ] || return 1
	printf '%s' "$_sci"
}

sms_cmd_done_file() {
	_scc=$(sms_card_id "$1" 2>/dev/null)
	[ -n "$_scc" ] && { echo "/etc/5gmodem/sms_cmd.sim$_scc"; return; }
	_scd=$(printf '%s' "$1" | sed 's/[^A-Za-z0-9]/_/g')
	[ -n "$_scd" ] && echo "/etc/5gmodem/sms_cmd.$_scd" || echo "/etc/5gmodem/sms_cmd"
}

sms_cmd_cool_file() {
	printf '%s.cool' "$(sms_cmd_done_file "$1")"
}

sms_cpms_state() {
	_cs_r=$(at_query "$1" "AT+CPMS?" 8) || return 1
	_cs_l=$(printf '%s' "$_cs_r" | sed -n 's/.*+CPMS:[[:space:]]*//p' | head -1)
	_cs_1=$(printf '%s' "$_cs_l" | awk -F, '{print $1}' | tr -d ' "')
	_cs_2=$(printf '%s' "$_cs_l" | awk -F, '{print $4}' | tr -d ' "')
	_cs_3=$(printf '%s' "$_cs_l" | awk -F, '{print $7}' | tr -d ' "')
	[ -n "$_cs_1" ] || return 1
	printf '%s|%s|%s\n' "$_cs_1" "$_cs_2" "$_cs_3"
}

# Limit selection only when an AT modem confirms SIM-only reception. Bind
# the cached answer to the live tty node, which may be replaced on replug.
sms_sim_only_storage() {
	local port="$1" action="${2:-}" path identity cache old reply
	is_devpath "$port" && [ -c "$port" ] || return 1
	case "$port" in
		/dev/wwan*at*) ;;
		/dev/cdc-wdm*|/dev/wwan*) return 1 ;;
	esac
	cache="/tmp/5gmodem/sms-cpms-${port##*/}"
	[ -f "$cache" ] || [ -n "$action" ] || return 1
	identity=$(stat -Lc '%t:%T:%i' "$port" 2>/dev/null) || return 1
	if [ -f "$cache" ] && read -r old < "$cache" && [ "$old" = "$identity" ]; then
		return 0
	fi
	path=$(tty_usbpath "$port") || path=""
	case "$action" in
	learn)
		# Only FM350 has a confirmed case of advertising ME but ignoring it
		# after a full CPMS write. Other models require an explicit capability reply.
		case "$(cat "/sys/bus/usb/devices/$path/idVendor" 2>/dev/null):$(cat "/sys/bus/usb/devices/$path/idProduct" 2>/dev/null)" in
			0e8d:7126|0e8d:7127) ;;
			*) return 1 ;;
		esac ;;
	probe)
		hl_web_port "$port" && return 1
		[ -z "$path" ] || ! mm_assembling "$path" || return 1
		command -v at_long_busy >/dev/null 2>&1 || . /usr/share/5gmodem/atlock.sh
		at_long_busy "$port" && return 1
		reply=$(at_query "$port" 'AT+CPMS=?' 4 2) || return 1
		printf '%s\n' "$reply" | awk '
			/^[[:space:]]*\+CPMS:/ {
				sub(/^[[:space:]]*\+CPMS:/, ""); gsub(/[[:space:]]/, "")
				if ($0 !~ /^\("[A-Z][A-Z]"(,"[A-Z][A-Z]")*\),\("[A-Z][A-Z]"(,"[A-Z][A-Z]")*\),\("SM"\)$/) next
				split($0, groups, /\),\(/)
				if (groups[1] ~ /"SM"/) supported = 1
			}
			END { exit !supported }' || return 1 ;;
	*) return 1 ;;
	esac
	( umask 077; mkdir -p /tmp/5gmodem && printf '%s\n' "$identity" > "$cache.$$" && mv -f "$cache.$$" "$cache" ) 2>/dev/null
}

sms_apply_cpms() {
	hl_web_port "$1" && return 1
	_cp_p="$1"; _cp_s="$2"
	[ -n "$_cp_p" ] && [ -c "$_cp_p" ] || return 1
	case "$_cp_s" in ''|*[!A-Za-z]*) return 1 ;; esac
	_cp_up=$(tty_usbpath "$_cp_p")
	if [ -n "$_cp_up" ] && mm_assembling "$_cp_up"; then
		_cp_w="/tmp/5gmodem/cpmswait_$(printf '%s' "$_cp_up" | tr -c 'A-Za-z0-9' '_')"
		if [ ! -f "$_cp_w" ]; then
			: > "$_cp_w" 2>/dev/null
			logger -t 5gmodem "sms: storage $_cp_s postponed - ModemManager has not assembled modem $_cp_up yet"
		fi
		return 1
	fi
	rm -f "/tmp/5gmodem/cpmswait_$(printf '%s' "$_cp_up" | tr -c 'A-Za-z0-9' '_')" 2>/dev/null

	_cp_o=$(at_query "$_cp_p" "AT+CPMS=\"$_cp_s\",\"$_cp_s\",\"$_cp_s\"" 8)
	case "$_cp_o" in
		*ERROR*)
			at_query "$_cp_p" "AT+CPMS=\"$_cp_s\"" 8 >/dev/null ;;
	esac

	_cp_st=$(sms_cpms_state "$_cp_p") || return 1
	_cp_m1=${_cp_st%%|*}; _cp_m3=${_cp_st##*|}
	if [ "$_cp_s:$_cp_m3" = ME:SM ]; then
		case "$_cp_o" in *+CPMS:*) sms_sim_only_storage "$_cp_p" learn ;; esac
	fi
	if [ "$_cp_m1" != "$_cp_s" ]; then
		logger -t 5gmodem "sms: modem rejected storage $_cp_s (still $_cp_st)"
		return 1
	fi
	if [ "$_cp_m3" != "$_cp_s" ]; then
		logger -t 5gmodem \
			"sms: reading switched to $_cp_s, but the modem stores incoming in $_cp_m3"
	else
		logger -t 5gmodem "sms: storage $_cp_s applied to the modem (read and receive)"
	fi
	printf '%s|%s\n' "$_cp_m1" "$_cp_m3"
}

sms_storage_capacity() {
	local out pid ticks=0 limit
	out=$(mktemp /tmp/5gmodem/bounded.XXXXXX) || return 1
	sleep_tick_init
	limit=$((8 * _TICKS_PER_SEC))
	(
		# The caller may own the AT lock. A stalled serial child must not keep it.
		exec 1000>&- 5>&- 6>&- 7>&- 8>&- 9>&-
		exec sms_tool -d "$1" -s "$2" status
	) > "$out" 2>/dev/null </dev/null &
	pid=$!
	while kill -0 "$pid" 2>/dev/null && [ "$ticks" -lt "$limit" ]; do
		( exec 1000>&- 5>&- 6>&- 7>&- 8>&- 9>&-; sleep "$_SLEEP_TICK" )
		ticks=$((ticks + 1))
	done
	if kill -0 "$pid" 2>/dev/null; then
		kill -9 "$pid" 2>/dev/null
		rm -f "$out"
		logger -t 5gmodem "sms: $2 storage status timed out on $1"
		return 124
	fi
	wait "$pid" 2>/dev/null || :
	sed -n 's/.*total:[ ]*\([0-9]\{1,\}\).*/\1/p' "$out" | head -1
	rm -f "$out"
}

set_sms_storage() {
	_ss_at="$1"
	[ -n "$_ss_at" ] && [ -e "$_ss_at" ] || return 0
	hl_web_port "$_ss_at" && return 0
	command -v sms_tool >/dev/null 2>&1 || return 0
	uci -q get 5gmodem.sms >/dev/null 2>&1 || return 0

	_ss_stg=$(uci -q get 5gmodem.sms.storage)
	_ss_alt=""

	if sms_sim_only_storage "$_ss_at" probe; then
		# The configured preference is shared by other modems.
		[ "$(sms_apply_cpms "$_ss_at" SM)" = 'SM|SM' ]
		return $?
	elif [ "$(uci -q get 5gmodem.sms.storage_touched)" != 1 ]; then
		_ss_me=$(sms_storage_capacity "$_ss_at" ME) || return $?
		_ss_sm=$(sms_storage_capacity "$_ss_at" SM) || return $?
		_ss_try=0
		while [ -n "$_ss_stg" ] && [ "$_ss_try" -lt 2 ] && { [ -z "$_ss_me" ] || [ -z "$_ss_sm" ]; } && [ -n "$_ss_me$_ss_sm" ]; do
			_ss_try=$((_ss_try + 1))
			sleep 3
			[ -n "$_ss_me" ] || _ss_me=$(sms_storage_capacity "$_ss_at" ME) || return $?
			[ -n "$_ss_sm" ] || _ss_sm=$(sms_storage_capacity "$_ss_at" SM) || return $?
		done
		_ss_vp=$(uci -q get "5gmodem.m_$(uci -q get 5gmodem.@5gmodem[0].active_modem | sed 's/[^A-Za-z0-9]/_/g').vidpid")
		[ "$_ss_vp" = "19d2:1485" ] || case "$_ss_stg" in
			ME) [ -z "$_ss_me" ] && [ -n "$_ss_sm" ] && _ss_alt=SM ;;
			SM) [ -z "$_ss_sm" ] && [ -n "$_ss_me" ] && _ss_alt=ME ;;
		esac
		if   [ "$_ss_vp" = "19d2:1485" ]; then _ss_new=MT
		elif [ -n "$_ss_alt" ]; then _ss_new="$_ss_stg"
		elif [ "${_ss_me:-0}" -gt "${_ss_sm:-0}" ] 2>/dev/null; then _ss_new=ME
		elif [ "${_ss_sm:-0}" -gt "${_ss_me:-0}" ] 2>/dev/null; then _ss_new=SM
		elif [ -n "$_ss_me" ]; then _ss_new=ME
		elif [ -n "$_ss_sm" ]; then _ss_new=SM
		else _ss_new=""
		fi
		if [ -n "$_ss_new" ] && [ "$_ss_new" != "$_ss_stg" ]; then
			uci -q set "5gmodem.sms.storage=$_ss_new"
			uci -q commit 5gmodem
			logger -t 5gmodem \
				"sms: storage auto-selected: $_ss_new (ME=${_ss_me:-?}, SM=${_ss_sm:-?})"
			_ss_stg="$_ss_new"
		fi
	fi

	[ -n "$_ss_stg" ] || return 0
	if ! _ss_st=$(sms_apply_cpms "$_ss_at" "$_ss_stg"); then
		[ -n "$_ss_alt" ] || return 1
		_ss_st=$(sms_apply_cpms "$_ss_at" "$_ss_alt") || return 1
		uci -q set "5gmodem.sms.storage=$_ss_alt"
		uci -q commit 5gmodem
		logger -t 5gmodem \
			"sms: storage auto-selected: $_ss_alt ($_ss_stg did not answer and was rejected by the modem)"
		_ss_stg="$_ss_alt"
	fi
	_ss_m3=${_ss_st##*|}
	if [ -n "$_ss_m3" ] && [ "$_ss_m3" != "$_ss_stg" ]; then
		if [ "$_ss_m3" = SM ] && sms_sim_only_storage "$_ss_at"; then
			[ "$(sms_apply_cpms "$_ss_at" SM)" = 'SM|SM' ]
			return $?
		fi
		uci -q set "5gmodem.sms.storage=$_ss_m3"
		uci -q commit 5gmodem
		logger -t 5gmodem \
			"sms: storage corrected to $_ss_m3: the modem cannot receive into $_ss_stg"
		sms_apply_cpms "$_ss_at" "$_ss_m3" >/dev/null 2>&1
	fi
	return 0
}

# curl config line: value in double quotes with \ and " escaped (for "curl -K -": keeps secrets out of argv)
curl_kq() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }

# The local HTTP proxy port of clash/mihomo: the mixed-port or port written in its config.yaml,
# else what the running core reports. Only when the core has no HTTP port at all and does not
# accept LAN clients (allow-lan false) a mixed port is opened through its API until it restarts.
net_proxy_port() {
	_np_p=$(sed -n 's/^ *\(mixed-port\|port\) *: *\([0-9]*\).*/\2/p' \
		/opt/clash/config.yaml /etc/clash/config.yaml 2>/dev/null | head -1)
	case "$_np_p" in ''|0) ;; *) printf '%s' "$_np_p"; return 0 ;; esac
	command -v curl >/dev/null 2>&1 || return 1
	_np_t=3
	[ "$1" != check ] || _np_t=$(_nf_remaining 2) || return 1
	_np_s=$(sed -n "s/^ *secret *: *[\"']*\([^\"' ]*\).*/\1/p" \
		/opt/clash/config.yaml /etc/clash/config.yaml 2>/dev/null | head -1)
	_np_capi() {
		if [ -n "$_np_s" ]; then
			printf 'header = "Authorization: Bearer %s"\n' "$(curl_kq "$_np_s")" | curl -s -m "$_np_t" -K - "$@" 2>/dev/null
		else
			curl -s -m "$_np_t" "$@" 2>/dev/null
		fi
	}
	_np_j=$(_np_capi "http://127.0.0.1:9090/configs")
	for _np_k in mixed-port port; do
		_np_r=$(printf '%s' "$_np_j" | jsonfilter -e "@[\"$_np_k\"]" 2>/dev/null)
		case "$_np_r" in ''|0|*[!0-9]*) ;; *) printf '%s' "$_np_r"; return 0 ;; esac
	done
	# no HTTP port anywhere; the API answered at all?
	[ -n "$(printf '%s' "$_np_j" | jsonfilter -e '@["mixed-port"]' 2>/dev/null)" ] || return 1
	# never open a port the LAN could use as an open proxy
	[ "$(printf '%s' "$_np_j" | jsonfilter -e '@["allow-lan"]' 2>/dev/null)" = false ] || return 1
	[ "$1" != check ] || _np_t=$(_nf_remaining 2) || return 1
	_np_capi -X PATCH "http://127.0.0.1:9090/configs" -d '{"mixed-port":7895}' -o /dev/null || return 1
	logger -t 5gmodem "net: direct path is blocked and clash has no HTTP port in its config - opened mixed-port 7895 (allow-lan is off: 127.0.0.1 only, until clash restarts)"
	printf '7895'
}

# Ways around a blocked direct path, best first, one curl option set per line:
# clash's mixed port, then every port a running proxy core listens on locally
# (sing-box, xray, ss-local...), then VPN and tun interfaces that are up.
# Nothing is configured: net_fetch probes each one and takes the first that works.
net_alt_paths() {
	_ap_cp=$(net_proxy_port "$1" 2>/dev/null) && [ -n "$_ap_cp" ] && echo "-x http://127.0.0.1:$_ap_cp"
	_ap_ino=""
	for _ap_d in /proc/[0-9]*; do
		{ read -r _ap_c < "$_ap_d/comm"; } 2>/dev/null || continue
		case "$_ap_c" in
			mihomo|*clash*|sing-box|xray|v2ray|ss-local|sslocal|hysteria*|tuic*|naive|trojan*|juicity*) ;;
			*) continue ;;
		esac
		_ap_ino="$_ap_ino $(ls -l "$_ap_d/fd" 2>/dev/null | sed -n 's/.*socket:\[\([0-9]*\)\].*/\1/p' | xargs)"
	done
	case "$_ap_ino" in *[0-9]*) ;; *) _ap_ino=0 ;; esac
	for _ap_h in $(awk -v ino="$_ap_ino" '
		BEGIN { n = split(ino, a, " "); for (i = 1; i <= n; i++) w[a[i]] = 1 }
		$4 == "0A" && ($10 in w) {
			split($2, l, ":")
			if (l[1] ~ /^(0100007F|0+|0+10+)$/ && !seen[l[2]]++) print l[2]
		}' /proc/net/tcp /proc/net/tcp6 2>/dev/null); do
		_ap_p=$(printf '%d' "0x$_ap_h")
		[ "$_ap_p" = "$_ap_cp" ] && continue
		echo "-x socks5h://127.0.0.1:$_ap_p"
		echo "-x http://127.0.0.1:$_ap_p"
	done
	# the default-route device is the direct path that already failed
	_ap_def=" $(ip -4 route show default 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | xargs) "
	for _ap_n in /sys/class/net/*; do
		case "$_ap_def" in *" ${_ap_n##*/} "*) continue ;; esac
		# 65534 (ARPHRD_NONE) covers wireguard, amneziawg and tun; bit 1 of flags is IFF_UP
		[ "$(cat "$_ap_n/type" 2>/dev/null)" = 65534 ] || continue
		[ $(( $(cat "$_ap_n/flags" 2>/dev/null || echo 0) & 1 )) -ne 0 ] || continue
		echo "--interface ${_ap_n##*/}"
	done
}

# wget (uclient-fetch) with a hard limit: its --timeout covers reads only, and a connection that
# never opens (a whitelist link that drops packets) kept it, and the caller, waiting for good.
_nf_wget() {
	_nw_t="$1"; shift
	wget "$@" &
	_nw_p=$!
	(
		if [ -z "$_nf_watch" ]; then
			sleep "$_nw_t"
		else
			# uclient-fetch's read timeout does not bound a connection that never opens.
			_nw_elapsed=0; _nw_idle=0; _nw_last=0
			while [ "$_nw_elapsed" -lt "$_nw_t" ] && [ "$_nw_idle" -lt 12 ]; do
				sleep 2
				kill -0 "$_nw_p" || exit 0
				_nw_elapsed=$((_nw_elapsed + 2))
				_nw_size=$(wc -c 2>/dev/null < "$_nf_watch") || _nw_size=0
				if [ "$_nw_size" -gt "$_nw_last" ]; then
					_nw_idle=0
				else
					_nw_idle=$((_nw_idle + 2))
				fi
				_nw_last=$_nw_size
			done
		fi
		kill "$_nw_p"
	) >/dev/null 2>&1 </dev/null &
	_nw_k=$!
	wait "$_nw_p"; _nw_rc=$?
	kill "$_nw_k" 2>/dev/null
	return $_nw_rc
}

_nf_remaining() {
	local limit="$1" now left
	if [ -n "$_nf_deadline" ]; then
		read -r now _ </proc/uptime || return 1
		left=$((_nf_deadline - ${now%%.*}))
		[ "$left" -gt 0 ] || return 1
		[ "$left" -ge "$limit" ] || limit="$left"
	fi
	printf '%s' "$limit"
}

net_fetch() {
	# $4: one optional request header, e.g. "Accept: application/octet-stream"
	# $5=check shares the time limit across routes for synchronous LuCI requests.
	# $5=download bounds idle package transfers without shortening active ones.
	_nf_t="$1"; _nf_u="$2"; _nf_o="$3"; _nf_h="$4"
	# Optional diagnostics for metadata requests only. Never mix errors into the response.
	local _nf_err="${6:-/dev/null}" _nf_stdout=-qO-
	[ -z "$6" ] || _nf_stdout=-O-
	local _nf_deadline="" _nf_watch="" _nf_download_opts="" _nf_now _nf_limit _nf_wait _nf_m
	_nf_limit="$_nf_t"; _nf_wait=$((_nf_t + 20))
	if [ "$5" = check ]; then
		read -r _nf_now _ </proc/uptime || return 1
		_nf_deadline=$((${_nf_now%%.*} + _nf_t))
		_nf_limit=3
		[ "$_nf_t" -gt 5 ] || _nf_limit=1
		_nf_wait="$_nf_limit"
	fi
	if [ "$5" = download ] && [ -n "$_nf_o" ]; then
		_nf_download_opts="--speed-limit 1 --speed-time 10"
		_nf_watch=$_nf_o
		_nf_wait=$_nf_t
	fi
	# a device the owner picked for downloads (GitHub blocked on the default uplink) goes first;
	# binding to a device needs curl, wget cannot do it
	_nf_d=$(uci -q get 5gmodem.@5gmodem[0].fetch_dev)
	case "$_nf_d" in *[!A-Za-z0-9._@-]*) _nf_d="" ;; esac
	if [ -n "$_nf_d" ] && [ -d "/sys/class/net/$_nf_d" ] && command -v curl >/dev/null 2>&1; then
		_nf_m=$(_nf_remaining "$_nf_limit") || return 1
		if [ -n "$_nf_o" ]; then
			curl -fsSL --connect-timeout 8 $_nf_download_opts -m "$_nf_m" --interface "$_nf_d" ${_nf_h:+-H} ${_nf_h:+"$_nf_h"} -o "$_nf_o" "$_nf_u" 2>/dev/null && [ -s "$_nf_o" ] && return 0
			rm -f "$_nf_o" 2>/dev/null
		else
			if _nf_b=$(curl -fsSL --connect-timeout 8 -m "$_nf_m" --interface "$_nf_d" ${_nf_h:+-H} ${_nf_h:+"$_nf_h"} "$_nf_u" 2>>"$_nf_err") && [ -n "$_nf_b" ]; then
				printf '%s' "$_nf_b"; return 0
			fi
		fi
		logger -t 5gmodem "net: fetch through $_nf_d failed - trying the default route"
	fi
	# A transparent VPN may need more than the short wget probe. Retry
	# unbound even after an explicit interface failed. Keep the deadline.
	if [ "$5" = check ] && [ -z "$_nf_o" ] && [ -z "$_nf_h" ] && [ "$_nf_t" -ge 5 ] &&
	   { [ "$_nf_u" = "$FEED/latest.json" ] || [ "$_nf_u" = "$API" ]; }; then
		_nf_m=$(_nf_remaining 8) || return 1
		# Reserve time for the configured proxy after a slow direct attempt.
		[ "$_nf_m" -le 2 ] || _nf_m=$((_nf_m - 2))
		if command -v curl >/dev/null 2>&1; then
			if _nf_b=$(curl -fsSL --connect-timeout 3 -m "$_nf_m" "$_nf_u" 2>>"$_nf_err") && [ -n "$_nf_b" ]; then
				printf '%s' "$_nf_b"; return 0
			fi
			_nf_wait=1; _nf_limit=1
		else
			_nf_wait=$_nf_m; _nf_limit=$_nf_m
		fi
	fi
	_nf_wait=$(_nf_remaining "$_nf_wait") || return 1
	if [ -n "$_nf_o" ]; then
		if [ -n "$_nf_download_opts" ] && command -v curl >/dev/null 2>&1; then
			curl -fsSL --connect-timeout 8 $_nf_download_opts -m "$_nf_t" ${_nf_h:+-H} ${_nf_h:+"$_nf_h"} -o "$_nf_o" "$_nf_u" 2>/dev/null && [ -s "$_nf_o" ] && return 0
		else
			_nf_wget "$_nf_wait" -qO "$_nf_o" ${_nf_h:+"--header=$_nf_h"} --timeout="$_nf_limit" "$_nf_u" 2>/dev/null && [ -s "$_nf_o" ] && return 0
		fi
		rm -f "$_nf_o" 2>/dev/null
	else
		if _nf_b=$(_nf_wget "$_nf_wait" "$_nf_stdout" ${_nf_h:+"--header=$_nf_h"} --timeout="$_nf_limit" "$_nf_u" 2>>"$_nf_err") && [ -n "$_nf_b" ]; then
			printf '%s' "$_nf_b"; return 0
		fi
	fi
	if ! command -v curl >/dev/null 2>&1; then
		_nf_p=$(net_proxy_port "$5") && [ -n "$_nf_p" ] || return 1
		if [ -n "$_nf_watch" ]; then
			_nf_wait=$((_nf_t))
		else
			_nf_wait=$((_nf_t + 20))
		fi
		_nf_wait=$(_nf_remaining "$_nf_wait") || return 1
		_nf_m=$(_nf_remaining "$_nf_t") || return 1
		logger -t 5gmodem "net: direct fetch failed - retrying via local proxy 127.0.0.1:$_nf_p"
		if [ -n "$_nf_o" ]; then
			( export http_proxy="http://127.0.0.1:$_nf_p" https_proxy="http://127.0.0.1:$_nf_p"
			  _nf_wget "$_nf_wait" -qO "$_nf_o" ${_nf_h:+"--header=$_nf_h"} --timeout="$_nf_m" "$_nf_u" 2>/dev/null ) && [ -s "$_nf_o" ] && return 0
			rm -f "$_nf_o" 2>/dev/null; return 1
		fi
		if _nf_b=$(export http_proxy="http://127.0.0.1:$_nf_p" https_proxy="http://127.0.0.1:$_nf_p"
			  _nf_wget "$_nf_wait" "$_nf_stdout" ${_nf_h:+"--header=$_nf_h"} --timeout="$_nf_m" "$_nf_u" 2>>"$_nf_err") && [ -n "$_nf_b" ]; then
			printf '%s' "$_nf_b"; return 0
		fi
		return 1
	fi
	net_alt_paths "$5" | {
		while read -r _nf_a; do
			# a one-byte probe, so a dead path costs seconds and not the whole timeout
			if [ "$5" != check ]; then
				curl -fsSL --connect-timeout 4 -m 8 -r 0-0 -o /dev/null $_nf_a ${_nf_h:+-H} ${_nf_h:+"$_nf_h"} "$_nf_u" 2>/dev/null || continue
			fi
			_nf_m=$(_nf_remaining "$_nf_t") || exit 1
			logger -t 5gmodem "net: direct fetch failed - using $_nf_a"
			if [ -n "$_nf_o" ]; then
				curl -fsSL --connect-timeout 8 $_nf_download_opts -m "$_nf_m" $_nf_a ${_nf_h:+-H} ${_nf_h:+"$_nf_h"} -o "$_nf_o" "$_nf_u" 2>/dev/null && [ -s "$_nf_o" ] && exit 0
				rm -f "$_nf_o" 2>/dev/null
			else
				if _nf_b=$(curl -fsSL -m "$_nf_m" $_nf_a ${_nf_h:+-H} ${_nf_h:+"$_nf_h"} "$_nf_u" 2>>"$_nf_err") && [ -n "$_nf_b" ]; then
					printf '%s' "$_nf_b"; exit 0
				fi
			fi
		done
		exit 1
	}
}

is_p2p_dev() {
	[ -n "$1" ] || return 1
	read -r _p2p 2>/dev/null < "/sys/class/net/$1/flags" || return 1
	case "$_p2p" in 0x*) ;; *) return 1 ;; esac
	[ $(( _p2p & 16 )) -ne 0 ]
}

svc_running() {
	[ -n "$1" ] && [ -x "/etc/init.d/$1" ] || return 1
	ubus -S call service list "{\"name\":\"$1\"}" 2>/dev/null | grep -q '"running": *true' && return 0
	if grep -qE "^status\(\)|^status_service\(\)" "/etc/init.d/$1" 2>/dev/null; then
		/etc/init.d/"$1" status >/dev/null 2>&1
		return $?
	fi
	grep -qE "^[[:space:]]*USE_PROCD=" "/etc/init.d/$1" 2>/dev/null && return 1
	for _sr in /etc/rc.d/S??"$1"; do
		[ -e "$_sr" ] && return 0
	done
	return 1
}

uplink_is_hidden() {
	[ -n "$1" ] || return 1
	case " $2 " in *" $1 "*) return 0 ;; *) return 1 ;; esac
}

# A manual uplink is armed only by an explicit selection in Internet priorities.
uplink_manual_blocked() {
	[ "$1" != "$2" ] || return 1
	case " $3 " in *" $1 "*) return 0 ;; *) return 1 ;; esac
}

uplink_drop_main_defaults() {
	local family count
	for family in -4 -6; do
		count=0
		while [ "$count" -lt 16 ] && ip "$family" route del default dev "$1" table main 2>/dev/null; do
			count=$((count + 1))
		done
	done
}

route_add_default() {
	_rad_f="$1"; _rad_d="$2"; _rad_m="$3"; _rad_gw="$4"; _rad_t="$5"
	RAD_METRIC=""
	[ "$_rad_f" = "-4" ] && [ -n "$_rad_gw" ] && \
		ip -4 route add "$_rad_gw" dev "$_rad_d" $_rad_t 2>/dev/null
	_rad_i=0
	while [ "$_rad_i" -lt 9 ]; do
		_rad_mx=$((_rad_m + _rad_i))
		if [ -n "$_rad_gw" ]; then
			_rad_e=$(ip "$_rad_f" route add default via "$_rad_gw" dev "$_rad_d" \
				metric "$_rad_mx" $_rad_t 2>&1) && { RAD_METRIC=$_rad_mx; return 0; }
		else
			_rad_e=$(ip "$_rad_f" route add default dev "$_rad_d" \
				metric "$_rad_mx" scope link $_rad_t 2>&1) && { RAD_METRIC=$_rad_mx; return 0; }
		fi
		case "$_rad_e" in *"File exists"*) ;; *) break ;; esac
		_rad_x=$(ip "$_rad_f" route show default $_rad_t 2>/dev/null \
			| grep -v '^default from ' \
			| awk -v d="$_rad_d" 'index($0 " ", " dev " d " ")' \
			| grep -E " metric $_rad_mx( |$)")
		if [ -n "$_rad_gw" ]; then
			printf '%s\n' "$_rad_x" | grep -Fq " via $_rad_gw " && { RAD_METRIC=$_rad_mx; return 0; }
		else
			printf '%s\n' "$_rad_x" | grep -q '^default ' \
				&& ! printf '%s\n' "$_rad_x" | grep -q ' via ' && { RAD_METRIC=$_rad_mx; return 0; }
		fi
		_rad_i=$((_rad_i + 1))
		logger -t 5gmodem "route: metric $((_rad_m + _rad_i - 1)) is taken by another device, trying $((_rad_m + _rad_i)) for $_rad_d"
	done
	logger -t 5gmodem "route: cannot add default ${_rad_gw:+via $_rad_gw }dev $_rad_d metric $_rad_m: $_rad_e"
	return 1
}

# netifd can put the default on a dynamic DHCP child of a modem.
# Keep the route ownership check on the child, but apply the parent's
# UCI policy. A separately configured network ending in _4/_6 is its own.
uplink_policy_net() {
	case "$1" in
		*_4|*_6)
			if ! ucinet_has "$1" && ucinet_has "${1%_*}"; then
				printf '%s' "${1%_*}"
				return
			fi ;;
	esac
	printf '%s' "$1"
}

# Both the watchdog and the priority editor need one entry per policy.
uplink_nets() {
	local zone members="" nets="" n
	zone=$(uci show firewall 2>/dev/null | sed -n "s/^firewall\\.\\([^.]*\\)\\.name='wan'\$/\\1/p" | head -1)
	[ -z "$zone" ] || members=$(uci -q get "firewall.$zone.network")
	for n in $members $(extra_uplink_nets "$members" "$1"); do
		case "$n" in *_4|*_6) n=$(uplink_policy_net "$n") ;; esac
		case " $nets " in *" $n "*) continue ;; esac
		nets="${nets:+$nets }$n"
	done
	printf '%s\n' "$nets"
}

extra_uplink_nets() {
	_eu_wan=" $1 "
	_eu_dump="$2"
	[ -n "$_eu_dump" ] || _eu_dump=$(ubus call network.interface dump 2>/dev/null)
	[ -n "$_eu_dump" ] || return 0
	ip -4 route show default 2>/dev/null \
		| sed -n 's/.* dev \([^ ]*\).*/\1/p' | sort -u | while read -r _eu_dev; do
		case "$_eu_dev" in
			tun*|tap*|wg*|zt*|vti*|xfrm*|gre*|tailscale*) continue ;;
		esac
		_eu_ifs=$(printf '%s' "$_eu_dump" \
			| jsonfilter -e "@.interface[@.l3_device=\"$_eu_dev\"].interface" 2>/dev/null)
		_eu_owner=""
		for _eu_if in $_eu_ifs; do
			case "$_eu_if" in loopback|*[!A-Za-z0-9._-]*) continue ;; esac
			# A management bridge and an uplink can share one kernel device.
			# Only netifd knows which logical network owns the default.
			if [ "$_eu_ifs" != "$_eu_if" ] || [ "$_eu_if" = lan ] || [ -d "/sys/class/net/$_eu_dev/bridge" ]; then
				printf '%s' "$_eu_dump" | jsonfilter -e \
					"@.interface[@.interface=\"$_eu_if\"].route[@.mask=0].target" 2>/dev/null \
					| grep -qx '0\.0\.0\.0' || continue
			fi
			case "$_eu_if" in *_4|*_6) _eu_if=$(uplink_policy_net "$_eu_if") ;; esac
			case "$_eu_wan" in *" $_eu_if "*) _eu_owner=""; break ;; esac
			case "$(ucinet_get "$_eu_if" defaultroute)" in 0|off|false|no) continue ;; esac
			[ -n "$_eu_owner" ] || _eu_owner="$_eu_if"
		done
		[ -z "$_eu_owner" ] || printf '%s\n' "$_eu_owner"
	done
}

# Standby of the device: an external power manager keeps this flag while it holds the uplinks down on purpose.
# The watchdog and the network jobs of sessionwatch pause; SMS keeps working. Contract: docs/subsystems/health-and-recovery.md#standby
standby_active() { [ -e /tmp/5gmodem/standby ]; }

cmd_allowed() {
	[ -x /usr/libexec/5gmodem/cmd-policy ] || return 0
	/usr/libexec/5gmodem/cmd-policy "$1" >/dev/null 2>&1 && return 0
	logger -t 5gmodem "command refused by policy: $(printf '%s' "$1" | head -c 120)"
	return 1
}

hl_brovi() {
	case "$(uci -q get "5gmodem.$1.model")" in
		*E33[0-9][0-9]*-325*|*E33[0-9][0-9]s-325*) return 0 ;;
	esac
	return 1
}

hl_web_metrics() {
	usb_web_profile "$(uci -q get "5gmodem.$1.vidpid")" && [ "$USB_WEB_MODE" = hybrid ] && return 0
	hl_brovi "$1"
}

# Match the firmware from this modem's snapshot. A failed HTTP probe must
# never permanently switch SMS transport for a USB slot.
hl_web_sms_disabled() {
	local vid port path snap fw
	vid=$(uci -q get "5gmodem.$1.vidpid")
	port=$(uci -q get "5gmodem.$1.at_port")
	[ -c "$port" ] || return 1
	path=$(uci -q get "5gmodem.$1.path")
	[ -n "$path" ] && [ "$(tty_usbpath "$port" 2>/dev/null)" = "$path" ] || return 1
	snap="/tmp/5gmodem/metrics_$(snap_key "$path").json"
	[ -s "$snap" ] || return 1
	fw=$(jsonfilter -i "$snap" -e '@.firmware' 2>/dev/null)
	[ -n "$fw" ] && [ "$(profile_resolve "usb/${vid%:*}${vid#*:}" "" "$fw" "" "" "" "" cnmi)" = store ] || return 1
	HL_SMS_AT="$port"
}

hl_sms_web() {
	HL_SMS_AT=""
	[ "$(uci -q get "5gmodem.$1.kind")" = hilink ] || return 1
	case "$(uci -q get "5gmodem.$1.vidpid")" in 12d1:*) return 0 ;; esac
	hl_web_sms_disabled "$1" && return 1
	case "$2" in hilink|[0-9]*.[0-9]*.[0-9]*.[0-9]*) return 0 ;; esac
	hl_web_metrics "$1" && return 0
	local port
	port=$(uci -q get "5gmodem.$1.at_port")
	! { [ -n "$port" ] && [ -c "$port" ]; }
}

hl_web_port() {
	[ -n "$1" ] || return 1
	for _hwp_s in $(uci -q show 5gmodem 2>/dev/null | grep -F ".at_port='$1'" | cut -d. -f2); do
		hl_sms_web "$_hwp_s" "$1" && return 0
	done
	return 1
}

_b64() {
	if command -v base64 >/dev/null 2>&1; then printf '%s' "$1" | base64 | tr -d '\n'; return; fi
	if command -v openssl >/dev/null 2>&1; then printf '%s' "$1" | openssl base64 | tr -d '\n'; return; fi
	printf '%s' "$1" | hexdump -v -e '/1 "%u\n"' | awk '
		BEGIN { t = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/" }
		{ b[n++] = $1 }
		END {
			for (i = 0; i < n; i += 3) {
				x = b[i] * 65536 + (i + 1 < n ? b[i + 1] : 0) * 256 + (i + 2 < n ? b[i + 2] : 0)
				o = o substr(t, int(x / 262144) % 64 + 1, 1) substr(t, int(x / 4096) % 64 + 1, 1)
				o = o (i + 1 < n ? substr(t, int(x / 64) % 64 + 1, 1) : "=") (i + 2 < n ? substr(t, x % 64 + 1, 1) : "=")
			}
			printf "%s", o
		}'
}

xmm_data_tty() {
	[ "$(cat "/sys/bus/usb/devices/$1/idVendor" 2>/dev/null):$(cat "/sys/bus/usb/devices/$1/idProduct" 2>/dev/null)" = 8087:095a ] || return 1
	for _xd_i in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
		for _xd_t in /sys/bus/usb/devices/$1:1.$_xd_i/tty/ttyACM*; do
			[ -e "$_xd_t" ] && { echo "/dev/${_xd_t##*/}"; return 0; }
		done
	done
	return 1
}

xmm_other_at() {
	for _xo_t in /sys/bus/usb/devices/$1:*/tty/ttyACM* /sys/bus/usb/devices/$1:*/ttyUSB* \
	             /sys/bus/usb/devices/$1:*/tty/ttyUSB*; do
		[ -e "$_xo_t" ] || continue
		[ "/dev/${_xo_t##*/}" = "$2" ] && continue
		/usr/share/5gmodem/atprobe.sh "/dev/${_xo_t##*/}" model >/dev/null 2>&1 || continue
		echo "/dev/${_xo_t##*/}"; return 0
	done
	return 1
}

# uplink_notify lives in uplink.sh so the iface hotplug can load it alone
if [ -f /usr/share/5gmodem/uplink.sh ]; then . /usr/share/5gmodem/uplink.sh; fi
