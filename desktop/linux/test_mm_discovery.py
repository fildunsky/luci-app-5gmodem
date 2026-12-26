import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import direct_service
from modem import Gio, LinuxProvider, ModemManager


class DiscoveryTests(unittest.TestCase):
    def test_dashboard_does_not_activate_service(self):
        manager = LinuxProvider(passive_discovery=True).modemmanager
        manager.bus = Mock()
        manager.bus.call_sync.return_value.unpack.return_value = ({},)
        self.assertEqual(manager.objects(), {})
        self.assertEqual(manager.bus.call_sync.call_args.args[6], Gio.DBusCallFlags.NO_AUTO_START)
        manager.call('/test', 'test.Modem', 'Enable')
        self.assertEqual(manager.bus.call_sync.call_args.args[6], Gio.DBusCallFlags.NONE)
        owner = ModemManager()
        owner.bus = manager.bus
        owner.objects()
        self.assertEqual(owner.bus.call_sync.call_args.args[6], Gio.DBusCallFlags.NONE)

    def test_deferred_service_request(self):
        unit = Path(__file__).with_name('5gmodem-direct@.service').read_text()
        self.assertNotIn('Wants=ModemManager.service', unit)
        key = 'a' * 64
        device = Mock()
        with TemporaryDirectory() as tmp, patch.object(direct_service, 'STORE', Path(tmp)), \
                patch.object(direct_service, 'find', side_effect=[None, device, device]), \
                patch.object(direct_service, 'sleep') as sleep, patch.object(direct_service, 'run') as run, \
                patch.object(direct_service, 'run_owner', side_effect=[OSError(), None]) as owner:
            (Path(tmp) / (key + '.json')).write_text(json.dumps({'user': 'root', 'uid': 0, 'observe': True}))
            calls = []
            sleep.side_effect = lambda _: calls.append(run.call_count)
            direct_service.supervise(key)
            self.assertEqual(calls, [0, 1])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][-2:], ['start', 'ModemManager.service'])
            owner.assert_called_with(device, 0, observe=True)
