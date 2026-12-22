"""Synthetic inputs only. Never open a serial port or send traffic in these tests."""
from struct import pack
import unittest
from unittest.mock import Mock, patch

from radio_common import sim_brand
from openstick_qmi import chains, cells
from qmi_bands import manage, selection, tlv, decode
from openstick_loc import position, Receiver
from openstick_radio import command
from openstick import OpenStick, PATH, measurements
from profile_probes import ProfileProbes, proxy_band, proxy_receivers
from web_peer import Combined, BIN
from test_web import FakePanel


class RadioTests(unittest.TestCase):
    def test_paired_carrier_details(self):
        radio = dict(pulbw='15 MHz', pulmimo='1', pulmod='QPSK',
                     s1ulbw='5 MHz', s1ulmimo='1', s1ulmod='16QAM', s1antports='1:-90:')
        self.assertEqual(measurements(dict(radio, private_field='hidden', s1ulunknown='x')), radio)

    @patch('profile_probes.proxy_nas')
    def test_proxy_reads_only_tuned_chains_and_active_tx(self, nas):
        nas.return_value = """RX Chain 0:
    Radio tuned: 'yes'
    Power: '-63.5 dBm'
    ECIO: '9.0 dB'
    RSRP: '91.4 dBm'
RX Chain 1:
    Radio tuned: 'no'
    RSRP: '-86.0 dBm'
RX Chain 2:
    Radio tuned: 'yes'
    RSRP: '-102.0 dBm'
RX Chain 3:
    Radio tuned: 'yes'
    RSRP: '-214748364.8 dBm'
TX:
    In traffic: 'yes'
    Power: '0.0 dBm'
"""
        result = proxy_receivers('wwan0qmi0')
        nas.assert_called_once_with('wwan0qmi0', '--nas-get-tx-rx-info=lte')
        self.assertEqual(result, dict(txpower=0, rx_chains=[dict(port=1, rsrp=-91.4, rssi=-63.5),
                                                         dict(port=3, rsrp=-102)]))
        nas.return_value = "TX:\n    In traffic: 'no'\n    Power: '14.2 dBm'"
        self.assertEqual(proxy_receivers('wwan0qmi0'), {})
        nas.return_value = None
        self.assertEqual(proxy_receivers('wwan0qmi0'), {})

    @patch('profile_probes.proxy_nas')
    def test_bandwidth_from_same_lte_report(self, nas):
        nas.return_value = ("Active Band Class: 'eutran-1'\nBandwidth:\n"
                            " Radio Interface: 'umts'\n Bandwidth: 'wcdma-5'\n"
                            " Radio Interface: 'lte'\n Bandwidth: '1-4'\n")
        extra = {}
        self.assertEqual(proxy_band('wwan0qmi0', extra), 'B1')
        self.assertEqual(extra, {'bandwidth': 1.4})
        nas.return_value += " Radio Interface: 'lte'\n Bandwidth: '15'\n"
        extra.clear()
        proxy_band('wwan0qmi0', extra)
        self.assertEqual(extra, {})

    @patch('profile_probes.proxy_receivers', return_value={'txpower': 12})
    def test_proxy_results_stay_with_their_own_cell(self, query):
        probes = ProfileProbes()
        self.addCleanup(probes.close)
        item = dict(id='mm:test', details=dict(profile='soc/05c68916'), state='connected',
                    transport='mm', mode='4G', control='qmi', primary_port='wwan0qmi0',
                    ports=['wwan0qmi0'], serving_cell={'id': 100})
        probes.fill_receivers(dict(item, ports=[]))
        self.assertIsNone(probes.rx_job)
        probes.fill_receivers(item)
        probes.rx_job[2].result(timeout=2)
        item['serving_cell']['id'] = 101
        probes.fill_receivers(item)
        self.assertNotIn('lte', item)
        probes.rx_job[2].result(timeout=2)
        probes.fill_receivers(item)
        self.assertEqual(item['lte'], {'txpower': 12})
        probes.fill_receivers(None)
        self.assertIsNone(probes.rx_sample)
        self.assertEqual(query.call_count, 2)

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
    def test_delete_verification_bypasses_recent_panel_cache(self):
        panel = FakePanel()
        app = OpenStick(panel)
        first = app.sms("recv", [])["msg"][0]
        panel.inbox[0]["text"] = "replacement"
        checked = app.sms("recv", ["ME", "", "verify"])["msg"][0]
        self.assertNotEqual(first["index"], checked["index"])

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
