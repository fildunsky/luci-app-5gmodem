"""Exercise the manual Cudy power button against a synthetic dual-root xHCI bus."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE


class CudyPower(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.driver = self.root / 'sys/bus/platform/drivers/xhci-mtk'
        self.controller = self.root / 'sys/devices/platform/11200000.usb'
        self.device = self.controller / 'usb2/2-1'
        self.port = self.device / '2-1:1.0'
        self.port.mkdir(parents=True)
        self.driver.mkdir(parents=True)
        (self.driver / '11200000.usb').symlink_to(self.controller)
        (self.driver / 'bind').touch()
        (self.driver / 'unbind').touch()
        (self.controller / 'of_node').mkdir()
        self.supply = self.controller / 'of_node/vbus-supply'
        self.supply.write_bytes(b'\0\0\0\x1f')
        usb = self.root / 'sys/bus/usb/devices'
        usb.mkdir(parents=True)
        (usb / '2-1').symlink_to(self.device)
        for field, value in [('idVendor', '1234'), ('idProduct', '0001'), ('bDeviceClass', '00'),
                             ('2-1:1.0/bInterfaceClass', 'ff'), ('authorized', '1')]:
            (self.device / field).write_text(value)
        self.board = self.root / 'tmp/sysinfo/board_name'
        self.board.parent.mkdir(parents=True)
        self.board.write_text('cudy,wbr3000uax-v1-ubootmod')
        script = (SHARE / 'reboot_modem.sh').read_text()
        script = re.sub(r'/(?:sys|tmp)/', lambda m: str(self.root) + m[0], script)
        self.script = script.split('if [ "$MODE" = haspower ];')[0].replace(
            '/usr/share/5gmodem/modemswitch.sh resolve', ':')

    def run_button(self, action, path='2-1', interrupt=False, detach=True):
        prelude = """
uci() { case "$*" in *5gmodem.m_2_1.vidpid) echo 1234:0001 ;; esac; }
logger() { :; }
sleep() {
    if [ "$1" = 2 ] && [ -s "$XHCI/unbind" ]; then
        [ "$detach" = 0 ] || unlink "$XHCI/$XHCI_ID"
        if [ "$interrupt" = 1 ]; then exit 1; fi
    elif [ "$1" = 1 ] && [ -s "$XHCI/bind" ]; then
        ln -s "$ctrl_path" "$XHCI/$XHCI_ID" 2>/dev/null || :
    fi
}
"""
        env = dict(ctrl_path=str(self.controller), interrupt=str(int(interrupt)),
                   detach=str(int(detach)), PATH='/bin:/usr/bin')
        cmd = ['busybox', 'ash'] if shutil.which('busybox') else ['sh']
        r = subprocess.run(cmd + ['-c', prelude + self.script, 'reboot_modem.sh', action, 'for=' + path],
                           capture_output=True, timeout=4, env=env, text=True, check=True)
        return json.loads(r.stdout)

    def test_both_layouts_and_manual_cycle(self):
        self.assertEqual(self.run_button('hasusbpower')['method'], 'xhci-mtk')
        self.assertFalse((self.driver / 'unbind').read_bytes())
        self.board.write_text('cudy,wbr3000uax-v1')
        self.assertTrue(self.run_button('usbvbus')['success'])
        for op in ('bind', 'unbind'):
            self.assertEqual((self.driver / op).read_text().strip(), '11200000.usb')
        self.assertTrue((self.driver / '11200000.usb').exists())
        self.assertFalse((self.root / 'tmp/5gmodem-vbus.lock').exists())

    def test_tr3000_needs_real_supply(self):
        for suffix in ('', '-ubootmod'):
            self.board.write_text('cudy,tr3000-v1' + suffix)
            self.assertEqual(self.run_button('hasusbpower')['method'], 'xhci-mtk')
        self.supply.unlink()
        self.assertFalse(self.run_button('usbvbus')['success'])

    def test_other_root_hotplug_blocks_the_cycle(self):
        self.assertEqual(self.run_button('hasusbpower')['method'], 'xhci-mtk')
        other = self.controller / 'usb1/1-1'
        other.mkdir(parents=True)
        (other / 'idVendor').write_text('4321')
        self.assertFalse(self.run_button('usbvbus')['success'])
        self.assertEqual(self.run_button('hasusbpower')['method'], 'authorized')
        self.assertEqual((self.driver / 'unbind').read_text(), '')

    def test_refuse_unsupported_or_replaced_device(self):
        for path in ('1-1', '2-1.1', 'ccci'):
            self.assertFalse(self.run_button('usbvbus', path)['success'])
        for file, value in [(self.board, 'cudy,other'), (self.device / 'idProduct', '0002'),
                            (self.device / 'bDeviceClass', '09'), (self.port / 'bInterfaceClass', '08')]:
            old = file.read_text()
            file.write_text(value)
            self.assertFalse(self.run_button('usbvbus')['success'])
            file.write_text(old)
        self.supply.unlink()
        self.assertFalse(self.run_button('usbvbus')['success'])
        self.assertEqual((self.driver / 'unbind').read_text(), '')

    def test_cleanup_rebinds_after_interruption(self):
        self.assertFalse(self.run_button('usbvbus', interrupt=True)['success'])
        self.assertEqual((self.driver / 'bind').read_text().strip(), '11200000.usb')
        self.assertTrue((self.driver / '11200000.usb').exists())

    def test_driver_still_bound_is_not_a_successful_cycle(self):
        self.assertFalse(self.run_button('usbvbus', detach=False)['success'])
        self.assertEqual((self.driver / 'bind').read_text(), '')
        self.assertFalse((self.root / 'tmp/5gmodem-vbus.lock').exists())

    def test_unattended_recovery_keeps_its_port_local_method(self):
        self.assertEqual(self.run_button('usbpower')['method'], 'authorized')
        self.assertEqual((self.driver / 'unbind').read_text(), '')


if __name__ == '__main__':
    unittest.main()
