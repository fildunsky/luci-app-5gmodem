"""Desktop dialer selection on simulated USB devices, without privileges."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import dialer
import direct_service
from features import Features
from luci_adapter import LuCIAdapter, modem_path
from connection import NetworkError


class HandoffTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.adapter = LuCIAdapter(Features(Mock(), Path(tmp.name)))
        self.addCleanup(self.adapter.close)
        self.adapter.local_dialer = True
        self.dev = Mock(port='cdc-wdm9', protocol='mbim', profile='usb/00000000',
                        id='direct:cdc-wdm9:10:20')
        self.dev.parent = Path('/sys/example/9-9')
        self.dev.borrow.return_value = nullcontext()
        common = dict(primary_port=self.dev.port, details=dict(profile=self.dev.profile),
                      bus_path=self.dev.parent.name, control=self.dev.protocol)
        self.direct = dict(common, transport='direct', id=self.dev.id, direct={'managed': True})
        self.mm = dict(common, transport='mm', id='mm:/example/1')
        self.adapter.update({'modems': [self.direct]})
        self.state = dict(enabled=False, managed=True, busy=False)
        self.stub('dialer.supported', return_value=True)
        self.stub('dialer.Device', return_value=self.dev)
        self.run = self.stub('dialer.run', return_value=Mock(returncode=0))
        self.stub('luci_adapter.direct_control', side_effect=lambda *a: dict(self.state))
        self.stub('luci_adapter.link_control', side_effect=lambda *a: dict(self.state))

    def stub(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def call(self, item, action, *args):
        return self.adapter.exec('/usr/share/5gmodem/mkiface.sh',
                                 [action, 'for=' + modem_path(item), *args])

    def test_roundtrip(self):
        for old, new, driver, command in (
                (self.direct, self.mm, 'modemmanager', ['disable', self.dev.port]),
                (self.mm, self.direct, 'mbim', ['enable', self.dev.port, '--no-dns', '--metric', '900'])):
            self.assertEqual(self.call(old, 'status')['drivers'], ['modemmanager', 'mbim'])
            self.assertTrue(self.call(old, 'driver', driver)['pending'])
            self.adapter.handoff.future.result(2)
            self.assertEqual(self.run.call_args.args[0],
                             [dialer.POLKIT, '--disable-internal-agent', dialer.ADMIN, *command])
            self.assertIn('error', self.call(old, 'connect', '', '900'))
            self.adapter.update({'modems': []})
            self.assertTrue(self.call(old, 'driver-status')['pending'])
            wrong = dict(new, bus_path='9-8', id='other')
            self.adapter.update({'modems': [wrong]})
            self.assertTrue(self.call(old, 'driver-status')['pending'])
            self.adapter.update({'modems': [wrong, new]})
            self.assertFalse(self.call(old, 'driver-status')['pending'])
            self.assertEqual(self.adapter.active, modem_path(new))
            self.assertEqual(self.call(new, 'status')['driver'], driver)
        self.dev.borrow.assert_called_once_with(check=True)

    def test_protect_busy_wrong_device_and_unsupported_methods(self):
        for field in ('busy', 'enabled', 'external', 'error_device'):
            self.state[field] = True
            self.assertTrue(self.call(self.direct, 'status')['driver_busy'])
            self.assertIn('error', self.call(self.direct, 'driver', 'modemmanager'))
            self.state[field] = False
        for args in (('qmi',), ('mbim',), ('modemmanager', '--connect'), ('fibocom',), ()):
            self.assertIn('error', self.call(self.direct, 'driver', *args))
        self.adapter.update({'modems': [self.mm, self.direct]})
        self.assertIn('error', self.call(self.direct, 'driver', 'modemmanager'))
        self.dev.parent = Path('/sys/example/9-8')
        self.assertNotIn('drivers', self.call(self.mm, 'status'))
        self.assertIn('error', self.call(self.mm, 'driver', 'mbim'))
        self.run.assert_not_called()

    def test_no_remote_or_unmanaged_switch(self):
        self.adapter.local_dialer = False
        self.assertNotIn('drivers', self.call(self.direct, 'status'))
        self.assertIn('error', self.call(self.direct, 'driver', 'modemmanager'))
        self.adapter.local_dialer = True
        for item in (dict(self.direct, direct={}), dict(self.mm, dial={}),
                     dict(self.mm, transport='hilink'), dict(self.mm, control='at')):
            self.assertFalse(dialer.choices(item, self.state))
        self.run.assert_not_called()

    def test_cancel_and_retry(self):
        self.run.return_value.returncode = 126
        self.assertTrue(self.call(self.direct, 'driver', 'modemmanager')['pending'])
        with self.assertRaises(NetworkError):
            self.adapter.handoff.future.result(2)
        self.assertIn('error', self.call(self.direct, 'driver-status'))
        self.assertIsNone(self.adapter.handoff)
        self.assertEqual(self.call(self.direct, 'status')['driver'], 'mbim')

    def test_qmi_framing_follows_driver(self):
        self.dev.protocol = self.mm['control'] = 'qmi'
        for value, name in [('raw-ip', 'qmiraw'), ('802-3', 'qmi')]:
            self.dev.format.return_value = value
            self.assertEqual(dialer.choices(self.mm, self.state)['drivers'], ['modemmanager', name])
        self.dev.format.side_effect = OSError()
        self.assertFalse(dialer.choices(self.mm, self.state))


class InstallTest(unittest.TestCase):
    def test_binding_does_not_follow_reused_port_or_ambiguous_devices(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ('cdc-wdm9', 'cdc-wdm8'):
                (root / path).mkdir()
            def device(port):
                return SimpleNamespace(parent=root / port, profile='usb/00000000', protocol='mbim')
            with patch('direct_service.Device', side_effect=device):
                key = direct_service.device_key(device('cdc-wdm9'))
                self.assertEqual(direct_service.find(key, root).parent, root / 'cdc-wdm9')
                for path in root.iterdir():
                    (path / 'serial').write_text('000000000000000')
                self.assertIsNone(direct_service.find(key, root))
                key = direct_service.device_key(device('cdc-wdm9'))
                self.assertIsNone(direct_service.find(key, root))

    def test_config_persisted_privately(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            direct_service.write(path, dict(metric=900))
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(list(path.parent.iterdir()), [path])
