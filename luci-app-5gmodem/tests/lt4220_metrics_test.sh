#!/bin/sh
set -eu

RES=$(CDPATH= cd -- "$(dirname "$0")/../root/usr/share/5gmodem" && pwd)
DEVICE=/dev/test
MODE='LTE | B1'
PCI=42
EARFCN=123
O='tsens_tz_sensor0:41
tsens_tz_sensor1:39
tsens_tz_sensor2:255'
NEIGHBORS=

sms_tool() {
	cat <<'EOF'
RSRP: -79.2dBm
RSRQ: -11.6dB
RSSI: -55.1dBm
RI: 2
CQI: 14
RS-SINR: 26dB
Tx Pwr: -13.1dB
+VZWRSRP: 42,123,"-792"
005,123,"-1029"
999,123,"-900"
+VZWRSRQ: 005,123,"-200",42,123,"-116"
EOF
}

. "$RES/modem/_lt4220_metrics"

[ "$TEMPS" = 'sensor0=41 sensor1=39' ]
[ "$RSRP,$RSRQ,$RSSI,$SINR,$PMIMO,$CQI,$TXPOWER" = '-79,-12,-55,26,2,14,-13 dBm' ]
case "$NEIGHBORS" in
	*'"band":"B1","earfcn":"123","pci":"42","rsrp":"-79","rsrq":"-12","rssi":"","serving":1'*) ;;
	*) exit 1 ;;
esac
case "$NEIGHBORS" in
	*'"band":"B1","earfcn":"123","pci":"5","rsrp":"-103","rsrq":"-20","rssi":"","serving":0'*) ;;
	*) exit 1 ;;
esac
case "$NEIGHBORS" in
	*'"pci":"999"'*) exit 1 ;;
esac
echo 'lt4220 metrics OK'
