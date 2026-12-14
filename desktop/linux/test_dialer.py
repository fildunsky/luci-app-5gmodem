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
from connection import NetworkError, change_link, link_control, network_options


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

    def test_selected_ip_type_does_not_imply_assigned_addresses(self):
        self.state.update(enabled=True, ip_type='ipv4v6')
        self.direct['connection'] = dict(interface='wwan9', ipv4='192.0.2.1')
        self.adapter.update({'modems': [self.direct]})
        row = self.call(self.direct, 'status')
        self.assertEqual(row['active_ips'], ['IPv4'])
        self.assertEqual(row['ip_type'], 'ipv4v6')
        self.assertEqual(row['interface'], 'wwan9')
        self.direct['connection']['ipv6'] = '2001:db8::1'
        self.adapter.update({'modems': [self.direct]})
        self.assertEqual(self.call(self.direct, 'status')['active_ips'], ['IPv4', 'IPv6'])

    def test_networkmanager_options_do_not_change_other_connections(self):
        modem = dict(state='registered', sim_state='ready', nm_type='gsm')
        for family, method in [('ipv4', 'disabled'), ('ipv4v6', 'auto')]:
            cli = Mock(return_value='other\nexample')
            change_link(modem, ('cdc-wdm9', '', 'example', None), True, 'test', 900,
                        runner=cli, options=network_options([family, '0', '0']))
            update = cli.call_args_list[1].args
            self.assertEqual(update[:4], ('connection', 'modify', 'uuid', 'example'))
            config = dict(zip(update[4::2], update[5::2]))
            self.assertEqual(config['ipv6.method'], method)
            for f in ('ipv4', 'ipv6'):
                self.assertEqual(config[f + '.ignore-auto-dns'], 'yes')
                self.assertEqual(config[f + '.route-metric'], '900')
            self.assertEqual(config['gsm.home-only'], 'yes')
            self.assertEqual(config['ipv6.may-fail'], 'yes')

    def test_saved_networkmanager_options_and_legacy_lcd(self):
        modem = dict(self.mm, nm_type='gsm', state='registered')
        with patch('connection.owner_snapshot', return_value=[modem]), \
                patch('connection.ENDPOINT', Path('/nonexistent/5gmodem-test')), \
                patch('connection.cellular_device', return_value=('cdc-wdm9', '', 'example', None)), \
                patch('connection.nmcli', side_effect=['example', 'test\n900\ndisabled\nyes\nno']):
            status = link_control(None, modem, 'status', [])
            self.assertEqual((status['ip_type'], status['use_dns'], status['allow_roaming'], status['metric']),
                             ('ipv4', False, True, 900))
            modem['dial'] = {'enabled': False, 'busy': False}
            self.assertNotIn('ip_types', link_control(None, modem, 'status', []))
            with self.assertRaises(NetworkError):
                link_control(None, modem, 'connect', ['', '900', 'ipv4v6', '0', '0'])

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
