#!/usr/bin/env bash
# Only used on disposable CI checkouts. A cache hit alone does not establish
# that the restored binaries were built from this revision of the sources.
set -euo pipefail
export LC_ALL=C
shopt -s dotglob
cd "$(dirname "$0")/../.."
src=luci-app-5gmodem/src
expected=c4fc0e00d013366608386175466e0b00b767035a2855d602ef052cb03052ea4b

fingerprint() {
    {
        sha256sum .github/scripts/build-qmi-connectors.sh "$src/qmi-connect.c" \
            "$src/fg360-mipc.c" luci-app-5gmodem/root/usr/share/5gmodem/hp-qmi-connect.sh
        (cd "$src" && sha256sum fg360-mipc.prebuilt qmi-connectors/*)
    } | sha256sum | cut -d' ' -f1
}

if [[ -d "$src/qmi-connectors" && ! -L "$src/qmi-connectors" &&
      -f "$src/fg360-mipc.prebuilt" && ! -L "$src/fg360-mipc.prebuilt" ]] &&
   [[ -z "$(find "$src/qmi-connectors" -mindepth 1 ! -type f -print -quit)" ]] &&
   actual=$(fingerprint) && [[ "$actual" == "$expected" ]]; then
    echo "Verified modem helper cache"
    exit 0
fi

rm -rf -- "$src/qmi-connectors" "$src/fg360-mipc.prebuilt"
sh .github/scripts/build-qmi-connectors.sh
actual=$(fingerprint)
echo "Fresh modem helper fingerprint: $actual"
