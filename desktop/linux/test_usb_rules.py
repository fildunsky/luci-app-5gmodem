"""Cross-check the Linux rules and the OpenWrt coldplug path on a fake USB bus."""
from pathlib import Path
import runpy
from shutil import which
from subprocess import run
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from profile_catalog import capabilities, usb_layout
from radio_common import RES
from usb_rules import generate, read_layout


SAMPLE = """# Synthetic QMI module
PROFILE_USB_CONFIG_COUNT=2
PROFILE_USB_BOOT_CONFIG=1
PROFILE_QMI_AT_CONFIG=2
PROFILE_USB_QMI_IFACE=10
PROFILE_USB_AT_IFACE=11
PROFILE_USB_SERIAL=native
"""


class USBRulesTest(unittest.TestCase):
    def setUp(self):
        tree = TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        self.root = Path(tree.name)
        self.profiles = self.root / 'modem/usb'
        self.profiles.mkdir(parents=True)
        for name in ('catalog.sh', 'resolve.awk'):
            (self.root / 'modem' / name).write_text((RES / 'modem' / name).read_text().replace(
                '/usr/share/5gmodem', str(self.root)))
        # Only stage the two physical layouts exercised in this test bus.
        self.catalog = self.root / 'modem/catalog.tsv'
        self.catalog.write_text(''.join(line for line in (RES / 'modem/catalog.tsv').read_text().splitlines(True)
                                        if line.startswith('usb/03f09d1d')))
        self.output = self.root / 'out'
        self.sample = self.profiles / '123400ab'
        self.sample.write_text(SAMPLE + 'exit 9\n')
        self.hp = self.profiles / '03f09d1d'
        self.hp.write_bytes((RES / 'modem/usb' / self.hp.name).read_bytes())
        self.node = self.root / 'devices/1-1'
        self.node.mkdir(parents=True)
        self.config = self.node / 'bConfigurationValue'
        self.shell = ['busybox', 'ash'] if which('busybox') else ['sh']

    def openwrt(self, profile, count, current):
        # Never execute the system's hotplug worker or access real USB nodes.
        script = (RES / 'usbports.sh').read_text().rsplit('\ncase "$1" in', 1)[0]
        script = (script.replace('/tmp/5gmodem', str(self.root))
                  .replace('/usr/share/5gmodem', str(self.root))
                  .replace('/sys/bus/usb/devices', str(self.node.parent)))
        for key, value in dict(idVendor=profile.name[:4], idProduct=profile.name[4:],
                               bDeviceClass='00', bNumInterfaces='5', bNumConfigurations=count,
                               bConfigurationValue=current).items():
            (self.node / key).write_text(f'{value}\n')
        script += """
sleep() { :; }
logger() { :; }
bind_ports() { echo "bind $1 $2"; }
coldplug
echo "$(driver_for "$1" "$2"):$(data_iface_for "$1" "$2")"
"""
        result = run([*self.shell, '-c', script, 'test', profile.name[:4], profile.name[4:]],
                     capture_output=True, text=True, check=True)
        return self.config.read_text().strip(), result.stdout.strip()

    def test_device_specific_modes_and_serial_assignment(self):
        paths = generate(self.profiles, self.output)
        self.assertEqual(len(paths), 3)
        qmi = (self.output / 'qmi/89-5gmodem-03f09d1d.rules').read_text()
        mbim = (self.output / 'mbim/89-5gmodem-03f09d1d.rules').read_text()
        for rule, target in ((qmi, 1), (mbim, 3)):
            self.assertIn('ATTR{bNumConfigurations}=="3", ATTR{bConfigurationValue}=="2", '
                          f'ATTR{{bConfigurationValue}}="{target}"', rule)
        self.assertIn('DRIVER=="qmi_wwan", ATTR{bInterfaceNumber}=="01"', qmi)
        self.assertIn('ENV{ID_USB_INTERFACE_NUM}=="03"', qmi)
        self.assertIn('KERNEL=="*:2.0"', qmi)
        self.assertIn('03f0 9d1d ff', qmi)
        for token in ('ID_MM_PORT_IGNORE', 'new_id', 'kmod load', 'ttyUSB'):
            self.assertNotIn(token, mbim)
        self.assertEqual(self.openwrt(self.hp, 3, 2), ('1', 'bind 03f0 9d1d\noption1:1'))
        self.assertEqual(self.openwrt(self.hp, 3, 1), ('1', 'bind 03f0 9d1d\noption1:1'))
        self.assertEqual(self.openwrt(self.hp, 3, 3), ('3', 'option1:1'))
        self.assertEqual(self.openwrt(self.hp, 1, 1), ('1', 'option1:1'))
        if which('udevadm') and 'verify' in run(['udevadm', '--help'], capture_output=True, text=True).stdout:
            run(['udevadm', 'verify', *paths], capture_output=True, check=True)

    def test_lcd_can_restage_rules_when_metrics_are_already_wired(self):
        wire = runpy.run_path(str(Path(__file__).with_name('almond-integrate.py')))['wire_panel_features']
        draw = 'NativeModem.draw(native_modem_area(), native, native_modem_tile);'
        extra = 'NativeModem.extra(native_modem_page, native_modem_offset, native_modem_bands);'
        source = '\n'.join(('function draw_radio_metrics_card() {}', draw, extra,
                            'if (modem_widgets) d.lte = modem_widgets;'))
        integrated = wire(source)
        self.assertIn('if (modem_widgets) { d.lte = modem_widgets; d.modem_present = true; }', integrated)
        self.assertIn('native_modem_tile, draw_radio_metrics_card);', integrated)
        self.assertIn('native_modem_bands, true);', integrated)
        self.assertEqual(wire(integrated), integrated)
        with self.assertRaises(ValueError):
            wire(integrated + '\n' + draw)

    def test_new_id_uses_its_own_layout_on_both_systems(self):
        generate(self.profiles, self.output)
        qmi = (self.output / 'qmi/89-5gmodem-123400ab.rules').read_text()
        self.assertIn('ATTR{idVendor}=="1234", ATTR{idProduct}=="00ab"', qmi)
        self.assertIn('ENV{ID_USB_INTERFACE_NUM}=="0b"', qmi)
        self.assertNotIn('new_id', qmi)
        self.assertNotIn('kmod load', qmi)
        self.assertEqual(self.openwrt(self.sample, 2, 1), ('2', 'native:10'))
        self.sample.write_text(SAMPLE.replace('native', 'option1'))
        generate(self.profiles, self.output)
        qmi = (self.output / 'qmi/89-5gmodem-123400ab.rules').read_text()
        self.assertIn('ATTR{bInterfaceNumber}=="0a"', qmi)
        self.assertIn('*:2.11/driver', qmi)
        self.assertEqual(self.openwrt(self.sample, 2, 1), ('2', 'bind 1234 00ab\noption1:10'))

    def test_mbim_only_composition_never_offers_a_serial_console(self):
        from luci_adapter import at_console
        with self.catalog.open('a') as catalog:
            catalog.writelines(line for line in (RES / 'modem/catalog.tsv').read_text().splitlines(True)
                               if line.startswith('usb/05c69063'))
        compal = self.profiles / '05c69063'
        compal.write_bytes((RES / 'modem/usb' / compal.name).read_bytes())
        generate(self.profiles, self.output)
        name = '89-5gmodem-05c69063.rules'
        self.assertFalse((self.output / 'qmi' / name).exists())
        rule = (self.output / 'mbim' / name).read_text()
        self.assertIn('ATTR{bConfigurationValue}=="1", ATTR{bConfigurationValue}="3"', rule)
        self.assertNotIn('ttyUSB', rule)
        self.assertEqual(at_console(dict(transport='mm', control='mbim', capabilities=[],
                                         details={'usb_id': '05c6:9063'})), 'mbim')
        for current in (0, 1, 3):
            self.assertEqual(self.openwrt(compal, 3, current), ('3', 'native:'))
        self.assertEqual(self.openwrt(compal, 1, 1), ('1', 'native:'))

    def test_alias_does_not_inherit_hardware_layout(self):
        self.sample.write_text('. "$RES/modem/usb/03f09d1d"\n')
        self.assertEqual(len(generate(self.profiles, self.output)), 2)
        self.assertEqual(self.openwrt(self.sample, 3, 2), ('2', 'generic:'))
        self.addCleanup(capabilities.cache_clear)
        self.addCleanup(usb_layout.cache_clear)
        with patch('profile_catalog.RES', self.root):
            self.assertIsNone(usb_layout('usb/123400ab'))
            info = capabilities('usb/123400ab')
            self.assertEqual(info['PROFILE_MBIM_NAS'], '1')
            self.assertNotIn('PROFILE_QMI_AT_CONFIG', info)
            self.assertNotIn('PROFILE_USB_AT_IFACE', info)

    def test_bad_headers_do_not_switch_or_bind(self):
        for invalid in ('AT_IFACE=10', 'AT_IFACE=00', 'AT_IFACE=abc', 'QMI_IFACE=256',
                        'BOOT_CONFIG=3', 'SERIAL=unexpected', 'AT_IFACE=$(exit 9)'):
            field = 'PROFILE_USB_' + invalid.split('=')[0] + '='
            with self.subTest(invalid=invalid):
                self.sample.write_text('\n'.join('PROFILE_USB_' + invalid if line.startswith(field) else line
                                                 for line in SAMPLE.splitlines()) + '\n')
                with self.assertRaises(ValueError):
                    read_layout(self.sample)
                self.assertEqual(self.openwrt(self.sample, 2, 1), ('1', 'generic:'))
        self.sample.write_text(SAMPLE + 'PROFILE_USB_AT_IFACE=1\n')
        with self.assertRaises(ValueError):
            generate(self.profiles, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.openwrt(self.sample, 2, 1), ('1', 'generic:'))

    def test_hotplug_matches_unpadded_ids_but_only_for_opted_in_profiles(self):
        hook = RES.parents[2] / 'etc/hotplug.d/usb/55-5gmodem-usbports'
        script = (hook.read_text().replace('/usr/share/5gmodem', str(self.root))
                  .replace('/etc/init.d/5gmodem-usbports start >/dev/null 2>&1 &', 'echo start'))
        def hotplug(product):
            return run([*self.shell, '-c', script], capture_output=True, text=True, check=True,
                       env={'ACTION': 'add', 'DEVTYPE': 'usb_device', 'PRODUCT': product}).stdout
        self.assertEqual(hotplug('1234/ab/100'), 'start\n')
        self.assertEqual(hotplug('1234/00ac/100'), '')
        self.assertEqual(hotplug('3f0/857/100'), 'start\n')
        self.sample.write_text('PROFILE_USB_CONTEXT=fm350\n')
        self.assertEqual(hotplug('1234/ab/100'), '')
