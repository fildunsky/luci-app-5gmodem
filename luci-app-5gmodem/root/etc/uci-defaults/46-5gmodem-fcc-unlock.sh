#!/bin/sh

D=/etc/ModemManager/fcc-unlock.d
S=/usr/share/5gmodem/fcc-unlock.sh
[ -x "$S" ] || exit 0
mkdir -p "$D" 2>/dev/null || exit 0
. /usr/share/5gmodem/modem/catalog.sh
_ids=$(profile_usb_ids fcc=foxconn) || exit 1
for id in $_ids; do
	[ -e "$D/$id" ] || [ -L "$D/$id" ] || ln -s "$S" "$D/$id" 2>/dev/null
done
exit 0
