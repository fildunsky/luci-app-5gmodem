#!/bin/sh

RES=/usr/share/5gmodem
. "$RES/lib.sh"
openstick_api_available || exit 1
. /usr/share/libubox/jshn.sh

path=$1
action=$2
printf '%s\n' "$path" | grep -Eq '^[0-9]+-[0-9]+(\.[0-9]+)*$' || exit 1
enroll=
case "${action}" in client|join|forget) enroll=enroll ;; esac
node="/sys/bus/usb/devices/$path"
net=$(openstick_netdev "$node" "$enroll") || exit 1
sec=$(secname "$path")
iface=$(uci -q get "5gmodem.$sec.network")
status=""
[ -z "$iface" ] || status=$(ubus call "network.interface.$iface" status 2>/dev/null)
if [ "$(jsonfilter -s "$status" -e '@.l3_device')" != "$net" ]; then
	iface=$(ubus call network.interface dump 2>/dev/null |
		jsonfilter -e "@.interface[@.l3_device=\"$net\"].interface" 2>/dev/null | head -1)
	[ -n "$iface" ] || exit 1
	status=$(ubus call "network.interface.$iface" status 2>/dev/null)
fi
[ "$(jsonfilter -s "$status" -e '@.l3_device')" = "$net" ] || exit 1
gateway=$(jsonfilter -s "$status" -e '@.route[@.target="0.0.0.0"].nexthop' | head -1)
case "$gateway" in ''|*[!0-9.]*|0.0.0.0) exit 1 ;; esac
ipaddr=$(jsonfilter -s "$status" -e '@["ipv4-address"][0].address')
[ -n "$ipaddr" ] || exit 1

base="/tmp/5gmodem/openstick_$(snap_key "$path")"
umask 077
mkdir -p "$base" || exit 1
exec 8>"$base/lock"
if ! flock -n 8; then
	sleep 1
	flock -n 8 || exit 1
fi
work=$(mktemp -d "$base/request.XXXXXX") || exit 1
trap 'rm -rf "$work"' EXIT
trap 'exit 143' HUP INT TERM

devnum=$(cat "$node/devnum") || exit 1
. "$RES/usb-client.sh"
fingerprint=$(printf '%s\n' "$devnum" "$net" "$gateway" "$login" "$password" | sha256sum | cut -d' ' -f1)
identity=$(cat "$base/peer" 2>/dev/null)
if [ "$identity" != "$fingerprint" ]; then
	rm -f "$base/cookies" "$base/csrf" "$base/failed" "$base/status" "$base/stamp" "$base/in.json" "$base/out.json"
	printf '%s\n' "$fingerprint" > "$base/peer" || exit 1
fi
api() {
	local method="$1" endpoint="$2" payload="${3:-}" limit="${4:-8}"
	set -- -q --noproxy '*' --interface "$net" --connect-timeout 2 --max-time "$limit" --max-filesize 524288 		-sS -o "$work/body" -w '%{http_code}' -b "$base/cookies" -c "$work/cookies" 		-H 'Accept: application/json' "$origin/api/$endpoint"
	if [ -n "$paired" ]; then
		set -- "$@" --cacert "$work/leaf"
		if [ "$method" = POST ] && [ "$endpoint" != login ]; then
			payload=$(printf '%s' "$payload" | ucode "$helper" csrf "$base/csrf") || return 1
		fi
	fi
	if [ "$method" = POST ]; then
		set -- "$@" -H 'Content-Type: application/json' -H "Origin: $origin" -H "Referer: $origin/"
		[ "$endpoint" = login ] || set -- "$@" -H "@$base/csrf"
		http=$(printf '%s' "$payload" | curl "$@" --data-binary @- 2>/dev/null) || return 1
	else
		http=$(curl "$@" 2>/dev/null) || return 1
	fi
	case "$http" in 2??) mv -f "$work/cookies" "$base/cookies"; return 0 ;; esac
	return 1
}

sign_in() {
	local now failed token
	now=$(uptime_s)
	failed=$(cat "$base/failed" 2>/dev/null)
	case "$failed" in ''|*[!0-9]*) ;; *) [ "$((now - failed))" -ge 30 ] || return 1 ;; esac
	local payload
	if [ -n "$paired" ]; then
		payload=$(cat "$work/login") || return 1
	else
		json_init
		json_add_string login "$login"
		json_add_string password "$password"
		payload=$(json_dump)
	fi
	if api POST login "$payload"; then
		token=$(jsonfilter -i "$work/body" -e '@.csrf')
		case "$token" in ''|*[!A-Za-z0-9._~+/=-]*) return 1 ;; esac
		printf 'X-CSRF-Token: %s\n' "$token" > "$base/csrf"
		rm -f "$base/failed"
		return 0
	fi
	case "$http" in 401|403|429) printf '%s\n' "$now" > "$base/failed" ;; esac
	return 1
}

request() {
	[ -s "$base/csrf" ] && [ -s "$base/cookies" ] || sign_in || return 1
	api "$@" && return 0
	# Retry only when the server explicitly rejects an expired login.
	[ "$http" = 401 ] || return 1
	rm -f "$base/csrf" "$base/cookies"
	sign_in && api "$@"
}

modem_status() {
	local now then
	now=$(uptime_s)
	then=$(cat "$base/stamp" 2>/dev/null)
	case "$then" in ''|*[!0-9]*) then=0 ;; esac
	if [ "$1" != fresh ] && [ -s "$base/status" ] && [ "$now" -ge "$then" ] && [ "$((now - then))" -lt 4 ]; then
		return 0
	fi
	request GET status || return 1
	cp "$work/body" "$base/status" && printf '%s\n' "$now" > "$base/stamp"
}

