#!/bin/sh
RES=/usr/share/5gmodem
. "$RES/lib.sh" 2>/dev/null

PORT="$1"
CMD="$2"
TMO="${3:-10}"

command -v is_devpath >/dev/null 2>&1 || { echo "lib unavailable" >&2; exit 1; }

case "$PORT" in
	usb-api:*)
		target=${PORT#usb-api:}
		case "$target" in ''|*[!0-9.-]*) exit 1 ;; esac
		[ -s "/etc/5gmodem-private/usb/$(secname "$target").json" ] || exit 1
		exec "$RES/openstick.sh" "$target" at "$CMD" ;;
esac

if [ "$PORT" = ccci ] && fg360_native "$PORT"; then
	if ! is_atcmd "$CMD" || [ "${#CMD}" -gt 256 ]; then echo 'bad command' >&2; exit 2; fi
	canonical=$(printf '%s' "$CMD" | tr -d '[:blank:]' | tr '[:lower:]' '[:upper:]')
	case "$canonical" in
		*';'*|AT+EGMR*'='*) echo 'unsupported command' >&2; exit 2 ;;
		AT*) ;;
		*) echo 'bad command' >&2; exit 2 ;;
	esac
	case "$TMO" in ''|*[!0-9]*) TMO=10 ;; esac
	[ "$TMO" -le 40 ] 2>/dev/null || TMO=40
	CMD="AT${CMD#??}"
	if fg360_telstra; then CMD="$canonical"; fi
	fg360_at "$CMD" normal "$TMO" 5
	exit $?
fi

if ! is_devpath "$PORT"; then
	logger -t 5gmodem "atcmd: device path rejected"
	echo "bad port" >&2; exit 2
fi
if ! is_atcmd "$CMD"; then
	logger -t 5gmodem "atcmd: command rejected by input validation"
	echo "bad command" >&2; exit 2
fi
case "$TMO" in ''|*[!0-9]*) TMO=10 ;; esac
[ "$TMO" -gt 40 ] && TMO=40

AT_PORT_INSTANCE=$(ls -i "$PORT" 2>/dev/null) || exit 1
_known=0
for _t in $("$RES/listmodems.sh" 2>/dev/null | jsonfilter -e '@[*].tty[*]' 2>/dev/null); do
	[ "$_t" = "$PORT" ] && { _known=1; break; }
done
if [ "$_known" != 1 ]; then
	logger -t 5gmodem "atcmd: port $PORT does not belong to any known modem"
	echo "unknown port" >&2; exit 2
fi

# A queued command must not follow a reused tty to another modem.
AT_REQUIRE_LOCK=1
at_query "$PORT" "$CMD" "$TMO" 8
_rc=$?
[ "$_rc" != 2 ] || echo 'port busy' >&2
exit "$_rc"
