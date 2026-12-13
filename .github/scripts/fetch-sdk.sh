#!/bin/bash
set -eu
VER="$1"
TGT="${2:-x86/64}"
OUT="$3"
P="releases/$VER/targets/$TGT"
HOSTS="https://downloads.openwrt.org https://mirror-01.infra.openwrt.org https://mirror-02.infra.openwrt.org https://mirror-03.infra.openwrt.org https://archive.openwrt.org"
# Pinned from OpenWrt's signed sha256sums. See docs/subsystems/ci.md before updating.
case "$VER/$TGT" in
	24.10.8/x86/64)
		FILE=openwrt-sdk-24.10.8-x86-64_gcc-13.3.0_musl.Linux-x86_64.tar.zst
		SUM=ac4a0405d2eea821b06f93c14ba13ffa90ad0457648903df7dde02570027ab21 ;;
	25.12.5/x86/64)
		FILE=openwrt-sdk-25.12.5-x86-64_gcc-14.3.0_musl.Linux-x86_64.tar.zst
		SUM=0c8df0151a1e88feb7c03d694d61f6a18d51872815b7c811d76e2b77504d5e9c ;;
	*) echo "::error::no verified SDK for $VER/$TGT"; exit 1 ;;
esac
echo "sdk_file=$FILE" >> "$GITHUB_OUTPUT"
echo "sdk_sum=$SUM" >> "$GITHUB_OUTPUT"
mkdir -p "$OUT"
if [ -f "$OUT/sdk.tar" ] && echo "$SUM  $OUT/sdk.tar" | sha256sum -c --quiet; then
	echo "cached SDK $FILE is valid"
	exit 0
fi
[ "${CHECK_ONLY:-0}" = 1 ] && exit 0
tmp=$(mktemp "$OUT/sdk.XXXXXX")
trap 'rm -f "$tmp"' EXIT
for h in $HOSTS; do
	echo "trying $h"
	if curl -fL --proto '=https' --retry 2 --speed-limit 500000 --speed-time 30 -m 1500 -o "$tmp" "$h/$P/$FILE" \
	   && echo "$SUM  $tmp" | sha256sum -c --quiet; then
		chmod 644 "$tmp"
		mv -f "$tmp" "$OUT/sdk.tar"
		echo "downloaded $FILE from $h"
		exit 0
	fi
done
echo "::error::could not download $FILE from any mirror"
exit 1
