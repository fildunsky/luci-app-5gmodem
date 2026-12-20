"""Cross-check the shared SIM catalog, Linux reader and native LCD renderer."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest

from radio_common import RES, sim_brand

HERE = Path(__file__).resolve().parent
TOOLS = RES.parents[3] / 'tools'


class OperatorBrands(unittest.TestCase):
    def test_shared_sim_evidence(self):
        for prefix, spn, gid, apn, expected in [
            ('310260', 'Mint Mobile', '', 'wholesale', 'Mint Mobile'),
            ('310260', 'T-Mobile', '6d:38', '', 'Metro by T-Mobile'),
            ('310260', 'Visible', '', 'h2g2', 'Visible'),
            ('31026097', '', '', '', 'Google Fi'),
            ('310240', '', '6941', 'wholesale', 'Tello'),
            ('310260', '', '', 'wholesale', None),
            ('311480', '', '', 'vzwinternet', None),
            ('311480', '', '', 'h2g2', None),
            ('302220', '', '', 'SP.KOODO.COM', 'Koodo'),
            ('302720', '', 'D2', '', 'chatr'),
            ('50501', 'Boost Mobile', '', '', 'Boost Mobile'),
            ('50502', 'amaysim', '', '', 'amaysim'),
        ]:
            with self.subTest(prefix=prefix, spn=spn, gid=gid, apn=apn):
                self.assertEqual(sim_brand(prefix, spn=spn, gid=gid, apn=apn)[1], expected)
                if shutil.which('busybox'):
                    output = subprocess.check_output(
                        ['busybox', 'awk', '-f', RES / 'operator-brand.awk', '-', RES / 'operator-brands.list'],
                        input='\t'.join([prefix, spn, gid, apn]) + '\n', text=True)
                    self.assertEqual(output.strip() or None, expected)
        self.assertEqual(sim_brand(None, '302220', gid=[75, 79]), ('302220', 'Koodo'))
        self.assertEqual(sim_brand(None, '25062'), ('25062', 'T-Mobile'))

    @unittest.skipUnless(shutil.which('busybox'), 'OpenWrt shell')
    def test_apn_override_is_regional(self):
        result = subprocess.check_output(['busybox', 'sh', '-c', '''
            RES=$1
            . "$RES/msw/apn.sh"
            apn_lookup T-Mobile 250-62
            apn_lookup T-Mobile 250-20
            apn_lookup T-Mobile 310-260 || echo skip
            apn_lookup "Metro by T-Mobile" 310240 || echo skip
        ''', 'test', RES], text=True)
        self.assertEqual(result.splitlines(), ['tt', 'tt', 'skip', 'skip'])

    @unittest.skipUnless(shutil.which('ucode'), 'Almond LCD runtime')
    def test_lcd(self):
        index = runpy.run_path(str(TOOLS / 'operator_catalog.py'))['catalog']()
        renderer = runpy.run_path(str(HERE / 'almond-integrate.py'))['TILE_RENDERER']
        resolver = renderer[renderer.index('function native_sim_key'):renderer.index('function native_modem_tile')]
        cases = [['T-Mobile', '25020', '25062'], ['T-Mobile', '310260', 'tmobile'],
                 ['Metro by T-Mobile', '310260', 'metro'], ['Vodafone', '40566', 'vi'],
                 ['Virgin Mobile', '302610', 'virginplus'], ['T2', '62160', 't2ng'],
                 ['Telkom', '63907', 'telkomke'], ['O2', '23410', 'o2-de'],
                 ['3', '23420', 'three'], ['Other', '310260', '310260']]
        for row in (RES / 'operator-brands.list').read_text().splitlines():
            if row.startswith('#'):
                continue
            slug, aliases, codes, *_ = row.split('|')
            cases.extend([name, '', slug] for name in aliases.split(','))
            cases.extend(['-', code, slug] for code in codes.split())
        code = ('let native_operator_icons = ' + json.dumps(index) + ';\n' + resolver
                + 'for (let t in ' + json.dumps(cases, ensure_ascii=False) + ') '
                  'if (native_sim_key(t[0], t[1]) != t[2]) print(t);')
        self.assertEqual(subprocess.check_output(['ucode', '-e', code], text=True), '')
