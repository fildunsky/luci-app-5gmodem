#!/bin/sh
# Read current descriptors only. No probing ports, changing configurations,
# loading modules, running a package manager or using USB strings as commands.
driver_pm() {
	if command -v apk >/dev/null 2>&1; then
		if ! command -v opkg >/dev/null 2>&1 || [ -f /lib/apk/db/installed ] || [ ! -f /usr/lib/opkg/status ]; then
			echo apk
			return
		fi
	fi
	if command -v opkg >/dev/null 2>&1; then echo opkg; fi
}

driver_install() {
	[ -n "$2" ] || return 0
	case "$1" in
		apk)  printf 'apk update && apk add %s\n' "$2" ;;
		opkg) printf 'opkg update && opkg install %s\n' "$2" ;;
	esac
}

# Bus driver, sysfs module and .ko filenames can differ (option1, cdc-acm).
# Ignore files left behind by a different kernel after a firmware upgrade.
driver_present() {
	local module="$1" driver="${2:-$1}"
	[ -d "/sys/module/$module" ] || [ -d "/sys/bus/usb/drivers/$module" ] ||
	[ -d "/sys/bus/usb/drivers/$driver" ] || [ -d "/sys/bus/usb-serial/drivers/$driver" ] ||
	[ -d "/sys/bus/pci/drivers/$driver" ] || [ -d "/sys/bus/mhi/drivers/$driver" ] || {
		if [ -z "$drv_index" ]; then
			local dir="/lib/modules/$(uname -r)"
			drv_index=" $( { find "$dir" -name '*.ko*' 2>/dev/null; cat "$dir/modules.builtin" 2>/dev/null; } |
				sed 's|.*/||; s/\.ko.*//; y/-/_/' | tr '\n' ' ')"
		fi
		case "$drv_index" in *" $module "*) return 0 ;; esac
		return 1
	}
}

_driver_need() {
	case " $seen " in *" $1 "*) return ;; esac
	seen="$seen $1"
	if driver_present "$1" "${3-}"; then
		unbound="${unbound:+$unbound }$1"
	else
		missing="${missing:+$missing }$1"
		packages="${packages:+$packages }kmod-$2"
	fi
}

# Vendor-specific interfaces cannot be identified by endpoint count alone.
# Match the active configuration and interface, never a modem name or tty index.
_driver_vendor() {
	local fields data serial cfg
	fields=$(profile_resolve "usb/$vid$pid" 2>/dev/null)
	data=$(profile_field "$fields" data)
	serial=$(profile_field "$fields" driver)
	read -r cfg 2>/dev/null < "$node/bConfigurationValue"
	if [ -n "$cfg" ] && [ "$cfg" = "$(profile_field "$fields" PROFILE_QMI_AT_CONFIG)" ]; then
		data=$(profile_field "$fields" PROFILE_USB_QMI_IFACE)
		serial=$(profile_field "$fields" PROFILE_USB_SERIAL)
	fi
	# qmi_wwan fixed interfaces and class matches, excluding diagnostic/ADB ports.
	case "$vid:$pid" in
		2c7c:*) serial=option1
			case "$pid" in
				0121|0191|0195|0296|030e) data=4 ;;
				0122|0125|0306|0512|0620|0800|0801) data=$qmi_ff ;;
			esac ;;
		1bc7:*) serial=option1
			case "$pid" in 1040|1050|1057|1060|1070|1080|1201) data=2 ;; 1900) data=1 ;; esac ;;
		1e0e:9001) serial=option1; data=5 ;;
		1e0e:*|12d1:*|19d2:*) serial=option1 ;;
		1199:68a2|1199:68c0|1199:901c|1199:901f|1199:9041|1199:905[1456]|1199:9063|1199:907[19b]|1199:9091|1199:c081|413c:81a[23489]|413c:81b[13]|413c:81c[2c])
			serial=qcserial; data=8 ;;
		413c:81b6) serial=qcserial; data="8 10" ;;
		413c:81d7) serial=option1; data="0 1" ;;
		413c:81e[046]) serial=option1; data=0 ;;
	esac
	if [ -z "$tty$acm" ] && [ -n "$at_candidate" ] && [ -n "$standard$net$vendor_data$fields" ]; then
		case "$serial" in
			option1) _driver_need option usb-serial-option option1 ;;
			qcserial) _driver_need qcserial usb-serial-qualcomm ;;
			*) case "$fields" in *coldplug=bind*) _driver_need usbserial usb-serial usbserial_generic ;; esac ;;
		esac
	fi
	[ -z "$net$standard" ] || return
	local num
	for num in $data; do
		case " $vendor_data " in *" $num "*) _driver_need qmi_wwan usb-net-qmi-wwan; break ;; esac
	done
}

