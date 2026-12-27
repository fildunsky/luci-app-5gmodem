#!/bin/sh
set -eu
is_modem() { return 0; }
modem_path_for() { echo 2-1; }
modem_section() { :; }
if ! command -v jsonfilter >/dev/null 2>&1; then
 # The Linux runner has no OpenWrt jsonfilter. Handle only the fixture's path.
 jsonfilter() {
  python3 -c '
import json, sys
row, = json.load(sys.stdin)
for expr in sys.argv[2::2]:
    path, key = expr.rsplit(".", 1)
    if path == "@[@.path=" + json.dumps(row["path"]) + "]":
        print(row[key])
' "$@"
 }
fi
_lm() { printf '[{"path":"2-1","alias":"","product":"%s","vidpid":"2c7c:0801","model":"%s"}]' "$PRODUCT" "$MODEL"; }
src=${1:-$(dirname "$0")/../root/usr/share/5gmodem/netpri.sh}
work=$(mktemp); trap 'rm -f "$work"' EXIT
sed -n '/^model_for() {/,/^ssid_for() {/p' "$src" | sed '$d' > "$work"
sed -n '/^at_strip_ok() {/,/^}/p; /^model_alias() {/,/^}/p' "$(dirname "$src")/lib.sh" >> "$work"
# Exercise the same alias lookup and path argument used for each modem card.
echo 'card_label() {' >> "$work"
echo ' n="$1"; _np_alias=""' >> "$work"
sed -n '/_np_path=$(modem_path_for "$n")/,/sub=$(model_for "$n" "$_np_path")/p' "$src" >> "$work"
echo ' echo "$sub"' >> "$work"
echo '}' >> "$work"
. "$work"

check() {
 PRODUCT="$1" MODEL="$2"; export PRODUCT MODEL
 result=$(card_label fixture)
 [ "$result" = "$3" ] || { printf 'expected %s, got %s\n' "$3" "$result" >&2; exit 1; }
}
check RG520N-EU RG520N-EU 'Quectel RG520N-EU'
check RM520N-GL RM520N-GL 'Quectel RM520N-GL'
check 'USB Modem' 'USB Modem' 'Quectel 5G'
check 'USB Modem' RG520N-EU RG520N-EU
modem_section() { echo m_fixture; }
_model_vendor_ok() { return 0; }
uci5g_get() {
 case "$2" in
  model) echo 'HP lt4120 Snapdragon X5 LTE' ;;
  model_vp) echo '03f0:9d1d' ;;
 esac
}
alias_name=""
_lm() { printf '[{"path":"2-1","alias":"%s","product":"Example","vidpid":"03f0:9d1d","model":"Example"}]' "$alias_name"; }
check unused unused 'HP lt4120'
alias_name='Selected label'
check unused unused 'Selected label'
[ "$(model_alias 'HP lt4120 Snapdragon X5 LTE' 'usb/03f09d1d')" = 'HP lt4120' ]
[ "$(model_alias 'Example Snapdragon X5' '' product)" = 'Example' ]
[ "$(model_alias 'Example Snapdragon X5')" = 'Example Snapdragon X5' ]
printf 'PASS model labels\n'
