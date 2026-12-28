#!/bin/sh

[ -n "$INCLUDE_ONLY" ] || {
	. /lib/functions.sh
	. ../netifd-proto.sh
	init_proto "$@"
}

proto_qmiraw_init_config() {
	available=1
	no_device=1
	proto_config_add_string "device:device"
	proto_config_add_string apn
	proto_config_add_string v6apn
	proto_config_add_string auth
	proto_config_add_string username
	proto_config_add_string password
	proto_config_add_string pincode
	proto_config_add_int delay
	proto_config_add_string modes
	proto_config_add_string pdptype
	proto_config_add_int profile
	proto_config_add_int v6profile
	proto_config_add_string devpath
	proto_config_add_string modem_path
	proto_config_add_boolean dhcp
	proto_config_add_boolean dhcpv6
	proto_config_add_boolean sourcefilter
	proto_config_add_boolean delegate
	proto_config_add_boolean autoconnect
	proto_config_add_int plmn
	proto_config_add_int timeout
	proto_config_add_int mtu
	proto_config_add_defaults
}

# Poll only the CID we just allocated. Never start another bearer on a
# transient WDS reply or use a previous JSON object after a failed read.
qmiraw_connected() {
	local cid="$1" attempt=0 state
	shift
	while [ "$attempt" -lt 3 ]; do
		[ "$attempt" = 0 ] || sleep 1
		attempt=$((attempt + 1))
		state=$(uqmi -s -d "$device" -t 2000 --set-client-id "wds,$cid" "$@" --get-data-status) || continue
		case "$state" in connected|'"connected"') return 0 ;; esac
	done
	return 1
}

qmiraw_settings() {
	local cid="$1" family="$2" attempt=0 reply
	while [ "$attempt" -lt 3 ]; do
		[ "$attempt" = 0 ] || sleep 1
		attempt=$((attempt + 1))
		reply=$(uqmi -s -d "$device" -t 2000 --set-client-id "wds,$cid" --get-current-settings) || continue
		json_init
		[ -n "$reply" ] && json_load "$reply" && json_select "$family" || continue
		if [ "$family" = ipv4 ]; then
			json_get_var ip_4 ip
			json_get_var gateway_4 gateway
			json_get_var subnet_4 subnet
			awk -v ip="$ip_4" -v gw="$gateway_4" -v mask="$subnet_4" '
				function valid(addr, a, i) {
					if (split(addr, a, /[.]/) != 4) return 0
					for (i=1; i<=4; i++) if (a[i] !~ /^[0-9]+$/ || a[i]+0 > 255) return 0
					return a[1]+0 > 0 && a[1]+0 != 127 && a[1]+0 < 224
				}
				BEGIN {
					if (!valid(ip) || (gw != "" && gw != "0.0.0.0" && !valid(gw))) exit 1
					if (mask ~ /^[0-9]+$/) exit !(mask+0 >= 1 && mask+0 <= 32)
					if (split(mask, m, /[.]/) != 4 || m[1]+0 == 0) exit 1
					for (i=1; i<=4; i++) {
						if (m[i] !~ /^(255|254|252|248|240|224|192|128|0)$/ || (i>1 && m[i-1]!=255 && m[i]!=0)) exit 1
					}
				}' || continue
			[ "$gateway_4" != 0.0.0.0 ] || gateway_4=""
			json_get_var dns1_4 dns1
			json_get_var dns2_4 dns2
		else
			json_get_var ip_6 ip
			json_get_var gateway_6 gateway
			json_get_var ip_prefix_length ip-prefix-length
			case "$ip_6" in ''|::|::1|*[!0-9a-fA-F:]*) continue ;; *:*) ;; *) continue ;; esac
			case "$ip_prefix_length" in ''|*[!0-9]*) continue ;; esac
			[ "$ip_prefix_length" -ge 1 ] && [ "$ip_prefix_length" -le 128 ] || continue
			json_get_var dns1_6 dns1
			json_get_var dns2_6 dns2
		fi
		return 0
	done
	return 1
}

