"""Run the actual temperature poll and LTE lock dispatcher with a fake AT port."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SHARE = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'
TEMP = (SHARE / 'modem/usb/413c81d7').read_text().split('O=$(sms_tool -d $DEVICE at "at^ca_info')[0]
BANDS = (SHARE / 'bands.sh').read_text()
WRITE = BANDS[BANDS.index('_celllock_write()'):BANDS.index('_celllock_remembered()')]
DISPATCH = BANDS[BANDS.index('\n\t"setcelllock")'):BANDS.index('\n\t"getantports")', BANDS.index('\n\t"setcelllock")'))]
FW = 'T77W968.F2.0.0.1.0.VF.001'

POLL = r"""
DEVICE=test
STATIC_CACHE="$PWD/static"
awk() { busybox awk "$@"; }
sms_tool() {
    case "$4" in
        AT+CGMR) printf '%s\r\n' "$FW" ;;
        at^temp\?)
            if [ -e queried ]; then printf '%s\n' "$RETRY"; touch repeated
            else printf '%s\n' "$READING"; touch queried; fi ;;
    esac
}
"""
PORT = r"""
. "$RES/$PROFILE"
_DEVICE=test
_PORT_OK=1
_bs_am=test
_bs_sec=m_test
awk() { busybox awk "$@"; }
logger() { :; }
_bands_flush() { :; }
uci() { echo "$*" >> uci.log; }
at_query() {
    echo "$2" >> calls
    case "$2" in
        AT+CGMR) echo "$FW"; echo OK ;;
        AT+CFUN=1,1) echo OK ;;
        *pci_lock\") echo "${PCI:-ERROR}" ;;
        *earfcn_lock\")
            if [ -s data ]; then
                echo "^EFS: $_dw_dir/earfcn_lock, $(cat data),"
                echo OK
            else echo ERROR; fi ;;
        *earfcn_lock\",*)
            case "$RESULT" in
                mismatch) echo '22,0b,00,00' > data; echo OK ;;
                reject) echo ERROR ;;
                timeout) return 1 ;;
                *) case "$2" in
                       *,0) : > data ;;
                       *) echo "$2" | cut -d '"' -f4 > data ;;
                   esac
                   echo OK ;;
            esac ;;
        *) return 1 ;;
    esac
}
"""


class Dell(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def poll(self, reading, retry='', fw=FW, profile='413c81e4'):
        for name in ('queried', 'repeated'):
            (self.root / name).unlink(missing_ok=True)
        result = subprocess.run(['busybox', 'sh', '-c', POLL + TEMP + '\necho "$TEMP"'],
                                env=dict(PATH=os.defpath, RES=str(SHARE), VIDPID='usb/'+profile,
                                         FW=fw, READING=reading, RETRY=retry),
                                cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(result.stderr, '')
        return result.stdout.strip().split()[0]

    def test_cold_history_and_repeat(self):
        self.assertEqual(self.poll('PA: 8C\nTSENS: 91C'), '9.1')
        self.assertEqual(self.poll('PA: 10C\nTSENS: 99C', 'PA: 10C\nTSENS: 98C'), '10')
        self.assertTrue((self.root / 'repeated').exists())
        self.assertEqual(self.poll('PA: 6C\nTSENS: 91C', 'PA: 6C\nTSENS: 91C'), '9.1')
        self.assertEqual(self.poll('PA: 6C\nTSENS: 90C', 'PA: 64C\nTSENS: 93C'), '93')
        self.assertEqual(self.poll('PA: 72C\nTSENS: 91C'), '91')

    def test_stale_history_and_freezing(self):
        (self.root/'static_tsens').write_text('999999999 9.1\n')
        self.assertEqual(self.poll('PA: 6C\nTSENS: 91C', 'PA: 6C\nTSENS: 91C'), '91')
        self.assertFalse((self.root / 'repeated').exists())
        self.assertEqual(self.poll('PA: 1C\nTSENS: 2.2C'), '2.2')
        self.assertEqual(self.poll('PA: 1C\nTSENS: 23C', 'PA: 1C\nTSENS: 24C'), '2.4')
        self.assertEqual(self.poll('PA: -17C\nTSENS: -16C'), '-16')

    def test_unconfirmed_and_other_profiles(self):
        self.assertEqual(self.poll('PA: 10C\nTSENS: 99C'), '99')
        self.assertEqual(self.poll('PA: 7C\nTSENS: 84C'), '8.4')
        self.assertEqual(self.poll('PA: 10C\nTSENS: 99C', 'PA: 10C'), '99')
        self.assertEqual(self.poll('PA: 8C\nTSENS: 91C', fw='other'), '91')
        self.assertEqual(self.poll('PA: 8C\nTSENS: 91C', profile='413c81d7'), '91')
        self.assertEqual(self.poll('PA: -8C\nTSENS: -7.5C'), '-7.5')
        self.assertEqual(self.poll('PA: 8C\nTSENS: 91C\nXO: 82C'), '82')

    def lock(self, *args, **params):
        script = PORT + WRITE + '\ncase "$1" in' + DISPATCH + '\nesac'
        env = dict(PATH=os.defpath, RES=str(SHARE/'modemband'), PROFILE='413c81e4', FW=FW)
        env.update(params)
        return subprocess.run(['busybox', 'sh', '-c', script, 'test', 'setcelllock', *args],
                              env=env, cwd=self.root, capture_output=True, text=True)

    def test_mm_dashboard_keeps_band_data(self):
        (self.root/'data').write_text('50,0C,00,00')
        effect = BANDS[BANDS.index('_celllock_effective()'):BANDS.index('_celllock_write()')]
        output = BANDS[BANDS.index('\t\t_mi_lock=""'):BANDS.index('\n\t\t;;', BANDS.index('\t\t_mi_lock=""'))]
        script = PORT + effect + """
