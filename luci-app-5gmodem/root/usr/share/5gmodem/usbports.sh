#!/bin/sh
[ -d /tmp/5gmodem ] || mkdir -p /tmp/5gmodem 2>/dev/null

[ ! -r /usr/share/5gmodem/modem/catalog.sh ] || . /usr/share/5gmodem/modem/catalog.sh

# Cache only unqualified hardware properties. No model or operating mode
# may transfer a layout from a different VID:PID during coldplug.
_usb_properties() {
	if [ "$_ul_key" != "$1$2" ]; then
		_ul_key=$1$2 _ul_fields=
		if command -v profile_resolve >/dev/null 2>&1; then
			_ul_fields=$(profile_resolve "usb/$_ul_key")
		fi
	fi
}

_usb_prop() {
	_usb_properties "$1" "$2"
	[ -n "$_ul_fields" ] && profile_field "$_ul_fields" "$3"
}

# Only read literal layout declarations before ports are bound.
# Parser aliases never select a physical USB layout.
usb_layout() {
	local file key val seen at mbim ecm header
	case "$1:$2" in
		????:????) case "$1$2" in *[!0-9a-f]*) return 1 ;; esac ;;
		*) return 1 ;;
	esac
	file="/usr/share/5gmodem/modem/usb/$1$2"
	_usb_properties "$1" "$2"
	case "$_ul_fields" in
		*PROFILE_USB_CONFIG_COUNT=*) header=$_ul_fields ;;
		*) # Standalone local profiles may still carry a legacy layout.
			[ -f "$file" ] && [ ! -L "$file" ] || return 1
			header=$(sed -n '/^PROFILE_/p; /^#/b; /^$/b; /^PROFILE_/b; q' "$file") ;;
	esac
	_ul_count= _ul_boot= _ul_qmi= _ul_data= _ul_serial= _ul_target=
	at= mbim= ecm= seen=
	while IFS='=' read -r key val || [ -n "$key" ]; do
		case "$key" in
			''|\#*|PROFILE_USB_CONTEXT) continue ;;
			PROFILE_USB_*|PROFILE_QMI_AT_CONFIG) ;;
			PROFILE_*) continue ;;
			*) continue ;;
		esac
		case "$seen" in *"|$key|"*) return 1 ;; esac
		seen="$seen|$key|"
		if [ "$key" = PROFILE_USB_SERIAL ]; then
			case "$val" in option1|native) _ul_serial=$val; continue ;; *) return 1 ;; esac
		fi
		case "$val" in ''|*[!0-9]*|0?*|????*) return 1 ;; esac
		[ "$val" -le 255 ] || return 1
		case "$key" in
			PROFILE_USB_CONFIG_COUNT) _ul_count=$val ;;
			PROFILE_USB_BOOT_CONFIG) _ul_boot=$val ;;
			PROFILE_QMI_AT_CONFIG) _ul_qmi=$val ;;
			PROFILE_USB_QMI_IFACE) _ul_data=$val ;;
			PROFILE_USB_AT_IFACE) at=$val ;;
			PROFILE_USB_MBIM_CONFIG) mbim=$val ;;
			PROFILE_USB_ECM_IFACE) ecm=$val ;;
			*) return 1 ;;
		esac
	done <<EOF
$header
EOF
	[ -n "$_ul_qmi$mbim" ] && [ "$mbim" != "$_ul_boot" ] && [ "$mbim" != "$_ul_qmi" ] || return 1
	for val in "$_ul_boot" $_ul_qmi $mbim; do
		[ "${val:-0}" -ge 1 ] && [ "$val" -le "${_ul_count:-0}" ] || return 1
	done
	_ul_target=${_ul_qmi:-$mbim}
	if [ -z "$_ul_qmi" ]; then
		[ -z "$_ul_serial$_ul_data$at$ecm" ] || return 1
		_ul_serial=native
		return 0
	fi
	[ -n "$_ul_serial" ] && [ -n "$_ul_data" ] && [ -n "$at" ] && [ "$at" != "$_ul_data" ] || return 1
	[ -z "$ecm" ] || [ "$_ul_boot" != "$_ul_qmi" ]
}

