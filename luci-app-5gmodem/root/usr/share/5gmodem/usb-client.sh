# Sourced by openstick.sh after resolving the physical USB path and lease.
# This directory is outside public telemetry, UCI exports and diagnostic logs.
pair_dir=/etc/5gmodem-private/usb
binding="$pair_dir/$sec.json"
helper="$RES/usb-client.uc"
vp="$(cat "$node/idVendor"):$(cat "$node/idProduct")"
origin="http://$gateway"
paired=
if [ "$action" = client ]; then
	if [ -s "$binding" ]; then
		id=$(jsonfilter -i "$binding" -e '@.id') || exit 1
		printf '{"saved":true,"peer":"%s"}\n' "$id"
	else echo '{"saved":false}'; fi
	exit 0
fi
if [ "$action" = forget ]; then
	rm -f "$binding" "$base/peer" "$base/cookies" "$base/csrf" "$base/status" "$base/stamp" || exit 1
	uci -q delete "5gmodem.$sec.usb_paired"
	uci -q commit 5gmodem
	echo '{"ok":true}'
	exit 0
fi
if [ "$action" = join ]; then
	[ ! -e "$binding" ] && [ "${#3}" = 32 ] || exit 1
	case "$3" in *[!0-9a-f]*) exit 1 ;; esac
	pin=$(printf '%s' "$3" | cut -c1-24)
	code=${3#"$pin"}
	mkdir -p "$pair_dir" || exit 1
	chmod 700 "$pair_dir" || exit 1
	origin="https://$gateway:9443"
	# Only fetch the public leaf on this first request. All following
	# requests check the pinned leaf and its IP before sending anything.
	curl -q --noproxy '*' --interface "$net" --connect-timeout 3 --max-time 8 --max-filesize 24576 \
		-fsk "$origin/api/certificate" -o "$work/public" || exit 1
	ucode "$helper" cert "$work/der" <"$work/public" >"$work/leaf" || exit 1
	[ "$(sha256sum <"$work/der" | cut -c1-24)" = "$pin" ] || exit 1
	[ "$(cat "$node/devnum")" = "$devnum" ] || exit 1
	printf '{"code":"%s","name":"OpenWrt"}' "$code" |
		curl -q --noproxy '*' --interface "$net" --connect-timeout 3 --max-time 10 --max-filesize 4096 \
			--cacert "$work/leaf" -fs -H 'Content-Type: application/json' -H "Origin: $origin" \
			--data-binary @- "$origin/api/pair" -o "$work/paired" || exit 1
	ucode "$helper" save "$gateway" "$work/leaf" "$vp" <"$work/paired" >"$binding.tmp" &&
		mv "$binding.tmp" "$binding" || exit 1
	uci -q set "5gmodem.$sec.usb_paired=1" && uci -q commit 5gmodem
	echo '{"ok":true}'
	exit 0
fi
if [ -s "$binding" ]; then
	case "$action" in snapshot|bands|native|at|setbands|setmode|smsread|smscount) ;; *) exit 1 ;; esac
	ucode "$helper" load "$gateway" "$work/leaf" "$vp" <"$binding" >"$work/login" || exit 1
	origin="https://$gateway:9443"
	paired=1
	login=usb
	password=$(sha256sum <"$binding")
else
	login=$(uci -q get "5gmodem.$sec.web_user")
	password=$(uci -q get "5gmodem.$sec.web_pass")
	[ -n "$password" ] || exit 1
	login=${login:-root}
fi
