"""Simulate Windows network snapshots, pairing and route changes without touching the host."""
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

import web_net
import web_probes as probes
import windows_backend as win
from usb_pair import Controllers, save

LAN = dict(idx=3, kind=6, name='Ethernet', ip='10.1.2.2', prefix=24, guid='test')
WIFI = dict(idx=6, kind=71, name='Wi-Fi', ip='10.2.3.2', prefix=24, gateway='10.2.3.1',
            metric=20, id=r'USB\VID_0000&PID_0000')


class Query(unittest.TestCase):
    @patch.dict(win.os.environ, SystemRoot='test')
    @patch('windows_backend.subprocess.run')
    def test_primary_failure_falls_back_without_logging_adapter_data(self, run):
        from io import StringIO
        import json
        run.side_effect = [
            Mock(returncode=1, stderr=b'private details\r\nINVENTORY:12:Get-NetAdapter:CimException'),
            Mock(returncode=0, stdout=json.dumps([dict(LAN, prefix='255.255.255.0', metric=0)]).encode())]
        with patch.object(win.sys, 'stderr', StringIO()) as log:
            result = win.inventory(win.query())
        self.assertIn('12:Get-NetAdapter:CimException', log.getvalue())
        self.assertNotIn('private details', log.getvalue())
        self.assertEqual(result['net3']['metrics'], {'4': 0})
        self.assertEqual([call.args[0][-1] for call in run.call_args_list], [win.QUERY, win.FALLBACK])

    @patch.dict(win.os.environ, SystemRoot='test')
    @patch('windows_backend.subprocess.run')
    def test_empty_snapshot_is_not_a_query_error(self, run):
        run.return_value = Mock(returncode=0, stdout=b'[]')
        self.assertEqual(win.query(), [])
        run.assert_called_once()


