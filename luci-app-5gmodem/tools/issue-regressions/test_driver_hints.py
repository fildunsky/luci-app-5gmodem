"""Run collect.sh with synthetic USB and PCI devices, never real package managers."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from test_runtime_audit import SHARE, shell


class DriverHints(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.usb = self.root / 'sys/bus/usb/devices'
        self.pci = self.root / 'sys/bus/pci/devices'
        self.modules = self.root / 'lib/modules/current'
        for directory in (self.usb, self.pci, self.modules, self.root / 'bin'):
            directory.mkdir(parents=True)
        for tool in 'cat tr find sed awk readlink sort rm mkdir head grep'.split():
            (self.root / 'bin' / tool).symlink_to(shutil.which('busybox'))
        (self.root / 'modem').symlink_to(SHARE / 'modem')
        for script in ('drivers.sh', 'notmodem.sh', 'collect.sh'):
            source = (SHARE / script).read_text()
            for token in ('/sys/', '/lib/modules', '/lib/apk/', '/usr/lib/opkg/'):
                source = source.replace(token, str(self.root) + token)
            source = source.replace('/usr/share/5gmodem', str(self.root)).replace('/tmp/5gmodem', str(self.root))
            (self.root / script).write_text(source)
        (self.root / 'lib.sh').write_text(f'''
_catalog_dir={self.root}/modem
. "$_catalog_dir/catalog.sh"
uname() {{ echo current; }}
uci() {{ case "$*" in *ignore_vidpid) echo "$ignore" ;; esac; }}
ip() {{ :; }}
jsonfilter() {{ :; }}
''')
        self.collect = (self.root / 'collect.sh').read_text()

    def check(self, pm='apk', summary=False, ignore=''):
        # The scan may look up a package manager but must never execute it.
        stubs = '\n'.join(name + '() { echo executed >&2; return 1; }' for name in pm.split())
        script = f'PATH={self.root}/bin\nignore={ignore}\n{stubs}\n'
        if summary:
            script += self.collect.split('\nDIR=' + str(self.root) + '/reports')[0]
            script += '\n. "$RES/drivers.sh"\nDRIVER_ROWS=$(driver_scan)\nANON=1\n_sum_verdict | _filter\n'
        else:
            script += f'set -- drivers\n. {self.root}/collect.sh'
        result = shell(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        return result.stdout if summary else json.loads(result.stdout)

    def device(self, path, vidpid, interfaces):
        dev = self.usb / path
        dev.mkdir()
        vid, pid = vidpid.split(':')
        (dev / 'devnum').write_text('2\n')
        for key, value in (('idVendor', vid), ('idProduct', pid), ('bConfigurationValue', '1'),
                           ('product', 'untrusted <example>'), ('serial', 'private-serial')):
            (dev / key).write_text(value + '\n')
        for i, spec in enumerate(interfaces):
            if not spec:
                continue
            desc, _, drv = spec.partition('/')
            node = self.usb / f'{path}:1.{i}'
            node.mkdir()
            for name, value in zip(('bInterfaceClass', 'bInterfaceSubClass', 'bInterfaceProtocol', 'bNumEndpoints'),
                                   desc.split(':')):
                (node / name).write_text(value + '\n')
            if drv:
                (node / 'driver').symlink_to(self.root / 'sys/bus/usb/drivers' / drv)
        return dev

    def test_xmm_lite_no_ports_deduplicates_both_drivers_in_report_and_ui(self):
        self.device('1-1.2', '8087:095a', ['02:02:01', '0a:00:00', '02:02:00', '0a:00:00',
                                            '02:02:00', '0a:00:00', 'ff:01:00:02'] +
                    ['02:0d:00', '0a:00:01'] * 3)
        for pm, prefix in [('apk', 'apk update && apk add'), ('opkg', 'opkg update && opkg install')]:
            cmd = prefix + ' kmod-usb-acm kmod-usb-net-cdc-ncm'
            row, = self.check(pm)
            self.assertEqual(row['command'], cmd)
            self.assertEqual(row['missing'], 'cdc_acm cdc_ncm')
            text = self.check(pm, summary=True)
            self.assertIn(cmd, text)
            self.assertIn('USB 1-1.2 (8087:095a)', text)
            for bad in ('debug/unknown', 'NO MODEM FOUND', 'private-serial', 'untrusted', 'ModemManager'):
                self.assertNotIn(bad, text + str(row))

    def test_running_kernel_loaded_unloaded_and_builtin(self):
        self.device('2-2', '8087:095a', ['02:02:01', '02:0d:00'])
        (self.root / 'sys/module/cdc_ncm').mkdir(parents=True)
        other = self.modules.parent / 'old'
        other.mkdir()
        (other / 'cdc-acm.ko').touch()
        row, = self.check()
        self.assertEqual(row['command'], 'apk update && apk add kmod-usb-acm')
        self.assertEqual(row['unbound'], 'cdc_ncm')
        (self.modules / 'kernel/drivers').mkdir(parents=True)
        (self.modules / 'kernel/drivers/cdc-acm.ko.zst').touch()
        row, = self.check()
        self.assertEqual(row['unbound'], 'cdc_acm cdc_ncm')
        self.assertFalse(row['command'])
        (self.modules / 'kernel/drivers/cdc-acm.ko.zst').unlink()
        (self.modules / 'modules.builtin').write_text('kernel/drivers/usb/class/cdc-acm.ko\n')
        self.assertIn('dmesg', self.check(summary=True))
        self.assertNotIn('apk add', self.check(summary=True))

    def test_active_driver_registration_without_module_dir(self):
        self.device('2-2', '2c7c:6005', ['02:06:00/cdc_ether', 'ff:ff:ff:02'])
        (self.root / 'sys/bus/usb/drivers/option1').mkdir(parents=True)
        row, = self.check()
        self.assertEqual(row['unbound'], 'option')
        self.assertFalse(row['command'])

    def test_package_manager_choice_and_unknown_manager(self):
        self.device('1-2', 'ffff:1000', ['02:0e:00'])
        row, = self.check('')
        self.assertFalse(row['command'])
        self.assertEqual(row['packages'], 'kmod-usb-net-cdc-mbim')
        self.assertIn('Packages: kmod-usb-net-cdc-mbim', self.check('', summary=True))
        for db, expected in (('usr/lib/opkg/status', 'opkg'), ('lib/apk/db/installed', 'apk')):
            dest = self.root / db
            dest.parent.mkdir(parents=True)
            dest.touch()
            row, = self.check('apk opkg')
            self.assertTrue(row['command'].startswith(expected + ' update'))

    def test_per_device_including_identical_models_and_partial_bindings(self):
        self.device('1-1', '8087:095a', ['02:02:01/cdc_acm', '02:0d:00/cdc_ncm'])
        self.device('1-2', '8087:095a', ['02:02:01/cdc_acm', '02:0d:00'])
        self.device('1-3', '2c7c:6005', ['02:06:00/cdc_ether', 'ff:ff:ff:02', 'ff:ff:ff:03'])
        self.device('1-4', '19d2:0016', ['e0:01:03'])
        self.device('1-5', '12d1:1506', ['ff:02:16:01'])
        self.device('1-6', '2c7c:6005', ['02:06:00', 'ff:ff:ff:02/option'])
        rows = self.check('opkg')
        self.assertEqual({row['path']: row['packages'] for row in rows}, {
            '1-2': 'kmod-usb-net-cdc-ncm', '1-3': 'kmod-usb-serial-option',
            '1-4': 'kmod-usb-net-rndis', '1-5': 'kmod-usb-net-huawei-cdc-ncm',
            '1-6': 'kmod-usb-net-cdc-ether'})
        self.assertTrue(all(row['command'].startswith('opkg update && opkg install ') for row in rows))

    def test_qmi_serial_and_catalog_layout(self):
        self.device('1-1', '2c7c:0125', ['ff:ff:ff:02'] * 4 + ['ff:ff:ff:03'])
        self.device('1-2', '1199:9071', ['ff:ff:ff:02'] + [None] * 7 + ['ff:ff:ff:03'])
        self.device('1-3', '1bc7:1060', [None, None, 'ff:ff:ff:03'])
        self.device('1-4', '03f0:9d1d', [None, 'ff:ff:ff:03', None, 'ff:ff:ff:02'])
        self.device('1-5', '05c6:9025', [None, 'ff:ff:ff:02', None, 'ff:42:01:02', 'ff:ff:ff:03'])
        self.assertEqual([row['missing'] for row in self.check()],
                         ['option qmi_wwan', 'qcserial qmi_wwan', 'qmi_wwan', 'option qmi_wwan', 'option qmi_wwan'])

    def test_skip_bootloaders_debug_non_modems_and_unknown_or_ignored_layouts(self):
        for i, (device, interface) in enumerate((
                ('05c6:9008', 'ff:ff:ff:02'), ('413c:81d6', 'ff:42:03:02'),
                ('2c7c:0125', 'ff:42:01:02'), ('ffff:1111', 'ff:ff:ff:03'),
                ('ffff:2222', '02:02:01'), ('ffff:3333', '02:06:00'),
                ('19d2:1225', '08:06:50'), ('1d6b:0002', '09:00:00'),
                ('0403:6001', '02:0e:00'), ('2c7c:6005', 'ff:ff:ff:03'),
                ('1bc7:1060', 'ff:ff:ff:03'), ('ffff:4444', '02:0e:00'))):
            self.device(f'1-{i+1}', device, [interface])
        self.assertEqual(self.check(ignore='ffff:4444'), [])

    def test_serial_driver_can_claim_a_data_interface(self):
        self.device('1-1', '3466:3301', ['ff:02:16:01/option'])
        self.device('1-2', '05c6:9025', ['ff:ff:ff:02/option'] * 4 + ['ff:ff:ff:03/option'])
        self.device('1-3', '05c6:9025', ['ff:ff:ff:02/option'] * 4 + ['ff:ff:ff:03/qmi_wwan'])
        self.assertEqual([row['missing'] for row in self.check()], ['huawei_cdc_ncm', 'qmi_wwan'])

    def test_reenumerated_device_is_discarded(self):
        self.device('1-1', '8087:095a', ['02:02:00', '02:0d:00'])
        self.device('1-2', '8087:095a', ['02:0d:00'])
        # Simulate the kernel assigning a new device number during enumeration.
        lib = self.root / 'drivers.sh'
        lib.write_text(lib.read_text().replace('_driver_usb() {', '''_driver_usb() {
	[ "$path" != 1-1 ] || echo 3 > "$node/devnum"
'''))
        self.assertEqual([row['path'] for row in self.check()], ['1-2'])

    def test_pci_and_mhi_only_infer_protocol_from_enumerated_channels(self):
        self.device('1-1', '8087:095a', ['02:02:00/cdc_acm', '02:0d:00/cdc_ncm'])
        for i, (vendor, device, drv) in enumerate((('17cb', '0308', ''), ('14c3', '4d75', ''),
                                                    ('17cb', '0308', 'mhi_q'), ('17cb', '0308', 'mhi-pci-generic'),
                                                    ('ffff', '1111', ''))):
            node = self.pci / f'0000:0{i+1}:00.0'
            node.mkdir()
            (node / 'vendor').write_text('0x' + vendor + '\n')
            (node / 'device').write_text('0x' + device + '\n')
            if drv:
                (node / 'driver').symlink_to(self.root / drv)
                for channel in ('DUN', 'MBIM', 'IP_HW0_MBIM'):
                    (node / 'mhi0' / ('mhi0_' + channel)).mkdir(parents=True)
        self.assertEqual([row['packages'] for row in self.check()],
                         ['kmod-mhi-pci-generic', 'kmod-mtk-t7xx', 'kmod-mhi-wwan-ctrl kmod-mhi-wwan-mbim'])


if __name__ == '__main__':
    unittest.main()
