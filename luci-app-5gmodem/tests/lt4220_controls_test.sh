#!/bin/sh
set -eu

RES=$(CDPATH= cd -- "$(dirname "$0")/../root/usr/share/5gmodem/modemband" && pwd)
. "$RES/03f00a57"
_DEVICE=/dev/test
mode=35
wcdma=1,2
lte=3,7
ignore_write=0
reported_bands=1,2,4,5,6,8,19

sms_tool() {
	case "$4" in
		'AT^SLMODE?') printf '^SLMODE:1,%s-Preference\r\n' "$mode" ;;
		AT^SLMODE=1,*) [ "$ignore_write" = 1 ] || mode=${4##*,} ;;
		'AT^SLBAND=?') printf '^SLBAND: WCDMA,(%s)\r\n^SLBAND: LTE,(3,7)\r\n' "$reported_bands" ;;
		'AT^SLBAND?'|'at^slband?')
			printf '^SLBAND: WCDMA,Disabled,4\r\n^SLBAND: WCDMA%s\r\n^SLBAND: LTE,%s\r\n' "${wcdma:+,Enabled,$wcdma}" "$lte"
			;;
		AT^SLBAND=WCDMA,*) [ "$ignore_write" = 1 ] || wcdma=${4#AT^SLBAND=WCDMA,} ;;
		*) printf 'Unexpected AT command: %s\n' "$4" >&2; return 1 ;;
	esac
}

[ "$(getsupportedmodes)" = '4:Auto 14:3G 30:4G 35:3G+4G' ]
for target in 14 30 4 35; do
	setmode "$target"
	[ "$(getmode)" = "$target" ]
	[ "$(getbands)" = '3 7' ]
done
if setmode 5; then exit 1; fi

[ "$(bands3g_style)" = mask ]
[ "$(getsupportedbands3g)" = '1 2 4 5 6 8 19' ]
[ "$(getbands3g)" = '1 2' ]
wcdma=
[ -z "$(getbands3g)" ]
setbands3g '8 1 8'
[ "$(getbands3g)" = '8 1' ]
[ "$(getbands)" = '3 7' ]
setbands3g default
[ "$(getbands3g)" = '1 2 4 5 6 8 19' ]
[ "$(getbands)" = '3 7' ]
if setbands3g '1 3'; then exit 1; fi
reported_bands=1,2,4,5,6,8,9,19
setbands3g 9
[ "$(getbands3g)" = 9 ]
[ "$(getbands)" = '3 7' ]
ignore_write=1
if setbands3g 8; then exit 1; fi
if setmode 14; then exit 1; fi

echo 'PASS lt4220 mode and WCDMA masks preserve LTE'
