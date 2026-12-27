"""LTE distance uses only the serving cell and the units of its transport."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class TimingAdvance(unittest.TestCase):
    def parse(self, sample, program='qmi-lte-cells.awk', **args):
        values = []
        for awk in (['busybox', 'awk'], ['awk']):
            command = awk + [arg for key, v in args.items() for arg in ('-v', f'{key}={v}')]
            command += ['-f', SHARE/program, '-']
            values.append(subprocess.check_output(command, input=sample, text=True).strip())
        self.assertEqual(*values)
        return values[0]

    def test_mbim_only_serving_lte_index(self):
        sample = ('GSM serving cell:\n Timing advance: 7 bit periods\n'
                  'LTE Serving cell:\n Cell id: 257\n EARFCN: 1300\n Physical cell id: 0\n'
                  ' Timing advance: {}\nNeighboring LTE cells: 1\n Cell id: 258\n'
                  ' EARFCN: 1300\n Physical cell id: 12\n Timing advance: 15\n'
                  'Serving NR cells: 1\n Timing advance: 50\n')
        for ta in ('9', '0', '256', 'unknown', '-1', '4294967295', '12 us', '1.2'):
            serving, other = json.loads('[' + self.parse(sample.format(ta)) + ']')
            self.assertNotIn('bs_distance', other)
            self.assertEqual(serving.get('bs_distance'), 703 if ta == '9' else None)

    def test_qmi_microseconds(self):
        sample = ("Intrafrequency LTE Info\n EUTRA Absolute RF Channel Number: '1300' (B3)\n"
                  " Serving Cell ID: '0'\nLTE Timing Advance: ")
        self.assertEqual(self.parse(sample + "'15' us", distance_only=1), '1300|0|2250')
        for value in ("'0' us", "'999' us", "'unavailable'", "'4294967295' us", "'4' ms", "'1.5' us"):
            self.assertEqual(self.parse(sample + value, distance_only=1), '1300|0|')

    def test_qmi_cache_bound_to_anchor(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'radio'
            Path(str(path)+'.dist').write_text('10|257|1300|0|2250\n')
            def read(**changes):
                env = dict(os.environ, _QS_P=str(path), MODE='LTE', TAC_DEC='10',
                           CID_DEC='257', EARFCN='1300', PCI='0')
                env.update(changes)
                return shell(function('_qmi_distance', '5gmodem.sh') +
                             '\n_qmi_distance\nprintf "%s" "$BS_DIST"', env).stdout
            self.assertEqual(read(), '2250')
            self.assertEqual(read(BS_DIST='703'), '703')
            for mismatch in (dict(TAC_DEC='11'), dict(CID_DEC='258'), dict(PCI='1'),
                             dict(EARFCN='1301'), dict(MODE='5G SA'), dict(MODE='UMTS')):
                self.assertEqual(read(**mismatch), '')

    def test_mtk_fallback_preserves_signal_but_marks_stale_data(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'mtkcell_test'
            path.write_text('+ECSQ: 1\n+ECELL: 1\n')
            env = dict(os.environ, CACHE_DIR=temp)
            source = function('mtk_cell', 'hilink.sh') + """
_tk() { echo test; }
mtk_at() { echo ERROR; }
mtk_cell dummy
"""
            fresh = shell(source, env)
            self.assertEqual(fresh.returncode, 0)
            os.utime(path, (path.stat().st_mtime - 60,) * 2)
            stale = shell(source, env)
            self.assertEqual(stale.returncode, 1)
            self.assertEqual(stale.stdout, fresh.stdout)

    def test_at_layouts(self):
        xmm = '+XMCI: 4,001,01,"0x0001","0x00000101","0x0000","0x00000514","0x00004D26","0xFFFFFFFF",81,19,50,"0x0000000A","0x00000000"'
        mtk = '+ECELL: 1,7,"00000101","000A",001,01,0,40,20,-360,-40,9,12,,0,1300'
        def read(text, **opts):
            return self.parse(text, 'lte-ta.awk', pci=0, ch=1300, **opts)
        self.assertEqual(read(xmm), '781')
        self.assertEqual(read(mtk), '703')
        self.assertEqual(read(mtk.rsplit(',', 2)[0], short_ecell=1, cid_now=257), '703')
        self.assertEqual(read(mtk.rsplit(',', 2)[0], short_ecell=1, cid_now=258), '')
        for bad in (xmm.replace('4,001','5,001'), xmm.replace('0000000A','FFFFFFFF'),
                    xmm.replace('0514','0515'), mtk.replace('1,7','1,11'),
                    mtk.replace('1,7','2,7'), mtk.replace(',9,',',,'),
                    mtk.replace('1300','1301'), mtk.replace('00000101','0FFFFFFF')):
            self.assertEqual(read(bad), '')
