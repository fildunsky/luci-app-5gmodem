"""Run the packaged recovery scripts against private sysfs and CLI fixtures."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

from diagnostic_system import usb_rows
from direct_link import Owner
from profile_catalog import resolve
from radio_common import RES, recovery_ids


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bus = self.root / 'sys/bus/usb/devices'
        self.device = self.bus / '1-2.3'
        self.iface = self.device / '1-2.3:1.0'
        self.iface.mkdir(parents=True)
        self.put('devnum', '7')
        self.put('bNumInterfaces', ' 1')
        self.ident('413c:81e1')
        for key, value in zip(['Class', 'SubClass', 'Protocol'], ['ff', '42', '03']):
            (self.iface / ('bInterface' + key)).write_text(value)
        (self.root / 'modem').symlink_to(RES / 'modem')
        (self.root / 'etc').mkdir()
        (self.root / 'etc/openwrt_release').touch()
        (self.root / 'calls').touch()
        for name in ('fastboot-rescue.sh', 'fcc-unlock.sh'):
            source = (RES / name).read_text()
            for tool in ('sleep', 'logger', 'pgrep', 'pidof', 'stty'):
                source = source.replace(tool + ' ', str(self.root / tool) + ' ')
            for item in ('/sys/', '/etc/', '/tmp/5gmodem', '/dev/$port', '/dev/${1##*/}', '/proc/[', '/run/5gmodem'):
                source = source.replace(item, str(self.root) + item)
            (self.root / name).write_text(source.replace('[ -c ', '[ -f '))
        self.stub('logger', 'echo "$@" >> messages')
        self.stub('sleep', ':')
        self.stub('uci', """case "$*" in
        *.network) echo modem ;;
        *.proto) echo qmi ;;
        *.auto) echo "${AUTO:-1}" ;;
        *.fastboot_rescue) echo "${RESCUE:-1}" ;;
        esac""")
        self.stub('ubus', '''echo "${STATUS:-{}}"''')
        self.stub('pgrep', 'exit 1')
        self.stub('pidof', 'exit 1')
        self.stub('fastboot', '''echo "$@" >> calls
        if [ "$1" = devices ]; then echo "dummy fastboot usb:${USB:-1-2.3}"; fi
        if [ "$1" = -s ]; then echo 81e0 > sys/bus/usb/devices/1-2.3/idProduct; fi''')
        self.stub('qmicli', '''echo "$@" >> calls
        case "$*" in
        *get-operating*) echo "Mode: '${POWER:-low-power}'"; echo "HW restricted: '${HW:-no}'" ;;
        *authentication*) echo Successfully; exit "${RC:-0}" ;;
        esac''')
        self.stub('mbimcli', '''echo "$@" >> calls
        echo "Hardware radio state: '${HARDWARE:-on}'"
        echo "Software radio state: 'off'"''')

    def put(self, key, value):
        (self.device / key).write_text(value + '\n')

    def ident(self, pair):
        self.put('idVendor', pair[:4])
        self.put('idProduct', pair[5:])

    def stub(self, name, body):
        path = self.root / name
        path.write_text('#!/bin/sh\n' + body + '\n')
        path.chmod(0o755)

    def invoke(self, name, *args, **env):
        cli = ['busybox', 'ash'] if shutil.which('busybox') and (self.root / 'etc/openwrt_release').exists() else ['sh']
        result = subprocess.run([*cli, str(self.root / name), *args], cwd=self.root, timeout=6,
                                env=dict(PATH=str(self.root) + ':/usr/bin:/bin', **env), capture_output=True, text=True)
        self.assertNotIn('syntax error', result.stderr)
        return result.returncode

    def calls(self):
        return (self.root / 'calls').read_text()

    def rescue(self, **env):
        return self.invoke('fastboot-rescue.sh', '1-2.3', '7', **env)

    def test_pairs_and_diagnostics(self):
        for boot, normal in recovery_ids().items():
            self.assertEqual(resolve('usb/' + normal.replace(':', ''))['fastboot'], boot.replace(':', ''))
            self.ident(boot)
            self.assertIn(normal, '\n'.join(usb_rows(self.bus)))
        self.assertEqual(recovery_ids()['413c:81e1'], '413c:81e0')
        self.assertEqual(recovery_ids()['0489:e0b7'], '0489:e0b4')

    def test_only_exact_path_and_once(self):
        self.rescue(USB='1-2.30')
        self.assertNotIn('reboot', self.calls())
        self.assertEqual(self.rescue(), 0)
        self.ident('413c:81e1')
        self.rescue()
        self.assertEqual(self.calls().count('-s usb:1-2.3 reboot'), 1)
        self.assertIn('confirmed (413c:81e0)', (self.root / 'messages').read_text())

    def test_edl_phone_working_modem_and_wrong_composition(self):
        for pair in ('05c6:9008', '0000:0001', '413c:81e6', '413c:81e0'):
            self.ident(pair)
            self.rescue()
        self.ident('413c:81e1')
        self.rescue(RESCUE='0')
        self.put('bNumInterfaces', '4')
        self.rescue()
        self.put('bNumInterfaces', '1')
        (self.iface / 'bInterfaceProtocol').write_text('01')
        self.rescue()
        self.assertFalse(self.calls())

    def test_flashing_and_port_reuse(self):
        proc = self.root / 'proc/10'
        proc.mkdir(parents=True)
        (proc / 'comm').write_text('fastboot\n')
        self.rescue()
        (proc / 'comm').unlink()
        self.stub('sleep', 'echo 8 > sys/bus/usb/devices/1-2.3/devnum')
        self.rescue()
        self.assertFalse(self.calls())

    def linux(self):
        (self.root / 'etc/openwrt_release').unlink()

    def test_linux_opt_in(self):
        self.linux()
        self.rescue()
        self.assertFalse(self.calls())
        config = self.root / 'etc/5gmodem-direct'
        config.mkdir()
        (config / 'fastboot-rescue').touch()
        self.rescue()
        self.assertIn('-s usb:1-2.3 reboot', self.calls())

    def wdm(self, driver='qmi_wwan'):
        self.ident('413c:81e0')
        (self.iface / 'usbmisc/cdc-wdm0').mkdir(parents=True)
        (self.iface / 'driver').symlink_to(driver)
        control = self.root / 'sys/class/usbmisc/cdc-wdm0'
        control.mkdir(parents=True)
        (control / 'device').symlink_to(self.iface)
        (self.root / 'dev').mkdir()
        (self.root / 'dev/cdc-wdm0').touch()

    def mm(self, **env):
        return self.invoke('fcc-unlock.sh', '/org/freedesktop/ModemManager1/Modem/1', 'ttyUSB1', 'cdc-wdm0', **env)

    def test_mm_no_forced_power_or_repeat(self):
        self.wdm('cdc_mbim')
        self.mm(HARDWARE='off')
        self.assertNotIn('authentication', self.calls())
        self.assertEqual(self.mm(), 0)
        self.mm()
        self.assertEqual(self.calls().count('authentication'), 1)
        self.assertIn('--device-open-mbim', self.calls())
        self.assertNotIn('--set-radio-state', self.calls())

    def test_no_blind_auth(self):
        self.wdm()
        for power in ('online', 'factory-test', 'offline', 'persistent-low-power', 'unknown'):
            self.mm(POWER=power)
        self.mm(HW='yes')
        self.ident('05c6:9025')
        self.mm()
        self.assertNotIn('authentication', self.calls())

    def test_failed_auth_does_not_loop(self):
        self.wdm()
        self.assertNotEqual(self.mm(RC='1'), 0)
        self.assertNotEqual(self.mm(), 0)
        self.assertEqual(self.calls().count('authentication'), 1)

    def test_openwrt_busy_disabled_and_up(self):
        self.wdm()
        for env in (dict(AUTO='0'), dict(STATUS='{"up":true}'), dict(STATUS='{"pending": true}')):
            self.invoke('fcc-unlock.sh', 'kernel', '1-2.3', **env)
        self.assertFalse(self.calls())
        self.invoke('fcc-unlock.sh', 'kernel', '1-2.3')
        self.assertEqual(self.calls().count('authentication'), 1)
        self.assertEqual(self.calls().count('get-operating-mode'), 2)

    def test_direct_rechecks_power_and_generation(self):
        self.linux()
        self.wdm()
        args = ('fcc-unlock.sh', 'direct', 'cdc-wdm0')
        self.invoke(*args, '8', 'usb/413c81e0')
        self.assertFalse(self.calls())
        self.assertNotEqual(self.invoke(*args, '7', 'usb/413c81e0'), 0)
        self.assertEqual(self.calls().count('get-operating-mode'), 3)
        self.assertIn('radio=low-power', (self.root / 'messages').read_text())

    def test_owner_only_on_connect(self):
        dev = Mock(profile='usb/413c81e0', protocol='qmi', port='cdc-wdm0', identity=(None, 1, 7))
        dev.snapshot.side_effect = lambda: {}
        radio = Mock(owned=False, cid=None)
        radio.read.side_effect = lambda: dict(state='searching')
        owner = Owner(dev, radio)
        with patch('direct_link.command') as command, patch.object(owner, 'publish'):
            owner.tick()
            command.assert_not_called()
            owner.enabled = True
            owner.tick()
            owner.tick()
            command.assert_called_once()

    def test_openwrt_serial_fallback_is_scoped(self):
        generic = self.root / 'sys/bus/usb-serial/drivers/generic'
        generic.mkdir(parents=True)
        (generic / 'new_id').touch()
        (generic / 'remove_id').touch()
        (self.iface / 'ttyUSB9').touch()
        (self.root / 'dev').mkdir()
        tty = self.root / 'dev/ttyUSB9'
        tty.touch()
        self.stub('stty', ':')
        other = self.bus / '2-1'
        other.mkdir()
        (other / 'idVendor').write_text('413c')
        (other / 'idProduct').write_text('81e1')
        self.rescue(USB='2-1')
        self.assertFalse(tty.read_text())
        self.assertFalse((generic / 'new_id').read_text())
        (other / 'idProduct').write_text('81e0')
        self.rescue(USB='2-1')
        self.assertEqual(tty.read_text(), 'reboot')
        self.assertEqual((generic / 'remove_id').read_text().strip(), '413c 81e1')
        self.assertEqual((generic / 'new_id').read_text().strip(), '413c 81e1 ff')

    def test_linux_normal_enable_without_auth(self):
        self.linux()
        self.wdm()
        self.stub('qmicli', '''echo "$@" >> calls
        case "$*" in *--dms-set-operating-mode=online*) touch online ;; esac
        if [ -e online ]; then echo "Mode: 'online'"; else echo "Mode: 'low-power'"; fi''')
        args = ('fcc-unlock.sh', 'direct', 'cdc-wdm0', '7', 'usb/413c81e0')
        self.assertEqual(self.invoke(*args), 0)
        self.assertNotIn('authentication', self.calls())
        status = self.root / 'run/5gmodem-direct'
        self.assertIn('check: online', '\n'.join(usb_rows(self.bus, recovery=status)))
        self.put('devnum', '8')
        self.assertNotIn('check: online', '\n'.join(usb_rows(self.bus, recovery=status)))

    def test_rfkill_and_unrelated_control_port(self):
        self.wdm()
        switch = self.root / 'sys/class/rfkill/rfkill0'
        switch.mkdir(parents=True)
        (switch / 'type').write_text('wwan')
        (switch / 'state').write_text('0')
        self.mm()
        (switch / 'state').write_text('1')
        self.invoke('fcc-unlock.sh', '/org/freedesktop/ModemManager1/Modem/1', 'cdc-wdm1')
        self.assertFalse(self.calls())
