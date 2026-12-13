#!/bin/sh
# Photonicat 2, stock PhotonicatWrt 26.10.0 (APK).
# Usage: sh install-photonicat2.sh [luci-app-5gmodem|luci-app-5gmodem-lite]
set -eu
export LC_ALL=C
pkg=${1:-luci-app-5gmodem}
case "$pkg" in
  luci-app-5gmodem|luci-app-5gmodem-lite) ;;
  *) echo "Unknown edition: $pkg" >&2; exit 1 ;;
esac
pcat=https://dl.photonicat.com/repos/photonicatwrt/photonicat2/releases/26.10.0/packages/aarch64_generic
if [ "$(cat /tmp/sysinfo/board_name 2>/dev/null)" != ariaboard,photonicat2 ] ||
   [ "$(cat /etc/apk/arch 2>/dev/null)" != aarch64_generic ] ||
   ! grep -Fxqs "$pcat/base/packages.adb" /etc/apk/repositories.d/distfeeds.list ||
   ! command -v apk >/dev/null 2>&1; then
  echo 'Expected Photonicat 2 with PhotonicatWrt 26.10.0 and APK' >&2
  exit 1
fi

feed=https://fildunsky.github.io/luci-app-5gmodem
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
key_sha256=f9df764078e9b7a12e522591d502f7f1ccb66d3ef84803e92c18f756ad44c045
wget -O "$work/5gmodem.pem" "$feed/keys/5gmodem.pem"
printf '%s  %s\n' "$key_sha256" "$work/5gmodem.pem" | sha256sum -c -
for dest in /etc/5gmodem/feed-apk/5gmodem.pem /etc/apk/keys/5gmodem.pem; do
  if [ -e "$dest" ] || [ -L "$dest" ]; then
    cmp -s "$work/5gmodem.pem" "$dest" || { echo "Different key at $dest" >&2; exit 1; }
  fi
done
mkdir -p /etc/apk/keys /etc/5gmodem/feed-apk
for dest in /etc/5gmodem/feed-apk/5gmodem.pem /etc/apk/keys/5gmodem.pem; do
  [ -e "$dest" ] || cp "$work/5gmodem.pem" "$dest"
done
config=/etc/apk/repositories.d/customfeeds.list
grep -Fxqs "$feed/apk/packages.adb" /etc/apk/repositories /etc/apk/repositories.d/*.list ||
  printf '\n%s\n' "$feed/apk/packages.adb" >> "$config"

# PhotonicatWrt 26.10.0 ships a missing telephony index. Skip it only here.
repos="$work/repos"
for f in /etc/apk/repositories /etc/apk/repositories.d/*.list; do
  [ -f "$f" ] || continue
  awk -v skip="$pcat/telephony/packages.adb" '$1 != skip' "$f"
done > "$repos"
pc_apk() { apk --repositories-file "$repos" --no-progress "$@"; }
pc_apk update
set -- "$pkg"
# Try the native feeds first. Reuse an existing tag only for the matching URL.
if [ "$pkg" = luci-app-5gmodem ] && ! pc_apk add --simulate "$pkg" > "$work/normal" 2>&1; then
  upstream=https://downloads.openwrt.org/releases/25.12.6/packages/aarch64_generic
  : > "$work/extra"
  for pair in adb:base luci-proto-mbim:luci mbim-utils:packages; do
    dep=${pair%:*}
    pc_apk info --installed "$dep" >/dev/null 2>&1 && continue
    grep -Eq "^  $dep( |-[0-9])" "$work/normal" || continue
    url="$upstream/${pair#*:}/packages.adb"
    tag=$(awk -v url="$url" '$2 == url && $1 ~ /^@[a-zA-Z0-9_-]+$/ {print $1; exit}' "$repos")
    if [ -z "$tag" ]; then
      tag=@5gmodem2512
      printf '%s %s\n' "$tag" "$url" >> "$work/extra"
    fi
    set -- "$@" "$dep$tag"
  done
  if [ -s "$work/extra" ]; then
    # Do not extend an existing tag that points at a different source.
    if awk -v prefix="$upstream/" '$1 == "@5gmodem2512" && index($2,prefix)!=1 {bad=1} END{exit !bad}' "$repos"; then
      echo 'Conflicting APK repository tag @5gmodem2512' >&2
      exit 1
    fi
    cat "$work/extra" >> "$repos"
    apk --repositories-file "$work/extra" update
  fi
fi
# Permit the six known additions and an upgrade of the app itself.
# Only write the tagged feeds once the exact transaction has passed.
pc_apk add --simulate --upgrade "$@" > "$work/plan" || { cat "$work/plan"; exit 1; }
awk '
  /^\( *[0-9]+\// {
    sub(/^\( *[0-9]+\/[0-9]+\) +/, "")
    if ($1 == "Installing" && $2 ~ /^(adb|mbim-utils|luci-proto-mbim)(@[^ ]+)?$/) next
    if ($1 == "Installing" && $2 ~ /^(modemmanager|luci-proto-modemmanager)$/) next
    if ($1 ~ /^(Installing|Upgrading)$/ && $2 ~ /^luci-app-5gmodem(-lite)?$/) next
    bad=1
  }
  /^OK:/ {ok=1; next}
  NF {bad=1}
  END {exit (bad || !ok)}
' "$work/plan" || { cat "$work/plan"; echo 'Unexpected APK transaction' >&2; exit 1; }
if [ -s "$work/extra" ]; then
  printf '\n' >> "$config"
  cat "$work/extra" >> "$config"
fi
pc_apk --cache-max-age 60 add --upgrade "$@"