qmiraw_prepare() {
	# DHCP legs get their addresses from the dynamic client after link-up.
	if [ -n "$pdh_4" ] && [ "$dhcp" = 0 ] && ! qmiraw_settings "$cid_4" ipv4; then
		echo "No valid WDS IPv4 settings"
		qmi_wds_stop "$cid_4" "$pdh_4" owned
		cid_4="" pdh_4=""
	fi
	if [ -n "$pdh_6" ] && [ "${dhcpv6:-0}" = 0 ] && ! qmiraw_settings "$cid_6" ipv6; then
		echo "No valid WDS IPv6 settings"
		qmi_wds_stop "$cid_6" "$pdh_6" owned
		cid_6="" pdh_6=""
	fi
	[ -n "$pdh_4$pdh_6" ]
}

proto_qmiraw_setup() {
	local interface="$1"

	local ip_4 subnet_4 gateway_4 dns1_4 dns2_4
	local dataformat mcc mnc plmn_mode
	local cid_4 cid_6 pdh_4 pdh_6
	local dns1_6 dns2_6 gateway_6 ip_6 ip_prefix_length
	local profile_pdptype

	local delegate ip4table ip6table mtu sourcefilter $PROTO_DEFAULT_OPTIONS
	json_get_vars delegate ip4table ip6table mtu sourcefilter $PROTO_DEFAULT_OPTIONS

	local apn auth delay device modes password pdptype pincode username v6apn
	json_get_vars apn auth delay device modes password pdptype pincode username v6apn

	local modem_path profile v6profile devpath dhcp dhcpv6 autoconnect plmn timeout
	json_get_vars profile v6profile devpath dhcp dhcpv6 autoconnect plmn timeout modem_path
	[ -n "$dhcp" ] || dhcp=0

	[ "$timeout" = "" ] && timeout="10"

	[ "$metric" = "" ] && metric="0"

	[ -n "$ctl_device" ] && device=$ctl_device
	case "$device" in
		/dev/wwan*qmi*)
			[ -n "$modem_path" ] || modem_path=$(uci -q get "network.$interface.modem_path")
			case "$modem_path" in
				*.remoteproc)
					case "$pdptype:$auth:$username:$password:$pincode" in
						ipv4:none:::|ipv4::::|:none:::|::::) ;;
						*) proto_notify_error "$interface" UNSUPPORTED_PROFILE; return 1 ;;
					esac
					proto_run_command "$interface" /usr/share/5gmodem/bam-qmi.sh "$interface" "$device" "$modem_path" "$defaultroute" "$peerdns"
					return ;;
			esac ;;
	esac

	if [ -n "$devpath" ]; then
		local usbmisc_or_wwan_path
		for usbmisc_or_wwan_path in \
		    "$devpath"/usbmisc/cdc-wdm* \
		    "$devpath"/*/usbmisc/cdc-wdm* \
		    "$devpath"/*/wwan[0-9]*/wwan[0-9]*qmi* \
		    "$devpath"/*/*/wwan[0-9]*/wwan[0-9]*qmi*; do
			[ ! -e "$usbmisc_or_wwan_path" ] && continue
			device="/dev/${usbmisc_or_wwan_path##*/}"
			break
		done
	fi

	[ -n "$device" ] || {
		echo "No control device specified"
		proto_notify_error "$interface" NO_DEVICE
		proto_set_available "$interface" 0
		return 1
	}

	[ -n "$delay" ] && sleep "$delay"

	device="$(readlink -f $device)"
	[ -c "$device" ] || {
		echo "The specified control device does not exist"
		proto_notify_error "$interface" NO_DEVICE
		proto_set_available "$interface" 0
		return 1
	}

	if [ -x /usr/share/5gmodem/simwait.sh ] && ! /usr/share/5gmodem/simwait.sh check-interface "$interface"; then
		proto_notify_error "$interface" SIM_MISSING
		proto_block_restart "$interface"
		return 1
	fi

	devname="$(basename "$device")"
	devpath="$(readlink -f /sys/class/usbmisc/$devname/device/)"
	ifname="$( ls "$devpath"/net )"
	# PCIe on generic MHI: the QMI control port is a WWAN port and the data netdev (mhi_net,
	# raw IP) sits under another channel of the same controller
	local mhi_pci=""
	if [ -z "$ifname" ] && [ -e "/sys/class/wwan/$devname/device" ]; then
		. /usr/share/5gmodem/lib.sh 2>/dev/null
		mhi_pci=$(tty_usbpath "$device" 2>/dev/null)
		[ -n "$mhi_pci" ] && [ -e "/sys/bus/pci/devices/$mhi_pci" ] || mhi_pci=""
		[ -n "$mhi_pci" ] && ifname=$(pci_data_netdev "$mhi_pci")
		[ -n "$ifname" ] && echo "PCIe $mhi_pci: data interface $ifname (generic MHI, raw IP)"
	fi
	[ -n "$ifname" ] || {
		echo "The interface could not be found."
		proto_notify_error "$interface" NO_IFACE
		proto_set_available "$interface" 0
		return 1
	}

	[ -n "$mtu" ] && {
		echo "Setting MTU to $mtu"
		/sbin/ip link set dev $ifname mtu $mtu
	}

	# see docs/subsystems/interfaces.md#qmiraw
	local opmode
	opmode=$(uqmi -s -d "$device" -t 3000 --get-device-operating-mode 2>/dev/null | tr -d '"')
	if [ "$opmode" != "online" ]; then
		echo "Device operating mode is ${opmode:-unknown} - going online before SIM initialization"
		uqmi -s -d "$device" -t 5000 --set-device-operating-mode online > /dev/null 2>&1 && sleep 2
	fi

	echo "Waiting for SIM initialization"
	local uninitialized_timeout=0
	uqmi -d "$device" -t 3000 --get-pin-status > /dev/null 2>&1
	local sim_wait=0 pin_out uim_out
	while [ "$sim_wait" -lt 30 ]; do
		if [ -f "/tmp/5gmodem/simwait/$interface" ] && /usr/share/5gmodem/simwait.sh blocked "$interface"; then
			proto_notify_error "$interface" SIM_MISSING
			proto_block_restart "$interface"
			return 1
		fi
		[ -e "$device" ] || return 1
		pin_out=$(uqmi -s -d "$device" -t 1000 --get-pin-status 2>&1)
		case "$pin_out" in
			*'"pin1_status":"not_initialized"'*) ;;
			*'"pin1_status":"'*) break ;;
		esac
		uim_out=$(uqmi -s -d "$device" -t 1000 --uim-get-sim-state 2>&1)
		case "$uim_out" in
			*'"pin1_status":"not_initialized"'*) ;;
			*'"pin1_status":"'*) break ;;
		esac
		case "$pin_out|$uim_out" in
			*'Not supported'*'|'*'Not supported'*|*'Invalid QMI command'*'|'*'Invalid QMI command'*) break ;;
		esac
		sim_wait=$((sim_wait + 1))
		sleep 1
	done
	[ "$sim_wait" -gt 0 ] && echo "Waited ${sim_wait}s for the SIM"
	while uqmi -s -d "$device" -t 1000 --get-pin-status | grep '"UIM uninitialized"' > /dev/null; do
		if [ -f "/tmp/5gmodem/simwait/$interface" ] && /usr/share/5gmodem/simwait.sh blocked "$interface"; then
			proto_notify_error "$interface" SIM_MISSING
			proto_block_restart "$interface"
			return 1
		fi
		[ -e "$device" ] || return 1
		if [ "$uninitialized_timeout" -lt "$timeout" -o "$timeout" = "0" ]; then
			let uninitialized_timeout++
			sleep 1;
		else
			echo "SIM not initialized"
			proto_notify_error "$interface" SIM_NOT_INITIALIZED
			proto_block_restart "$interface"
			return 1
		fi
	done

	local uim_state_timeout=0
	local uim_unavail_timeout=0
	while true; do
		if [ -f "/tmp/5gmodem/simwait/$interface" ] && /usr/share/5gmodem/simwait.sh blocked "$interface"; then
			proto_notify_error "$interface" SIM_MISSING
			proto_block_restart "$interface"
			return 1
		fi
		json_load "$(uqmi -s -d "$device" -t 2000 --uim-get-sim-state)"
		json_get_var card_application_state card_application_state

		# empty state means UIM not ready, not illegal; see docs/subsystems/interfaces.md#qmiraw
		if [ -z "$card_application_state" ]; then
			[ -e "$device" ] || return 1
			if [ "$uim_unavail_timeout" -lt "$timeout" ] || [ "$timeout" = "0" ]; then
				let uim_unavail_timeout++
				sleep 1
				continue
			fi
			echo "SIM state unavailable - not power-cycling the SIM"
			proto_notify_error "$interface" SIM_NOT_INITIALIZED
			proto_block_restart "$interface"
			return 1
		fi

		if [ "$card_application_state" = "illegal" ]; then
			echo "SIM in illegal state - Power-cycling SIM"

			uqmi -d "$device" -t 1000 --uim-power-off --uim-slot 1
			sleep 3
			uqmi -d "$device" -t 1000 --uim-power-on --uim-slot 1

			if [ "$uim_state_timeout" -lt "$timeout" ] || [ "$timeout" = "0" ]; then
				let uim_state_timeout++
				sleep 5
				continue
			fi

			proto_notify_error "$interface" SIM_ILLEGAL_STATE
			proto_block_restart "$interface"
			return 1
		else
			break
		fi
	done

	if uqmi -s -d "$device" -t 1000 --uim-get-sim-state | grep -q '"Not supported"\|"Invalid QMI command"' &&
	   uqmi -s -d "$device" -t 1000 --get-pin-status | grep -q '"Not supported"\|"Invalid QMI command"' ; then
		[ -n "$pincode" ] && {
			uqmi -s -d "$device" -t 1000 --verify-pin1 "$pincode" > /dev/null || uqmi -s -d "$device" -t 1000 --uim-verify-pin1 "$pincode" > /dev/null || {
				echo "Unable to verify PIN"
				proto_notify_error "$interface" PIN_FAILED
				proto_block_restart "$interface"
				return 1
			}
		}
	else
		json_load "$(uqmi -s -d "$device" -t 1000 --get-pin-status)"
		json_get_var pin1_status pin1_status
		if [ -z "$pin1_status" ]; then
			json_load "$(uqmi -s -d "$device" -t 1000 --uim-get-sim-state)"
			json_get_var pin1_status pin1_status
		fi
		json_get_var pin1_verify_tries pin1_verify_tries

		case "$pin1_status" in
			disabled)
				echo "PIN verification is disabled"
				;;
			blocked)
				echo "SIM locked PUK required"
				proto_notify_error "$interface" PUK_NEEDED
				proto_block_restart "$interface"
				return 1
				;;
			not_verified)
				[ "$pin1_verify_tries" -lt "3" ] && {
					echo "PIN verify count value is $pin1_verify_tries this is below the limit of 3"
					proto_notify_error "$interface" PIN_TRIES_BELOW_LIMIT
					proto_block_restart "$interface"
					return 1
				}
				if [ -n "$pincode" ]; then
					uqmi -s -d "$device" -t 1000 --verify-pin1 "$pincode" > /dev/null 2>&1 || uqmi -s -d "$device" -t 1000 --uim-verify-pin1 "$pincode" > /dev/null 2>&1 || {
						echo "Unable to verify PIN"
						proto_notify_error "$interface" PIN_FAILED
						proto_block_restart "$interface"
						return 1
					}
				else
					echo "PIN not specified but required"
					proto_notify_error "$interface" PIN_NOT_SPECIFIED
					proto_block_restart "$interface"
					return 1
				fi
				;;
			verified)
				echo "PIN already verified"
				;;
			*)
				echo "PIN status failed (${pin1_status:-sim_not_present})"
				proto_notify_error "$interface" PIN_STATUS_FAILED
				proto_block_restart "$interface"
				return 1
			;;
		esac
		json_cleanup
	fi

	if [ -n "$plmn" ]; then
		json_load "$(uqmi -s -d "$device" -t 1000 --get-plmn)"
		json_get_var plmn_mode mode
		json_get_vars mcc mnc || {
			mcc=0
			mnc=0
		}

		if [ "$plmn" = "0" ]; then
			if [ "$plmn_mode" != "automatic" ]; then
				mcc=0
				mnc=0
				echo "Setting PLMN to auto"
			fi
		elif [ "$mcc" -ne "${plmn:0:3}" -o "$mnc" -ne "${plmn:3}" ]; then
			mcc=${plmn:0:3}
			mnc=${plmn:3}
			echo "Setting PLMN to $plmn"
		else
			mcc=""
			mnc=""
		fi
	fi

	uqmi -s -d "$device" -t 1000 --stop-network 0xffffffff --autoconnect > /dev/null 2>&1
	uqmi -s -d "$device" -t 1000 --set-ip-family ipv6 --stop-network 0xffffffff --autoconnect > /dev/null 2>&1

	uqmi -s -d "$device" -t 1000 --set-device-operating-mode online > /dev/null 2>&1

	uqmi -s -d "$device" -t 1000 --set-data-format raw-ip > /dev/null 2>&1
	uqmi -s -d "$device" -t 1000 --wda-set-data-format raw-ip > /dev/null 2>&1
	json_load "$(uqmi -s -d "$device" -t 1000 --wda-get-data-format)"
	json_get_var dataformat link-layer-protocol

	if [ "$dataformat" = "raw-ip" ]; then

		if [ -f /sys/class/net/$ifname/qmi/raw_ip ]; then
			echo "Device does not support 802.3 mode. Informing driver of raw-ip only for $ifname .."
			echo "Y" > /sys/class/net/$ifname/qmi/raw_ip
		else
			case "$(basename "$(readlink -f "$devpath/driver")"):$mhi_pci" in
				qmi_wwan_[qfs]:*) echo "Driver of $ifname is a vendor fork with fixed raw-ip, no raw_ip attribute needed" ;;
				*:?*) echo "$ifname is an MHI raw-ip interface, no raw_ip attribute needed" ;;
				*)
					echo "Device only supports raw-ip mode but is missing this required driver attribute: /sys/class/net/$ifname/qmi/raw_ip"
					return 1 ;;
			esac
		fi
	fi

	uqmi -s -d "$device" -t 1000 --sync > /dev/null 2>&1

	case "$(uqmi -s -d "$device" -t 3000 --get-serving-system 2>/dev/null | jsonfilter -e '@.registration' 2>/dev/null)" in
		registered|searching) ;;
		*) uqmi -s -d "$device" -t 20000 --network-register > /dev/null 2>&1 ;;
	esac

	if [ -n "$mcc" -a -n "$mnc" ]; then
		uqmi -s -d "$device" -t 1000 --set-plmn --mcc "$mcc" --mnc "$mnc" > /dev/null 2>&1 || {
			echo "Unable to set PLMN"
			proto_notify_error "$interface" PLMN_FAILED
			proto_block_restart "$interface"
			return 1
		}
	fi

	[ -n "$modes" ] && {
		uqmi -s -d "$device" -t 1000 --set-network-modes "$modes" > /dev/null 2>&1
		sleep 3
		uqmi -s -d "$device" -t 30000 --network-scan > /dev/null 2>&1
	}

	echo "Waiting for network registration"
	sleep 5
	local registration_timeout=0
	local serving_system=""
	local registration_state=""
	while true; do
		serving_system="$(uqmi -s -d "$device" -t 1000 --get-serving-system 2>/dev/null)"
		registration_state=$(echo "$serving_system" | jsonfilter -e "@.registration" 2>/dev/null)

		[ "$serving_system" = "\"Invalid QMI command\"" ] && break
		[ "$registration_state" = "registered" ] && break

		if [ "$registration_state" = "searching" ] || [ "$registration_state" = "not_registered" ]; then
			if [ "$registration_timeout" -lt "$timeout" ] || [ "$timeout" = "0" ]; then
				[ "$registration_state" = "searching" ] || {
					echo "Device stopped network registration. Restart network registration"
					uqmi -s -d "$device" -t 20000 --network-register > /dev/null 2>&1
				}
				let registration_timeout++
				sleep 1
				continue
			fi
			echo "Network registration failed, registration timeout reached"
		else
			echo "Network registration failed (reason: '$registration_state')"
		fi

		proto_notify_error "$interface" NETWORK_REGISTRATION_FAILED
		return 1
	done

	echo "Starting network $interface"

	pdptype="$(echo "$pdptype" | awk '{print tolower($0)}')"

	[ "$pdptype" = "ip" -o "$pdptype" = "ipv6" -o "$pdptype" = "ipv4v6" ] || pdptype="ip"

	profile_pdptype="$pdptype"
	[ "$profile_pdptype" = "ip" ] && profile_pdptype="ipv4"
	uqmi -s -d "$device" -t 1000 --modify-profile "3gpp,${profile:-1}" --apn "$apn" --pdp-type "$profile_pdptype" > /dev/null 2>&1

	if [ "$pdptype" = "ip" ]; then
		[ -z "$autoconnect" ] && autoconnect=1
		[ "$autoconnect" = 0 ] && autoconnect=""
	else
		[ "$autoconnect" = 1 ] || autoconnect=""
	fi

	[ "$pdptype" = "ip" -o "$pdptype" = "ipv4v6" ] && {
		cid_4=$(uqmi -s -d "$device" -t 1000 --get-client-id wds)
		if ! [ "$cid_4" -eq "$cid_4" ] 2> /dev/null; then
			echo "Unable to obtain client ID"
			proto_notify_error "$interface" NO_CID
			return 1
		fi

		uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid_4" --set-ip-family ipv4 > /dev/null 2>&1

		pdh_4=$(uqmi -s -d "$device" -t 5000 --set-client-id wds,"$cid_4" \
			--start-network \
			${apn:+--apn $apn} \
			${profile:+--profile $profile} \
			${auth:+--auth-type $auth} \
			${username:+--username $username} \
			${password:+--password $password} \
			${autoconnect:+--autoconnect})

		if ! [ "$pdh_4" -eq "$pdh_4" ] 2> /dev/null; then
			echo "Unable to connect IPv4"
			uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid_4" --release-client-id wds > /dev/null 2>&1
			proto_notify_error "$interface" CALL_FAILED
			return 1
		fi

		qmiraw_connected "$cid_4" || {
			echo "No data link!"
			qmi_wds_stop "$cid_4" "$pdh_4" owned
			proto_notify_error "$interface" CALL_FAILED
			return 1
		}
	}

	[ "$pdptype" = "ipv6" -o "$pdptype" = "ipv4v6" ] && {
		cid_6=$(uqmi -s -d "$device" -t 1000 --get-client-id wds)
		if ! [ "$cid_6" -eq "$cid_6" ] 2> /dev/null; then
			echo "Unable to obtain client ID"
			[ -n "$pdh_4" ] && qmi_wds_stop "$cid_4" "$pdh_4" owned
			proto_notify_error "$interface" NO_CID
			return 1
		fi

		uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid_6" --set-ip-family ipv6 > /dev/null 2>&1

		: "${v6apn:=${apn}}"
		: "${v6profile:=${profile}}"

		pdh_6=$(uqmi -s -d "$device" -t 5000 --set-client-id wds,"$cid_6" \
			--start-network \
			${v6apn:+--apn $v6apn} \
			${v6profile:+--profile $v6profile} \
			${auth:+--auth-type $auth} \
			${username:+--username $username} \
			${password:+--password $password} \
			${autoconnect:+--autoconnect})

		if ! [ "$pdh_6" -eq "$pdh_6" ] 2> /dev/null; then
			echo "Unable to connect IPv6"
			uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid_6" --release-client-id wds > /dev/null 2>&1
			[ -n "$pdh_4" ] && qmi_wds_stop "$cid_4" "$pdh_4" owned
			proto_notify_error "$interface" CALL_FAILED
			return 1
		fi

		qmiraw_connected "$cid_6" --set-ip-family ipv6 || {
			echo "No data link!"
			qmi_wds_stop "$cid_6" "$pdh_6" owned
			qmi_wds_stop "$cid_4" "$pdh_4" owned
			proto_notify_error "$interface" CALL_FAILED
			return 1
		}
	}

	qmiraw_prepare || {
		proto_notify_error "$interface" CALL_FAILED
		return 1
	}
	echo "Setting up $ifname"
	proto_init_update "$ifname" 1
	proto_set_keep 1
	proto_add_data
	[ -n "$pdh_4" ] && {
		json_add_string "cid_4" "$cid_4"
		json_add_string "pdh_4" "$pdh_4"
	}
	[ -n "$pdh_6" ] && {
		json_add_string "cid_6" "$cid_6"
		json_add_string "pdh_6" "$pdh_6"
	}
	proto_close_data
	proto_send_update "$interface"

	local zone="$(fw3 -q network "$interface" 2>/dev/null)"

	[ -n "$pdh_6" ] && {
		if [ -z "$dhcpv6" -o "$dhcpv6" = 0 ]; then
			proto_init_update "$ifname" 1
			proto_set_keep 1
			proto_add_ipv6_address "$ip_6" "128"
			proto_add_ipv6_prefix "${ip_6}/${ip_prefix_length}"
			[ -z "$gateway_6" ] || proto_add_ipv6_route "$gateway_6" "128"
			[ "$defaultroute" = 0 ] || proto_add_ipv6_route "::0" 0 "$gateway_6" "" "" "${ip_6}/${ip_prefix_length}"
			[ "$peerdns" = 0 ] || {
				proto_add_dns_server "$dns1_6"
				proto_add_dns_server "$dns2_6"
			}
			[ -n "$zone" ] && {
				proto_add_data
				json_add_string zone "$zone"
				proto_close_data
			}
			proto_send_update "$interface"
		else
			json_init
			json_add_string name "${interface}_6"
			json_add_string ifname "@$interface"
			[ "$pdptype" = "ipv4v6" ] && json_add_string iface_464xlat "0"
			json_add_string proto "dhcpv6"
			[ -n "$ip6table" ] && json_add_string ip6table "$ip6table"
			proto_add_dynamic_defaults
			json_add_string extendprefix 1
			[ "$delegate" = "0" ] && json_add_boolean delegate "0"
			[ "$sourcefilter" = "0" ] && json_add_boolean sourcefilter "0"
			[ -n "$zone" ] && json_add_string zone "$zone"
			json_close_object
			ubus call network add_dynamic "$(json_dump)"
		fi
	}

	if [ -n "$pdh_4" ]; then
		if [ "$dhcp" = 0 ]; then
			proto_init_update "$ifname" 1
			proto_set_keep 1
			proto_add_ipv4_address "$ip_4" "$subnet_4"
			[ -z "$gateway_4" ] || proto_add_ipv4_route "$gateway_4" "32"
			[ "$defaultroute" = 0 ] || proto_add_ipv4_route "0.0.0.0" 0 "$gateway_4"
			[ "$peerdns" = 0 ] || {
				proto_add_dns_server "$dns1_4"
				proto_add_dns_server "$dns2_4"
			}
			[ -n "$zone" ] && {
				proto_add_data
				json_add_string zone "$zone"
				proto_close_data
			}
			proto_send_update "$interface"
		else
			json_init
			json_add_string name "${interface}_4"
			json_add_string ifname "@$interface"
			json_add_string proto "dhcp"
			[ -n "$ip4table" ] && json_add_string ip4table "$ip4table"
			proto_add_dynamic_defaults
			[ -n "$zone" ] && json_add_string zone "$zone"
			json_close_object
			ubus call network add_dynamic "$(json_dump)"
		fi
	fi
}

