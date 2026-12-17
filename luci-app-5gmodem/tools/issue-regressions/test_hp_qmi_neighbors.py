#!/usr/bin/env python3
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class HpQmiNeighbors(unittest.TestCase):
    def run_sample(self, vidpid='usb/03f09d1d', pci='123', earfcn='1300',
                   neighbors='AT fallback', cached=True):
        qmi = ('{"band":"3","earfcn":"1300","pci":"123","rsrp":"-95.3",'
               '"rsrq":"-10.4","rssi":"-65.8","serving":1},'
               '{"band":"3","earfcn":"1300","pci":"124","rsrp":"-105.2",'
               '"rsrq":"-12.1","rssi":"-85.3","serving":0}')
        with tempfile.TemporaryDirectory() as directory:
            prefix = str(Path(directory) / 'qmi')
            if cached:
                Path(prefix + '.nb').write_text(qmi)
            env = dict(os.environ, _QS_P=prefix, VIDPID=vidpid, PCI=pci,
                       PROFILE_MBIM_NAS='1' if vidpid == 'usb/03f09d1d' else '',
                       EARFCN=earfcn, NEIGHBORS=neighbors)
            result = shell(function('_qmi_neighbors', '5gmodem.sh') +
                           '\n_qmi_neighbors\nprintf "%s" "$NEIGHBORS"', env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, '')
            return result.stdout, qmi

    def test_hp_serving_without_measurements_and_duplicate_pci_on_a_different_frequency(self):
        report = """Intrafrequency LTE Info
    EUTRA Absolute RF Channel Number: '1300'
    Serving Cell ID: '12'
Interfrequency LTE Info
    Frequency [0]
        EUTRA Absolute RF Channel Number: '3150'
        Cell [0]
            Physical Cell ID: '12'
            RSRP: '-89'
"""
        helpers = '\n'.join(function(name, '5gmodem.sh') for name in
                            ('_profile_lte_serving', 'earfcn2band', 'band4g'))
        result = shell(helpers + '''
MODE=LTE
NEIGHBORS=$(printf '%s' "$REPORT" | busybox awk -f "$RES/qmi-lte-cells.awk" "$RES/lte-earfcn.tsv" -)
_profile_lte_serving
printf '%s %s %s\n' "$EARFCN" "$PCI" "$MODE"
printf '[%s]' "$NEIGHBORS"
''', dict(os.environ, REPORT=report, RES=str(SHARE)))
        self.assertEqual(result.returncode, 0, result.stderr)
        first, raw = result.stdout.split('\n', 1)
        self.assertTrue(first.startswith('1300 12 LTE | B3'), first)
        import json
        serving, neighbor = json.loads(raw)
        self.assertEqual((serving['rsrp'], neighbor['rsrp'], neighbor['band']), ('', '-89', '7'))

    def test_hp_gets_real_neighbor_rssi(self):
        result, qmi = self.run_sample()
        self.assertEqual(result, qmi)

    def test_cell_change_keeps_current_at_neighbors(self):
        for changes in ({'pci': '125'}, {'earfcn': '1400'}, {'pci': ''}):
            with self.subTest(changes=changes):
                result, _ = self.run_sample(**changes)
                self.assertEqual(result, 'AT fallback')

    def test_missing_qmi_keeps_at_fallback(self):
        result, _ = self.run_sample(cached=False)
        self.assertEqual(result, 'AT fallback')

    def test_other_profiles_keep_their_neighbors(self):
        result, _ = self.run_sample(vidpid='usb/00000000')
        self.assertEqual(result, 'AT fallback')

    def test_generic_empty_neighbors_still_use_qmi(self):
        result, qmi = self.run_sample(vidpid='usb/00000000', neighbors='')
        self.assertEqual(result, qmi)


class MbimFallback(unittest.TestCase):
    def test_primary_before_supplement(self):
        text = (SHARE / '5gmodem.sh').read_text()
        self.assertLess(text.index('\nIFPROTO='), text.index('\n_mbim_supplement\n'))

    def test_shared_parser_busybox(self):
        import json
        import subprocess
        sample = ('LTE Serving cell:\n\tCell id: 1234\n\tEARFCN: 1900\n\tPhysical cell id: 0\n'
                  '\tTAC: 10\n\tRSRP: -83 dBm\nNeighboring LTE cells: 1\n'
                  '\tNeighboring cell [1]:\n\t\tCell id: unknown\n\t\tEARFCN: 3400\n'
                  '\t\tPhysical cell id: 0\n\t\tRSRP: -89 dBm\n')
        rows = subprocess.check_output(['busybox', 'awk', '-f', SHARE / 'qmi-lte-cells.awk',
                                        SHARE / 'lte-earfcn.tsv', '-'], text=True, input=sample)
        serving, neighbor = json.loads('[' + rows + ']')
        self.assertEqual((serving['id'], serving['pci'], serving['tac']), (1234, '0', 10))
        self.assertEqual((neighbor['band'], neighbor['rsrp'], neighbor['serving']), ('7', '-89', 0))


if __name__ == '__main__':
    unittest.main()
