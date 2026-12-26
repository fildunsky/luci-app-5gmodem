"""Run the actual OpenWrt policy against isolated UCI, sysfs and procd state."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SHARE = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'


class MMNeed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ('sys/bus/usb/devices', 'sys/bus/platform/devices', 'run', 'state'):
            (self.root / folder).mkdir(parents=True)
        for file in ('lib.sh', 'mmneed.sh'):
            src = (SHARE / file).read_text()
            for old, new in [('/usr/share/5gmodem', '.'), ('/tmp/5gmodem', './state'),
                             ('/var/run/5gmodem-mm-inhibit', './run'), ('/sys/', './sys/'),
                             ('/lib/netifd/proto/mbimp.sh', './mbimp'), ('/proc/uptime', 'uptime'),
                             ('/etc/init.d/modemmanager', './service')]:
                src = src.replace(old, new)
            (self.root / file).write_text(src)
        (self.root / 'service').write_text("""#!/bin/sh
case "$1" in
 enabled) test -f enabled; exit $? ;;
 enable) touch enabled ;;
 disable) rm -f enabled ;;
 start) touch running ;;
 stop) rm -f running ;;
esac
echo "$1" >> calls
""")
        (self.root / 'service').chmod(0o755)
        (self.root / 'listmodems.sh').write_text('#!/bin/sh\ncat listed\n')
        (self.root / 'listmodems.sh').chmod(0o755)
        with (self.root / 'lib.sh').open('a') as stream:
            stream.write("""
