"""Offline cross-platform LTE timing advance checks."""
import unittest

from luci_adapter import metrics
from profile_probes import ProfileProbes, apply_cells, parse_mbim_cells
from profile_runtime import run_profile
import test_fibocom_direct


class Distance(unittest.TestCase):
    def test_xmm_profiles_share_hex_ta(self):
        def query(cmd):
            if 'XMCI' in cmd.upper():
                return ('+XLEC: 0,1,4,4,BAND_LTE_3\n'
                        '+XMCI: 4,001,01,"0x0001","0x00000101","0x0000","0x00000514",'
                        '"0x00004D26","0xFFFFFFFF",81,19,50,"0x0000000A","0x00000000"')
        for key in ('2cb70007', '8087095a', '1199a001', '413c81d9', '2cb7000b', '808707f9'):
            with self.subTest(key=key):
                row = run_profile('usb/' + key, query, mode='4G')
                self.assertEqual(row['bs_distance'], '781')

    def test_fm350_only_consumes_passive_ecell(self):
        sample = test_fibocom_direct.FibocomTests()
        sample.setUp()
        sample.radio.owned = True
        batch = 'AT+GTCCINFO?;+GTCAINFO?;+CESQ;+GTRXPATHEN?'
        baseline = sample.radio.query(batch)
        before = sample.radio.read()
        self.assertNotIn('bs_distance', before['luci'])
        sample.rows[batch] = baseline + '\n+ECELL: 1,7,"00000101","000A",001,01,223,40,20,-360,-40,9,12,,0,1721'
        live = sample.radio.read()
        self.assertEqual(live['luci']['bs_distance'], '703')
        self.assertNotIn('AT+ECELL', sample.commands)
        for key in ('state', 'metrics', 'band', 'serving_cell'):
            self.assertEqual(before[key], live[key])

    def test_qmi_and_mbim_to_network_card(self):
        for report, expected in [
            ("Intrafrequency LTE Info\n EUTRA Absolute RF Channel Number: '1300'\n"
             " Serving Cell ID: '0'\nLTE Timing Advance: '15' us\n", '2250'),
            ('LTE Serving cell:\n EARFCN: 1300\n Physical cell id: 0\n Timing advance: 15\n', '1172')
        ]:
            serving, _ = parse_mbim_cells(report)
            modem = dict(id='test', name='Test', transport='direct', control='qmi',
                         state='connected', signal=50, mode='5G | 4G', capabilities=[],
                         serving_cell=serving, metrics=dict(values={}))
            self.assertEqual(metrics(modem, 0)['bs_distance'], expected)
            self.assertNotIn('bs_distance', metrics(dict(modem, mode='5G'), 0))
            self.assertNotIn('bs_distance', metrics(dict(modem, state='searching'), 0))
            self.assertNotIn('bs_distance', metrics(dict(modem, luci=dict(pci='1')), 0))
            apply_cells(modem, [{'cell-type': 5, 'physical-ci': '01', 'earfcn': 1300, 'serving': True}])
            self.assertNotIn('bs_distance', metrics(modem, 0))

    def test_manager_uses_the_units_of_the_control_port(self):
        anchor = {'cell-type': 5, 'physical-ci': '00', 'earfcn': 1300, 'serving': True, 'timing-advance': 15}
        for control, expected in [('qmi', 2250), ('mbim', 1172), ('unknown', None)]:
            for changes, value in [({}, expected), ({'timing-advance': 0xffffffff}, None),
                                   ({'timing-advance': True}, None), ({'serving': False}, None),
                                   ({'serving-cell-type': 2}, None),
                                   ({'cell-type': 6, 'nrarfcn': 630000}, None)]:
                modem = dict(transport='mm', control=control, mode='5G' if 'nrarfcn' in changes else '4G')
                apply_cells(modem, [dict(anchor, **changes)])
                self.assertEqual(modem['serving_cell'].get('bs_distance'), value)

    def test_lost_proxy_does_not_clear_native_direct_reading(self):
        probes = ProfileProbes()
        self.addCleanup(probes.cell_executor.shutdown)
        modem = dict(transport='direct', serving_cell=dict(bs_distance=625), state='registered')
        probes.fill_cells(modem)
        self.assertEqual(modem['serving_cell']['bs_distance'], 625)
        modem.update(transport='mm')
        probes.fill_cells(modem)
        self.assertNotIn('bs_distance', modem['serving_cell'])