driver_for() {
	local driver
	driver=$(_usb_prop "$1" "$2" driver)
	if [ -n "$driver" ]; then echo "$driver"
	elif usb_layout "$1" "$2"; then echo "$_ul_serial"
	else echo generic; fi
}

newid_for() {
	local cls
	cls=$(_usb_prop "$1" "$2" newid)
	echo "$1 $2${cls:+ $cls}"
}

data_iface_for() {
	local data
	data=$(_usb_prop "$1" "$2" data)
	if [ -n "$data" ]; then echo "$data"
	elif usb_layout "$1" "$2"; then echo "$_ul_data"
	else echo ""; fi
}

_has_adb_iface() {
	[ "$(_usb_prop "$1" "$2" adb)" = 1 ]
}

_rescue_data() {
	[ "$1:$2" = 3466:3301 ] && _td_rescue_data
	_rd_n=$(data_iface_for "$1" "$2")
	[ -n "$_rd_n" ] && _rescue_rmnet "$1" "$2" "$_rd_n"
	_has_adb_iface "$1" "$2" && _release_adb "$1" "$2"
	return 0
}

_td_rescue_data() {
	_td_drop_serial_id
	for _td_d in /sys/bus/usb/devices/*; do
		[ "$(cat "$_td_d/idVendor" 2>/dev/null):$(cat "$_td_d/idProduct" 2>/dev/null)" = 3466:3301 ] || continue
		[ "$(cat "$_td_d/bConfigurationValue" 2>/dev/null)" = 2 ] || continue
		for _td_i in "$_td_d":2.0 "$_td_d":2.1; do
			[ -f "$_td_i/bInterfaceClass" ] || continue
			case "$(basename "$(readlink -f "$_td_i/driver" 2>/dev/null)" 2>/dev/null)" in
				option|option1|usb_serial_generic|usbserial_generic|generic)
					echo "${_td_i##*/}" > "$_td_i/driver/unbind" 2>/dev/null
					[ "$(cat "$_td_i/bInterfaceClass" 2>/dev/null)" = ff ] \
						|| echo "${_td_i##*/}" > /sys/bus/usb/drivers_probe 2>/dev/null
					logger -t 5gmodem-usbports "TD Tech: released network interface ${_td_i##*/} from serial binding"
					;;
			esac
		done
		_td_bind_ncm "$_td_d:2.0"
	done
}

_td_bind_ncm() {
	[ -e "$1/driver" ] && return 0
	[ "$(cat "$1/bInterfaceClass" 2>/dev/null):$(cat "$1/bInterfaceSubClass" 2>/dev/null):$(cat "$1/bInterfaceProtocol" 2>/dev/null)" = ff:02:16 ] || return 1
	modprobe huawei_cdc_ncm >/dev/null 2>&1
	_tn_drv=/sys/bus/usb/drivers/huawei_cdc_ncm
	[ -d "$_tn_drv" ] || return 1
	echo "${1##*/}" > "$_tn_drv/bind" 2>/dev/null
	if [ ! -e "$1/driver" ]; then
		echo "3466 3301 ff 12d1 0" > "$_tn_drv/new_id" 2>/dev/null
		[ -e "$1/driver" ] || echo "${1##*/}" > "$_tn_drv/bind" 2>/dev/null
	fi
	if [ -e "$1/driver" ]; then
		logger -t 5gmodem-usbports "TD Tech: bound vendor NCM ${1##*/} to huawei_cdc_ncm"
		return 0
	fi
	logger -t 5gmodem-usbports "TD Tech: huawei_cdc_ncm did not bind ${1##*/}"
	return 1
}

_td_drop_serial_id() {
	for _ts_driver in option usbserial_generic; do
		[ -w "/sys/bus/usb/drivers/$_ts_driver/remove_id" ] || continue
		echo "3466 3301" > "/sys/bus/usb/drivers/$_ts_driver/remove_id" 2>/dev/null
	done
	return 0
}

