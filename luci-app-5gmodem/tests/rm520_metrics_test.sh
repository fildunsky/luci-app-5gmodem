#!/usr/bin/env bash

RES=$(CDPATH= cd -- "$(dirname "$0")/../root/usr/share/5gmodem" && pwd)
. "$RES/lib.sh"

DEVICE=/dev/test
REG=1
REGOK=1
MODE_NUM=13
band4g() { printf 'B%s\n' "$1"; }
band5g() { printf 'n%s\n' "$1"; }

sms_tool() {
	case "$4" in
		'at+qnwinfo;+qcainfo;+qeng="servingcell";+qspn')
			cat <<-'EOF'
			+QNWINFO: "FDD LTE","00101","LTE BAND 3",1800
			+QCAINFO: "PCC",1800,100,"LTE BAND 3",1,100,-77,-10,-48,8
			+QCAINFO: "SCC",650000,12,"NR5G BAND 78",200,-86,-11,2031
			+QENG: "servingcell","NOCONN"
			+QENG: "LTE","FDD",001,01,12345,100,1800,3,5,5,1234,-77,-9,-48,14,10,215,-
			+QENG: "NR5G-NSA",001,01,200,-74,18,-10,650000,78,12,1
			EOF
			;;
		'AT+CGMM') echo 'RM520N-GL' ;;
		'AT+CGMI') echo 'Quectel' ;;
		'AT+QNWCFG="lte_mimo_layers"')
			printf '%s\n' '+QNWCFG: "lte_mimo_layers",1' '+QNWCFG: "lte_mimo_layers",1,4'
			;;
		'AT+QNWCFG="nr5g_mimo_info"')
			printf '%s\n' '+QNWCFG: "nr5g_mimo_info",201,650000,4,1' \
				'+QNWCFG: "nr5g_mimo_info",200,650000,2,1'
			;;
		'AT+QNWCFG="nr5g_meas_info"')
			printf '%s\n' '+QNWCFG: "nr5g_meas_info",1,651000,16,-89,-11,20' \
				'+QNWCFG: "nr5g_meas_info",1,651000,16,-92,-11,10' \
				'+QNWCFG: "nr5g_meas_info",1,651000,17,-32768,-32768,-32768'
			;;
		'AT+QNWCFG="lte_ambr"')
			printf '%s\n' '+QNWCFG: "lte_ambr","ims",1000000,500000' \
				'+QNWCFG: "lte_ambr","internet",1000000,10250'
			;;
		'AT+QNWCFG="nr5g_ambr"')
			printf '%s\n' '+QNWCFG: "nr5g_ambr","internet",0,250,6,10' \
				'+QNWCFG: "nr5g_ambr","internet",6,250,3,625'
			;;
	esac
}

. "$RES/modem/usb/2c7c0801"

assert_equal() {
	if [ "$1" != "$2" ]; then
		printf 'Expected %s, got %s\n' "$2" "$1" >&2
		exit 1
	fi
}

assert_equal "$CQI" 10
assert_equal "$TXPOWER" '21.5 dBm'
assert_equal "$PMIMO" 4
assert_equal "$S1MIMO" 2
assert_equal "$NEIGHBORS" '{"rat":"nr","earfcn":"651000","pci":"16","rsrp":"-89","rsrq":"-11","serving":false}'
assert_equal "$(_rm520_ambr INTERNET)" '1000 10.25'
assert_equal "$(_rm520_ambr missing)" ''
MODE='5G SA'
assert_equal "$(_rm520_ambr internet)" '250 10'
printf 'PASS RM520N USB metrics\n'
