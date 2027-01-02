import os
import tempfile
import unittest
from pathlib import Path

from test_runtime_audit import SHARE, shell


class CompalRadio(unittest.TestCase):
    def test_nas_uses_serving_rat_once_and_ignores_stale_lte(self):
        script = r'''
DEVICE=/dev/null
PROFILE_FAMILY=compal
PROFILE_AT_TRANSPORT=1
REGOK=1
MODE_NUM=11
MODE='5G SA'
at_static() { :; }
mmcli() { return 1; }
band4g() { echo "B$1"; }
band5g() { echo "n$1"; }
qmi_channel_free() { return 0; }
sms_tool() {
    case "$4" in
        'AT$QCRSRP?'|'AT$QCSQ'|at+binfo) echo LTE >> "$TESTDIR/commands";;
    esac
}
qmicli() {
    case "$*" in
        *--nas-get-rf-band-info*)
            if [ "$RAT" = NSA ]; then
                echo "Active Band Class: 'eutran-3'"
                echo "Active Channel: '1300'"
            fi
            echo "Active Band Class: 'ngran-78'"
            echo "Active Channel: '630000'" ;;
        *--nas-get-signal-info*)
            echo NAS >> "$TESTDIR/commands"
            printf "LTE:\n  RSRP: '-81 dBm'\n  RSRQ: '-11 dB'\n  SNR: '12.5 dB'\n"
            if [ "$RAT" = empty ]; then
                echo "5G:"
                echo "  RSRP: 'n/a'"
                echo "  SNR: '-3276.8 dB'"
            else
                printf "5G:\n  RSRP: '-98 dBm'\n  SNR: '0.0 dB'\n  RSRQ: '-9 dB'\n"
            fi
            echo "Other:"
            echo "  RSRP: '-40 dBm'" ;;
    esac
}
if [ "$RAT" = NSA ]; then MODE_NUM=13; MODE='5G NSA'; fi
. "$RES/modem/usb/05c690d6"
printf '%s|%s|%s|%s|%s\n' "$PBAND" "$EARFCN" "$RSRP" "$RSRQ" "$SINR"
'''
        for rat, expected in [('SA', 'n78|630000|-98|-9|0.0'),
                              ('empty', 'n78|630000|||'),
                              ('NSA', 'B3|1300|-81|-11|12.5')]:
            with self.subTest(rat=rat), tempfile.TemporaryDirectory() as work:
                result = shell(script, dict(os.environ, RES=str(SHARE), TESTDIR=work, RAT=rat))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)
                calls = (Path(work) / 'commands').read_text().splitlines()
                self.assertEqual(calls.count('NAS'), 1)
                self.assertEqual('LTE' in calls, rat == 'NSA')

    def test_gps_explanation_requires_missing_radio_report_and_current_receiver(self):
        profile = (SHARE / 'modem/usb/05c690d6').read_text()
        with tempfile.TemporaryDirectory() as work:
            caps = Path(work) / 'gnss_caps_m_1_1_2-7'
            last = Path(work) / 'gnss_last_m_1_1_2-7.json'
            script = r'''
DEVICE=/dev/null
PROFILE_AT_TRANSPORT=1
PROFILE_FAMILY=compal
_hl_sec=m_1_1
_USB_GEN=2-7
REGOK=1
MODE_NUM=7
MODE=LTE
at_static() { :; }
mmcli() { return 1; }
qmi_channel_free() { return 1; }
sms_tool() { [ "$4" = at+binfo ] && printf '%s\n' "$BINFO"; }
''' + profile.replace('/tmp/5gmodem/', work + '/') + '\necho "$GPS_RADIO_LIMIT"'
            for state, data, stale, want in (('on', 'OK', False, '1'), ('off', 'OK', False, ''),
                                             ('on', 'OK', True, ''), ('on', '<LTE PCC INFO>', False, '')):
                caps.write_text('fam=compal\nloc=at\n')
                last.write_text('{"family":"compal","state":"' + state + '","source":"at"}')
                if stale:
                    os.utime(last, (1, 1))
                result = shell(script, dict(os.environ, RES=str(SHARE), BINFO=data))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), want)

    def test_shared_profiles_preserve_identity_and_qmi_takes_precedence(self):
        source = (SHARE / '5gmodem.sh').read_text()
        supplement = '\n'.join(line for line in source.splitlines() if '$_CP_AT_ANT' in line)
        self.assertIn('$_QS_P.ant', supplement)
        script = r'''
_catalog_dir="$RES/modem"
. "$_catalog_dir/catalog.sh"
profile_metrics "$KEY" "Qualcomm HS-USB" "RXMG1.1" qmi mm
[ "$PROFILE_FAMILY:$_metrics_handler" = compal:usb/05c690d6 ] || exit 1
DEVICE=/dev/null
PROFILE_AT_TRANSPORT=1
REGOK=1
MODE_NUM=7
MODE=LTE
at_static() { :; }
mmcli() { return 1; }
qmi_channel_free() { return 0; }
qmicli() { return 1; }
sms_tool() {
    case "$4" in
        at+binfo) printf '<LTE PCC INFO>\nRX0 rsrp: -90 dBm\nRX0 power: -256 dBm\nRX1 rsrp: -256 dBm\ntx_pwr: 7 dBm\n' ;;
        'AT$QCSQ') echo '$QCSQ: -125,-2,0,0,-80' ;;
    esac
}
. "$RES/modem/$_metrics_handler"
printf '%s|%s|%s|%s\n' "$RSSI" "$TXPOWER" "$ANTPORTS" "$RXDIV"
_QS_P="$TESTDIR/qmi"
echo '0:-88::-75 1:-89::-76' > "$_QS_P.ant"
echo '2rx' > "$_QS_P.rxd"
''' + supplement + r'''
printf '%s|%s\n' "$ANTPORTS" "$RXDIV"
profile_metrics usb/05c69025 T99W175 "" qmi direct
printf '%s|%s\n' "$PROFILE_FAMILY" "$_metrics_handler"
'''
        for key in ('05c690d5', '05c690d6', '05c69025', '1e2d00b7', '04b79058',
                    '05c69058', '05c69091', '05c6901f', '05c690ad'):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as work:
                result = shell(script, dict(os.environ, KEY='usb/' + key, RES=str(SHARE), TESTDIR=work))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(), ['-80|7 dBm|0:-90::|off',
                                 '0:-88::-75 1:-89::-76|2rx', '|usb/05c69025'])

    def test_csq_is_independent_of_spacing_and_respects_the_unknown_code(self):
        source = (SHARE / '5gmodem.sh').read_text()
        start = source.index('\nCSQ=$(')
        read = source[start:source.index('\nCOPS=""', start)]
        start = source.index('if [ -z "$CSQ" ] && [ -n "$RSSI" ]')
        fallback = source[start:source.index('\nAMBRDL=', start)]
        for reply, rssi, want in (('+CSQ:0,99', '-79', '0'), ('+CSQ:  18,99', '-81', '18'),
                                  ('+CSQ: 08,99', '', '8'), ('+CSQ: 99,99', '-79', '17'),
                                  ('+CSQ: 99,99', '', ''), ('+CSQ: bad,99', '', '')):
            result = shell(read + fallback + '\necho "$CSQ"', dict(os.environ, O=reply, RSSI=rssi))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), want, reply)

    def test_direct_mbim_prefers_measured_rssi_and_reports_idle(self):
        profile = (SHARE / 'modem/usb/05c690d6').read_text()
        script = r'''
DEVICE=/dev/null
PROFILE_AT_TRANSPORT=1
_IS_COMPAL=1
REGOK=1
MODE_NUM=7
MODE=LTE
at_static() { :; }
mmcli() { return 1; }
qmi_channel_free() { return 1; }
qmicli() { echo unexpected; }
sms_tool() {
    case "$4" in
        at+cesq) echo '+CESQ: 99,99,255,255,20,45' ;;
        at+binfo) printf '<LTE PCC INFO>\n%s\n' "$BINFO" ;;
        'AT$QCSQ') echo '$QCSQ: -125,-2,0,0,-80' ;;
    esac
}
''' + profile + '\nprintf "%s|%s|%s" "$RSSI" "$TXPOWER" "$TX_IDLE"'
        for rssi, report, want in (
                ('', 'tx_pwr: 0 dBm,pa_gain_state 0', '-80|0 dBm|'),
                ('-75', 'tx_pwr:-3dBm', '-75|-3 dBm|'),
                ('', 'TX POWER INFO:<INVALID>\nLTE RRC STATE:IDLE_CAMPED_NORMAL', '-80||1'),
                ('', 'TX POWER INFO:<INVALID>', '-80||'),
                ('', 'tx_pwr: -256 dBm', '-80||')):
            result = shell(script, dict(os.environ, RES=str(SHARE), RSSI=rssi, BINFO=report))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, want, report)