_driver_usb() {
	local iface cls sub proto ep index drv known= tty= net= acm= standard= at_candidate= vendor_data= qmi_ff= n
	is_not_modem "$vid:$pid" && return
	[ -f "$RES/modem/usb/$vid$pid" ] && known=1
	case "$vid:$pid" in
		12d1:*|19d2:*|2c7c:*|1bc7:*|1e0e:*|1199:*|2cb7:*|3466:3301) known=1 ;;
	esac
	case " $NOT_MODEM_FORCE " in *" $vid:$pid "*) known=1 ;; esac
	for iface in "$node":*; do
		for n in "$iface"/net/* "$iface"/usbmisc/cdc-wdm*; do [ ! -e "$n" ] || net=1; done
		for n in "$iface"/ttyUSB* "$iface"/tty/tty*; do [ ! -e "$n" ] || tty=1; done
		read -r cls 2>/dev/null < "$iface/bInterfaceClass" || continue
		read -r sub 2>/dev/null < "$iface/bInterfaceSubClass" || continue
		read -r proto 2>/dev/null < "$iface/bInterfaceProtocol" || continue
		index=${iface##*.}
		drv=
		[ ! -L "$iface/driver" ] || drv=$(readlink "$iface/driver" 2>/dev/null)
		case "${drv##*/}" in
			cdc_acm) tty=1; continue ;;
			option|option1|qcserial|sierra|usbserial_generic|usb_serial_generic|generic)
				# A serial driver can also claim a vendor data interface after re-enumeration.
				tty=1
				[ "$cls" = ff ] || continue ;;
			cdc_*|qmi_wwan*|rndis_host|huawei_cdc_ncm|sierra_net|GobiNet) net=1; continue ;;
			'') ;;
			*) continue ;;
		esac
		case "$cls:$sub:$proto" in
			02:02:ff|e0:01:03|ef:04:01|ef:01:01) standard="$standard rndis" ;;
			02:02:0[0-6]) acm=1 ;;
			02:06:00) standard="$standard ether" ;;
			02:0d:00) standard="$standard ncm" ;;
			02:0e:00) standard="$standard mbim"; known=1 ;;
			ff:02:16|ff:02:46|ff:02:76|ff:03:16)
				case "$vid:$pid" in 12d1:*|3466:3301) standard="$standard huawei" ;; esac ;;
			ff:42:*|ff:ff:30|ff:ff:60) continue ;;
			ff:*)
				read -r ep 2>/dev/null < "$iface/bNumEndpoints" || continue
				case "$ep" in
					02|2) at_candidate=1 ;;
					03|3)
						vendor_data="$vendor_data $index"
						[ "$sub:$proto" != ff:ff ] || qmi_ff=$index
						[ "$sub:$proto" != ff:40 ] || at_candidate=1 ;;
				esac ;;
		esac
	done
	# A lone ACM port, Ethernet adapter or vendor-class interface is not
	# evidence of a cellular device. MBIM and composite ACM + data are distinct.
	[ -n "$known" ] || { [ -n "$acm$tty" ] && [ -n "$standard$net" ]; } || return
	[ -z "$acm" ] || [ -n "$tty" ] || _driver_need cdc_acm usb-acm
	if [ -n "$at_candidate$vendor_data" ] && { [ -z "$tty$acm" ] || [ -z "$net$standard" ]; }; then
		_driver_vendor
	fi
	[ -z "$net" ] || return
	for n in $standard; do
		case "$n" in
			mbim)   _driver_need cdc_mbim usb-net-cdc-mbim ;;
			ncm)    _driver_need cdc_ncm usb-net-cdc-ncm ;;
			huawei) _driver_need huawei_cdc_ncm usb-net-huawei-cdc-ncm ;;
			ether)  _driver_need cdc_ether usb-net-cdc-ether ;;
			rndis)  _driver_need rndis_host usb-net-rndis ;;
		esac
	done
}

