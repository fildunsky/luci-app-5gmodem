"""Supplement one ModemManager session without taking over data or SMS."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import sleep
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import dialer
import direct_service
from connection import NetworkError
from direct_client import devices, observer_measurements, request
from direct_link import serve
from mm_observer import Observer
from modem import MODEM, BEARER, LTE


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.dev = SimpleNamespace(port='cdc-wdm9', nic='wwan9', protocol='mbim',
                                   parent=Path('/sys/example/9-9'), profile='usb/00000000', check=Mock())
        self.path = '/example/Modem/9'
        self.info = {'State': 11, 'PrimaryPort': self.dev.port, 'Physdev': str(self.dev.parent),
                     'AccessTechnologies': LTE, 'Ports': [(self.dev.port, 7)], 'Bearers': ['/example/bearer']}
        self.bearer = dict(Connected=True, Interface=self.dev.nic)
        with patch('mm_observer.capabilities', return_value={'PROFILE_MBIM_NAS':'1'}):
            self.reader = Observer(self.dev)
        self.addCleanup(self.reader.probes.close)
        self.reader.manager = Mock()
        self.reader.manager.objects.return_value = {self.path: {MODEM: self.info},
                                                     '/example/bearer': {BEARER: self.bearer}}
        self.ident = 'mm:' + self.path

    def test_only_active_matching_bearer_and_profile(self):
        with patch('profile_probes.ProfileProbes.collect_proxy',
                   side_effect=lambda row: row.update(temp=24, band='B3', serving_cell={'pci': 30})) as collect:
            self.reader.poll()
            reply = self.reader.request('radio', self.ident, [])
            self.assertEqual(reply['data'], dict(temp=24, band='B3', serving_cell={'pci': 30}, luci={}))
            self.assertEqual(self.reader.request('radio', 'mm:another', []), {})
            item = dict(self.reader.connected(), transport='mm', control='mbim', metrics={'values': {}})
            with patch('pathlib.Path.is_socket', return_value=True), patch('direct_client.request', return_value=reply):
                self.assertTrue(observer_measurements(item))
                self.assertEqual(item['temp'], 24)
                other = dict(item, connection=dict(item['connection'], bearer='/other'))
                del other['temp']
                self.assertTrue(observer_measurements(other))
                self.assertNotIn('temp', other)
            self.bearer['Connected'] = False
            self.reader.poll()
            self.assertFalse(self.reader.request('radio', self.ident, []))
            self.bearer.update(Connected=True, Interface='another')
            self.reader.poll()
            self.bearer['Interface'] = self.dev.nic
            self.info['Physdev'] = '/sys/other'
            self.reader.poll()
            collect.assert_called_once()
        self.reader.manager.call.assert_not_called()

    def test_read_only_and_fresh(self):
        for action in ['connect', 'disconnect', 'status', 'inbox', 'setall', 'setmode']:
            with self.assertRaises(NetworkError):
                self.reader.request(action, self.ident, [])
        self.reader.sample = (0, dict(id=self.ident))
        with patch('mm_observer.monotonic', return_value=25):
            self.assertFalse(self.reader.request('radio', self.ident, []))

    def test_observer_socket_never_appears_as_a_second_modem(self):
        item = dict(self.reader.connected(), transport='mm', control='mbim', metrics={'values': {}})
        with TemporaryDirectory() as tmp, patch('direct_link.ROOT', Path(tmp)), \
                patch('direct_client.ROOT', Path(tmp)), \
                patch('profile_probes.ProfileProbes.collect_proxy',
                      side_effect=lambda row: row.update(temp=21, band='B3')):
            done = Event()
            thread = Thread(target=serve, args=(self.reader, os.getuid(), done))
            thread.start()
            try:
                for _ in range(50):
                    if observer_measurements(item) and item.get('temp') == 21:
                        break
                    sleep(.02)
                self.assertEqual(item.get('band'), 'B3')
                self.assertEqual(item.get('temp'), 21)
                self.assertEqual(list(devices(set())), [])
                with self.assertRaises(NetworkError):
                    request(self.dev.port, 'connect', self.ident, ['', '900'])
            finally:
                done.set()
                self.reader.wake.set()
                thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertFalse(observer_measurements(item))

    def test_switch_chooses_observer_only_for_opted_in_profiles(self):
        with patch('dialer.OBSERVER') as path, patch('dialer.run', return_value=Mock(returncode=0)) as run:
            path.is_file.return_value = True
            with patch('dialer.capabilities', return_value={'PROFILE_TS_SENSORS':'pa'}):
                dialer.authorize(self.dev, False)
                self.assertEqual(run.call_args.args[0][-2:], ['observe', self.dev.port])
                path.is_file.return_value = False
                dialer.authorize(self.dev, False)
                self.assertEqual(run.call_args.args[0][-2:], ['disable', self.dev.port])

    def test_observe_then_direct_replaces_only_the_selected_unit(self):
        with TemporaryDirectory() as tmp, patch.object(direct_service, 'STORE', Path(tmp)), \
                patch('direct_service.Device', return_value=self.dev), patch('direct_service.find', return_value=self.dev), \
                patch('direct_service.run') as run, patch('direct_service.os.geteuid', return_value=0), \
                patch('mm_observer.eligible', return_value=True), patch.dict(os.environ, SUDO_UID=str(os.getuid())):
            for action, observe in [('observe', True), ('enable', False), ('observe', True)]:
                with patch.object(sys, 'argv', ['5gmodem-direct', action, self.dev.port]):
                    direct_service.main()
                config, = Path(tmp).glob('*.json')
                self.assertIs(json.loads(config.read_text())['observe'], observe)
                if observe:
                    self.assertNotIn('apn', json.loads(config.read_text()))
            self.assertEqual([x.args[0][1] for x in run.call_args_list], ['enable','restart','restart'])
            self.assertEqual(len({x.args[0][-1] for x in run.call_args_list}), 1)
