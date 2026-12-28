#!/bin/sh
# netifd command for the integrated MSM8916 only. rpmsg destroys the WDS
# client on last close, so fd 5 stays open until netifd tears us down.
. /lib/functions.sh
. /lib/netifd/netifd-proto.sh
. /usr/share/5gmodem/lib.sh

bam_resolve() {
	local node d
	[ "$(soc_modem_vidpid)" = 05c6:8916 ] || return 1
	node=$(soc_modem_node "$path") || return 1
	[ -n "$node" ] && [ -c "$dev" ] || return 1
	case "$(readlink -f "/sys/class/wwan/${dev##*/}/device")" in "$node"/wwan/*) ;; *) return 1 ;; esac
	net=
	for d in /sys/class/net/wwan*; do
		case "$(readlink -f "$d/device")" in "$node"/*) ;; *) continue ;; esac
		[ "$(basename "$(readlink -f "$d/device/driver")")" = bam-dmux ] || continue
		[ "$(cat "$d/dev_port")" = 0 ] && [ "$(cat "$d/type")" = 519 ] || continue
		[ -z "$net" ] || return 1
		net=${d##*/}
	done
	[ -n "$net" ]
}

bam_claim() {
	local i
	if ! pidof ModemManager >/dev/null && ! /etc/init.d/modemmanager enabled 2>/dev/null; then
		return 0
	fi
	# Wait for the SoC object on boot. Never inhibit a USB modem by index.
	for i in $(seq 1 45); do
		if pidof ModemManager >/dev/null; then
			mmcli --inhibit-device=qcom-soc >"$tmp/mm" 2>&1 7>&- &
			holder=$!
			sleep 1
			if kill -0 "$holder" 2>/dev/null && grep -q 'successfully inhibited' "$tmp/mm"; then
				return 0
			fi
			kill "$holder" 2>/dev/null
			wait "$holder" 2>/dev/null
			holder=
		else
			sleep 1
		fi
	done
	return 1
}

bam_owner() {
	# After remoteproc recovery the pathname can refer to a new endpoint.
	[ "$dev" -ef "/proc/$$/fd/5" ] || return 1
	if [ -n "$holder" ]; then kill -0 "$holder" 2>/dev/null
	else ! pidof ModemManager >/dev/null; fi
}

bam_q() {
	bam_owner || return 1
	timeout -s INT 35 qmicli -d "$dev" "$@" 2>/dev/null
}

bam_wds() {
	bam_q --client-cid="$cid" --client-no-release-cid "$@"
}

bam_finish() {
	trap '' TERM INT
	if [ -n "$opened" ] && bam_owner; then
		if [ -n "$locked" ] || flock -n 8; then
			if [ -n "$pdh" ]; then
				bam_q --client-cid="$cid" --wds-stop-network="$pdh" >/dev/null
			elif [ -n "$cid" ]; then
				bam_q --client-cid="$cid" --wds-noop >/dev/null
			fi
			[ "$old" != 802-3 ] || bam_q --wda-set-data-format=802-3 >/dev/null
		fi
		exec 5>&-
	fi
	if [ -n "$holder" ]; then kill "$holder" 2>/dev/null; wait "$holder" 2>/dev/null; fi
	rm -f "$tmp/mm"; rmdir "$tmp"
}

bam_ip() {
	awk -v key="$1:" '$1=="IPv4" && index($0,key) {
		if (split($NF,a,/[.]/)!=4 || a[1]<1 || a[1]==127 || a[1]>=224) exit 1
		for (i=1;i<=4;i++) if (a[i]!~/^[0-9]+$/ || a[i]+0>255) exit 1
		print $NF; exit
	}'
}

bam_ready() {
	local mode serving i
	# At boot rpmsg may be present before DMS accepts mode changes.
	for i in 1 2 3 4 5; do
		mode=$(bam_q --dms-get-operating-mode) || mode=
		case "$mode" in *"HW restricted: 'yes'"*) return 1 ;; esac
		case "$mode" in
			*"Mode: 'online'"*) break ;;
			*"Mode: 'shutting-down'"*|*"Mode: 'low-power'"*|*"Mode: 'offline'"*)
				bam_q --dms-set-operating-mode=online >/dev/null && break ;;
			*"Mode:"*) return 1 ;;
		esac
		[ "$i" != 5 ] || return 1
		sleep 3
	done
	for i in $(seq 1 20); do
		serving=$(bam_q --nas-get-serving-system) || serving=
		case "$serving" in *"PS: 'attached'"*) return 0 ;; esac
		sleep 2
	done
	return 1
}

