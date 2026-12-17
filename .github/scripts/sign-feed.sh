#!/usr/bin/env bash
set -euo pipefail

# Usage: sign-feed.sh <built apk directory> <built ipk directory> <output directory>
apk_dir=$(realpath "$1")
ipk_dir=$(realpath "$2")
out=$(realpath -m "$3")
dist=dist/5gmodem-mtk-at
umask 077
keys=$(mktemp -d)
trap 'rm -rf "$keys"' EXIT
printf '%s\n' "${APK_SIGN_KEY:?missing APK signing key}" > "$keys/apk.pem"
printf '%s\n' "${OPKG_SIGN_KEY:?missing opkg signing key}" > "$keys/usign.sec"
unset APK_SIGN_KEY OPKG_SIGN_KEY

mkdir -p "$out/feed/"{apk,opkg,keys} "$out/release"
openssl pkey -in "$keys/apk.pem" -pubout -out "$out/feed/keys/5gmodem.pem"
usign -F -s "$keys/usign.sec" > "$keys/usign.id"
# usign does not derive a public key from a secret. Use the separately provisioned public key.
printf '%s\n' "${OPKG_PUBLIC_KEY:?missing opkg public key}" > "$out/feed/keys/5gmodem.pub"
[ "$(usign -F -p "$out/feed/keys/5gmodem.pub")" = "$(cat "$keys/usign.id")" ]
printf '%s  %s\n' "${APK_KEY_SHA256:?missing APK key digest}" "$out/feed/keys/5gmodem.pem" \
	"${OPKG_KEY_SHA256:?missing opkg key digest}" "$out/feed/keys/5gmodem.pub" | sha256sum -c

if [ "${GITHUB_ACTIONS:-}" = true ]; then
	pkg_keys=luci-app-5gmodem/root/usr/share/5gmodem/keys
	cmp "$pkg_keys/5gmodem.pem" "$out/feed/keys/5gmodem.pem"
	cmp "$pkg_keys/5gmodem.pub" "$out/feed/keys/5gmodem.pub"
fi

cp "$apk_dir"/*.apk "$out/feed/apk/"
cp "$ipk_dir"/*.ipk "$out/feed/opkg/"
version=$(python3 - "$dist" <<'PY'
import hashlib
import json
from pathlib import Path
import re
import sys

directory = Path(sys.argv[1])
manifest = json.loads((directory / 'manifest.json').read_text())
version = manifest['version']
if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*-r[0-9]+', version):
    sys.exit('Invalid MediaTek helper version')
for ext in ('apk', 'ipk'):
    name = f'5gmodem-mtk-at.{ext}'
    if hashlib.sha256((directory / name).read_bytes()).hexdigest() != manifest['packages'][name]:
        sys.exit(f'MediaTek helper checksum mismatch: {name}')
print(version)
PY
)
cp "$dist/5gmodem-mtk-at.apk" "$out/feed/apk/5gmodem-mtk-at-$version.apk"
cp "$dist/5gmodem-mtk-at.ipk" "$out/feed/opkg/5gmodem-mtk-at_${version}_all.ipk"

(
	cd "$out/feed/apk"
	# SDK inputs may be unsigned. Verify each output using only the pinned public key.
	for pkg in ./*.apk; do
		apk adbsign --allow-untrusted --reset-signatures --sign-key "$keys/apk.pem" "$pkg"
	done
	apk --keys-dir "$out/feed/keys" verify ./*.apk
	apk --keys-dir "$out/feed/keys" mkndx --sign-key "$keys/apk.pem" -o packages.adb ./*.apk
	apk --keys-dir "$out/feed/keys" verify packages.adb
)
(
	cd "$out/feed/opkg"
	for pkg in ./*.ipk; do
		tar -xzOf "$pkg" ./control.tar.gz > "$keys/control.tar.gz"
		tar -xzOf "$keys/control.tar.gz" ./control > "$keys/control"
		sed '/^Description:/,$d' "$keys/control"
		printf 'Filename: %s\nSize: %s\nSHA256sum: %s\n' "${pkg#./}" \
			"$(stat -c%s "$pkg")" "$(sha256sum "$pkg" | cut -c1-64)"
		sed -n '/^Description:/,$p' "$keys/control"
		printf '\n'
	done > Packages
	case $(((64 + $(stat -c%s Packages)) % 128)) in
		110|111) printf '\n\n' >> Packages ;; # usign SHA-512 padding, as in OpenWrt
	esac
	gzip -n -c Packages > Packages.gz
	usign -S -m Packages -s "$keys/usign.sec" -x Packages.sig
	usign -V -m Packages -p ../keys/5gmodem.pub -x Packages.sig
)

for f in "$out/feed/"{apk/*.apk,opkg/*.ipk}; do
	base=${f##*/}
	if [[ $base =~ ^(luci-i18n-5gmodem-[a-z-]+)[-_][0-9].*\.(apk|ipk)$ ]]; then
		base="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}"
	fi
	cp "$f" "$out/release/$base"
done
(
	cd "$out/release"
	sha256sum -- *.ipk > ipk-sha256sums
	usign -S -m ipk-sha256sums -s "$keys/usign.sec" -x ipk-sha256sums.sig
	usign -V -m ipk-sha256sums -p ../feed/keys/5gmodem.pub -x ipk-sha256sums.sig
)
if [[ ${PUBLISH_WEB:-} == 1 ]]; then
	python3 .github/scripts/sign-web.py "$GITHUB_REF_NAME" web-portable "$out" "$keys/apk.pem"
fi
chmod -R a+rX "$out"