_driver_pci() {
	local drv ch
	drv=$(readlink "$node/driver" 2>/dev/null)
	case "$vid:$pid" in
		14c3:4d75|14c0:4d75)
			[ -n "$drv" ] || _driver_need mtk_t7xx mtk-t7xx mtk_t7xx
			return ;;
		17cb:030[4689]|1eac:100[1247d]|1eac:2001|03f0:0a6c|1269:00b[34ab]) ;;
		105b:e0ab|105b:e0b[01f]|105b:e0c3|105b:e0d[89]|105b:e0f[01259]|105b:e11[8de]) ;;
		*) return ;;
	esac
	case "${drv##*/}" in
		'') _driver_need mhi_pci_generic mhi-pci-generic mhi-pci-generic ;;
		mhi-pci-generic|mhi_pci_generic) ;;
		*) return ;;
	esac
	# Only the channels advertised by a running controller reveal the protocol.
	for ch in "$node"/mhi*/mhi*_*; do
		[ -d "$ch" ] && [ ! -L "$ch/driver" ] || continue
		case "${ch##*/}" in
			*_IP_HW0_MBIM) _driver_need mhi_wwan_mbim mhi-wwan-mbim ;;
			*_MBIM|*_QMI|*_DUN|*_DUN2) _driver_need mhi_wwan_ctrl mhi-wwan-ctrl ;;
			*_IP_HW0) _driver_need mhi_net mhi-net ;;
		esac
	done
}

# Output fields contain only kernel bus addresses, hex IDs and fixed names.
driver_scan() {
	local node path vid pid seen missing packages unbound devnum current drv_index=
	. "$RES/notmodem.sh"
	for node in /sys/bus/usb/devices/[0-9]*-[0-9]* /sys/bus/pci/devices/*; do
		path=${node##*/}
		seen= missing= packages= unbound= devnum=
		case "$path" in
			*[!0-9a-f:.-]*) continue ;;
			????:??:??.?)
				read -r vid 2>/dev/null < "$node/vendor" && read -r pid 2>/dev/null < "$node/device" || continue
				vid=${vid#0x}; pid=${pid#0x} ;;
			*:*) continue ;;
			*) read -r devnum 2>/dev/null < "$node/devnum" || devnum=
				read -r vid 2>/dev/null < "$node/idVendor" && read -r pid 2>/dev/null < "$node/idProduct" || continue ;;
		esac
		case "$vid:$pid" in ????:????) ;; *) continue ;; esac
		case "$vid$pid" in *[!0-9a-f]*) continue ;; esac
		case "$path" in *:*) _driver_pci ;; *) _driver_usb ;; esac
		[ -n "$missing$unbound" ] && [ -d "$node" ] || continue
		# Discard a partial scan if USB re-enumerated on the same port.
		if [ -n "$devnum" ]; then
			read -r current 2>/dev/null < "$node/devnum" && [ "$current" = "$devnum" ] || continue
		fi
		printf '%s|%s:%s|%s|%s|%s\n' "$path" "$vid" "$pid" "$missing" "$packages" "$unbound"
	done
}

# The short verdict and the LuCI hint must describe the very same evidence.
driver_render() {
	local pm path id missing packages unbound cmd comma= bus
	pm=$(driver_pm)
	[ "$1" != json ] || printf '['
	while IFS='|' read -r path id missing packages unbound; do
		[ -n "$path" ] || continue
		cmd=$(driver_install "$pm" "$packages")
		case "$path" in *:*) bus=PCIe ;; *) bus=USB ;; esac
		if [ "$1" = json ]; then
			printf '%s{"path":"%s","bus":"%s","id":"%s","missing":"%s","packages":"%s","unbound":"%s","command":"%s"}' \
				"$comma" "$path" "$bus" "$id" "$missing" "$packages" "$unbound" "$cmd"
			comma=,
		else
			echo "$bus $path ($id)"
			if [ -n "$missing" ]; then
				echo "  Missing modem drivers: $missing"
				if [ -n "$cmd" ]; then
					echo "  Run over SSH on this router: $cmd"
				else
					echo "  Packages: $packages (no apk or opkg found)"
				fi
				[ "$bus" != USB ] || echo "  Reconnect the USB modem after installation."
			fi
			if [ -n "$unbound" ]; then
				echo "  Drivers present but not bound: $unbound. Check dmesg for probe errors."
			fi
		fi
	done <<EOF
$2
EOF
	if [ "$1" = json ]; then echo ']'; fi
}
