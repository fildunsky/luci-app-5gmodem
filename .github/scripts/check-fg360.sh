#!/usr/bin/env bash
# Verify both package variants before leaving the SDK container.
set -euo pipefail
out=$(realpath "$1")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
helper=usr/share/5gmodem/fg360-mipc
for name in luci-app-5gmodem luci-app-5gmodem-lite; do
    mkdir "$tmp/$name"
    cd "$tmp/$name"
    shopt -s nullglob
    packages=("$out/$name"-[0-9]*.apk "$out/${name}_"[0-9]*.ipk)
    [[ ${#packages[@]} == 1 ]] || { echo "Expected one package for $name" >&2; exit 1; }
    case "${packages[0]}" in
        *.apk) apk --allow-untrusted extract "${packages[0]}" ;;
        *.ipk) tar -xzOf "${packages[0]}" ./data.tar.gz | tar -xz ;;
    esac
    if [[ ! -x "$helper" || ! -f "$helper" ]] ||
       ! readelf -h "$helper" | grep 'Machine:.*AArch64' >/dev/null; then
        echo "Missing or invalid ARM64 FG360 helper in $name" >&2
        exit 1
    fi
done
