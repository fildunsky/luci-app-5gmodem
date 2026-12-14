import os
from pathlib import Path
import pty
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from connection import NetworkError
from serial_at import exchange, exclusive_port, reserved_port


class ReservedATTest(unittest.TestCase):
    def test_only_a_marked_ignored_port_on_the_same_usb_device_is_eligible(self):
        with TemporaryDirectory() as tmp, patch.object(Path, 'is_char_device', return_value=True):
            root = Path(tmp)
            dev = root / 'dev'
            (dev / '5gmodem').mkdir(parents=True)
            usb = root / 'usb' / '1-1'
            qmi = usb / '1-1:1.1'
            tty = usb / '1-1:1.3' / 'ttyUSB3'
            for path in (qmi, tty, root / 'tty' / tty.name, root / 'usbmisc' / 'cdc-wdm1'):
                path.mkdir(parents=True)
            (usb / 'subsystem').symlink_to(root / 'usb')
            (usb / 'idVendor').write_text('03f0')
            (usb / 'idProduct').write_text('9d1d')
            (usb / 'bConfigurationValue').write_text('1')
            (usb / 'bNumConfigurations').write_text('3')
            (qmi / 'bInterfaceNumber').write_text('01')
            (tty.parent / 'bInterfaceNumber').write_text('03')
            (root / 'usbmisc/cdc-wdm1/device').symlink_to(qmi)
            link = root / 'tty' / tty.name / 'device'
            link.symlink_to(tty)
            node = dev / tty.name
            node.touch()

            def probe(kind=9, control=6):
                props = dict(PrimaryPort='cdc-wdm1', Ports=[('cdc-wdm1', control), (tty.name, kind)])
                return reserved_port(props, dev=dev, sys_class=root)

            self.assertIsNone(probe())
            (dev / '5gmodem/at-ttyUSB3').symlink_to(node)
            self.assertEqual(probe(), (node, node.stat().st_ino))
            self.assertIsNone(probe(kind=3))
            self.assertIsNone(probe(control=7))
            for path, invalid in ((usb / 'bNumConfigurations', '1'), (qmi / 'bInterfaceNumber', '02'),
                                  (tty.parent / 'bInterfaceNumber', '02')):
                original = path.read_text()
                path.write_text(invalid)
                self.assertIsNone(probe())
                path.write_text(original)
            (usb / 'bConfigurationValue').write_text('3')
            self.assertIsNone(probe())
            (usb / 'bConfigurationValue').write_text('1')
            other = root / 'usb/1-2/1-2:1.3/ttyUSB3'
            other.mkdir(parents=True)
            link.unlink()
            link.symlink_to(other)
            self.assertIsNone(probe())

    def test_read_only_identity_reply_can_omit_ok_but_a_write_cannot(self):
        with (patch('serial_at.termios.tcflush'), patch('serial_at.select', return_value=([1], [1], [])),
              patch('serial_at.os.write', side_effect=lambda fd, data: len(data)) as write,
              patch('serial_at.os.read', side_effect=[b'\r\nSynthetic\r\n', b'\r\nPending\r\n', b''])):
            self.assertEqual(exchange(1, 'AT+CGMM', 1, manual=True), 'Synthetic')
            with self.assertRaises(OSError):
                exchange(1, 'AT+TEST=1', 1, manual=True)
            self.assertEqual(write.call_count, 2)

    def test_lock_waits_before_sending_and_rechecks_device_identity(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        device = os.ttyname(slave)
        inode = os.fstat(slave).st_ino
        with self.assertRaises(OSError), exclusive_port(device, inode + 1):
            self.fail('device changed')
        with exclusive_port(device, inode), self.assertRaises(NetworkError):
            with exclusive_port(device, inode):
                self.fail('port already in use')
        with patch('serial_at.fcntl.flock', side_effect=[BlockingIOError(11, 'busy'), None]) as lock:
            with exclusive_port(device, inode, wait=1):
                self.assertEqual(lock.call_count, 2)
