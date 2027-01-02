"""Simulated Linux WDM devices. No hardware, actual routes or SIM messages."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch

import direct_client
from connection import NetworkError
from direct_link import Device, Owner, Link, serve
from direct_radio import Radio, ipv4, mbim_ipv6, measurements, registration
from features import Features
from luci_adapter import LuCIAdapter, metrics, modem_path
from modem import BEARER, MODEM, ModemLease, SIM_MISSING
from profile_probes import apply_lte_measurements

MBIM = """Register state: 'home'
    Provider ID: '00101'
    Provider name: 'Example'
    Available data classes: 'lte'"""
NET = """[/dev/cdc-wdm9] IPv4 configuration available: 'address, gateway, dns'
    IP [0]: '192.0.2.10/28'
    Gateway: '192.0.2.1'
    DNS [0]: '192.0.2.2'
    DNS [1]: '192.0.2.3'
[/dev/cdc-wdm9] IPv6 configuration available: 'address'
    IP [0]: '2001:db8::1/64'"""
QMI = """Registration state: 'registered'
    Radio interfaces: '1'
        [0]: 'lte'
    Roaming indicators: '1'
        [0]: 'off' (lte)
    Current PLMN:
        MCC: '001'
        MNC: '01'
        Description: 'Example'"""
SETTINGS = """IPv4 address: 192.0.2.10
    IPv4 gateway address: 192.0.2.1
    IPv4 subnet mask: 255.255.255.240
    IPv4 primary DNS: 192.0.2.2
    IPv4 secondary DNS: 192.0.2.3"""
EXPECTED = ('192.0.2.10/28', '192.0.2.1', ['192.0.2.2', '192.0.2.3'])


class Fake:
    port = 'cdc-wdm9'
    nic = 'wwan9'
    protocol = 'mbim'
    id = 'direct:cdc-wdm9:1:10'
    gone = False

    def snapshot(self):
        return dict(id=self.id, primary_port=self.port, name='Example', transport='direct',
                    control=self.protocol, capabilities=[], bus_path='9-9', statistics_id='test')

    def check(self):
        if self.gone:
            raise OSError('gone')

    def available(self):
        self.check()

    def format(self):
        return 'raw-ip'


class TemporaryOwner(unittest.TestCase):
    def test_mbim_ipv6_fields_are_separate_and_optional(self):
        self.assertIsNone(mbim_ipv6(NET.split('IPv6')[0]))
        for invalid in ('::/64', '::1/128', 'ff02::1/64', 'fe80::2%wwan8/64', '192.0.2.1/24'):
            self.assertIsNone(mbim_ipv6(NET.replace('2001:db8::1/64', invalid)))
        self.assertEqual(mbim_ipv6(NET + "\n    Gateway: 'fe80::1'\n    DNS [0]: '2001:db8::53'\n"),
                         ('2001:db8::1/64', 'fe80::1', ['2001:db8::53']))

    def test_optional_ipv6_rollback_preserves_ipv4(self):
        def execute(*args):
            if args[:4] == ('ip', '-6', 'route', 'add'):
                raise NetworkError('rejected')
            return ''
        calls = Mock(side_effect=execute)
        link = Link(Fake(), calls, use_dns=False)
        self.assertIn('IPv6', link.start(EXPECTED, 900, mbim_ipv6(NET)))
        self.assertEqual(calls.call_args.args, ('ip', '-6', 'address', 'del', '2001:db8::1/64', 'dev', 'wwan9'))
        self.assertEqual(len(link.undo), 3)
        self.assertIsNotNone(link.started)
        link.stop()
        self.assertFalse(any(c.args[0] == 'resolvectl' for c in calls.call_args_list))

    def setUp(self):
        self.dev = Device.__new__(Device)
        self.dev.port, self.dev.nic, self.dev.parent = 'cdc-wdm9', 'wwan9', Path('/fake/usb')
        self.dev.protocol = 'mbim'
        self.dev.available = Mock()
        self.dev.check = Mock()
        self.dev.reserve = Mock()
        self.item = dict(PrimaryPort=self.dev.port, Device=str(self.dev.parent), State=8,
                         Ports=[(self.dev.nic, 2), (self.dev.port, 7)], Bearers=[])
        self.manager = Mock()
        self.objects = {'/example': {MODEM: self.item}}
        self.manager.objects.return_value = self.objects
        manager = patch('modem.ModemManager', return_value=self.manager)
        manager.start()
        self.addCleanup(manager.stop)

    @patch('modem.ModemLease')
    def test_check_is_read_only_and_reservation_released_on_error(self, lease):
        with self.dev.borrow(check=True):
            lease.assert_not_called()
        self.dev.reserve.assert_not_called()
        self.dev.reserve.side_effect = NetworkError('busy')
        with self.assertRaises(NetworkError), self.dev.borrow():
            self.fail('unexpected ownership')
        lease.assert_called_once_with(self.manager, '/example', str(self.dev.parent))
        lease.return_value.close.assert_called_once()
        self.assertIsNone(self.dev.lease)

    @patch('modem.ModemLease')
    def test_idle_bearer_listed_only_by_path(self, lease):
        self.item['Bearers'] = ['/example/bearer']
        self.manager.properties.return_value = {'Connected': False}
        with self.dev.borrow(check=True):
            self.manager.properties.assert_called_once_with('/example/bearer', BEARER)
        for data in ({'Connected': True}, {}, {'Connected': None}):
            self.manager.properties.return_value = data
            with self.assertRaises(NetworkError), self.dev.borrow():
                self.fail('unexpected ownership')
        lease.assert_not_called()

    @patch('modem.ModemLease')
    def test_do_not_inhibit_a_busy_or_different_modem(self, lease):
        self.objects['/bearer'] = {BEARER: {'Connected': True}}
        for update in (dict(State=11), dict(State=10), dict(State=9), dict(Device='/other'),
                       dict(PrimaryPort='cdc-wdm8'), dict(Bearers=['/bearer']), dict(Bearers=['/unknown']),
                       dict(Ports=[('wwan9', 2), ('cdc-wdm9', 6)])):
            self.objects['/example'][MODEM] = dict(self.item, **update)
            with self.subTest(update=update), self.assertRaises(NetworkError), self.dev.borrow():
                self.fail('unexpected ownership')
        lease.assert_not_called()

    def test_exclusive_connection_expires_when_manager_restarts(self):
        from modem import Gio
        client = Mock()
        client.is_closed.return_value = False
        client.call_sync.return_value.unpack.return_value = (':1.7',)
        self.manager.objects.return_value = {}
        with patch.object(Gio, 'dbus_address_get_for_bus_sync', return_value='test'), \
                patch.object(Gio.DBusConnection, 'new_for_address_sync', return_value=client):
            self.dev.lease = ModemLease(self.manager, '/example', str(self.dev.parent))
        self.assertTrue(self.dev.lease.active())
        self.assertEqual(client.call_sync.call_args_list[1].args[4].unpack(), ('/fake/usb', True))
        client.call_sync.return_value.unpack.return_value = (':1.8',)
        run = Mock()
        with self.assertRaises(OSError):
            Radio(self.dev, run).read()
        run.assert_not_called()
        self.dev.lease.close()
        client.close_sync.assert_called_once()

    def test_missing_sim_is_reported_before_reservation(self):
        self.item.update(State=-1, StateFailedReason=SIM_MISSING)
        with self.assertRaisesRegex(NetworkError, 'SIM'):
            self.dev.idle_modem(self.manager)


class Protocols(unittest.TestCase):
    def test_mbim_and_qmi_same_parameters(self):
        self.assertEqual(ipv4(NET, True), EXPECTED)
        self.assertEqual(ipv4(SETTINGS, False), EXPECTED)
        self.assertEqual(registration(MBIM, True), registration(QMI, False))
        self.assertTrue(registration(MBIM.replace('home', 'partner'), True)['roaming'])
        self.assertTrue(registration(QMI.replace('off', 'on'), False)['roaming'])
        for bad in ['', NET.replace('192.0.2.10', '127.0.0.1'), NET.replace('/28', '/0'),
                    NET.replace('192.0.2.2', 'invalid'), NET.replace('IPv4', 'IPv6')]:
            with self.assertRaises(NetworkError):
                ipv4(bad, True)

    def test_metrics_and_unavailable_signal(self):
        both = """LTE:
    RSSI: '-79 dBm'
    RSRP: '-105 dBm'
    RSRQ: '-12 dB'
    SNR: '9.0 dB'
