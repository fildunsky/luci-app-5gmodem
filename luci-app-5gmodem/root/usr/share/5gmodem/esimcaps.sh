#!/bin/sh
[ ! -r /usr/share/5gmodem/modem/catalog.sh ] || . /usr/share/5gmodem/modem/catalog.sh

esim_capable() {
	[ "$(profile_get "$1" esim "$2")" = 1 ] && return 0
	case "$2" in
		*eSIM*|*ESIM*|*esim*) return 0 ;;
	esac
	return 1
}
