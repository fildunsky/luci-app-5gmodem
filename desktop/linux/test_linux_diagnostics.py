import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from diagnostics import diagnostic
from features import Features
from luci_adapter import LuCIAdapter, metrics, modem_path
from modem import LinuxProvider, MODEM, parse_serving_cell
from modem_snapshot import SnapshotPublisher, owner_snapshot, MAX_AGE

BIN = '/usr/share/5gmodem/'
OBJECT = '/org/freedesktop/ModemManager1/Modem/7'


def example():
    return dict(id='mm:' + OBJECT, name='Synthetic', state='connected', transport='mm', mode='4G',
                connection={'seconds': 1}, metrics={'values': {'rsrp': -85}}, signal=60, capabilities=[],
                operator_code='00101', sim_operator_code='99999',
                details={'identity': {'imei': '000000000000000'}},
                serving_cell=parse_serving_cell('001,01,0,10100,1'), inbox=['private contents'])


class LinuxNetworkTest(unittest.TestCase):
    def test_at_requires_a_real_transport_for_the_selected_modem(self):
        with TemporaryDirectory() as tmp:
            ui = LuCIAdapter(Features(None, Path(tmp)))
            self.addCleanup(ui.close)
            hp = dict(example(), id='direct:cdc-wdm9:1:2', control='mbim', transport='direct',
                      details={'usb_id': '03f0:9d1d'}, capabilities=['ussd'])
            other = dict(example(), capabilities=['at'])
            ui.update({'modems': [hp, other]})
            selected, second = ui.modems()
            self.assertEqual((selected['tty'], selected['at_console']), ([], 'mbim-qmi-1'))
            self.assertEqual(second['at_console'], 'manager')
            with patch.object(ui, 'call_device', return_value={'text': 'OK'}) as send:
                with self.assertRaises(ValueError):
                    ui.exec(BIN + 'atcmd.sh', [selected['comm_port'], 'AT', '8'])
                send.assert_not_called()
                self.assertEqual(ui.exec(BIN + 'atcmd.sh', [second['tty'][0], 'AT', '8']), 'OK')
                send.assert_called_once_with('at.send', {'command': 'AT'}, other)

    def test_reserved_at_console_never_replays_a_failed_write_via_manager(self):
        with TemporaryDirectory() as tmp:
            features = Features(Mock(), Path(tmp))
            self.addCleanup(features.close)
            ui = LuCIAdapter(features)
            self.addCleanup(ui.close)
            ui.update({'modems': [dict(example(), control='qmi', reserved_at=True, capabilities=['at'])]})
            selected, = ui.modems()
            self.assertEqual(selected['at_console'], 'usb')
            manager = Mock()
            port = selected['comm_port']
            with (patch.object(features, 'managed', return_value=(manager, OBJECT, {MODEM: {}}, {})),
                  patch('features.reserved_port', return_value=(Path('/dev/ttyUSB7'), 42)),
                  patch('features.exclusive_port') as lock,
                  patch('features.exchange', side_effect=['', OSError('lost reply')]) as send):
                lock.return_value.__enter__.return_value = 7
                self.assertEqual(ui.exec(BIN + 'atcmd.sh', [port, 'AT', '8']), 'OK')
                with self.assertRaisesRegex(ValueError, 'lost reply'):
                    ui.exec(BIN + 'atcmd.sh', [port, 'AT+TEST=1', '8'])
                self.assertEqual(send.call_count, 2)
                send.assert_called_with(7, 'AT+TEST=1', 10, manual=True)
                manager.call.assert_not_called()

    def test_hotplug_redirects_only_the_status_poll(self):
        with TemporaryDirectory() as tmp:
            adapter = LuCIAdapter(Features(None, Path(tmp)))
            self.addCleanup(adapter.close)
            modem = example()
            old = modem_path(modem)
            target = 'for=' + old
            adapter.update(dict(modems=[]))
            self.assertEqual(adapter.exec(BIN + '5gmodem.sh', ['cached', target]), {})
            new = dict(modem, id='direct:cdc-wdm9:10:4', transport='direct', control='mbim',
                       primary_port='cdc-wdm9', direct_bands=True)
            adapter.update(dict(modems=[new]))
            self.assertEqual(adapter.exec(BIN + '5gmodem.sh', ['cached', target]),
                             dict(error='not_active', replacement_path=modem_path(new)))
            self.assertEqual(adapter.exec(BIN + '5gmodem.sh', ['peek', old]), {})
            with patch('direct_client.request') as radio:
                for args in (['setall', 'lte=7', target], ['setall', 'lte=7'], ['setmode', '16', target]):
                    with self.assertRaises(ValueError):
                        adapter.exec(BIN + 'bands.sh', args)
                radio.assert_not_called()
                radio.return_value = dict(enabled=[7])
                fresh = 'for=' + modem_path(new)
                reply = adapter.exec(BIN + 'bands.sh', ['mgmtjson', fresh])
                self.assertEqual(reply, dict(source='vendor', bands=dict(enabled=[7])))
                self.assertEqual(adapter.exec(BIN + 'bands.sh', ['setall', 'lte=7', fresh])['state'], 'done')
                radio.assert_called_with('cdc-wdm9', 'setall', new['id'], ['lte=7'])

    def test_map_link_uses_visited_plmn_and_preserves_leading_zeroes(self):
        item = example()
        row = metrics(item, 0)
        self.assertEqual((row['operator_mcc'], row['operator_mnc'], row['cid_dec']), ('001', '01', '65792'))
        self.assertEqual(row['tac_dec'], '1')
        item.update(operator_code='001001', mode='3G', serving_cell=parse_serving_cell('001,001,7B,10100,0'))
        row = metrics(item, 0)
        self.assertEqual((row['operator_mnc'], row['lac_dec']), ('001', '123'))
        item['operator_code'] = ''
        self.assertNotIn('operator_mnc', metrics(item, 0))

    @patch('diagnostics.SystemChecks.command', return_value=None)
    def test_diagnostics(self, _command):
        item = example()
        row = metrics(item, 0)
        row.update(phone='0000000000', web_pass='confidential', neighbors=[{'cell': 'private cell'}])
        with patch('diagnostics.devices',return_value=['USB']), patch('diagnostics.ports',return_value=['ttyUSB0']):
            for mode in ('anon','full'):
                report = diagnostic(['linux','report',mode], row, item)
                self.assertIn('ttyUSB0', report)
                self.assertIn('"rsrp": "-85"', report)
                self.assertNotRegex(report, '0000000000|private|confidential|imei|web_pass')
                self.assertEqual('cid_dec' in report, mode == 'full')
            self.assertNotIn('operator_mnc',json.loads(diagnostic(['linux','sample'],row,item)))
            with self.assertRaises(ValueError):
                diagnostic(['linux','exec'], row)

    def test_shared_modem_no_repeat_or_stale(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'snapshot'
            self.assertIsNone(owner_snapshot(path))
            publisher = SnapshotPublisher(path)
            provider = LinuxProvider()
            try:
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(owner_snapshot(path), [])
                modem = example()
                publisher.publish([modem], 42)
                rows = owner_snapshot(path)
                self.assertNotIn('inbox', rows[0])
                self.assertEqual(rows[0]['connection']['seconds'],42)
                self.assertEqual(modem['connection']['seconds'],1)
                with patch('modem.owner_snapshot',return_value=rows), patch('modem.which', return_value=None), \
                     patch.object(provider.modemmanager, 'read', side_effect=AssertionError('second MM poll')):
                    self.assertEqual(provider.read()['modems'],rows)
                with patch('modem_snapshot.monotonic',return_value=0):
                    publisher.publish([modem],0)
                with patch('modem_snapshot.monotonic',return_value=MAX_AGE+1):
                    self.assertEqual(owner_snapshot(path), [])
                publisher.publish([],0)
                self.assertEqual(owner_snapshot(path), [])
            finally:
                publisher.close()
                provider.close()
            self.assertFalse(path.exists())

    def test_restart_targets_only_current_modem(self):
        manager = Mock()
        manager.objects.return_value = {OBJECT:{MODEM:{'State':11}}}
        with TemporaryDirectory() as tmp:
            adapter = LuCIAdapter(Features(Mock(modemmanager=manager),Path(tmp)))
            item = example()
            adapter.update(dict(modems=[item]))
            script = BIN+'reboot_modem.sh'
            target = 'for='+modem_path(item)
            for args in (['soft'], ['hard','for=absent'],['power',target]):
                self.assertFalse(adapter.exec(script,args)['success'])
            manager.call.assert_not_called()
            self.assertTrue(adapter.exec(script,['soft',target])['success'])
            self.assertTrue(adapter.exec(script,['hard',target])['success'])
            self.assertEqual([x.args[:3] for x in manager.call.call_args_list],
                             [(OBJECT, MODEM, k) for k in ('Enable','Enable','Reset')])
            self.assertEqual([x.args[3].unpack() for x in manager.call.call_args_list[:2]],[(False,), (True,)])
            adapter.close()