_td_prepare_usb() {
	_td_drop_serial_id
	modprobe cdc_ncm >/dev/null 2>&1
	for _tp_d in /sys/bus/usb/devices/*; do
		[ "$(cat "$_tp_d/idVendor" 2>/dev/null):$(cat "$_tp_d/idProduct" 2>/dev/null)" = 3466:3301 ] || continue
		_tp_net=""
		for _tp_n in "$_tp_d":*/net/*; do
			[ -e "$_tp_n" ] && { _tp_net=1; break; }
		done
		[ -n "$_tp_net" ] && continue
		pick_config "$_tp_d" 2
		_tp_i="$_tp_d:2.0"
		if [ "$(cat "$_tp_i/bInterfaceClass" 2>/dev/null):$(cat "$_tp_i/bInterfaceSubClass" 2>/dev/null):$(cat "$_tp_i/bInterfaceProtocol" 2>/dev/null)" = ff:02:16 ]; then
			_tp_mark="/tmp/5gmodem/td_ncm_${_tp_d##*/}_$(cat "$_tp_d/devnum" 2>/dev/null)"
			if [ ! -f "$_tp_mark" ] && ! modprobe huawei_cdc_ncm >/dev/null 2>&1; then
				: > "$_tp_mark"
				logger -t 5gmodem-usbports "TD Tech: configuration 2 has vendor NCM ff/02/16 and huawei_cdc_ncm is not installed"
			fi
		fi
	done
}