WCDMA:
    RSSI: '-85 dBm'"""
        row = measurements('4G', both, False)
        self.assertEqual(row['signal'], 66)
        self.assertEqual(row['metrics']['values']['csq'], 17)
        self.assertEqual(measurements('3G', both, False)['metrics']['values']['rssi'], -85)
        self.assertIsNone(measurements('4G', "RSSI [0-31,99]: '99'", True)['signal'])
        self.assertEqual(measurements('4G', "RSSI [0-31,99]: '17'", True)['metrics']['values']['rssi'], -79)

    def test_serving_cell_fills_only_missing_lte_measurements(self):
        sample = measurements('4G', "RSSI: '8'", True)
        apply_lte_measurements(sample, dict(rsrp=-105, rsrq=-12, rssi=-91))
        self.assertEqual(sample['metrics']['values'], dict(rssi=-97, csq=8, rsrp=-105, rsrq=-12))
        self.assertEqual(sample['signal'], 66)
        other = measurements('3G', "RSSI: '8'", True)
        apply_lte_measurements(other, dict(rsrp=-105, rsrq=-12))
        self.assertNotIn('rsrp', other['metrics']['values'])

    def test_qmi_missing_sim_needs_positive_evidence_for_all_slots(self):
        dev = Fake()
        dev.protocol = 'qmi'
        absent = "  Card state: 'absent'\n"
        searching = "Registration state: 'not-registered-searching'"
        for reply, expected in [
                (absent, 'absent'), (absent * 2, 'absent'),
                (absent + "  Card state: 'present'", 'unknown'),
                (absent + "  Card state: 'error'", 'unknown'),
                ('', 'unknown'), (NetworkError('unsupported'), 'unknown')]:
            run = Mock(side_effect=[searching, reply, ''])
            self.assertEqual(Radio(dev, run).read()['sim_state'], expected)
            self.assertIn('--uim-get-card-status', run.call_args_list[1].args)
        for reply, connected in [(QMI, False), (searching, True)]:
            run = Mock(side_effect=lambda *args, **kw: reply if '--nas-get-serving-system' in args else '')
            radio = Radio(dev, run)
            radio.owned = connected
            radio.read()
            self.assertFalse(any('--uim-get-card-status' in call.args for call in run.call_args_list))

    def test_qmi_uses_only_allocated_handle(self):
        dev = Fake()
        dev.protocol = 'qmi'
        run = Mock(side_effect=["[/dev/cdc-wdm9] Connection status: 'disconnected'",
                                "Link layer protocol: 'raw-ip'", "CID: '7'",
                                "Packet data handle: '91'", "Connection status: 'connected'", SETTINGS, '', ''])
        radio = Radio(dev, run)
        self.assertEqual(radio.start('example'), EXPECTED)
        radio.stop()
        calls = [c.args for c in run.call_args_list]
        self.assertIn('--wds-start-network=apn=example,ip-type=4', calls[3])
        self.assertIn('--wds-stop-network=91', calls[-2])
        for args in calls[3:]:
            self.assertIn('--client-cid=7', args)
        self.assertNotIn('--client-no-release-cid', calls[-1])
        self.assertIsNone(radio.cid)

    @patch('direct_radio.sleep')
    def test_slow_wds_reads_do_not_start_a_second_session(self, sleep):
        dev = Fake()
        dev.protocol = 'qmi'
        run = Mock(side_effect=["Connection status: 'disconnected'", "Link layer protocol: 'raw-ip'",
                                "CID: '7'", "Packet data handle: '91'", NetworkError('timeout'),
                                "Connection status: 'connected'", '', "Connection status: 'connected'", SETTINGS])
        radio = Radio(dev, run)
        self.assertEqual(radio.start('example'), EXPECTED)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(sum('--wds-start-network=' in str(c) for c in run.call_args_list), 1)
        for args in run.call_args_list[4:]:
            self.assertIn('--client-cid=7', args.args)

    @patch('direct_radio.sleep')
    def test_invalid_wds_settings_unwind_only_owned_handle(self, sleep):
        dev = Fake()
        dev.protocol = 'qmi'
        run = Mock(side_effect=["Connection status: 'disconnected'", "Link layer protocol: 'raw-ip'",
                                "CID: '7'", "Packet data handle: '91'"] +
                               ["Connection status: 'connected'", "IPv4 address: '0.0.0.0'"] * 3 + ['', ''])
        radio = Radio(dev, run)
        with self.assertRaises(NetworkError):
            radio.start('example')
        radio.stop()
        self.assertEqual(sleep.call_count, 2)
        self.assertIn('--wds-stop-network=91', run.call_args_list[-2].args)
        self.assertIn('--client-cid=7', run.call_args.args)
        self.assertFalse(radio.owned)

    def test_qmi_failure_releases_only_own_client(self):
        dev = Fake()
        dev.protocol = 'qmi'
        run = Mock(side_effect=["Connection status: 'disconnected'", "Link layer protocol: 'raw-ip'",
                                "CID: '8'", NetworkError('failure'), ''])
        radio = Radio(dev, run)
        with self.assertRaises(NetworkError):
            radio.start('example')
        radio.stop()
        self.assertIn('--wds-noop', run.call_args.args)
        self.assertIn('--client-cid=8', run.call_args.args)

    def test_existing_or_unknown_session_never_touched(self):
        for state in ('activated', 'activating', 'unknown', 'deactivating'):
            run = Mock(return_value=f"Activation state: '{state}'")
            radio = Radio(Fake(), run)
            with self.assertRaises(NetworkError):
                radio.start('example')
            radio.stop()
            self.assertEqual(run.call_count, 1)
            self.assertIn('--query-connection-state=0', run.call_args.args)

    def test_link_rollback_and_unplug(self):
        run = Mock(side_effect=['', '', NetworkError('route'), '', '', ''])
        link = Link(Fake(), run)
        with self.assertRaises(NetworkError):
            link.start(EXPECTED, 500)
        link.stop()
        ops = [call.args for call in run.call_args_list]
        self.assertIn('500', ops[2])
        self.assertEqual(ops[3], ('ip', 'address', 'del', EXPECTED[0], 'dev', 'wwan9'))
        self.assertEqual(ops[-1][-1], 'down')
        self.assertFalse(any('flush' in call or 'replace' in call for call in ops))
        link = Link(Fake(), Mock())
        link.start(EXPECTED, 500)
        link.device.gone = True
        with self.assertRaises(OSError):
            link.stop()
        self.assertEqual(link.execute.call_count, 4)

    def test_rejects_non_modem_devices(self):
        for value in ('../cdc-wdm0', '/dev/cdc-wdm0', 'usb0', 'sda', 'ttyUSB0', 'cdc-wdm'):
            with self.assertRaises(NetworkError):
                Device(value)

    def test_refuses_mm_and_active_interface_before_commands(self):
        from modem import MODEM
        dev = Device.__new__(Device)
        dev.port, dev.nic, dev.parent = 'cdc-wdm9', 'wwan9', Path('/fake/usb')
        dev.protocol, dev.profile = 'mbim', 'usb/00000000'
        dev.check = Mock()
        with patch('direct_link.Path.exists', return_value=True), patch('direct_link.command') as cli, \
                patch('modem.ModemManager.objects') as mm:
            cli.return_value = ''
            with self.assertRaises(NetworkError):
                dev.reserve()
            mm.assert_not_called()
            cli.return_value = 'ID_MM_DEVICE_IGNORE=1'
            mm.return_value = {'fake': {MODEM: {'Ports': [('wwan9', 2)]}}}
            with self.assertRaises(NetworkError):
                dev.reserve()
            self.assertTrue(all(c.args[0] == 'udevadm' for c in cli.call_args_list))
        with TemporaryDirectory() as tmp, patch('direct_link.command') as cli:
            dev.net = Path(tmp)
            (dev.net / 'flags').write_text('0x1001')
            with self.assertRaises(NetworkError):
                dev.available()
            cli.assert_not_called()

    def test_never_lower_an_interface_with_another_address(self):
        def commands(*args):
            return 'address' if '-o' in args else ''
        run = Mock(side_effect=commands)
        link = Link(Fake(), run)
        link.start(EXPECTED, 500)
        link.stop()
        self.assertFalse(any('down' in c.args for c in run.call_args_list))

    def test_secondary_route_without_dns_writes(self):
        run = Mock(return_value='')
        link = Link(Fake(), run, use_dns=False)
        link.start(EXPECTED, 900)
        link.stop()
        calls = [c.args for c in run.call_args_list]
        self.assertTrue(all(c[0] == 'ip' for c in calls))
        self.assertEqual([c[3] for c in calls if 'default' in c and '900' in c], ['add', 'del'])


class Cycle(unittest.TestCase):
    def setUp(self):
        self.dev = Fake()
        self.owner = Owner(self.dev)
        self.state = 'deactivated'
        self.ready = 'initialized'
        self.register = MBIM
        self.commands = []
        self.owner.radio = Radio(self.dev, self.cli)
        self.owner.link = Link(self.dev, Mock())
        for func, value in [('command', 'default dev wwan9'), ('interface_network', {'interface': 'wwan9', 'ipv4': '192.0.2.10'})]:
            mock = patch('direct_link.' + func, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        self.owner.poll()

    def cli(self, name, proxy, flag, device, operation, **kwargs):
        self.commands.append(operation)
        if operation.startswith('--connect='):
            self.state = 'activated'
        elif operation == '--disconnect=0':
            self.state = 'deactivated'
        return {
            '--query-device-caps': "Device ID: '000000000000000'",
            '--query-device-services': "Service: 'basic-connect'\nService: 'ussd'\n CIDs: ussd (1)",
            '--query-subscriber-ready-status': (f"Ready state: '{self.ready}'\nSubscriber ID: '123456789012345'\n"
                                                "SIM ICCID: '00000000000000000000'\nTelephone numbers: (1) '+00000000000'"),
            '--query-register-state': self.register,
            '--query-signal-state': "RSSI [0-31,99]: '18'",
            '--query-packet-service-state': "Packet service state: 'attached'",
            '--query-connection-state=0': f"Activation state: '{self.state}'",
            '--connect=access-string=example,ip-type=ipv4': "Activation state: 'activated'",
            '--connect=access-string=example,ip-type=ipv4v6': "Activation state: 'activated'",
            '--query-ip-configuration=0': NET, '--disconnect=0': '',
        }[operation]

    def connect(self):
        self.owner.request('connect', self.dev.id, ['example', '500'])
        self.owner.poll()

    def test_dual_stack_over_mbim_with_dns_disabled(self):
        self.owner.save = Mock()
        self.owner.request('connect', self.dev.id, ['example', '900', 'ipv4v6', '0', '0'])
        self.owner.poll()
        self.assertIn('--connect=access-string=example,ip-type=ipv4v6', self.commands)
        self.assertIn('ipv4v6', self.owner.sample['direct']['ip_types'])
        self.assertIsNotNone(self.owner.sample['direct']['last_dial'])
        self.assertEqual(self.owner.save.call_args.args[3], dict(ip_type='ipv4v6', use_dns=False, allow_roaming=False))
        with patch('direct_link.interface_network', return_value={'ipv4':'192.0.2.10', 'ipv6':'2001:db8::1'}):
            self.owner.poll()
            self.assertEqual(metrics(self.owner.sample, 0)['ipaddr6'], '2001:db8::1')
        self.owner.request('disconnect', self.dev.id, [])
        self.owner.poll()
        self.assertEqual(self.owner.sample['direct']['ip_type'], 'ipv4v6')
        self.assertNotIn('last_dial', self.owner.sample['direct'])
        cmds = [c.args for c in self.owner.link.execute.call_args_list]
        for act in ('add', 'del'):
            self.assertIn(('ip','-6','route',act,'default','dev','wwan9','metric','900'), cmds)
        self.assertFalse(any(cmd[0] == 'resolvectl' for cmd in cmds))

    def test_late_ipv6_never_redials_ipv4(self):
        def delay(*args, **kw):
            if args[-1] == '--query-ip-configuration=0':
                return NET.partition('IPv6')[0]
            return self.cli(*args, **kw)
        self.owner.radio.execute = delay
        self.owner.request('connect', self.dev.id, ['example', '900', 'ipv4v6', '0', '0'])
        self.owner.poll()
        self.assertEqual(self.owner.sample['state'], 'connected')
        self.assertIn('IPv6', self.owner.sample['direct']['notice'])
        self.owner.radio.execute = self.cli
        self.owner.ipv6_retries = [0]
        self.owner.poll()
        self.assertFalse(self.owner.ipv6_retries)
        self.assertNotIn('--disconnect=0', self.commands)
        self.assertEqual(sum(name.startswith('--connect=') for name in self.commands), 1)
        self.assertEqual(self.owner.link.execute.call_args.args[:4], ('ip', '-6', 'route', 'add'))

    def test_dual_rejection_retries_only_on_idle_session(self):
        def reject(*args, **kw):
            if args[-1].endswith('=ipv4v6'):
                raise NetworkError('refused')
            return self.cli(*args, **kw)
        self.owner.radio.execute = reject
        self.owner.request('connect', self.dev.id, ['example','900','ipv4v6','0','0'])
        self.owner.poll()
        self.assertEqual(self.owner.sample['state'], 'connected')
        self.assertIn('--connect=access-string=example,ip-type=ipv4', self.commands)
        self.assertNotIn('--disconnect=0', self.commands)

    def test_validates_extended_dial_options(self):
        for args in (['ipv6','0','0'], ['ipv4v6','yes','0'], ['ipv4v6','1','-1']):
            with self.assertRaises(NetworkError):
                self.owner.request('connect', self.dev.id, ['example','900',*args])
        self.dev.protocol = 'qmi'
        with self.assertRaises(NetworkError):
            self.owner.request('connect', self.dev.id, ['example','900','ipv4v6','0','0'])

    def test_mbim_sim_details_follow_the_ready_report(self):
        def view():
            return metrics(self.owner.sample, 0)
        self.assertEqual(view()['imei'], '000000000000000')
        self.assertEqual(view()['imsi'], '123456789012345')
        self.assertEqual(view()['iccid'], '0' * 20)
        self.assertEqual(view()['phone'], '+00000000000')
        self.ready = 'sim-not-inserted'
        self.owner.poll()
        self.assertEqual(view()['imei'], '000000000000000')
        self.assertFalse(set(view()) & {'imsi', 'iccid', 'phone'})
        self.ready = 'initialized'
        self.owner.poll()
        self.assertEqual(self.commands.count('--query-device-caps'), 1)
        self.assertEqual(view()['imsi'], '123456789012345')

    def test_no_autodial_before_request_and_wait_for_sim(self):
        self.assertFalse(self.owner.enabled)
        self.ready = 'sim-not-inserted'
        self.connect()
        self.assertEqual(self.owner.sample['sim_state'], 'absent')
        for transport in ('direct', 'mm'):
            unseen = dict(self.owner.sample, transport=transport, operator='old')
            self.assertEqual(metrics(unseen, 1)['registration'], 'SIM not inserted')
            self.assertEqual(metrics(unseen, 1)['operator_name'], '-')
        self.assertFalse(self.owner.radio.owned)
        self.ready = 'initialized'
        self.owner.poll()
        self.assertEqual(self.owner.sample['state'], 'connected')
        self.assertEqual(metrics(self.owner.sample, 1)['registration'], '1')
        self.assertEqual(metrics(self.owner.sample, 1)['protocol'], 'mbim')
        self.assertIn(('resolvectl','dns','wwan9',*EXPECTED[2]), [c.args for c in self.owner.link.execute.call_args_list])
        self.owner.request('disconnect', self.dev.id, [])
        self.owner.poll()
        self.owner.poll()
        self.assertNotIn('connection', self.owner.sample)
        self.assertEqual(self.commands.count('--disconnect=0'), 1)
        self.assertFalse(self.owner.enabled)

    def test_two_confirmed_losses_and_no_reset_on_unknown(self):
        self.connect()
        for state in ('deactivated', 'unknown', 'deactivated', 'activated'):
            self.state = state
            self.owner.poll()
        self.assertEqual(sum(name.startswith('--connect=') for name in self.commands), 1)
        self.state = 'deactivated'
        self.owner.poll()
        self.owner.poll()
        self.assertEqual(sum(name.startswith('--connect=') for name in self.commands), 2)
        self.assertNotIn('--disconnect=0', self.commands)

    def test_external_activation_stops_pending_retries(self):
        self.ready = 'sim-not-inserted'
        self.connect()
        self.ready = 'initialized'
        self.state = 'activated'
        self.owner.poll()
        self.assertTrue(self.owner.sample['direct']['external'])
        self.assertFalse(self.owner.enabled)
        self.state = 'deactivated'
        self.owner.poll()
        self.assertFalse(any(c.startswith(('--connect=', '--disconnect=')) for c in self.commands))

    def test_dual_stack_keeps_ipv6_and_resets_timer_during_transition(self):
        self.connect()
        self.owner.options['ip_type'] = 'ipv4v6'
        with patch('direct_link.command', side_effect=lambda *cmd: 'default' if '-6' in cmd else ''):
            self.owner.missing_since = monotonic() - 91
            self.owner.poll()
            self.assertIsNone(self.owner.missing_since)
            self.owner.missing_since = monotonic() - 91
            with patch.object(self.owner.radio, 'state', return_value=None):
                self.owner.poll()
            self.assertIsNone(self.owner.missing_since)
            self.assertNotIn('--disconnect=0', self.commands)

    def test_silent_recovery_rechecks_owned_bearer(self):
        self.connect()
        with patch.object(self.owner.recovery, 'check', return_value=True) as check:
            with patch.object(self.owner.radio, 'state', side_effect=[True, None]):
                self.owner.poll()
            self.assertNotIn('--disconnect=0', self.commands)
            self.owner.poll()
            check.assert_called_with('wwan9', (4,), backup=None)
            self.assertEqual(self.commands.count('--disconnect=0'), 1)
            self.owner.poll()
            self.assertEqual(self.owner.sample['state'], 'connected')

    def test_missing_route_grace(self):
        self.connect()
        with patch('direct_link.command', return_value=''):
            self.owner.poll()
            self.assertNotIn('--disconnect=0', self.commands)
            self.owner.missing_since = monotonic() - 91
            self.owner.poll()
            self.assertIn('--disconnect=0', self.commands)

    def test_failure_after_connect_rolls_back_once_and_backs_off(self):
        self.owner.link.execute.side_effect = NetworkError('failure')
        self.connect()
        self.assertNotIn('connection', self.owner.sample)
        self.assertEqual(self.commands.count('--disconnect=0'), 1)
        self.assertTrue(self.owner.sample['direct']['error'])
        self.owner.poll()
        self.assertEqual(sum(name.startswith('--connect=') for name in self.commands), 1)

    def test_disconnect_drops_queued_proxy_work_for_this_owner_only(self):
        from concurrent.futures import Future
        from profile_probes import ProfileProbes
        other = ProfileProbes()
        other.cell_probe = ('other', Future())
        probes = self.owner.probes
        cells, rx = Future(), Future()
        probes.cell_probe = ('old', cells)
        probes.rx_job = ('old', 0, rx)
        probes.cell_sample = probes.band_sample = probes.temperature_sample = ('old',)
        self.owner.stop(lost=True)
        self.assertTrue(cells.cancelled() and rx.cancelled())
        self.assertFalse(other.cell_probe[1].cancelled())
        self.assertFalse(any((probes.cell_sample, probes.band_sample, probes.temperature_sample)))

    def test_proxy_probes_only_run_on_owned_connected_mbim(self):
        with patch.object(self.owner.probes, 'collect_proxy') as probe:
            self.owner.poll()
            probe.assert_not_called()
            self.connect()
            self.assertEqual(probe.call_args.args[0]['state'], 'connected')

    @patch('direct_radio.proxy_nas')
    def test_extra_signal_requires_an_active_session_and_profile(self, nas):
        self.dev.profile = 'usb/03f09d1d'
        self.owner.poll()
        nas.assert_not_called()
        self.connect()
        nas.return_value = "LTE:\n  RSRP: '-105 dBm'\n  RSRQ: '-12 dB'\n  SNR: '10.0 dB'"
        self.owner.poll()
        nas.assert_called_once_with(self.dev.port, '--nas-get-signal-info', require='mbim')
        self.assertEqual(self.owner.sample['metrics']['values'],
                         dict(rssi=-77, csq=18, rsrp=-105, rsrq=-12, sinr=10))
        nas.return_value = None
        self.owner.poll()
        self.assertEqual(self.owner.sample['metrics']['values'], dict(rssi=-77, csq=18))
        nas.reset_mock()
        self.dev.profile = 'usb/00000000'
        self.owner.poll()
        nas.assert_not_called()

    def test_band_requests_require_ownership_and_invalidate_cache_on_write(self):
        self.dev.lease = None
        self.dev.profile = 'usb/03f09d1d'
        self.owner.poll()
        def action(name, *args):
            return self.owner.request(name, self.dev.id, list(args))
        with patch('direct_link.command', return_value='{"enabled":[7]}') as command:
            self.assertEqual(action('bands'), dict(enabled=[7]))
            action('bands')
            self.assertEqual(command.call_count, 1)
            action('setall', 'lte=7')
            self.assertEqual(command.call_count, 2)
            self.assertEqual(command.call_args.args[-2:], ('setall', 'lte=7'))
            with self.assertRaises(NetworkError):
                self.owner.request('setall', 'stale', ['lte=7'])
            self.dev.lease = Mock()
            self.dev.lease.active.return_value = False
            with self.assertRaises(NetworkError):
                action('setall', 'lte=7')
            self.dev.lease = None
            self.state = 'activated'
            with self.assertRaises(NetworkError):
                action('setall', 'lte=7')
            self.assertEqual(command.call_count, 2)

    def test_busy_or_stale_controls_and_roaming(self):
        for args in (['bad apn', '42'], ['x', '0'], ['x', '70000'], ['x', 'a']):
            with self.assertRaises(NetworkError):
                self.owner.request('connect', self.dev.id, args)
        with self.assertRaises(NetworkError):
            self.owner.request('connect', 'old', ['example', '500'])
        self.owner.request('connect', self.dev.id, ['example', '500'])
        with self.assertRaises(NetworkError):
            self.owner.request('connect', self.dev.id, ['example', '500'])
        self.register = MBIM.replace('home', 'roaming')
        self.owner.poll()
        self.assertFalse(self.owner.radio.owned)
        self.assertTrue(self.owner.sample['direct']['error'])

    def test_local_client_to_web_contract(self):
        with TemporaryDirectory() as tmp, patch('direct_link.ROOT', Path(tmp)), patch('direct_client.ROOT', Path(tmp)):
            done = Event()
            thread = Thread(target=serve, args=(self.owner, os.getuid(), done))
            thread.start()
            adapter = LuCIAdapter(Features(None, Path(tmp)))
            try:
                for _ in range(50):
                    devices = list(direct_client.devices(set()))
                    if devices:
                        break
                    sleep(.02)
                self.assertEqual(len(devices), 1)
                self.assertEqual(list(direct_client.devices({'9-9'})), [])
                adapter.update({'modems': devices})
                path = modem_path(devices[0])
                self.assertEqual(adapter.modems()[0]['proto'], 'mbim')
                def send(*args):
                    return adapter.exec('/usr/share/5gmodem/mkiface.sh', [args[0], 'for='+path, *args[1:]])
                self.assertTrue(send('status')['direct'])
                self.assertTrue(send('connect','example','500')['pending'])
                for _ in range(50):
                    if send('status')['enabled']:
                        break
                    sleep(.02)
                self.assertTrue(send('status')['enabled'])
                self.assertEqual(send('status')['metric'], 500)
            finally:
                done.set()
                self.owner.wake.set()
                thread.join(3)
                adapter.close()
            self.assertFalse(thread.is_alive())
