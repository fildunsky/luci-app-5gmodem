#!/bin/sh
# Runtime data, never shipped as a package-owned template.
(
	umask 077
	f=/etc/5gmodem/modem/at-favorites.json
	if [ ! -e "$f" ]; then
		mkdir -p /etc/5gmodem/modem && (set -C; printf '{}\n' > "$f")
	fi
)
