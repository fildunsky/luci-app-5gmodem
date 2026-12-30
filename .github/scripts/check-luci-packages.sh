#!/usr/bin/env bash
# Verify both package variants before leaving the SDK container.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
views=luci-static/resources/view/modem5g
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
    connectors=("$root/luci-app-5gmodem/src/qmi-connectors"/*)
    if [[ "$name" = luci-app-5gmodem ]]; then
        [[ ${#connectors[@]} == 13 ]] || { echo "Incomplete QMI bundle" >&2; exit 1; }
        for file in "${connectors[@]}"; do
            cmp "$file" "usr/share/5gmodem/qmi-connectors/${file##*/}"
        done
    elif [[ -e usr/share/5gmodem/qmi-connectors ]]; then
        echo "Unexpected QMI bundle in Lite" >&2
        exit 1
    fi
    styles=("$root/luci-app-5gmodem/htdocs/$views"/*.css)
    [[ ${#styles[@]} -gt 0 ]] || { echo "Missing source stylesheets" >&2; exit 1; }
    for css in "${styles[@]}"; do
        cmp -s "$css" "www/$views/${css##*/}" || {
            echo "Missing or modified stylesheet in $name: ${css##*/}" >&2
            exit 1
        }
    done
    if compgen -G "www/$views/*.js.o" >/dev/null; then
        echo "Unfinished LuCI JavaScript minification in $name" >&2
        exit 1
    fi
done
