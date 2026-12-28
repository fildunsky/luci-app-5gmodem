"""Run BusyBox through the OpenWrt trial path with simulated USB and AT."""
import subprocess
import tempfile
from pathlib import Path
import unittest

RES = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'


class CellTrial(unittest.TestCase):
    def test_shared_profiles_only_clear_lte(self):
        for profile in ('_foxconn_mv32_common', '_qualcomm_sdx55_common', '_quectel_common2'):
            with self.subTest(profile=profile):
                commands = subprocess.check_output(['busybox', 'ash', '-c', """
                    exec 3>&1
                    RES=$1; . "$RES/$2"; _DEVICE=/dev/null; CELL_TRIAL_OWNER=1
                    sms_tool() {
                        echo "$4" >&3
                        case "$4" in
                            *qnwlock*4g*","*) echo OK ;;
                            *qnwlock*) echo '+QNWLOCK: "common/4g",1,1500,0' ;;
                            *) echo OK ;;
                        esac
                    }
                    setcelllock off
                """, 'ash', str(RES / 'modemband'), profile], text=True)
                self.assertRegex(commands, 'LTE_LOCK|qnwlock')
                self.assertNotRegex(commands, 'NR5G_LOCK|WCDMA_LOCK|save_ctrl')

    def test_invalid_lock_is_not_off(self):
        for profile in ('_foxconn_mv32_common', '_qualcomm_sdx55_common'):
            state = subprocess.check_output(['busybox', 'ash', '-c', """
                RES=$1; . "$RES/$2"; _DEVICE=/dev/null; CELL_TRIAL_OWNER=1
                sms_tool() { echo '^LTE_LOCK: (12,'; }
                getcelllock
            """, 'ash', str(RES / 'modemband'), profile], text=True)
            self.assertEqual(state.strip(), 'Unsupported')

    def test_temporary_mask_does_not_change_boot_selection(self):
        body = (RES / 'bands.sh').read_text().split('_persist_bands() {', 1)[1].split('\n}', 1)[0]
        script = '_persist_bands() {' + body + """
}
active_modem() { echo 1-1; }
uci() { echo "$*" >&3; }
exec 3>&1
CELL_TRIAL_OWNER=1
_persist_bands "" 3 || :
"""
        self.assertEqual(subprocess.check_output(['busybox', 'ash', '-c', script]), b'')
        saved = subprocess.check_output(['busybox', 'ash', '-c', script.replace('OWNER=1', 'OWNER=0')])
        self.assertIn(b'save_band=3', saved)

    def test_pci_generation(self):
        body = (RES / 'lib.sh').read_text().split('modem_generation() {', 1)[1].split('\n}', 1)[0]
        with tempfile.TemporaryDirectory() as work:
            slot = Path(work) / '0000:01:00.0'
            source = 'modem_generation() {' + body.replace('/sys/bus/pci/devices', work)
            generation = []
            for name in ('first', 'second'):
                target = Path(work) / name
                target.mkdir()
                slot.symlink_to(target)
                generation.append(subprocess.check_output(
                    ['busybox', 'ash', '-c', source + '\n}\nmodem_generation 0000:01:00.0'], text=True))
                slot.unlink()
            self.assertNotEqual(*generation)

    def simulate(self, swapped=False):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'lte-earfcn.tsv').symlink_to(RES / 'lte-earfcn.tsv')
            (root / 'devnum').write_text('2\n' if swapped else '1\n')
            (root / 'lib.sh').write_text("""
snap_key() { echo unit; }
secname() { echo m_unit; }
uptime_s() { echo 999999999; }
uci() { case "$*" in *.imei) echo 000000000000000 ;; *.proto) echo qmi ;; *) echo modem ;; esac; }
ifstatus() { echo fixture; }
jsonfilter() {
    case "$*" in
        *.imei) echo 000000000000000 ;;
        *.device_generation|*.registration) echo 1 ;;
        *.l3_device) echo test0 ;;
        *.earfcn) echo 1900 ;;
        *.pci) echo 0 ;;
        *.rsrp) echo -88 ;;
        *.sinr) echo 12 ;;
    esac
}
""")
            (root / 'metrics_unit.stamp').write_text('999999999')
            script = (RES / 'cell-trial.sh').read_text().replace('/tmp/5gmodem', work)
            generation = (RES / 'lib.sh').read_text().split('modem_generation() {', 1)[1].split('\n}', 1)[0]
            with (root / 'lib.sh').open('a') as f:
                f.write('modem_generation() {' + generation.replace('/sys/bus/usb/devices/$1/devnum',
                                                                    work + '/devnum') + '\n}\n')
            script = script.replace('sleep 1\n', ':\n').replace('latency=$(ping_ms)', 'latency=12')
            script = script.replace('( run_trials "$@" ) </dev/null >/dev/null 2>&1 &', 'run_trials "$@"')
            (root / 'job').write_text(script)
            driver = root / 'bands.sh'
            driver.write_text('''#!/bin/sh
case "$1" in
 getcelllock) cat lock 2>/dev/null || echo off ;;
 setcelllock) echo "$2" >>writes; echo "$2 $3 $4" | sed 's/ for=.*//;s/ *$//' >lock ;;
esac
''')
            driver.chmod(0o700)
            subprocess.run(['busybox', 'ash', str(root / 'job'), 'openwrt', '1-1', 'scan', 'ping',
                            'keep', '1900:0'], timeout=5)
            path = root / 'trial-1-1'
            if swapped:
                self.assertFalse((path / 'writes').exists())
                self.assertEqual((path / 'state').read_text().strip(), 'failed')
            else:
                self.assertEqual((path / 'state').read_text().strip(), 'done')
                self.assertEqual((path / 'writes').read_text().splitlines(), ['cell', 'off'])
                self.assertIn('yes 1900 0 -88 12 12', (path / 'rows').read_text())

    def test_roundtrip(self):
        self.simulate()

    def test_usb_swap(self):
        self.simulate(swapped=True)
