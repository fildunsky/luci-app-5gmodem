#!/bin/sh

[ -z "${IPKG_INSTROOT:-}" ] && command -v apk >/dev/null 2>&1 || exit 0

if [ "${1:-}" = after-install ]; then
	# Wait for the installer to write world and release its lock. This also
	# migrates the first update made by an older LuCI updater.
	parent="${2:-}"
	name=""
	while [ -n "$parent" ] && [ "$parent" != 1 ]; do
		case "$parent" in *[!0-9]*) exit 0 ;; esac
		read -r name < "/proc/$parent/comm" 2>/dev/null || break
		[ "$name" != apk ] || break
		parent=$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$parent/status" 2>/dev/null)
	done
	if [ "$name" = apk ]; then
		left=60
		while kill -0 "$parent" 2>/dev/null; do
			[ "$left" -gt 0 ] || exit 0
			sleep 1
			left=$((left - 1))
		done
	fi
	set -- luci-app-5gmodem luci-app-5gmodem-lite 5gmodem-mtk-at
fi

packages=""
for package in "$@"; do
	case "$package" in
		luci-app-5gmodem|luci-app-5gmodem-lite|5gmodem-mtk-at) ;;
		*) continue ;;
	esac
	grep -q "^$package><" /etc/apk/world 2>/dev/null || continue
	apk info --no-network -e "$package" >/dev/null 2>&1 || continue
	packages="${packages}${packages:+ }${package}"
done
[ -n "$packages" ] || exit 0

# Adding the installed package by name replaces the file hash constraint.
# With no upgrade flag, APK prefers the already installed version.
if ! result=$(apk add --no-network --wait 15 $packages 2>&1); then
	logger -t 5gmodem "could not restore APK feed tracking for $packages: $(printf '%s\n' "$result" | head -n 4)"
	exit 1
fi
