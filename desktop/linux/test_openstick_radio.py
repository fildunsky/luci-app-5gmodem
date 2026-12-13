"""Synthetic inputs only. Never open a serial port or send traffic in these tests."""
from struct import pack
import unittest
from unittest.mock import Mock, patch

from radio_common import sim_brand
from openstick_qmi import chains, cells
from qmi_bands import manage, selection, tlv, decode
from openstick_loc import position, Receiver
from openstick_radio import command
from openstick import OpenStick, PATH
from web_peer import Combined, BIN
from test_web import FakePanel


class RadioTests(unittest.TestCase):
    def test_sim_brand_uses_home_prefix_only(self):
        self.assertEqual(sim_brand('25062' + '0' * 10, '25020'), ('25062', 'T-Mobile'))
        self.assertEqual(sim_brand(None, '25062'), ('25062', 'T-Mobile'))
        self.assertEqual(sim_brand('000000000000000', '25020'), (None, None))

    def test_secondary_port_tlvs(self):
        self.assertEqual(decode(tlv(2, bytes(4)) + tlv(1, b'OK'))[1], b'OK')
        for data in (tlv(2, bytes([1, 0, 3, 0])), tlv(1, b'A')[:-1]):
            with self.assertRaises(ValueError):
                decode(data)

    def test_bands_preserve_other_radios_and_unknown_bits(self):
        caps = {0x12: (1 << 22) | (1 << 26) | (1 << 7), 0x15: 0b101}
        old = {0x12: (1 << 64)-1, 0x15: 0xff}
        buttons, wanted = selection(caps, old, {'3g': '1', 'lte': '3'})
        self.assertEqual(buttons['enabled2g'], [1800])
        self.assertEqual(buttons['enabled3g'], [1, 5])
        self.assertEqual(buttons['enabled'], [1, 3])
        self.assertEqual(wanted, {0x12: old[0x12] ^ (1 << 26), 0x15: 0xfe})
        self.assertEqual(selection(caps, wanted, {'3g': 'default'})[1][0x15], 0xfe)
        for changes in ({'lte': ''}, {'lte': '2'}, {'4g': '1'}, {'3g': '1;2'}, {'2g': '850'}):
            with self.assertRaises(ValueError):
                selection(caps, old, changes)

    @patch('qmi_bands.sleep')
    def test_band_readback_retries_without_rewriting(self, _sleep):
        old = {0x15: pack('<Q', 5)}
        after = {0x15: pack('<Q', 1)}
        nas = Mock(side_effect=[old, {}, old, after])
        self.assertEqual(manage(nas, {0x15: 5}, {'lte': '1'})['enabled'], [1])
        self.assertEqual([call.args[0] for call in nas.call_args_list], [0x34, 0x33, 0x34, 0x34])
        self.assertEqual(nas.call_args_list[1].args[1], tlv(0x15, after[0x15]) + tlv(0x17, bytes([1])))
        with self.assertRaises(ValueError):
            manage(Mock(return_value=old), {0x15: 5}, {'lte': '1'})

    def test_rx_and_neighbor_cells_do_not_mix(self):
        def chain(level):
            return pack('<BiiiiI', 1, -650, 20, 0, level, 0)
        self.assertEqual(chains({16: chain(950), 17: chain(-1000), 21: chain(-2147483648)})['antports'],
                         '1:-95::-65 2:-100::-65')
        header = pack('<B3sHIHH4xB', 1, bytes.fromhex('00f000'), 0, 256, 1500, 1, 2)
        cell = lambda pci: pack('<Hhhhh', pci, -120, -950, -730, 0)
        row = cells({19: header + cell(1) + cell(2), 20: pack('<BBH3xB', 1, 1, 100, 1) + cell(1)}, 8, 1500)
        self.assertEqual(row['enbid'], '1')
        self.assertEqual([(n['pci'], n['band']) for n in row['neighbors']], [(2, 'B3'), (1, 'B1')])
        self.assertEqual(cells({19: header}, 8, 100), {})

    def test_no_intermediate_gps_fix(self):
        fields = {1: pack('<I', 1), 16: pack('<d', 1), 17: pack('<d', 2),
                  0x1b: pack('<f', 5), 0x18: pack('<f', 10), 0x24: pack('<fff', 3, 2, 1)}
        self.assertEqual(position(fields), {})
        fields[1] = bytes(4)
        self.assertEqual(position(fields), dict(lat=1, lon=2, fix=3, alt=5, speed=36, hdop=2))
        fields[16] = pack('<d', float('nan'))
        self.assertEqual(position(fields), {})

    @patch('openstick_loc.select', return_value=([], [], []))
    def test_failed_interval_keeps_periodic_location_alive(self, _select):
        gps = Receiver()
        gps.sock, gps.peer, gps.active = Mock(), (0, 0), True
        def report(status):
            body = tlv(1, pack('<I', status)) + tlv(2, bytes([1]))
            body += tlv(16, pack('<d', 1)) + tlv(17, pack('<d', 2))
            gps.sock.recvfrom.return_value = (pack('<BHHH', 4, 1, 0x24, len(body)) + body, gps.peer)
            gps.receive()
            return gps.call('status')
        self.assertEqual(report(0)['fix'], 2)
        for status in (2, 1, 3):
            state = report(status)
            self.assertEqual((state['state'], state['fix']), ('on', 0))
            self.assertNotIn('lat', state)
        self.assertNotIn('loc_status', report(0))
        gps.close()

    def test_at_requires_one_command_and_privileged_panel(self):
        for line in ('AT\rAT', 'echo', 'AT\n', 'AT' + 'x'*255):
            with self.assertRaises(ValueError):
                command(line)
        with patch('openstick_radio.request') as radio:
            app = OpenStick(FakePanel())
            app.snapshot()
            self.assertEqual(app.exec(BIN+'gps.sh', ['status']), {'supported': 0})
            with self.assertRaises(ValueError):
                app.exec(BIN+'atcmd.sh', ['/dev/wwan0at0', 'ATI'])
            radio.assert_not_called()