_rescue_rmnet() {
	for _rr_d in /sys/bus/usb/devices/*; do
		[ -f "$_rr_d/idVendor" ] || continue
		[ "$(cat "$_rr_d/idVendor" 2>/dev/null)" = "$1" ] || continue
		[ "$(cat "$_rr_d/idProduct" 2>/dev/null)" = "$2" ] || continue
		for _rr_i in "$_rr_d":*."$3"; do
			[ -f "$_rr_i/bInterfaceNumber" ] || continue
			_rr_drv=$(basename "$(readlink -f "$_rr_i/driver" 2>/dev/null)" 2>/dev/null)
			case "$_rr_drv" in
				option|option1|usb_serial_generic|usbserial_generic|generic)
					_rr_if=$(basename "$_rr_i")
					echo "$_rr_if" > "$_rr_i/driver/unbind" 2>/dev/null
					_rr_ok=0
					for _rr_nat in qmi_wwan qmi_wwan_q qmi_wwan_f qmi_wwan_s cdc_mbim cdc_ncm cdc_ether rndis_host; do
						[ -d "/sys/bus/usb/drivers/$_rr_nat" ] || continue
						echo "$_rr_if" > "/sys/bus/usb/drivers/$_rr_nat/bind" 2>/dev/null || continue
						[ -e "$_rr_i/driver" ] || continue
						_rr_ok=1
						logger -t 5gmodem-usbports "rescued data interface $_rr_if from $_rr_drv (bound to $_rr_nat)"
						break
					done
					if [ "$_rr_ok" = 0 ]; then
						echo "$_rr_if" > /sys/bus/usb/drivers_probe 2>/dev/null
						logger -t 5gmodem-usbports "rescued data interface $_rr_if from $_rr_drv (returned to its native driver)"
					fi
					;;
			esac
		done
	done
}

_release_adb() {
	for _ra_d in /sys/bus/usb/devices/*; do
		[ -f "$_ra_d/idVendor" ] || continue
		[ "$(cat "$_ra_d/idVendor" 2>/dev/null)" = "$1" ] || continue
		[ "$(cat "$_ra_d/idProduct" 2>/dev/null)" = "$2" ] || continue
		for _ra_i in "$_ra_d":*; do
			[ -f "$_ra_i/bInterfaceSubClass" ] || continue
			[ "$(cat "$_ra_i/bInterfaceSubClass" 2>/dev/null)" = "42" ] || continue
			[ "$(cat "$_ra_i/bInterfaceClass" 2>/dev/null)" = "ff" ] || continue
			[ "$(cat "$_ra_i/bInterfaceProtocol" 2>/dev/null)" = "01" ] || continue
			_ra_drv=$(basename "$(readlink -f "$_ra_i/driver" 2>/dev/null)" 2>/dev/null)
			case "$_ra_drv" in
				option|option1|usb_serial_generic|usbserial_generic|generic)
					_ra_if=$(basename "$_ra_i")
					echo "$_ra_if" > "$_ra_i/driver/unbind" 2>/dev/null
					logger -t 5gmodem-usbports "released ADB interface $_ra_if from $_ra_drv (it is not a serial port)"
					;;
			esac
		done
	done
}

_load_driver() {
	[ "$1" = option1 ] || return 0
	[ -w /sys/bus/usb-serial/drivers/option1/new_id ] && return 0
	[ -n "$(find "/lib/modules/$(uname -r)" -name option.ko 2>/dev/null | head -1)" ] || return 1
	modprobe option >/dev/null 2>&1 || insmod option >/dev/null 2>&1
	_ld_n=0
	while [ ! -w /sys/bus/usb-serial/drivers/option1/new_id ] && [ "$_ld_n" -lt 5 ]; do
		sleep 1; _ld_n=$((_ld_n + 1))
	done
	[ -w /sys/bus/usb-serial/drivers/option1/new_id ]
}

_move_to_option() {
	[ "$(driver_for "$1" "$2")" = option1 ] || return 0
	_mv_id=""
	_mv_dn=$(data_iface_for "$1" "$2")
	for _mv_d in /sys/bus/usb/devices/*; do
		[ -f "$_mv_d/idVendor" ] || continue
		[ "$(cat "$_mv_d/idVendor" 2>/dev/null)" = "$1" ] || continue
		[ "$(cat "$_mv_d/idProduct" 2>/dev/null)" = "$2" ] || continue
		for _mv_i in "$_mv_d":*; do
			[ -f "$_mv_i/bInterfaceClass" ] || continue
			[ "$(cat "$_mv_i/bInterfaceClass" 2>/dev/null)" = ff ] || continue
			if [ "$1:$2" = 3466:3301 ]; then
				[ "$(cat "$_mv_i/bInterfaceSubClass" 2>/dev/null)" = 06 ] || continue
			fi
			[ "$(cat "$_mv_i/bInterfaceSubClass" 2>/dev/null)" = 42 ] && continue
			if [ -n "$_mv_dn" ]; then
				_mv_n=$(cat "$_mv_i/bInterfaceNumber" 2>/dev/null)
				[ "$((0x${_mv_n:-ff}))" = "$_mv_dn" ] && continue
			fi
			case "$(basename "$(readlink -f "$_mv_i/driver" 2>/dev/null)" 2>/dev/null)" in
				usb_serial_generic|usbserial_generic|generic) ;;
				*) continue ;;
			esac
			_load_driver option1 || return 1
			_mv_if=$(basename "$_mv_i")
			echo "$_mv_if" > "$_mv_i/driver/unbind" 2>/dev/null
			echo "$_mv_if" > /sys/bus/usb/drivers/option/bind 2>/dev/null
			if [ ! -e "$_mv_i/driver" ] && [ -z "$_mv_id" ]; then
				_mv_id=1
				echo "$(newid_for "$1" "$2")" > /sys/bus/usb-serial/drivers/option1/new_id 2>/dev/null
				sleep 1
			fi
			if [ -e "$_mv_i/driver" ]; then
				logger -t 5gmodem-usbports "moved $_mv_if from usbserial_generic to option (its AT port needs option)"
			else
				echo "$_mv_if" > /sys/bus/usb/drivers_probe 2>/dev/null
				logger -t 5gmodem-usbports "could not move $_mv_if to option - returned it to the kernel"
			fi
		done
	done
	return 0
}

bind_ports() {
	[ -n "$1" ] && [ -n "$2" ] || return 1
	[ "$1:$2" = 3466:3301 ] && _td_prepare_usb

	_rescue_data "$1" "$2"

	_bp_haswdm=0
	for _bp_d in /sys/bus/usb/devices/*; do
		[ -f "$_bp_d/idVendor" ] || continue
		[ "$(cat "$_bp_d/idVendor" 2>/dev/null)" = "$1" ] || continue
		[ "$(cat "$_bp_d/idProduct" 2>/dev/null)" = "$2" ] || continue
		for _bp_w in "$_bp_d":*/usbmisc/cdc-wdm* "$_bp_d":*/net/*; do
			[ -e "$_bp_w" ] || continue
			_bp_haswdm=1
			break
		done
	done

	for _bp_d in /sys/bus/usb/devices/*; do
		[ -f "$_bp_d/idVendor" ] || continue
		[ "$(cat "$_bp_d/idVendor" 2>/dev/null)" = "$1" ] || continue
		[ "$(cat "$_bp_d/idProduct" 2>/dev/null)" = "$2" ] || continue
		for _bp_t in "$_bp_d":*/ttyUSB* "$_bp_d":*/tty/ttyUSB*; do
			[ -e "$_bp_t" ] || continue
			_move_to_option "$1" "$2"
			if [ "$1:$2" = 3466:3301 ]; then
				_td_drop_serial_id
				_td_rescue_data
			fi
			_bp_once="/tmp/5gmodem/usbports_${_bp_d##*/}.hasports"
			if [ ! -f "$_bp_once" ]; then
				: > "$_bp_once" 2>/dev/null
				logger -t 5gmodem-usbports "$1:$2 already has ports - leaving the binding alone"
			fi
			return 0
		done
	done

	_bp_drv=$(driver_for "$1" "$2")
	[ "$_bp_drv" != native ] || return 0
	_load_driver "$_bp_drv"
	_bp_path="/sys/bus/usb-serial/drivers/$_bp_drv/new_id"
	if [ ! -w "$_bp_path" ] && [ "$_bp_drv" != "generic" ]; then
		logger -t 5gmodem-usbports "no $_bp_drv driver for $1:$2 ($_bp_path missing) - falling back to generic"
		_bp_drv="generic"
		_bp_path="/sys/bus/usb-serial/drivers/$_bp_drv/new_id"
	fi
	if [ ! -w "$_bp_path" ]; then
		logger -t 5gmodem-usbports "no $_bp_drv driver for $1:$2 ($_bp_path missing)"
		return 1
	fi
	if ! echo "$(newid_for "$1" "$2")" > "$_bp_path" 2>/dev/null; then
		logger -t 5gmodem-usbports "new_id write failed for $1:$2 via $_bp_drv (kernel rejected '$(newid_for "$1" "$2")')"
		return 1
	fi
	if [ "$1:$2" = 3466:3301 ]; then
		_td_drop_serial_id
		_td_rescue_data
	fi
	logger -t 5gmodem-usbports "bound $1:$2 via $_bp_drv"
	if [ -n "$(data_iface_for "$1" "$2")" ]; then
		sleep 1
		_rescue_data "$1" "$2"
	fi
	if [ "$(_usb_prop "$1" "$2" debug_ports)" = 1 ]; then
		sleep 1
		_release_adb "$1" "$2"
	fi

	[ "$_bp_haswdm" = 1 ] || return 0
	sleep 2
	for _bp_d in /sys/bus/usb/devices/*; do
		[ -f "$_bp_d/idVendor" ] || continue
		[ "$(cat "$_bp_d/idVendor" 2>/dev/null)" = "$1" ] || continue
		[ "$(cat "$_bp_d/idProduct" 2>/dev/null)" = "$2" ] || continue
		for _bp_i in "$_bp_d":*; do
			[ -f "$_bp_i/bInterfaceClass" ] || continue
			_bp_cls=$(cat "$_bp_i/bInterfaceClass" 2>/dev/null)
			[ "$_bp_cls" = "ff" ] && continue
			_bp_idrv=$(basename "$(readlink -f "$_bp_i/driver" 2>/dev/null)" 2>/dev/null)
			case "$_bp_idrv" in
				option|option1|"usb_serial_generic"|usbserial_generic|generic)
					_bp_if=$(basename "$_bp_i")
					echo "$_bp_if" > "$_bp_i/driver/unbind" 2>/dev/null
					echo "$_bp_if" > /sys/bus/usb/drivers_probe 2>/dev/null
					logger -t 5gmodem-usbports "returned interface $_bp_if (class $_bp_cls) to its native driver"
					;;
			esac
		done
	done
}

pick_config() {
	[ -f "$1/bConfigurationValue" ] || return 0
	_pc_now=$(cat "$1/bConfigurationValue" 2>/dev/null)
	[ "$_pc_now" = "$2" ] && return 0
	_pc_num=$(cat "$1/bNumConfigurations" 2>/dev/null)
	case "$_pc_num" in ''|*[!0-9]*) return 0 ;; esac
	[ "$_pc_num" -ge "$2" ] || return 0
	echo "$2" > "$1/bConfigurationValue" 2>/dev/null \
		&& logger -t 5gmodem "usb: $(basename "$1") switched to configuration $2 (was $_pc_now)"
}

lt4220_select_mbim() {
	local node="$1" net flags rule
	[ "$(cat "$node/bConfigurationValue" 2>/dev/null)" = 2 ] || return 0
	[ "$(cat "$node/bNumConfigurations" 2>/dev/null)" = 3 ] || return 0
	[ "$(cat "$node:2.0/bInterfaceClass" 2>/dev/null):$(cat "$node:2.0/bInterfaceSubClass" 2>/dev/null)" = 02:06 ] || return 0
	[ -d /sys/bus/usb/drivers/cdc_mbim ] || return 0
	if [ -f /etc/usb-mode.json ]; then
		command -v jsonfilter >/dev/null 2>&1 || return 0
		rule=$(jsonfilter -i /etc/usb-mode.json -e '@.devices["03f0:0857"]' 2>/dev/null)
		[ -z "$rule" ] || return 0
	fi
	for net in "$node":2.*/net/*; do
		[ -d "$net" ] || continue
		read -r flags < "$net/flags" 2>/dev/null || return 0
		case "$flags" in 0x*) ;; *) return 0 ;; esac
		case "${flags#0x}" in ''|*[!0-9a-fA-F]*) return 0 ;; esac
		[ "$((flags & 1))" -eq 0 ] || return 0
	done
	pick_config "$node" 3
}

lt4220_bind_qmi() {
	local node="$1" iface="$1:1.1" port driver other
	[ "$(cat "$node/idVendor" 2>/dev/null):$(cat "$node/idProduct" 2>/dev/null)" = 03f0:0857 ] || return 1
	[ "$(cat "$node/bNumConfigurations" 2>/dev/null)" = 1 ] || return 1
	[ "$(cat "$node/bConfigurationValue" 2>/dev/null)" = 1 ] || return 1
	[ "$(cat "$iface/bInterfaceClass" 2>/dev/null):$(cat "$iface/bNumEndpoints" 2>/dev/null)" = ff:03 ] || return 1
	bind_ports 03f0 0857 || return 1
	driver=$(readlink "$iface/driver" 2>/dev/null)
	case "${driver##*/}" in
		qmi_wwan) return 0 ;;
		option) ;;
		*) return 1 ;;
	esac
	for port in "$node":1.0 "$node":1.2 "$node":1.3 "$node":1.4; do
		[ -L "$port/driver" ] || return 1
	done
	# A dynamic USB ID probes every unclaimed interface with the same ID.
	for other in /sys/bus/usb/devices/*; do
		[ "$other" != "$node" ] || continue
		[ "$(cat "$other/idVendor" 2>/dev/null):$(cat "$other/idProduct" 2>/dev/null)" = 03f0:0857 ] || continue
		for port in "$other":*; do
			[ ! -L "$port/driver" ] || continue
			[ "$(cat "$port/bInterfaceClass" 2>/dev/null):$(cat "$port/bNumEndpoints" 2>/dev/null)" != ff:03 ] || return 1
		done
	done
	modprobe qmi_wwan >/dev/null 2>&1
	driver=/sys/bus/usb/drivers/qmi_wwan
	# The LN940 reference supplies the DTR quirk for this control interface.
	echo '03f0 0857 ff 1bc7 1900' > "$driver/new_id" 2>/dev/null || return 1
	if echo "${iface##*/}" > "$iface/driver/unbind" 2>/dev/null; then
		echo "${iface##*/}" > "$driver/bind" 2>/dev/null ||
			echo "${iface##*/}" > /sys/bus/usb/drivers/option/bind 2>/dev/null
	fi
	echo '03f0 0857' > "$driver/remove_id" 2>/dev/null
	port=$(readlink "$iface/driver" 2>/dev/null)
	[ "${port##*/}" = qmi_wwan ]
}

