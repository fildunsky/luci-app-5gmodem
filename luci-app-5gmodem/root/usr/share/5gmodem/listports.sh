#!/bin/sh

[ -r /usr/share/5gmodem/notmodem.sh ] && . /usr/share/5gmodem/notmodem.sh

esc() { echo "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }

first=1
printf '{'
for t in /dev/ttyUSB* /dev/ttyACM* /dev/cdc-wdm* /dev/wwan*; do
	[ -e "$t" ] || continue
	b=$(basename "$t")
	p=$(readlink -f "/sys/class/tty/$b/device" 2>/dev/null)
	[ -n "$p" ] || p=$(readlink -f "/sys/class/usbmisc/$b/device" 2>/dev/null)
	[ -n "$p" ] || p=$(readlink -f "/sys/class/wwan/$b/device" 2>/dev/null)
	[ -n "$p" ] || p=$(readlink -f "/sys/class/net/$b/device" 2>/dev/null)
	while [ -n "$p" ] && [ "$p" != "/" ] && [ ! -f "$p/idVendor" ] && [ ! -d "$p/remoteproc" ]; do p="${p%/*}"; done
	if [ -f "$p/idVendor" ]; then
		vid=$(cat "$p/idVendor" 2>/dev/null)
		pid=$(cat "$p/idProduct" 2>/dev/null)
		command -v usb_is_modem >/dev/null 2>&1 && ! usb_is_modem "$p" && continue
		prod=$(esc "$(cat "$p/product" 2>/dev/null)")
		path=$(basename "$p" 2>/dev/null)
	elif [ -d "$p/remoteproc" ]; then
		path=$(basename "$p" 2>/dev/null)
		sec="m_$(printf '%s' "$path" | sed 's/[^A-Za-z0-9]/_/g')"
		vp=$(uci -q get "5gmodem.$sec.vidpid" 2>/dev/null)
		if [ -z "$vp" ]; then
			. /usr/share/5gmodem/lib.sh
			vp=$(soc_modem_vidpid)
		fi
		vid="${vp%%:*}"; pid="${vp#*:}"
		prod=$(esc "$(uci -q get "5gmodem.$sec.model" 2>/dev/null)")
	else
		continue
	fi
	[ "$first" = 1 ] || printf ','
	first=0
	printf '"%s":{"vidpid":"%s:%s","product":"%s","path":"%s"}' "$t" "$vid" "$pid" "$prod" "$path"
done
printf '}\n'