qmi_wds_stop() {
	local cid="$1"
	local pdh="$2"

	[ -n "$cid" ] || return

	# Setup rollback must not stop other clients or the surviving family.
	[ "$3" = owned ] || uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid" \
		--stop-network 0xffffffff \
		--autoconnect > /dev/null 2>&1

	[ -n "$pdh" ] && {
		uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid" \
			--stop-network "$pdh" > /dev/null 2>&1
	}

	uqmi -s -d "$device" -t 1000 --set-client-id wds,"$cid" \
		--release-client-id wds > /dev/null 2>&1
}

proto_qmiraw_teardown() {
	local interface="$1"

	local modem_path device devpath cid_4 pdh_4 cid_6 pdh_6
	json_get_vars device devpath modem_path

	[ -n "$ctl_device" ] && device=$ctl_device
	case "$device" in
		/dev/wwan*qmi*)
			[ -n "$modem_path" ] || modem_path=$(uci -q get "network.$interface.modem_path")
			case "$modem_path" in
				*.remoteproc)
					proto_kill_command "$interface"
					return ;;
			esac ;;
	esac

	if [ -n "$devpath" ]; then
		local usbmisc_or_wwan_path
		for usbmisc_or_wwan_path in \
		    "$devpath"/usbmisc/cdc-wdm* \
		    "$devpath"/*/usbmisc/cdc-wdm* \
		    "$devpath"/*/wwan[0-9]*/wwan[0-9]*qmi* \
		    "$devpath"/*/*/wwan[0-9]*/wwan[0-9]*qmi*; do
			[ -e "$usbmisc_or_wwan_path" ] || continue
			device="/dev/${usbmisc_or_wwan_path##*/}"
			break
		done
	fi

	echo "Stopping network $interface"

	json_load "$(ubus call network.interface.$interface status)"
	json_select data
	json_get_vars cid_4 pdh_4 cid_6 pdh_6

	qmi_wds_stop "$cid_4" "$pdh_4"
	qmi_wds_stop "$cid_6" "$pdh_6"

	proto_init_update "*" 0
	proto_send_update "$interface"
}

[ -n "$INCLUDE_ONLY" ] || {
	add_protocol qmiraw
}
