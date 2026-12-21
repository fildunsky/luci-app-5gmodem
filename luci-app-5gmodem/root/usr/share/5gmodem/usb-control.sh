#!/bin/sh
# Admin actions from the local LuCI session only. Never accept a destination
# address or a port from the browser.
set -eu
umask 077
RES=/usr/share/5gmodem
dir=/etc/5gmodem/usb-api
svc=/etc/init.d/5gmodem-api
run=/var/run/5gmodem-api
action=${1:-status}
case "$action" in
	window) exec "$RES/usb-window.sh" "${2:-}" ;;
	status|enable|disable|issue|revoke|cancel) ;;
	join|forget|client)
		case "${2:-}" in ''|*[!0-9.-]*) exit 1 ;; esac
		exec "$RES/openstick.sh" "$2" "$action" "${3:-}" ;;
	*) exit 1 ;;
esac
usb=
for p in /sys/class/net/usb[0-9]* /sys/class/net/rndis[0-9]* /sys/class/net/ncm[0-9]* /sys/class/net/ecm[0-9]*; do
	[ -d "$p" ] && [ ! -e "$p/device/../idVendor" ] || continue
	[ -z "$usb" ] || { echo '{"error":"ambiguous"}'; exit; }
	usb=${p##*/}
done
if [ "$action" = disable ]; then
	"$svc" disable || :
	"$svc" stop || :
	rm -f "$run/pending"
	echo '{"enabled":false}'
	exit
fi
# Only offer LAN when no gadget is present. Never migrate an existing USB pairing.
lan=false
if [ -z "$usb" ] && [ "$action" != revoke ]; then
	if [ -s "$dir/peer.json" ]; then
		case "$(jsonfilter -i "$dir/peer.json" -e '@.usb')" in lan:*) ;; *) echo '{}'; exit ;; esac
	fi
	link=$(ubus call network.interface.lan status 2>/dev/null | jsonfilter -e '@.l3_device' || :)
	case "$link" in ''|*[!a-zA-Z0-9_.-]*) echo '{}'; exit ;; esac
	[ -d "/sys/class/net/$link" ] || { echo '{}'; exit; }
	usb="lan:$link"
	lan=true
fi
if ! ucode -e 'require("digest");require("fs")' 2>/dev/null; then
	echo '{"error":"modules"}'; exit
fi
if [ "$action" = enable ]; then
	link=${usb#lan:}
	if [ -L "/sys/class/net/$usb/master" ]; then link=$(basename "$(readlink "/sys/class/net/$usb/master")"); fi
	addr=$(ip -4 addr show dev "$link" | awk '/inet / {split($2,a,"/");print a[1];exit}')
	case "$addr" in 10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;; *) exit 1 ;; esac
	mkdir -p "$dir"
	chmod 700 "$dir"
	if [ ! -s "$dir/peer.json" ]; then
		command -v openssl >/dev/null || { echo '{"error":"openssl"}'; exit; }
		openssl req -new -x509 -newkey rsa:2048 -nodes -days 3650 -subj '/CN=5gmodem USB' \
			-addext "subjectAltName=IP:$addr" -addext "basicConstraints=critical,CA:FALSE" \
			-keyout "$dir/key.tmp" -outform DER -out "$dir/cert.der" 2>/dev/null
		openssl rsa -in "$dir/key.tmp" -traditional -outform DER -out "$dir/key.der" 2>/dev/null
		rm -f "$dir/key.tmp"
		printf '{"usb":"%s","address":"%s"}\n' "$usb" "$addr" >"$dir/peer.tmp"
		mv "$dir/peer.tmp" "$dir/peer.json"
	else
		[ "$(jsonfilter -i "$dir/peer.json" -e '@.address')" = "$addr" ] &&
			[ "$(jsonfilter -i "$dir/peer.json" -e '@.usb')" = "$usb" ] || exit 1
	fi
	"$svc" enable
	"$svc" restart
fi
if [ ! -s "$dir/peer.json" ]; then printf '{"enabled":false,"lan":%s}\n' "$lan"; exit; fi
mkdir -p "$run"
chmod 700 "$run"
case "$action" in
	issue|cancel) "$svc" enabled; exec ucode "$RES/usb-control.uc" "$action" ;;
	revoke) exec ucode "$RES/usb-control.uc" revoke "${2:-}" ;;
esac
enabled=false
if "$svc" enabled && "$svc" running >/dev/null 2>&1; then enabled=true; fi
peers=$(ucode "$RES/usb-control.uc" list)
printf '{"enabled":%s,"lan":%s,"peers":%s}\n' "$enabled" "$lan" "$peers"
