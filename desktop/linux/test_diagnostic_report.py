"""Diagnostics use synthetic snapshots and never query the host's modem or journal."""
import json
from pathlib import Path
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from diagnostic_system import SystemChecks, timeline, usb_rows
from diagnostics import diagnostic
from luci_host import save_diagnostic


MODEM = '/org/freedesktop/ModemManager1/Modem/7'
BEARER = '/org/freedesktop/ModemManager1/Bearer/5'
IFACE = 'synthetic0'


def section(text, heading):
    return json.loads(text.split('\n[' + heading + ']\n')[1].split('\n\n')[0])


def report_command(label, *cmd):
    if label == 'ModemManager':
        return json.dumps({'modem': {'generic': {
            'primary-port': 'cdc-wdm3', 'bearers': [BEARER], 'state': 'connected',
            'equipment-identifier': '000000000000000', 'own-numbers': ['0000000000']}}})
    if label == 'bearer':
        return json.dumps({'bearer': {
            'properties': {'ip-type': 'ipv4v6', 'apn': 'private.invalid', 'password': 'private-password'},
            'status': {'connected': 'yes', 'connection-error': {'message': 'private information'}},
            'ipv4-config': {'address': '192.0.2.3', 'gateway': '192.0.2.1', 'method': 'static',
                            'prefix': '24', 'dns': ['192.0.2.4', '192.0.2.5']},
            'ipv6-config': {'method': '--'}}})
    if label == 'ipv4 routes':
        return json.dumps([dict(dev=IFACE, gateway='192.0.2.1', metric=900),
                           dict(dev='private', metric=100)])
    if label == 'ipv6 routes':
        return '[]'
    if label == 'ipv4 lookup':
        return json.dumps([dict(dev=IFACE, prefsrc='192.0.2.3')])
    if label == 'ipv4 rules':
        return json.dumps([dict(priority=32766), dict(priority=42, src='192.0.2.3')])
    if label == 'addresses':
        return json.dumps([dict(addr_info=[
            dict(family='inet', local='192.0.2.3', scope='global', prefixlen=24),
            dict(family='inet6', local='2001:db8::1', scope='global', tentative=True)])])
    if label == 'systemd':
        return 'Id=5gmodem-direct@private.service\nActiveState=active\nNRestarts=2\nDescription=private'
    if label == 'kernel':
        return json.dumps({'MESSAGE': 'usb 1-2: USB disconnect private', '__MONOTONIC_TIMESTAMP': '2000000'})
    return {'NM device': '/org/freedesktop/NetworkManager/ActiveConnection/1',
            'NM profile': 'auto\n900\nno\nauto\n900\nno\nno',
            'NM DNS': '192.0.2.4, 192.0.2.5;\n2001:db8::4 2001:db8::5',
            'resolved DNS': 'Link 3 (private): 192.0.2.4 192.0.2.5',
            'system DNS': '192.0.2.7 STREAM example.org'}.get(label)


