import json
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem/powercheck.sh'


class UsbPowerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.sysfs = root / 'usb'
        self.klog = root / 'klog'
        self.modems = root / 'modems'
        (root / 'uptime').write_text('200.00 50.00\n')
        listmodems = root / 'listmodems.sh'
        listmodems.write_text(f'#!/bin/sh\ncat "{self.modems}"\n')
        listmodems.chmod(0o755)
        for path in ('3-5.2', '3-6'):
            device = self.sysfs / path
            cdc = device / f'{path}:1.0'
            cdc.mkdir(parents=True)
            (device / 'bMaxPower').write_text('500mA\n')
            (cdc / 'bInterfaceClass').write_text('02\n')
        self.script = root / 'powercheck.sh'
        source = (SCRIPT.read_text().replace('/usr/share/5gmodem', str(root))
                  .replace('/sys/bus/usb/devices', str(self.sysfs))
                  .replace('/proc/uptime', str(root / 'uptime')))
        self.script.write_text(f'jsonfilter() {{ cat; }}\ndmesg() {{ cat "{self.klog}"; }}\n' + source)

    def check_power(self, log, paths='3-5.2\n3-6\n'):
        self.klog.write_text(log)
        self.modems.write_text(paths)
        output = subprocess.check_output(['sh', str(self.script)], text=True)
        return json.loads(output)

    def test_unbound_cdc_with_clean_usb_log_does_not_warn(self):
        data = self.check_power('[ 199.123] usb 3-5.2: new high-speed USB device\n')
        self.assertEqual(data, dict(modems=2, total_ma=1000, kernel_errors=0, suspect=0, paths=''))

    def test_recent_faults_warn_only_on_the_affected_modem_card(self):
        for message in ('usb 3-5.2: device descriptor read/64, error -71',
                        'usb usb3-port5: Cannot enable. Maybe the USB cable is bad?',
                        'usb 3-5-port2: over-current condition'):
            with self.subTest(message=message):
                data = self.check_power(f'[ 199.456] {message}\n')
                self.assertEqual(data, dict(modems=2, total_ma=1000, kernel_errors=1,
                                            suspect=1, paths='3-5.2'))

    def test_overcurrent_warns_when_modem_never_enumerates(self):
        data = self.check_power('[ 199.456] usb usb3-port5: over-current condition\n', paths='')
        self.assertEqual(data, dict(modems=0, total_ma=0, kernel_errors=1, suspect=1, paths=''))

    def test_old_usb_errors_and_non_usb_errors_do_not_warn(self):
        data = self.check_power('[  10.321] usb 3-5.2: device descriptor read/64, error -71\n'
                                '[ 199.321] netdev: error -71\n')
        self.assertEqual(data['suspect'], 0)
        self.assertEqual(data['paths'], '')


if __name__ == '__main__':
    unittest.main()
