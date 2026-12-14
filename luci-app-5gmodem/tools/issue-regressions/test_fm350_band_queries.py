import os
import subprocess
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import ROOT, SHARE, shell


class Fm350BandQueries(unittest.TestCase):
    def run_profile(self, body, scenario):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            commands = temp / 'commands'
            profiles = SHARE / 'modemband'
            for name in ('0e8d7127', '_fibocom_fm350_common'):
                (temp / name).write_text(
                    (profiles / name).read_text().replace('/tmp/5gmodem/', str(temp) + '/'),
                )
            result = shell(r'''
sms_tool() { echo "unbounded sms_tool: $*" >&2; return 1; }
logger() { :; }
at_query() {
    [ "$1" = /dev/ttyUSB3 ] || return 1
    printf '%s\n' "$2" >> "$COMMANDS"
    case "$2" in
        *\?) [ -z "$AT_QUERY_RAW" ] || return 1 ;;
        *) [ "$AT_QUERY_RAW" = 1 ] || return 1 ;;
    esac
    case "$2" in
        'AT+GTACT?')
            if [ ! -f "$WRITTEN" ]; then
                echo '+GTACT: 20,6,3,101'
            elif [ "$SCENARIO" != stalled ]; then
                echo '+GTACT: 20,6,3,103'
            fi ;;
        'AT+GTACT=20,6,3,103')
            if [ "$SCENARIO" = fallback ]; then
                printf 'ERROR\r\n'
            else
                : > "$WRITTEN"
                printf 'OK\r\n'
            fi ;;
        'AT+GTACT=,,,103')
            : > "$WRITTEN"
            printf 'OK\r\n' ;;
        'AT+GTACT=2'|'AT+GTACT=20,6,3,0')
            printf '%s\r\n' "$2"
            case "$SCENARIO" in
                rejected) printf 'OK\r\n+CME ERROR: 100\r\n' ;;
                timeout) : ;;
                acknowledged) printf ' OK \r\n\r\n \r\n' ;;
            esac ;;
    esac
    return 0
}
. "$RES/0e8d7127"
_DEVICE=/dev/ttyUSB3
''' + body, dict(
                os.environ, RES=str(temp), SCENARIO=scenario, AT_QUERY_RAW='',
                COMMANDS=str(commands), WRITTEN=str(temp / 'written'),
            ))
            return result, commands.read_text().splitlines()

    def test_nr_read_uses_the_same_encoding_as_capabilities(self):
        with tempfile.TemporaryDirectory() as temp:
            script = (SHARE / 'modemband/_fibocom_fm350_common').read_text().replace(
                '/tmp/5gmodem/', temp + '/') + r"""
_DEVICE=/dev/null
_fibocom_band_at() {
    case "$1" in
        'AT+GTACT=?') echo '+GTACT: (20),(6),(3),(900),(1),(103),(),(),(501,5078,50257,50512)' ;;
        'AT+GTACT?') echo '+GTACT: 20,6,3,1,103,850,900,1800,501,5078,50257,50512' ;;
    esac
}
_fm350_caps nr
getbands5gnsa
"""
            result = subprocess.run(['busybox', 'ash', '-c', script], text=True,
                                    capture_output=True, timeout=5, check=True)
            self.assertEqual([line.strip() for line in result.stdout.splitlines()],
                             ['1 78 257 512', '1 78 257 512'])

    def test_band_read_uses_bounded_at_transport(self):
        result, commands = self.run_profile('getbands\n', 'read')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '1')
        self.assertEqual(commands, ['AT+GTACT?'])

    def test_band_write_reports_success_after_readback(self):
        result, commands = self.run_profile(
            "_fm350_gtact_set 103 '^1[0-9][0-9]$' 6p\n", 'changed',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(commands, ['AT+GTACT?', 'AT+GTACT=20,6,3,103', 'AT+GTACT?'])

    def test_band_write_retries_after_rejected_first_form(self):
        result, commands = self.run_profile(
            "_fm350_gtact_set 103 '^1[0-9][0-9]$' 6p\n", 'fallback',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(commands, [
            'AT+GTACT?', 'AT+GTACT=20,6,3,103', 'AT+GTACT?',
            'AT+GTACT=,,,103', 'AT+GTACT?',
        ])

    def test_setmode_requires_terminal_ok(self):
        for scenario, status in [('rejected', 1), ('timeout', 1), ('acknowledged', 0)]:
            with self.subTest(scenario=scenario):
                result, commands = self.run_profile('setmode 2\n', scenario)
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                self.assertEqual(commands, ['AT+GTACT=2'])

    def test_band_reset_without_capabilities_requires_terminal_ok(self):
        for scenario, status in [('rejected', 1), ('acknowledged', 0)]:
            with self.subTest(scenario=scenario):
                result, commands = self.run_profile(
                    "_fm350_gtact_set 0 '^1[0-9][0-9]$' 6p\n", scenario,
                )
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                self.assertEqual(commands, ['AT+GTACT?', 'AT+GTACT=?', 'AT+GTACT=20,6,3,0'])

    def test_missing_readback_stops_additional_writes(self):
        result, commands = self.run_profile(
            "_fm350_gtact_set 103 '^1[0-9][0-9]$' 6p\n", 'stalled',
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(commands, ['AT+GTACT?', 'AT+GTACT=20,6,3,103', 'AT+GTACT?'])


class Fm350BootRestore(unittest.TestCase):
    def test_prepare_distinguishes_unverified_already_set_and_changed_masks(self):
        bands = (SHARE / 'bands.sh').read_text()
        body = bands.split('\t"restorebands")\n', 1)[1].split('\n\t\t;;\n', 1)[0]
        stub = r'''
set -- restorebands prepare-fm350
active_modem() { echo 2-1; }
uci() {
    case "$3" in
        *.save_band) echo '1 3' ;;
        *.save_band5gnsa) echo 78 ;;
    esac
}
getbands() { echo "$LTE"; }
getbands5gnsa() { echo "$NR"; }
setbands() { [ "$LTE_WRITE" = ok ]; }
setbands5gnsa() { [ "$NR_WRITE" = ok ]; }
logger() { :; }
sleep() { exit 90; }
'''
        for lte, nr, lte_write, nr_write, expected in (
            ('1 3', '78', '', '', 3),
            ('1 3 7', '41 78', 'ok', 'ok', 0),
            ('', '78', '', '', 4),
            ('1 3', '41 78', '', '', 4),
            ('1 3 7', '41 78', 'ok', '', 5),
        ):
            with self.subTest(lte=lte, nr=nr, expected=expected):
                result = shell(stub + body, env=dict(os.environ, LTE=lte, NR=nr,
                                                     LTE_WRITE=lte_write, NR_WRITE=nr_write))
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_ifup_retries_only_unconfirmed_fm350_prepare(self):
        proto = (ROOT / 'root/lib/netifd/proto/fibocom.sh').read_text()
        prepare = proto[proto.index('\tlocal bands_changed=0'):proto.index('\n\tlocal ip="" try')]
        hook = (ROOT / 'root/etc/hotplug.d/iface/31-5gmodem-bands').read_text()
        prepare = prepare.replace('/tmp/5gmodem', '$T').replace('/usr/share/5gmodem/bands.sh', 'restore_bands')
        hook = hook.replace('/tmp/5gmodem', '$T').replace('/usr/share/5gmodem/bands.sh', 'restore_bands')
        stub = r'''
uci() {
    case "$*" in
        '-q show 5gmodem') echo "5gmodem.m_2_1.network='modem'" ;;
        *m_2_1.network) echo modem ;;
        *m_2_1.path) echo 2-1 ;;
        *m_2_1.vidpid) echo "$VIDPID" ;;
        *m_2_1.at_port) echo /dev/ttyUSB1 ;;
        *m_2_1.save_band) echo '1 3' ;;
        *m_2_1.save_band5gnsa) echo 78 ;;
    esac
}
cat() {
    case "$1" in */devnum) echo 2 ;; *) command cat "$@" ;; esac
}
restore_bands() {
    echo "$2 ${_AT_LOCK_HELD:-unlocked}" >> "$T/calls"
    case "$2" in prepare*) return "$PREPARE_RC" ;; esac
}
interface=modem; INTERFACE=modem; ACTION=ifup; usbpath=2-1
export _AT_LOCK_HELD=ttyUSB3
'''
        for vidpid, prepare_rc, expected in (
            ('0e8d:7127', 0, 'prepare-fm350 unlocked\ncold=1 lock=ttyUSB3\n'),
            ('0e8d:7127', 3, 'prepare-fm350 unlocked\ncold=0 lock=ttyUSB3\n'),
            ('0e8d:7127', 4, 'prepare-fm350 unlocked\ncold=0 lock=ttyUSB3\nretry-fm350 unlocked\n'),
            ('0e8d:7127', 5, 'prepare-fm350 unlocked\ncold=1 lock=ttyUSB3\nretry-fm350 unlocked\n'),
            ('2cd2:0001', 1, 'prepare ttyUSB3\ncold=0 lock=ttyUSB3\n'),
        ):
            with self.subTest(vidpid=vidpid, prepare_rc=prepare_rc), tempfile.TemporaryDirectory() as temp:
                # The hook writes its generation marker before scheduling the asynchronous restore.
                body = stub + 'dial_prepare() {\n' + prepare
                body += '\necho "cold=$bands_changed lock=$_AT_LOCK_HELD" >> "$T/calls"\n}\ndial_prepare\n'
                body += '(\n' + hook + '\nwait\n)\n(\n' + hook + '\nwait\n)\n'
                result = shell(body, env=dict(os.environ, T=temp, VIDPID=vidpid, PREPARE_RC=str(prepare_rc)))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((Path(temp) / 'calls').read_text(), expected)
