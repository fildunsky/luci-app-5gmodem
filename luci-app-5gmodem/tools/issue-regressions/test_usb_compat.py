"""Simulate two USB modems, netifd and MediaTek debugfs without network access."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE


class USBCompat(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bus = self.root / 'sys/bus/usb/devices'
        self.hnat = self.root / 'sys/kernel/debug/hnat'
        self.hnat.mkdir(parents=True)
        self.hook = self.hnat / 'hook_toggle'
        self.hook.write_text('enabled')
        self.ext = self.hnat / 'external_interface'
        self.ext.write_text('  ext devices [3] = wwan0  (dev=..., ifindex=19)\n')
        self.routes = self.root / 'route'
        self.routes.write_text('default dev eth0 metric 20\ndefault dev wwan0 metric 10\n')
        self.turbo = self.root / 'turboacc'
        self.turbo.write_text("turboacc.config.fastpath='mediatek_hnat'")
        for i, path in enumerate(('1-1', '2-1.3')):
            device = self.bus / path
            (device / 'power').mkdir(parents=True)
            iface = device / (path + ':1.0')
            iface.mkdir()
            net = self.root / ('sys/class/net/wwan%d' % i)
            net.mkdir(parents=True)
            (net / 'device').symlink_to(iface)
            for name, val in [('idVendor', '1234'), ('idProduct', '0001'), ('devnum', '2'),
                              ('power/control', 'auto'), ('power/usb2_hardware_lpm', 'enabled')]:
                (device / name).write_text(val)
            sec = '5gmodem.m_' + path.replace('-', '_').replace('.', '_')
            for name, val in [('vidpid', '1234:0001'), ('path', path), ('network', 'modem%d' % i)]:
                (self.root / (sec + '.' + name)).write_text(val)
            (self.root / ('modem%d' % i)).write_text('true wwan%d' % i)
        source = (SHARE / 'usb-compat.sh').read_text()
        self.script = self.root / 'script'
        self.script.write_text('''
uci() {
    shift
    case "$1" in
        get|show) cat "$BASE/$2" 2>/dev/null ;;
        set) echo "${2#*=}" > "$BASE/${2%%=*}" ;;
        delete|revert) rm -f "$BASE/$2" ;;
        commit) [ ! -e "$BASE/fail" ] ;;
    esac
}
ip() { [ "$*" = "-4 route show default" ] && cat "$BASE/route"; }
ifstatus() { cat "$BASE/$1"; }
jsonfilter() { read -r up dev; case "$2" in @.up) echo "$up" ;; @.l3_device) echo "$dev" ;; esac; }
''' + source.replace('/sys/', '$BASE/sys/').replace('/tmp/5gmodem/', '$BASE/tmp/5gmodem/'))
        self.ctrl = self.bus / '1-1/power/control'
        self.lpm = self.bus / '1-1/power/usb2_hardware_lpm'

    def invoke(self, *args, fail=False):
        shell = ['busybox', 'ash'] if shutil.which('busybox') else ['sh']
        r = subprocess.run(shell + [str(self.script), *args], env=dict(BASE=str(self.root), PATH='/bin:/usr/bin'),
                           text=True, capture_output=True, timeout=5)
        self.assertEqual(bool(r.returncode), fail, r.stderr)
        return r.stdout

    def toggle(self, key, enable='1', path='1-1', **kw):
        self.invoke('set', path, '1234:0001', key, enable, **kw)

    def test_isolation_and_new_enumeration(self):
        self.invoke('apply')
        self.assertEqual(self.ctrl.read_text(), 'auto')
        self.toggle('usb_awake')
        self.toggle('usb_no_lpm')
        self.assertEqual(self.ctrl.read_text().strip(), 'on')
        self.assertEqual(self.lpm.read_text().strip(), '0')
        self.assertEqual((self.bus / '2-1.3/power/control').read_text(), 'auto')
        self.assertEqual(self.hook.read_text(), 'enabled')
        self.toggle('usb_no_lpm', '0')
        self.assertEqual(self.lpm.read_text().strip(), '1')
        (self.bus / '1-1/devnum').write_text('3')
        self.toggle('usb_awake', '0')
        self.assertEqual(self.ctrl.read_text().strip(), 'on')

    def test_replug_and_cleanup(self):
        self.toggle('usb_awake')
        self.ctrl.write_text('auto')
        (self.bus / '1-1/devnum').write_text('5')
        self.invoke('apply')
        self.assertEqual(self.ctrl.read_text().strip(), 'on')
        self.invoke('cleanup')
        self.assertEqual(self.ctrl.read_text().strip(), 'auto')

    def test_replacement_and_unsupported_lpm(self):
        self.lpm.unlink()
        self.assertNotIn('usb_no_lpm', self.invoke('profile', '1-1', '1234:0001'))
        self.toggle('usb_no_lpm', fail=True)
        self.toggle('usb_awake')
        self.ctrl.write_text('auto')
        (self.bus / '1-1/idProduct').write_text('0002')
        self.invoke('apply')
        self.toggle('usb_awake', fail=True)
        self.assertEqual(self.ctrl.read_text(), 'auto')
        self.toggle('usb_awake', path='../1-1', fail=True)

    def test_same_id_other_serial_and_hotplug_scope(self):
        self.toggle('usb_awake')
        self.ctrl.write_text('auto')
        self.invoke('apply', '2-1.3')
        self.assertEqual(self.ctrl.read_text(), 'auto')
        (self.root / '5gmodem.m_1_1.serial').write_text('TEST-A')
        (self.bus / '1-1/serial').write_text('TEST-B')
        self.invoke('apply', '1-1')
        self.assertEqual(self.ctrl.read_text(), 'auto')
        self.toggle('hnat_guard', fail=True)

    def test_commit_failure_restores_state(self):
        (self.root / 'fail').touch()
        self.toggle('usb_awake', fail=True)
        self.assertEqual(self.ctrl.read_text().strip(), 'auto')
        self.toggle('hnat_guard', fail=True)
        self.assertEqual(self.hook.read_text().strip(), '1')

    def test_guard_diagnostics_and_failover(self):
        self.assertIn('WARNING', self.invoke('diagnose'))
        self.assertEqual(self.hook.read_text(), 'enabled')
        self.toggle('hnat_guard', path='2-1.3')
        self.assertEqual(self.hook.read_text(), 'enabled')
        self.toggle('hnat_guard')
        self.assertEqual(self.hook.read_text().strip(), '0')
        self.routes.write_text('default dev wwan0 metric 20\ndefault dev eth0 metric 10\n')
        self.invoke('sync')
        self.assertEqual(self.hook.read_text().strip(), '1')
        self.routes.write_text('default dev wwan0 metric 10\ndefault dev eth0 metric 10\n')
        self.invoke('sync')
        self.assertEqual(self.hook.read_text().strip(), '1')
        self.routes.write_text('default dev wwan0\n')
        self.invoke('sync')
        self.assertEqual(self.hook.read_text().strip(), '0')
        self.toggle('hnat_guard', '0')
        self.assertEqual(self.hook.read_text().strip(), '1')

    def test_no_false_matches(self):
        self.ext.write_text('ext devices [3] = wwan01\n')
        self.toggle('hnat_guard')
        self.assertNotIn('WARNING', self.invoke('diagnose'))
        self.assertEqual(self.hook.read_text(), 'enabled')
        self.ext.write_text('ext devices [3] = wwan0\n')
        (self.root / 'modem0').write_text('true wwan1')
        self.invoke('sync')
        self.assertEqual(self.hook.read_text(), 'enabled')

    def test_respect_disabled_hnat_and_config_change(self):
        self.hook.write_text('disabled')
        self.toggle('hnat_guard')
        self.invoke('cleanup')
        self.assertEqual(self.hook.read_text(), 'disabled')
        self.hook.write_text('enabled')
        self.invoke('sync')
        self.turbo.write_text('')
        self.invoke('cleanup')
        self.assertEqual(self.hook.read_text().strip(), '0')
