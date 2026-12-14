#!/bin/sh

[ -f /etc/config/5gmodem ] || exit 0

[ -r /usr/share/5gmodem/modem/catalog.tsv ] || exit 0
. /usr/share/5gmodem/lib.sh

CHANGED=0

for SEC in $(uci -q show 5gmodem 2>/dev/null \
		| sed -n "s/^5gmodem\.\(m_[A-Za-z0-9_]*\)\.kind='hilink'\$/\1/p"); do
	VIDPID=$(uci -q get "5gmodem.$SEC.vidpid")
	[ -n "$VIDPID" ] || continue
	# Profiles can be offline during upgrade. Check the saved identity,
	# and let autosetup reconcile the live USB interfaces on reattachment.
	if usb_web_profile "$VIDPID" "$(uci -q get "5gmodem.$SEC.product")"; then
		# A vendor-only candidate does not prove a panel was present.
		[ "$USB_WEB_MODE" = probe ] || continue
		[ -z "$(uci -q get "5gmodem.$SEC.hl_api")" ] || continue
	fi
	uci -q delete "5gmodem.$SEC.kind"
	uci -q delete "5gmodem.$SEC.netdev"
	uci -q delete "5gmodem.$SEC.at_debug"
	logger -t 5gmodem "migration: removed bogus hilink mark from $SEC ($VIDPID)"
	CHANGED=1
done

[ "$CHANGED" = "1" ] && uci -q commit 5gmodem

exit 0