bam_connect() {
	local reply ip dns label
	old=$(bam_q --wda-get-data-format | awk -F"'" '/Link layer protocol:/{print $2}')
	case "$old" in
		802-3) bam_q --wda-set-data-format=raw-ip | grep -q "Link layer protocol: 'raw-ip'" || return 1 ;;
		raw-ip) ;;
		*) return 1 ;;
	esac
	reply=$(bam_q --wds-bind-data-port=a2-mux-rmnet0 --client-no-release-cid) || return 1
	cid=$(printf '%s\n' "$reply" | sed -n "s/.*CID: *'\([0-9]*\)'.*/\1/p")
	[ -n "$cid" ] || return 1
	bam_wds --wds-set-ip-family=4 >/dev/null || return 1
	reply=$(bam_wds --wds-start-network="${apn:+apn=$apn,}ip-type=4") || return 1
	pdh=$(printf '%s\n' "$reply" | sed -n "s/.*Packet data handle: *'\([0-9]*\)'.*/\1/p")
	[ -n "$pdh" ] || return 1
	reply=$(bam_wds --wds-get-current-settings) || return 1
	ip=$(printf '%s\n' "$reply" | bam_ip 'IPv4 address')
	case "$ip" in ''|0.0.0.0|*[!0-9.]*) return 1 ;; esac
	proto_init_update "$net" 1
	proto_add_ipv4_address "$ip" 32
	[ "$route" = 0 ] || proto_add_ipv4_route 0.0.0.0 0
	if [ "$peer" != 0 ]; then
		for label in primary secondary; do
			dns=$(printf '%s\n' "$reply" | bam_ip "IPv4 $label DNS")
			case "$dns" in ''|0.0.0.0|*[!0-9.]*) continue ;; esac
			proto_add_dns_server "$dns"
		done
	fi
	proto_send_update "$iface"
}

bam_fail() {
	proto_notify_error "$iface" "$1"
	# netifd immediately restarts a failed command. Bound the retry rate
	# even when registration, SIM or the control device is unavailable.
	sleep 12 5>&- 7>&- 8>&- & wait $!
	exit 1
}

export LC_ALL=C
iface=$1 dev=$2 path=$3 route=$4 peer=$5
case "$path" in *.remoteproc) ;; *) exit 1 ;; esac
printf '%s\n' "$dev" | grep -Eq '^/dev/wwan[0-9]+qmi[0-9]+$' || exit 1
command -v qmicli >/dev/null && command -v timeout >/dev/null || bam_fail MISSING_TOOLS
[ "$(uci -q get "network.$iface.proto")" = qmiraw ] &&
[ "$(uci -q get "network.$iface.device")" = "$dev" ] &&
[ "$(uci -q get "network.$iface.modem_path")" = "$path" ] || exit 1
apn=$(uci -q get "network.$iface.apn")
case "$apn" in *[!A-Za-z0-9._-]*) bam_fail INVALID_APN ;; esac
umask 077
exec 7>/var/lock/5gmodem_bam.lock
flock -n 7 || bam_fail QMI_BUSY
tmp=$(mktemp -d) || exit 1
cid= pdh= old= holder= opened= locked=
trap bam_finish EXIT
trap 'exit 0' TERM INT
for i in $(seq 1 30); do bam_resolve && break; sleep 1; done
bam_resolve || bam_fail NO_DEVICE
bam_claim || bam_fail MM_BUSY
exec 8>"/var/lock/5gmodem_qmi_${dev##*/}.lock"
flock -n 8 || bam_fail QMI_BUSY
locked=1
exec 5<"$dev"
opened=1
bam_ready || bam_fail NOT_REGISTERED
bam_connect || bam_fail QMI_FAILED
flock -u 8
locked=
# Only an explicit WDS disconnect should end a session. A busy port,
# missing response or filtered Internet probe cannot establish that.
while bam_owner; do
	sleep 20 5>&- 7>&- 8>&- & wait $!
	flock -n 8 || continue
	locked=1
	status=$(bam_wds --wds-get-packet-service-status) || status=
	case "$status" in *"Connection status: 'disconnected'"*) break ;; esac
	flock -u 8
	locked=
done
exit 1