uci() { [ "$2" = show ] && cat "$3" 2>/dev/null; }
pidof() { test -f running; }
ubus() { [ "$2" = network.interface.mobile ] && cat status; }
jsonfilter() { cat; }
logger() { :; }
sleep() { [ ! -f replug ] || mkdir -p sys/bus/usb/devices/1-2; }
""")
        self.network = {"direct.proto": "fibocom", "mobile.proto": "modemmanager",
                        "mobile.device": "./sys/bus/usb/devices/1-2", "mobile.modem_path": "1-2"}
        self.config = {"m_2_1.path": "2-1", "m_2_1.network": "direct", "m_2_1.mm_exclude": "1",
                       "m_1_2.path": "1-2", "m_1_2.network": "mobile", "m_1_2.mm_exclude": "0"}
        self.plug('2-1')
        for file, value in [('listed', '2-1\n'), ('calls', ''), ('uptime', '600.1 0'), ('status', 'false')]:
            (self.root / file).write_text(value)

    def plug(self, path):
        (self.root / 'sys/bus/usb/devices' / path).mkdir()

    def invoke(self, *args):
        for file, config in [('network', self.network), ('5gmodem', self.config)]:
            if config is not None:
                (self.root / file).write_text(''.join(f"{file}.{k}='{v}'\n" for k,v in config.items()))
        result = subprocess.run(['busybox','ash','mmneed.sh',*args], cwd=self.root,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        if args == ('check',):
            return json.loads(result.stdout)['needed']
        return (self.root / 'calls').read_text().splitlines()

    def test_absent_profile_does_not_claim_any_other_modem(self):
        for proto in ('fibocom','qmi','qmiraw','mbim','ncm','atc','3g','xmm','wwan','ppp','dhcp'):
            with self.subTest(proto=proto):
                self.network['direct.proto'] = proto
                self.assertEqual(self.invoke('check'), 0)
        (self.root / 'enabled').touch()
        self.assertEqual(self.invoke('boot'), ['disable'])
        self.assertEqual(self.invoke('apply'), ['disable'])
        self.assertEqual(self.invoke('grace'), ['disable'])

    def test_return_and_second_manager_user(self):
        self.plug('1-2')
        self.assertEqual(self.invoke('apply'), ['enable','start'])
        self.network.update({'other.proto':'modemmanager', 'other.modem_path':'3-1'})
        self.plug('3-1')
        (self.root/'sys/bus/usb/devices/1-2').rmdir()
        self.assertEqual(self.invoke('apply','now'), ['enable','start'])

    def test_move_after_owner_reconciliation(self):
        self.plug('3-4')
        (self.root/'listed').write_text('2-1\n3-4\n')
        self.assertEqual(self.invoke('check'), 0)
        self.network.update({'mobile.modem_path':'3-4','mobile.device':'./sys/bus/usb/devices/3-4'})
        self.config.update({'m_3_4.path':'3-4','m_3_4.network':'mobile'})
        self.assertEqual(self.invoke('apply'), ['enable','start'])

    def test_excluded_port_and_other_owner(self):
        self.plug('1-2')
        self.config['m_1_2.mm_exclude'] = '1'
        self.assertEqual(self.invoke('check'), 0)
        self.config['m_1_2.mm_exclude'] = '0'
        self.config['m_1_2.network'] = 'direct'
        self.assertEqual(self.invoke('check'), 0)

    def test_manual_disabled_and_pending(self):
        self.plug('1-2')
        for key in ('disabled','auto','modem_stale','modem_swapped','modem_parked'):
            self.network['mobile.'+key] = '0' if key == 'auto' else '1'
            self.assertEqual(self.invoke('check'), 0, key)
            del self.network['mobile.'+key]
        self.network['mobile.auto'] = '0'
        (self.root/'status').write_text('false\ntrue\n')
        (self.root/'running').touch()
        self.assertNotIn('stop', self.invoke('apply', 'now'))

    def test_grace_rechecks_before_stopping(self):
        (self.root/'running').touch()
        self.assertEqual(self.invoke('grace'), [])
        (self.root/'uptime').write_text('899.0 0')
        self.assertEqual(self.invoke('grace'), [])
        (self.root/'uptime').write_text('901.0 0')
        (self.root/'replug').touch()
        self.assertEqual(self.invoke('grace'), [])
        self.assertTrue((self.root/'running').exists())

    def test_idle_service_and_temporary_band_takeover(self):
        pause = self.root/'run/2-1.pause'
        pause.touch()
        self.assertEqual(self.invoke('apply'), ['start'])
        pause.unlink()
        self.assertEqual(self.invoke('apply','now'), ['start','stop'])

    def test_mbimp_follows_control_device(self):
        self.network.update({'mobile.proto':'mbimp','mobile.device':'/dev/null'})
        (self.root/'mbimp').touch()
        node = self.root/'sys/class/usbmisc/null'
        node.mkdir(parents=True)
        (node/'device').symlink_to(self.root/'sys/bus/usb/devices/2-1/2-1:1.0')
        self.assertEqual(self.invoke('check'), 0)
        self.plug('1-2')
        (node/'device').unlink()
        (node/'device').symlink_to(self.root/'sys/bus/usb/devices/1-2/1-2:1.0')
        self.assertEqual(self.invoke('check'), 1)

    def test_unbound_and_platform(self):
        del self.network['mobile.modem_path']
        del self.config['m_1_2.network']
        self.network['mobile.device'] = ''
        self.assertEqual(self.invoke('check'), 0)
        self.network['mobile.device'] = 'qcom-soc'
        self.assertEqual(self.invoke('check'), 0)
        (self.root/'sys/bus/platform/devices/soc.remoteproc/remoteproc').mkdir(parents=True)
        self.assertEqual(self.invoke('check'), 1)

    def test_stale_pending_is_not_a_request_to_start(self):
        (self.root/'status').write_text('false\ntrue\n')
        self.assertEqual(self.invoke('check'), 0)
        self.plug('1-2')
        self.network['mobile.auto'] = '0'
        self.assertEqual(self.invoke('check'), 1)
        self.network['mobile.disabled'] = '1'
        self.assertEqual(self.invoke('check'), 0)

    def test_replaced_by_storage(self):
        self.plug('1-2')
        node = self.root/'sys/bus/usb/devices/1-2:1.0'
        node.mkdir()
        (node/'bInterfaceClass').write_text('08\n')
        self.assertEqual(self.invoke('check'), 0)
        (node/'bInterfaceClass').write_text('ff\n')
        self.assertEqual(self.invoke('check'), 1)

    def test_failed_config_read_preserves_running_service(self):
        self.config = None
        (self.root/'running').touch()
        (self.root/'enabled').touch()
        self.assertEqual(self.invoke('apply', 'now'), [])

    def test_conflicting_identity_on_reused_port(self):
        self.plug('1-2')
        self.network['mobile.modem_imei'] = '000000000000000'
        self.config['m_1_2.imei'] = '123456789012345'
        self.assertEqual(self.invoke('check'), 0)
        self.config['m_1_2.imei'] = self.network['mobile.modem_imei']
        self.assertEqual(self.invoke('check'), 1)

    def test_explicit_setup_does_not_restart_or_stop_other_modems(self):
        src = (SHARE/'mkiface.sh').read_text()
        block = src[src.index('if [ "$_MM_WANT" = "1" ]'):src.index('ctrl_devpath() {')]
        block = block.replace('/etc/init.d/modemmanager', './service').replace('/usr/share/5gmodem/', './')
        script = self.root/'mm-inhibit.sh'
        script.write_text('#!/bin/sh\necho "$@" >> calls\nexit 1\n')
        script.chmod(0o755)
        (self.root/'running').touch()
        dev = self.root/'sys/bus/usb/devices/2-1'
        (dev/'idVendor').touch()
        (dev/'2-1:1.0').mkdir()
        ctrl = self.root/'sys/class/usbmisc/cdc-wdm1'
        ctrl.mkdir(parents=True)
        (ctrl/'device').symlink_to(dev/'2-1:1.0')
        for proto, target, want, rc, calls in [
                ('modemmanager', '1-2', '1', 0, ['enable']),
                ('mbim', '1-2', '0', 0, []),
                ('qmi', '2-1', '0', 1, ['handoff 2-1'])]:
            (self.root/'calls').write_text('')
            result = subprocess.run(['busybox', 'ash', '-c', '''
. ./lib.sh
uci() { echo modemmanager; }
json() { :; }
IDEV=/dev/cdc-wdm1
PROTO=$1 AMP=$2 _MM_WANT=$3
''' + block, 'test', proto, target, want], cwd=self.root, capture_output=True, text=True, timeout=5)
            self.assertEqual((result.returncode, result.stderr), (rc, ''))
            self.assertEqual((self.root/'calls').read_text().splitlines(), calls)