class DiagnosticReportTest(unittest.TestCase):
    def setUp(self):
        self.modem = dict(id='mm:' + MODEM, transport='mm', control='mbim', primary_port='cdc-wdm3',
                          bus_path='1-2', ports=['cdc-wdm3', 'wwan0', 'ttyUSBprivate'],
                          connection=dict(interface=IFACE, bearer=BEARER), sim_state='ready',
                          inbox=[{'text': 'private SMS'}])
        self.reading = dict(operator_name='Test network', cid_dec='12345678', pci='2', earfcn='100',
                            rsrp='-99', neighbors=[{'pci': 2, 'rsrp': -88, 'cell': 'private'}],
                            imei='000000000000000', iccid='123456789012345', phone='0000000000',
                            ipaddr='192.0.2.3', ipaddr6='2001:db8::1', mac='00:00:00:00:00:00',
                            at_debug='private', error='private', firmware='token=private',
                            location='private coordinates')
        for mocker in (patch('diagnostics.devices', return_value=[]), patch('diagnostics.ports', return_value=[])):
            mocker.start()
            self.addCleanup(mocker.stop)

    def report(self, *mode):
        with patch('diagnostic_system.read', return_value=''):
            return diagnostic(['linux', 'report', *mode], self.reading, self.modem, context={
                'mqtt': True, 'expected_apn': 'private.invalid', 'web_password': 'private',
                'features': {'PROFILE_MBIM_NAS': '1', 'password': 'private'}})

    @patch('diagnostic_system.probe', return_value=('up', 7))
    @patch.object(SystemChecks, 'command', side_effect=report_command)
    def test_mtu_and_errors(self, commands, probe):
        values = {'mtu': '1380', 'rx_over_errors': '5', 'rx_errors': '7', 'rx_dropped': 'invalid'}
        with patch('diagnostic_system.read', side_effect=lambda path: values.get(path.name, '')):
            data = SystemChecks().network(IFACE)
        self.assertEqual(data['link']['mtu'], '1380')
        self.assertEqual(data['counters']['rx_over_errors'], 5)
        self.assertEqual(data['counters']['rx_errors'], 7)
        self.assertIsNone(data['counters']['rx_dropped'])

    @patch('diagnostic_system.probe', return_value=('up', 7))
    @patch.object(SystemChecks, 'command', side_effect=report_command)
    def test_selected_connection_and_privacy_in_both_modes(self, commands, probe):
        for mode in ([], ['anon'], ['full'], ['unexpected']):
            with self.subTest(mode=mode):
                probe.reset_mock()
                text = self.report(*mode)
                self.assertNotRegex(text, '0000000000|123456789012345|192\\.0\\.2\\.|2001:db8|00:00:00|private')
                self.assertEqual('Test network' in text, mode == ['full'])
                self.assertEqual('12345678' in text, mode == ['full'])
                self.assertEqual('"pci"' in text, mode == ['full'])
                self.assertEqual(section(text, 'Radio and SIM')['neighbors'][0]['rsrp'], -88)
                bearer = section(text, 'ModemManager')['bearers'][0]
                self.assertTrue(bearer['apn_matches_operator'])
                self.assertEqual(bearer['ipv4']['dns_count'], 2)
                self.assertEqual(section(text, 'NetworkManager')['dns_count'], 4)
                self.assertEqual(section(text, 'Network')['link_dns_count'], 2)
                self.assertEqual(section(text, 'Network')['ipv4_extra_rules'], 1)
                self.assertTrue(section(text, 'Network')['ipv4_lookup_via_modem'])
                self.assertIn('IPv6 requested but no configuration supplied', text)
                self.assertIn('another interface', text)
                self.assertIn('USB disconnect', text)
                self.assertEqual(section(text, 'Services')['5gmodem-direct'][0]['ActiveState'], 'active')
                probe.assert_called_once_with(IFACE, (4,))
        self.assertNotIn('private.invalid', str(commands.call_args_list))

    @patch.object(SystemChecks, 'command', side_effect=report_command)
    def test_mismatched_port_does_not_read_another_bearer(self, commands):
        self.modem['primary_port'] = 'cdc-wdm4'
        self.assertEqual(SystemChecks().manager(self.modem), {'available': False})
        commands.assert_called_once()

    @patch('diagnostic_system.probe')
    @patch('diagnostic_system.run', side_effect=TimeoutExpired(['private'], 2))
    def test_failures_are_local_and_redacted(self, run, probe):
        text = self.report()
        self.assertEqual(section(text, 'Unavailable checks')['ModemManager'], 'timeout')
        self.assertEqual(section(text, 'Modem')['rsrp'], '-99')
        self.assertNotIn('private', text)
        probe.assert_not_called()

    @patch('diagnostic_system.probe')
    @patch.object(SystemChecks, 'command', side_effect=report_command)
    def test_no_modem_does_not_probe_default_route(self, commands, probe):
        text = diagnostic(['linux', 'report'], {'error': 'no_modem'})
        self.assertIn('No modem', text)
        self.assertFalse(any(row['selected_modem'] for row in section(text, 'Network')['ipv4']))
        probe.assert_not_called()

    def test_kernel_journal_is_limited_and_scoped(self):
        raw = '\n'.join(json.dumps({'MESSAGE': msg}) for msg in
                        ['usb 2-1: USB disconnect', 'unrelated error'] + ['usb 1-2: reset high-speed USB device'] * 25)
        data = timeline(raw, True, '1-2')
        self.assertEqual(data['counts'], {'USB reset': 25})
        self.assertEqual(len(data['latest']), 20)
        self.assertFalse(timeline(None)['available'])

    def test_usb_driver_and_configuration_without_serial(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, value in {'1-2/idVendor': '0000', '1-2/idProduct': '0001', '1-2/serial': 'private',
                                '1-2/bConfigurationValue': '3', '1-2/bNumConfigurations': '3',
                                '1-2:3.0/bInterfaceClass': '02', '1-2:3.0/bInterfaceSubClass': '0e',
                                '1-2:3.0/bInterfaceProtocol': '00'}.items():
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_text(value)
            (root / '1-2:3.0/driver').symlink_to(root / 'cdc_mbim')
            row, = usb_rows(root, '1-2')
            self.assertTrue(row.startswith('*1-2 0000:0001 config=3/3'))
            self.assertIn('02/0e/00=cdc_mbim', row)
            self.assertNotIn('private', row)

    @patch('diagnostic_system.probe', return_value=('up', 7))
    @patch.object(SystemChecks, 'command', side_effect=report_command)
    def test_collector_platform_and_native_download(self, commands, probe):
        with TemporaryDirectory() as tmp:
            for os_name, label in [('Linux', 'Linux'), ('Windows', 'Windows'), ('Darwin', 'macOS')]:
                with self.subTest(os=os_name), patch('diagnostics.platform.system', return_value=os_name):
                    for mode in ('anon', 'full'):
                        text = self.report(mode)
                        self.assertEqual(text.splitlines()[0], '5gmodem Web · ' + label)
                        suffix = '-anon' if mode == 'anon' else ''
                        name = '5gmodem-diag-20000101-0000' + suffix + '.txt'
                        self.assertEqual(save_diagnostic(Path(tmp), text, name).read_text(), text)
                        with self.assertRaises(ValueError):
                            save_diagnostic(Path(tmp), text.replace(label, 'Other', 1), name)

    @patch('diagnostics.platform.system', return_value='Linux')
    def test_native_download_is_private_never_overwrites_or_accepts_paths(self, platform_system):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp) / 'Downloads'
            name = '5gmodem-diag-20000101-0000-anon.txt'
            text = '5gmodem Web · Linux\nAnonymous\n'
            first = save_diagnostic(directory, text, name)
            second = save_diagnostic(directory, text + '2', name)
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_text(), text)
            self.assertEqual(second.stat().st_mode & 0o777, 0o600)
            for bad_name, content in [('../' + name, text), ('other.txt', text), (name, 'bad'),
                                      (name, text + 'x' * 524288)]:
                with self.assertRaises(ValueError):
                    save_diagnostic(directory, content, bad_name)
            with self.assertRaises(OSError):
                save_diagnostic(first, text, name)
