#!/bin/sh
# A passive client must never ask libmbim to spawn a daemon. The shared
# descriptor survives exec, so timeouts still signal the actual mbimcli.
# Acquisition of another modem is independent of this last-release gate.
exec 5>/tmp/5gmodem/mbimp-clients.lock || exit 1
flock -s -n 5 || exit 1
listening() {
	awk '$4 == "00010000" && $8 == "@mbim-proxy" { found=1 } END { exit !found }' /proc/net/unix
}
client=mbimcli
if [ "$1" = --qmi ]; then
	client=qmicli
	shift
fi
if [ "$1" = -p ]; then
	listening || exit 1
else
	# Keep existing direct-mode slot reads, but never take over a busy port.
	if listening || pidof mbim-proxy ModemManager >/dev/null 2>&1; then exit 1; fi
fi
exec "$client" "$@"
