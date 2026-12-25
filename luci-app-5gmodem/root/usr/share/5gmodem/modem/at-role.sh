#!/bin/sh
# udev IMPORT helper. Only return hints, never open the tty or switch USB modes.
_catalog_dir=$(dirname "$0")
. "$_catalog_dir/catalog.sh"
case "$1" in ttyUSB[0-9]*) ;; *) exit 1 ;; esac
node=$(readlink -f "/sys/class/tty/$1/device") || exit 1
[ -f "$node/bInterfaceNumber" ] || node=${node%/*}
usb=${node%/*}
path=${usb##*/}
layout=$(profile_at_layout "$path") || exit 1
case "$(profile_at_role "$path" "$layout" "$1")" in
	A) echo ID_MM_PORT_TYPE_AT_PRIMARY=1 ;;
	M) echo ID_MM_PORT_TYPE_AT_SECONDARY=1 ;;
	Q) echo ID_MM_PORT_TYPE_QCDM=1 ;;
	G) echo ID_MM_PORT_TYPE_GPS=1 ;;
	D|L) echo ID_MM_PORT_IGNORE=1 ;;
	*) exit 1 ;;
esac