class WebBridgeTests(unittest.TestCase):
    def test_volatile_panel_ids_do_not_restore_unread(self):
        panel = FakePanel()
        panel.inbox[0].update(storage='sim')
        app = OpenStick(panel)
        first = app.messages()[0]['index']
        panel.inbox[0]['id'] = 'another-id'
        panel.inbox.append(dict(id='new', text='Fixture B', number='000', storage='sim'))
        app.messages(force=True)
        self.assertEqual(app.rows[0]['index'], first)
        self.assertEqual(app.sms('newcount', []), '1')
        app.sms('markread', [str(app.rows[1]['index'])])
        panel.inbox[1]['id'] = 'updated'
        app.messages(force=True)
        self.assertEqual(app.sms('newcount', []), '0')
        self.assertIn('Storage type: SM', app.sms('status', []))
        app.sms('delete-start', [str(first)])
        self.assertEqual(panel.sent, [('sms/delete', {'id': 'another-id'})])

    def test_ambiguous_duplicates_never_deleted(self):
        panel = FakePanel()
        app = OpenStick(panel)
        first = app.messages()[0]['index']
        panel.inbox.append(dict(panel.inbox[0], id='copy'))
        with self.assertRaises(ValueError):
            app.sms('delete-start', [str(first)])
        self.assertEqual(panel.sent, [])

    def test_combined_tabs_and_pinned_target(self):
        panel = FakePanel()
        stick = OpenStick(panel)
        native = Mock()
        native.modems.return_value = [{'path':'usb_1'}]
        native.modem.side_effect = lambda path: {'id': 'usb:1'} if path == 'usb_1' else None
        api = Combined(stick, native)
        self.assertEqual([m['path'] for m in api.modems()], [PATH, 'usb_1'])
        api.exec(BIN + 'modemswitch.sh', ['switch', 'usb_1'])
        api.exec(BIN + 'smsbridge.sh', ['recv'])
        native.exec.assert_called_once_with(BIN + 'smsbridge.sh', ['recv'], {'SMS_MODEM':'usb_1'})
        self.assertEqual(api.exec(BIN+'bands.sh',['getmode','for='+PATH]), '1')
        with self.assertRaises(ValueError):
            api.exec(BIN+'smsbridge.sh', ['recv'], {'SMS_MODEM':'removed'})
        self.assertFalse(panel.sent)