profile_coldplug() {
	local node="$1" current count
	usb_layout "$2" "$3" || return 0
	read -r count < "$node/bNumConfigurations" || return 0
	[ "$count" = "$_ul_count" ] || return 0
	read -r current < "$node/bConfigurationValue" || return 0
	if [ "$current" != "$_ul_target" ]; then
		# usb-modeswitch may leave the device unconfigured at boot.
		[ "$current" = "$_ul_boot" ] || [ "$current" = 0 ] || return 0
		pick_config "$node" "$_ul_target" || return 0
		[ "$_ul_serial" = option1 ] || return 0
		sleep 2
		read -r current < "$node/bConfigurationValue" || return 0
		[ "$current" = "$_ul_target" ] || return 0
	fi
	[ "$_ul_serial" = option1 ] || return 0
	bind_ports "$2" "$3"
}

coldplug() {
	for _cp_d in /sys/bus/usb/devices/*; do
		[ -f "$_cp_d/idVendor" ] || continue
		_cp_v=$(cat "$_cp_d/idVendor" 2>/dev/null)
		_cp_p=$(cat "$_cp_d/idProduct" 2>/dev/null)
		case "$_cp_v:$_cp_p" in
			413c:81e1|413c:81d6|1199:9070) _cp_fb=1 ;;
			*) _cp_fb=0
			   [ "$(cat "$_cp_d/bDeviceClass" 2>/dev/null)" != "09" ] \
			   && [ "$(tr -d ' ' < "$_cp_d/bNumInterfaces" 2>/dev/null)" = "1" ] && _cp_fb=1 ;;
		esac
		[ "$_cp_fb" = 1 ] && [ -f /etc/hotplug.d/usb/62-5gmodem-fastboot-rescue ] && \
			ACTION=add DEVTYPE=usb_device DEVPATH="$(readlink -f "$_cp_d" | sed 's#^/sys##')" \
				sh /etc/hotplug.d/usb/62-5gmodem-fastboot-rescue >/dev/null 2>&1 </dev/null
		_usb_properties "$_cp_v" "$_cp_p"
		case "$(_usb_prop "$_cp_v" "$_cp_p" coldplug)" in
			bind) bind_ports "$_cp_v" "$_cp_p" ;;
			lt4220)
				if [ "$(cat "$_cp_d/bNumConfigurations" 2>/dev/null)" = 1 ]; then
					lt4220_bind_qmi "$_cp_d"
				else
					lt4220_select_mbim "$_cp_d"
				fi ;;
			*) profile_coldplug "$_cp_d" "$_cp_v" "$_cp_p" ;;
		esac
	done
}

case "$1" in
	bind)     bind_ports "$2" "$3" ;;
	driver)   driver_for "$2" "$3" ;;
	dataif)   data_iface_for "$2" "$3" ;;
	coldplug) coldplug ;;
	lt4220-qmi)
		case "$2" in ''|*[!0-9.-]*) exit 1 ;; esac
		lt4220_bind_qmi "/sys/bus/usb/devices/$2" ;;
	rescue)
		if [ -n "$2" ] && [ -n "$3" ]; then
			_rescue_data "$2" "$3"
		else
			for _r_d in /sys/bus/usb/devices/*; do
				[ -f "$_r_d/idVendor" ] || continue
				_rescue_data "$(cat "$_r_d/idVendor" 2>/dev/null)" \
					"$(cat "$_r_d/idProduct" 2>/dev/null)"
			done
		fi ;;
esac
