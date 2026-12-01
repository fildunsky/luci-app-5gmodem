#!/bin/sh
# Provision the signed package feed with the bundled keys. Never fetch a new
# trust anchor from the update endpoint or replace an administrator's key.
set -e
keys=/usr/share/5gmodem/keys
feed=https://fildunsky.github.io/luci-app-5gmodem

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

add_feed() {
	local manager="$1" dest="$2" entry="$3" conf temp
	shift 3
	# Honour an existing repository, including a locally managed entry with the same name.
	[ ! -e "$dest" ] && [ ! -L "$dest" ] || return 0
	for conf in "$@"; do
		[ -f "$conf" ] || continue
		if awk -v manager="$manager" -v url="$feed/$manager" '
			/^[[:space:]]*#/ { next }
			manager == "opkg" && ($1 == "src" || $1 == "src/gz") {
				sub(/\/$/, "", $3)
				if ($2 == "5gmodem" || $3 == url) found = 1
			}
			manager == "apk" {
				value = ($1 ~ /^@/) ? $2 : $1
				sub(/\/$/, "", value)
				if (value == url || value == url "/packages.adb") found = 1
			}
			END { exit !found }
		' "$conf"; then
			return 0
		fi
	done

	mkdir -p "${dest%/*}" || return 1
	temp=$(mktemp "${dest}.XXXXXX") || return 1
	if printf '%s\n' "$entry" > "$temp" && chmod 644 "$temp" && mv -n "$temp" "$dest"; then
		rm -f "$temp"
	else
		rm -f "$temp"
		return 1
	fi
}

status=0
if command -v apk >/dev/null 2>&1; then
	add_key "$keys/5gmodem.pem" /etc/5gmodem/feed-apk/5gmodem.pem || status=1
	add_key "$keys/5gmodem.pem" /etc/apk/keys/5gmodem.pem || status=1
	if [ "$status" = 0 ]; then
		add_feed apk /etc/apk/repositories.d/5gmodem.list "$feed/apk/packages.adb" \
			/etc/apk/repositories /etc/apk/repositories.d/*.list || status=1
	fi
elif command -v opkg >/dev/null 2>&1; then
	pub="$keys/5gmodem.pub"
	fingerprint=$(usign -F -p "$pub")
	case "$fingerprint" in ''|*[!0-9a-f]*) exit 1 ;; esac
	add_key "$pub" /etc/5gmodem/feed-usign.pub || status=1
	add_key "$pub" "/etc/opkg/keys/$fingerprint" || status=1
	if [ "$status" = 0 ] && grep -Eq '^[[:space:]]*option[[:space:]]+check_signature([[:space:]]*(#.*)?)?$' /etc/opkg.conf; then
		add_feed opkg /etc/opkg/5gmodem.conf "src/gz 5gmodem $feed/opkg" \
			/etc/opkg.conf /etc/opkg/*.conf || status=1
	fi
fi
exit "$status"