_bo_proto=modemmanager
_mi_nrat=0
_mi_curmode=4g
_mi_arr() { [ "$2" != eutran- ] || echo 3; }
""" + output
        for port in ('test', ''):
            env = dict(PATH=os.defpath, RES=str(SHARE/'modemband'), PROFILE='413c81e4', FW=FW, MM_AT_PORT=port)
            result = subprocess.run(['busybox', 'sh', '-c', script], env=env, cwd=self.root,
                                    capture_output=True, text=True, check=True)
            data = json.loads(result.stdout)
            self.assertEqual(data['source'], 'mmcli')
            self.assertEqual(data['cur4g'], [3])
            self.assertEqual(data.get('celllock'), 'arfcn 3152' if port else None)
            self.assertEqual(data.get('earfcn_only'), 1 if port else None)

    def test_modemmanager_and_watchdog(self):
        self.assertNotEqual(self.lock('arfcn', '3152', _bo_proto='modemmanager').returncode, 0)
        self.assertFalse((self.root/'calls').exists())
        reply = self.lock('arfcn', '3152', _bo_proto='modemmanager', MM_AT_PORT='test')
        self.assertEqual(reply.returncode, 0, reply.stderr)
        self.assertNotEqual(self.lock('off', _dw_guard='arfcn 1500').returncode, 0)
        self.assertEqual((self.root/'data').read_text().strip(), '50,0c,00,00')
        self.assertEqual(self.lock('off', _dw_guard='arfcn 3152').returncode, 0)

    def test_roundtrip(self):
        for profile in ('413c81e4', '413c81e6'):
            reply = self.lock('arfcn', '3152', PROFILE=profile)
            self.assertEqual(reply.returncode, 0, reply.stderr)
            self.assertEqual((self.root/'data').read_text().strip(), '50,0c,00,00')
            self.assertIn('celllock=arfcn 3152', (self.root/'uci.log').read_text())
            self.assertEqual(self.lock('off', PROFILE=profile).returncode, 0)
            self.assertEqual((self.root/'data').read_text(), '')
            self.assertIn('delete 5gmodem.m_test.celllock', (self.root/'uci.log').read_text())
        log = (self.root/'calls').read_text()
        self.assertEqual(log.count('AT+CFUN=1,1'), 4)
        self.assertNotIn('pci_lock",', log)
        self.assertNotIn('SLBAND', log)

    def test_rejection_does_not_save_or_restart(self):
        for arg in ('-1', '99999', '0x123', '0300', '1500;AT'):
            self.assertNotEqual(self.lock('arfcn', arg).returncode, 0)
        self.assertNotEqual(self.lock('cell', '1500', '1').returncode, 0)
        for option in [dict(FW='other'), dict(PCI='OK'), dict(RESULT='reject'),
                       dict(RESULT='timeout'), dict(RESULT='mismatch')]:
            self.assertNotEqual(self.lock('arfcn', '3152', **option).returncode, 0)
        (self.root/'data').write_text('23,00')
        self.assertNotEqual(self.lock('off').returncode, 0)
        self.assertEqual((self.root/'data').read_text(), '23,00')
        self.assertNotIn('AT+CFUN', (self.root/'calls').read_text())
        self.assertFalse((self.root/'uci.log').exists())