class Inventory(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(win, '_links', {}))
        self.enterContext(patch.object(win, '_adapters', win.inventory([LAN, WIFI])))
        self.enterContext(patch.object(web_net.sys, 'platform', 'win32'))

    def test_wifi_lan_and_vpn(self):
        self.assertFalse(win.parse([WIFI]))
        lan, wifi = win.priorities()
        self.assertFalse(lan['has_route'])
        self.assertTrue(wifi['live'])
        self.assertEqual(wifi['type'], 'wifi')
        vpn = dict(WIFI, idx=7, name='VPN', kind=131, metric=200, split=True)
        win._adapters = win.inventory([LAN, WIFI, vpn])
        self.assertEqual([r['label'] for r in win.priorities() if r['live']], ['VPN'])
        win._adapters = win.inventory([dict(idx=8, ip6='2001:db8::1', metric6=10), dict(idx=1, ip6='::1')])
        self.assertEqual([(r['live'], r['metrics']) for r in win.priorities()], [(True, {'6': 10})])

    def test_health_bound_to_selected_route_and_card_visibility_saved(self):
        from threading import Lock
        from types import SimpleNamespace
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        native = win.WindowsBackend.__new__(win.WindowsBackend)
        native.features = SimpleNamespace(directory=directory)
        native.active = ''
        native.visibility_lock = Lock()
        native.exec('netpri.sh', ['setvisible', 'net6', '0'])
        rows = native.exec('netpri.sh', ['list'])
        self.assertEqual(rows[-1]['hidden_active'], 'net6')
        self.assertFalse(native.exec('netpri.sh', ['visibility'])[1]['visible'])
        sock = Mock(family=socket.AF_INET)
        win.bind_uplink(sock, 'net6')
        sock.bind.assert_called_once_with(('10.2.3.2', 0))
        with self.assertRaises(OSError):
            win.bind_uplink(sock, 'net3')
        old = win.route_key(None, '4')
        win._adapters = win.inventory([dict(WIFI, gateway='10.2.3.3')])
        self.assertNotEqual(win.route_key(None, '4'), old)

    def test_window_revalidates_usb_device_and_rejects_lan(self):
        from usb_window import current
        win._links = win.parse([dict(WIFI, kind=6)])
        backend = win.WindowsBackend.__new__(win.WindowsBackend)
        panel = backend.device(win._links['usb6']).panel
        self.assertTrue(current(panel))
        win._links['usb6']['device'] = 'another'
        self.assertFalse(current(panel))
        self.assertFalse(current(web_net.lan_panel('10.1.2.1')))

    def test_binding_and_ambiguity(self):
        panel = web_net.lan_panel('10.1.2.1')
        sock = Mock()
        win.bind(sock, panel.interface, panel.address)
        sock.bind.assert_called_once_with(('10.1.2.2', 0))
        sock.setsockopt.assert_called_once_with(socket.IPPROTO_IP, 31, b'\0\0\0\3')
        for bad in ['10.1.2.2', '10.1.2.255', '10.1.2.0', '10.3.4.1', '8.8.8.8']:
            with self.assertRaises(ValueError):
                web_net.lan_panel(bad)
        win._adapters = win.inventory([dict(LAN, guid='replacement')])
        self.assertNotEqual(web_net.lan_panel(panel.address), panel)
        win._adapters = win.inventory([LAN, dict(LAN, idx=9)])
        with self.assertRaises(OSError):
            win.bind(sock, panel.interface, panel.address)
        win._adapters = win.inventory([dict(LAN, virtual=True)])
        with self.assertRaises(ValueError):
            web_net.lan_panel(panel.address)

    def test_only_saved_and_reachable_router(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        panel = web_net.lan_panel('10.1.2.1')
        with patch.object(win, 'Panel') as api:
            self.assertFalse(list(win.routers(directory)))
            api.assert_not_called()
            save(Controllers(directory).path(panel), {'certificate': 'test'})
            api.return_value.device = panel.number
            api.return_value.request.return_value = {'authenticated': False}
            item, = win.routers(directory)
            api.assert_called_once_with(panel.address, panel.interface, certificate='test', lan=True)
            win._links = {panel.key: item}
            native = win.WindowsBackend.__new__(win.WindowsBackend)
            native.active = ''
            self.assertEqual(native.device(item).panel, panel)
            self.assertEqual(native.exec('5gmodem.sh', ['cached'])['iface'], 'net3')
            self.assertNotIn('ipaddr', native.exec('5gmodem.sh', ['cached']))
            self.assertEqual(win.priorities()[0]['type'], 'wan')
            win._adapters = win.inventory([dict(LAN, gateway=panel.address, metric=5)])
            self.assertEqual(win.priorities()[0]['type'], 'modem')
            api.return_value.request.side_effect = OSError()
            self.assertFalse(list(win.routers(directory)))


class Probes(unittest.TestCase):
    def test_numeric_ping_zero_and_timeout(self):
        with patch.dict(probes.os.environ, SystemRoot='test'), patch.object(probes, 'run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b'0\r\n'
            self.assertEqual(probes.windows_echo('8.8.8.8'), 0)
            run.return_value.stdout = b''
            self.assertIsNone(probes.windows_echo('8.8.8.8'))
            with self.assertRaises(ValueError):
                probes.windows_echo('127.0.0.1')

    def test_ipv6_unreachable_then_ipv4(self):
        with patch.object(probes.os, 'name', 'nt'), patch.object(probes, 'proxy_ping', return_value=None), \
                patch.object(probes, 'resolve', side_effect=[(socket.AF_INET6, '::'), (socket.AF_INET, '8.8.8.8')]), \
                patch.object(probes, 'windows_echo', side_effect=[None, 42]), \
                patch.object(probes, 'connection', side_effect=OSError):
            self.assertEqual(probes.ping('google.com')['ms'], 42)

    def test_proxy_scoped_to_builtin_hosts(self):
        with patch('urllib.request.getproxies', return_value={'https': 'http://localhost:8123'}), \
                patch('urllib.request.proxy_bypass', return_value=False), patch.object(probes, 'HTTPSConnection') as conn:
            self.assertIsNone(probes.proxy_ping('example.org'))
            conn.assert_not_called()
            self.assertEqual(probes.proxy_ping('github.com')['via'], 'https')
            conn.return_value.set_tunnel.assert_called_once_with('github.com', 443)
