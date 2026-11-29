#!/bin/sh
# Provision the project keys shipped in the installed package. Never fetch a new
# trust anchor from the update endpoint or replace an administrator's key.
set -e
keys=/usr/share/5gmodem/keys

add_key() {
	local source="$1" dest="$2" temp
	if [ -e "$dest" ] || [ -L "$dest" ]; then
		cmp -s "$source" "$dest"
		return
	fi
	mkdir -p "${dest%/*}" || return 1
	temp=$(mktemp "${dest}.XXXXXX") || return 1
	if cp "$source" "$temp" && chmod 644 "$temp" && mv -n "$temp" "$dest"; then
		rm -f "$temp"
		cmp -s "$source" "$dest"
	else
		rm -f "$temp"
		return 1
	fi
}

status=0
if command -v apk >/dev/null 2>&1; then
	add_key "$keys/5gmodem.pem" /etc/5gmodem/feed-apk/5gmodem.pem || status=1
	add_key "$keys/5gmodem.pem" /etc/apk/keys/5gmodem.pem || status=1
elif command -v opkg >/dev/null 2>&1; then
	pub="$keys/5gmodem.pub"
	fingerprint=$(usign -F -p "$pub")
	case "$fingerprint" in ''|*[!0-9a-f]*) exit 1 ;; esac
	add_key "$pub" /etc/5gmodem/feed-usign.pub || status=1
	add_key "$pub" "/etc/opkg/keys/$fingerprint" || status=1
fi
exit "$status"