band_mask() {
	ucode "$RES/openstick-api.uc" band-mask "$@" < "$base/status"
}

set_bands() {
	local wanted actual attempt
	[ -n "$1$2" ] || return 1
	modem_status fresh || return 1
	wanted=$(band_mask "$1" "$2") || return 1
	actual=$(band_mask) || return 1
	[ "$actual" != "$wanted" ] || return 0
	rm -f "$base/stamp"
	request POST bands "$wanted" 25 || return 1
	# ModemManager may still report the old mask immediately after the write.
	# Retry the uncached read once, never the write.
	for attempt in 1 2; do
		[ "$attempt" = 1 ] || sleep 1
		modem_status fresh && actual=$(band_mask) && [ "$actual" = "$wanted" ] && return 0
	done
	return 1
}

case "$action" in
	at)
		[ -n "$paired" ] && modem_status || exit 1
		[ "$(jsonfilter -i "$base/status" -e '@.modem.at_supported')" = true ] || exit 1
		json_init
		json_add_string command "$3"
		request POST at "$(json_dump)" 30 || exit 1
		jsonfilter -i "$work/body" -e '@.reply' ;;
	native)
		[ -n "$paired" ] && modem_status || exit 1
		ucode "$helper" native "$3" < "$base/status" || exit $?
		shift 2
		payload=$(ucode "$helper" encode "$@" </dev/null) || exit 1
		request POST native-bands "$payload" 35 || exit 1
		ucode "$helper" value < "$work/body" || exit 1 ;;
	snapshot|bands)
		ipaddr6=""
		if [ "$action" = snapshot ]; then
			ipaddr6=$(ip -6 addr show dev "$net" scope global 2>/dev/null | awk '/inet6 / && !/tentative|deprecated/ {split($2,a,"/"); print a[1]; exit}')
			[ -n "$ipaddr6" ] || ipaddr6=$(jsonfilter -s "$status" -e '@["ipv6-address"][0].address' 2>/dev/null)
			[ -n "$ipaddr6" ] || ipaddr6=$(ubus call "network.interface.${iface}6" status 2>/dev/null | jsonfilter -e '@["ipv6-address"][0].address' 2>/dev/null)
		fi
		modem_status && ucode "$RES/openstick-api.uc" "$action" "" "$path" "$iface" "$net" "$gateway" "$ipaddr" "$ipaddr6" "${paired:+$vp}" < "$base/status" ;;
	setbands)
		set_bands "$3" "$4" || exit 1
		echo ok ;;
	setmode)
		case "$3" in 1) mode=auto ;; 8) mode=2g ;; 2) mode=3g ;; 4) mode=4g ;; *) exit 1 ;; esac
		rm -f "$base/stamp"
		modem_status || exit 1
		jsonfilter -i "$base/status" -e '@.modem.available[*]' | grep -qxF "$mode" || exit 1
		request POST radio "{\"mode\":\"$mode\"}" 25 || exit 1
		rm -f "$base/stamp"
		echo ok ;;
	smsread|smscount)
		direction=in; [ "$3" != out ] || direction=out
		endpoint=sms; [ "$direction" != out ] || endpoint=sms/outgoing
		request GET "$endpoint" "" 18 || exit 1
		if [ "$action" = smscount ]; then
			count=$(ucode "$RES/openstick-api.uc" count < "$work/body") || exit 1
			printf '<LocalInbox>%s</LocalInbox><LocalStore>ME</LocalStore>\n' "$count"
		else
			ucode "$RES/openstick-api.uc" sms "$direction" "$work/ids" < "$work/body" > "$work/messages" &&
				mv -f "$work/ids" "$base/$direction.json" && cat "$work/messages"
		fi ;;
	smssend)
		case "$3" in ''|*[!0-9+]*) exit 1 ;; esac
		[ -n "$4" ] && [ "${#3}" -le 24 ] && [ "${#4}" -le 8192 ] || exit 1
		json_init
		json_add_string number "$3"
		json_add_string text "$4"
		if request POST sms/send "$(json_dump)" 20; then echo '{"success":true}'
		else echo '{"success":false}'; exit 1; fi ;;
	smsdel)
		case "$3" in ''|*[!0-9]*) exit 1 ;; esac
		[ "${#3}" -le 10 ] || exit 1
		direction=in; [ "$3" -le 1000000000 ] || direction=out
		id=$(jsonfilter -i "$base/$direction.json" -e "@[\"$3\"]" 2>/dev/null)
		[ -n "$id" ] || exit 1
		json_init
		json_add_string id "$id"
		if request POST sms/delete "$(json_dump)" 18; then echo '{"success":true}'
		else echo '{"success":false}'; exit 1; fi ;;
	ussd)
		case "$3" in initiate|respond)
			case "$4" in ''|*[!0-9*#+]*) exit 1 ;; esac
			[ "${#4}" -le 64 ] || exit 1 ;;
		cancel) ;;
		*) exit 1 ;;
		esac
		json_init
		json_add_string action "$3"
		json_add_string code "$4"
		request POST ussd "$(json_dump)" 50 && cat "$work/body" ;;
	gps-status)
		request GET gps "" 8 && cat "$work/body" ;;
	gps-on|gps-off)
		request POST gps "{\"action\":\"${action#gps-}\"}" 26 && cat "$work/body" ;;
	*) exit 1 ;;
esac
