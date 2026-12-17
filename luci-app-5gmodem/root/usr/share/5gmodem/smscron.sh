#!/bin/sh

CRON=/etc/crontabs/root
MARK=5gmodem-sms-notify
COMMAND="/etc/init.d/$MARK enable && /etc/init.d/$MARK restart"

# Match the entire line we generate, including the schedule and both actions.
_schedule() {
	awk -v command="$COMMAND" -v action="$1" -v hours="$2" '
	{
		h = substr($2, 3)
		if (h ~ /^[0-9]+$/ && h+0 >= 1 && h+0 <= 24 &&
		    $0 == ("1 */" h " * * * " command)) {
			if (action == "status") { print h; exit }
			next
		}
		if (action != "status") print
	}
	END { if (action == "on") print "1 */" hours " * * * " command }
	' "$3"
}

_update_schedule() {
	src="$CRON"
	[ -f "$src" ] || src=/dev/null
	if [ "$1" != on ]; then
		current=$(_schedule status "" "$src") || return 1
		[ -n "$current" ] || return 0
	fi
	tmp=$(mktemp "$CRON.XXXXXX") || return 1
	if { [ "$src" = /dev/null ] || cp -p "$src" "$tmp"; } &&
	   _schedule "$1" "$2" "$src" > "$tmp" && mv "$tmp" "$CRON"; then
		if [ "$1" = on ] || /etc/init.d/cron running >/dev/null 2>&1; then
			/etc/init.d/cron restart >/dev/null 2>&1
		fi
		return 0
	fi
	rm -f "$tmp"
	return 1
}

case "$1" in
on)
	H="$2"
	case "$H" in
		''|*[!0-9]*) echo '{"error":"bad interval"}'; exit 2 ;;
	esac
	[ "$H" -ge 1 ] && [ "$H" -le 24 ] || { echo '{"error":"interval out of range"}'; exit 2; }

	_update_schedule on "$H" || exit 1
	/etc/init.d/"$MARK" enable >/dev/null 2>&1
	/etc/init.d/"$MARK" start >/dev/null 2>&1
	logger -t 5gmodem "smscron: SMS notifier restart scheduled every ${H}h"
	echo '{"result":"ok","every":'"$H"'}'
	;;
off|cleanup)
	_update_schedule "$1" "" || exit 1
	[ "$1" = cleanup ] && exit 0
	/etc/init.d/"$MARK" stop >/dev/null 2>&1
	/etc/init.d/"$MARK" disable >/dev/null 2>&1
	logger -t 5gmodem "smscron: SMS notifier schedule removed"
	echo '{"result":"ok"}'
	;;
status)
	_every=""
	if [ -f "$CRON" ]; then
		_every=$(_schedule status "" "$CRON") || exit 1
	fi
	printf '{"enabled":%s,"every":"%s"}\n' \
		"$([ -n "$_every" ] && echo 1 || echo 0)" "$_every"
	;;
*)
	echo '{"error":"usage: on <hours> | off | status"}'
	exit 2 ;;
esac
exit 0
