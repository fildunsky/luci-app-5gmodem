#!/bin/sh
# Called only by the LuCI admin action. Resolve both ends here, not in JS.
umask 077
RES=/usr/share/5gmodem
. "$RES/lib.sh"
path=$1
printf '%s\n' "$path" | grep -Eq '^[0-9]+-[0-9]+(\.[0-9]+)*$' || exit 1
[ "$path" = "$(uci -q get '5gmodem.@5gmodem[0].active_modem')" ] || exit 1
node=/sys/bus/usb/devices/$path
number=$(cat "$node/devnum") || exit 1
sec=$(secname "$path")
kind=$(uci -q get "5gmodem.$sec.kind")
case "$kind" in
	tether) net=$(openstick_netdev "$node" enroll) || exit 1 ;;
	hilink)
		. "$RES/msw/hilink.sh"
		net=$(hilink_netdev "$path") || exit 1 ;;
	*) exit 1 ;;
esac
case "$net" in ''|*[!0-9a-zA-Z_.-]*) exit 1 ;; esac
[ ! -e "/sys/class/net/$net/master" ] || exit 1
[ "$(readlink -f "/sys/class/net/$net/device/..")" = "$(readlink -f "$node")" ] || exit 1
case "$(basename "$(readlink "/sys/class/net/$net/device/driver")")" in
	cdc_ether|cdc_ncm|rndis_host|huawei_cdc_ncm) ;;
	*) exit 1 ;;
esac

lan=$(ubus call network.interface.lan status | jsonfilter -e '@.l3_device')
case "$lan" in ''|*[!0-9a-zA-Z_.-]*) exit 1 ;; esac
[ "$lan" != "$net" ] || exit 1
cidr() { ip -4 addr show dev "$1" | awk '/inet / {print $2; exit}'; }
local_addr=$(cidr "$lan")
usb_addr=$(cidr "$net")
gateway=$(ip -4 route show dev "$net" | awk '$1=="default" && $2=="via" {print $3; exit}')
if [ -z "$gateway" ]; then
	case "$usb_addr" in */24) gateway=${usb_addr%.*}.1 ;; *) exit 1 ;; esac
fi
[ -n "$local_addr" ] && [ -n "$usb_addr" ] || exit 1
# The stock LuCI web server runs a separate, short-lived CGI instance. Only
# the launcher is in its document root. No changes to UCI, firewall or routes.
run=/var/run/5gmodem-windows
mkdir -p "$run" || exit 1
dir=$(mktemp -d "$run/$path.XXXXXX") || exit 1
ticket=$dir/result
serve() {
	server=
	trap 'exit 1' HUP TERM INT
	trap 'if [ -n "$server" ]; then kill "$server" 2>/dev/null; wait "$server" 2>/dev/null; fi
	      rm -f "$dir/www/relay" "$dir/state" "$dir/peer" "$ticket" "$ticket.tmp"
	      rmdir "$dir/claimed" 2>/dev/null; rmdir "$dir/www" "$dir"' EXIT
	mkdir "$dir/www" || exit 1
	printf '#!/bin/sh\numask 077\nexec %s %s/usb-window.uc\n' "$(command -v ucode)" "$RES" > "$dir/www/relay"
	chmod 755 "$dir/www/relay" || exit 1
	printf '%s' "$dir" > "$run/$path" || exit 1
	for attempt in 1 2 3; do
		port=$(ucode "$RES/usb-window.uc" prepare "$dir" "$path" "$number" "$lan" "$local_addr" "$net" "$usb_addr" "$gateway" "$kind") || exit 1
		uhttpd -f -c /dev/null -p "${local_addr%/*}:$port" -h "$dir/www" -S -D \
			-x /relay -y /=/relay -n 4 -N 12 -t 15 -T 10 &
		server=$!
		sleep 1
		kill -0 "$server" 2>/dev/null && break
		server=
	done
	[ -n "$server" ] || exit 1
	ucode "$RES/usb-window.uc" watch "$dir"
}
(exec </dev/null >/dev/null 2>&1; serve; exit) &
worker=$!
for i in 1 2 3 4 5 6 7; do
	sleep 1
	if [ -s "$ticket" ]; then cat "$ticket"; rm -f "$ticket"; exit; fi
	kill -0 "$worker" 2>/dev/null || break
done
exit 1
