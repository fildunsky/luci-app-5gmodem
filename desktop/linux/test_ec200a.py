"""Synthetic EC200A serial replies for the shared OpenWrt and Linux profiles."""
import subprocess
import unittest

from profile_catalog import RES, shell_functions
from profile_runtime import run_profile

KEY = 'usb/2c7c6005'
SERVING = 'AT+QENG="servingcell"'
NEIGHBORS = 'AT+QENG="neighbourcell"'


class EC200A(unittest.TestCase):
    def test_idle_qcell_only_when_serving_matches_and_neighbors_missing(self):
        eng = '+QENG: "servingcell","NOCONN","LTE","FDD",001,01,A,12,1300,3,4,4,1,-80,-10,-66,18'
        own = '+QCELL: "servingcell","LTE",001,01,0001,a,12,60'
        other = '+QCELL: "neighbourcell inter","LTE",001,01,0001,b,0,45'
        replies = {SERVING: eng, 'AT+QCELL?': own}
        trace = {}
        self.assertNotIn('neighbors', run_profile(KEY, replies.get, trace=trace))
        self.assertIn('AT+QCELL?', trace['commands'])
        replies['AT+QCELL?'] = '\r\n'.join([own, other, other, other.replace(',0,45', ',65535,45')])
        row = run_profile(KEY, replies.get)
        self.assertEqual(row['neighbors'], [dict(pci='0', rxlev=45, serving=False)])
        self.assertEqual(row['rssi'], '-66')
        replies['AT+QCELL?'] = own.replace(',a,', ',c,') + '\n' + other
        self.assertNotIn('neighbors', run_profile(KEY, replies.get))
        replies[SERVING] = eng.replace('NOCONN', 'CONNECT')
        run_profile(KEY, replies.get, trace=trace)
        self.assertNotIn('AT+QCELL?', trace['commands'])

    def test_independent_queries_and_neighbors(self):
        replies = {
            SERVING: '+QENG: "servingcell","NOCONN","LTE","FDD",001,01,1,0,1300,3,5,5,0001,-94,-9,-64,21',
            NEIGHBORS: ('+QENG: "neighbourcell intra","LTE",1300,0,-9,-94,-64,21\r\n'
                        '+QENG: "neighbourcell inter","LTE",6300,23,-91,-12,-,8\r\n'
                        '+QENG: "neighbourcell inter","LTE",6300,23,-91,-12,-,8\r\n'
                        '+QENG: "neighbourcell inter","LTE",6300,65535,-140,-20,-,-'),
            'at+qrsrp': '+QRSRP: -91,-97,-32768,-32768,LTE',
        }
        trace = {}
        row = run_profile(KEY, replies.get, trace=trace)
        self.assertFalse(trace['blocked'])
        self.assertNotIn('AT+QCELL?', trace['commands'])
        self.assertFalse(any(';' in c for c in trace['commands']))
        self.assertEqual((row['pci'], row['earfcn'], row['bandwidth']), ('0', '1300', '20 MHz'))
        self.assertIn('B3', row['pband'])
        self.assertEqual(row['antports'], '0:-91: 1:-97:')
        self.assertEqual(len(row['neighbors']), 2)
        self.assertTrue(row['neighbors'][0]['serving'])
        self.assertEqual(row['neighbors'][1], dict(band='20', earfcn='6300', pci='23',
                                                   rsrp='-91', rsrq='-12', rssi='', serving=False))

    def test_el_echoed_commands_and_empty_optional_replies(self):
        replies = {
            SERVING: '+QENG: "servingcell","NOCONN","LTE","FDD",001,01,1,123,1300,3,4,4,1,-78,-10,-67,17,40',
            'AT+QNWINFO': '+QNWINFO: "FDD LTE","00101","LTE BAND 3",1300',
            'AT+QCSQ': '+QCSQ: "LTE",50,-78,170,-10',
            'at+qcfg="band"': '+QCFG: "band",0xd0,0x1a0080800d5',
            'at+qnwlock="common/4g"': '+QNWLOCK: "common/4g",0,0,0',
        }
        def query(cmd):
            return cmd + '\r\n' + replies.get(cmd, '')
        row = run_profile(KEY, query, context={'CSQ': 31})
        self.assertEqual([row[k] for k in ('bandwidth', 'rsrp', 'rsrq', 'rssi', 'sinr')],
                         ['15 MHz', '-78', '-10', '-67', '17'])
        self.assertIn('B3', row['pband'])
        for key in ('neighbors', 'antports', 's1band'):
            self.assertNotIn(key, row)
        bands = run_profile(KEY, query, bands=True, model='EC200A', revision='EC200AELLAR01A01')
        self.assertEqual(bands['enabled3g'], '1 5 8')
        self.assertEqual(bands['enabled'].strip(), '1 3 5 7 8 20 28 38 40 41')
        self.assertEqual(run_profile(KEY, query, bands=True, cell='get')['celllock'], 'off')

    def test_no_serving_reply(self):
        replies = {'AT+QNWINFO': '+QNWINFO: "FDD LTE","00101","LTE BAND 3",1300',
                   'AT+QCSQ': '+QCSQ: "LTE",-67,-94,124,-12'}
        row = run_profile(KEY, replies.get, context={'CSQ': 31})
        self.assertEqual((row['earfcn'], row['rssi'], row['rsrp'], row['rsrq']), ('1300', '-67', '-94', '-12'))
        self.assertIn('B3', row['mode'])
        for key in ('pci', 'antports', 'sinr', 's1band'):
            self.assertNotIn(key, row)
        for csq, rssi in [(28, '-57'), (31, '-51'), (99, None)]:
            row = run_profile(KEY, lambda _: 'ERROR', context={'CSQ': csq})
            self.assertEqual(row.get('rssi'), rssi)
            self.assertNotIn('pband', row)

    def test_variant_by_revision(self):
        for suffix, gsm in [('EL', False), ('EU', True), ('CN', True), ('', False)]:
            row = run_profile(KEY, lambda c: '+QCFG: "band",0xd3,0x4' if 'band' in c else None,
                              model='Quectel EC200A', revision='EC200A' + suffix + 'LAR01A01', bands=True)
            self.assertEqual(row.get('enabled3g'), '1 5 8' if suffix else None)
            self.assertEqual(row.get('enabled2g'), '900 1800' if gsm else None)
            self.assertEqual(row['enabled'].strip(), '3')

    def test_live_lock_uses_one_matching_reply(self):
        for state, expected in [('0,0,0', 'off'), ('1,1300,0', 'cell 1300 0'),
                                ('1', None), ('1,1300', None), ('1,1300,999', None)]:
            calls = []
            def query(cmd):
                calls.append(cmd)
                if len(calls) == 1:
                    return '+QNWLOCK: "common/5g",0\r\n+QNWLOCK: "common/4g",' + state
                return 'ERROR'
            row = run_profile(KEY, query, bands=True, cell='get')
            self.assertEqual(row.get('celllock'), expected)
            self.assertEqual(calls, ['at+qnwlock="common/4g"'])

    def test_cell_lock_requires_readback(self):
        for applied in (False, True):
            calls = []
            def query(cmd):
                calls.append(cmd)
                if cmd == 'at+qnwlock="common/4g"':
                    active = applied and 'at+qnwlock="common/4g",1,1300,12' in calls
                    return '+QNWLOCK: "common/4g",' + ('1,1300,12' if active else '0')
                return 'OK'
            row = run_profile(KEY, query, bands=True, cell='cell 1300 12', expected='off')
            self.assertEqual(row.get('celllock'), 'cell 1300 12' if applied else None)

    def test_band_writes(self):
        helper = next(shell_functions((RES / 'bands.sh').read_text(), ('bandstohex',)))
        def write(profile, action, mask='0xd3'):
            script = helper + r"""
RES=$1
. "$RES/$2"
_DEVICE=/dev/null
sms_tool() {
    case "$4" in
        'at+qcfg="band"') echo "+QCFG: \"band\",$MASK,0x4" ;;
        *) echo "$4" ;;
    esac
}
""" + action
            return subprocess.run(['busybox', 'ash', '-c', script, 'test', str(RES / 'modemband'), profile],
                                  env={'MASK': mask}, text=True, capture_output=True, timeout=4).stdout.strip()
        eu = '2c7c6005EC200A-EU'
        el = '2c7c6005EC200A-EL'
        self.assertEqual(write(eu, 'setbands3g 1'), 'at+qcfg="band",13,0')
        self.assertEqual(write(eu, 'setbands2g 900'), 'at+qcfg="band",d1,0')
        self.assertIn('ERROR', write(el, 'setbands3g 1', 'invalid'))
        self.assertEqual(write(el, 'setbands 3'), 'at+qcfg="band",0,4')
        self.assertEqual(write(el, 'setbands 20'), 'at+qcfg="band",0,80000')
        self.assertEqual(write(el, 'setmode 1'), 'Unsupported')
        self.assertEqual(write(el, 'setmode 2'), 'at+qcfg="nwscanmode",2')
        self.assertEqual(write('2c7c0125', 'setbands 3'), 'at+qcfg="band",0,4,0,1')
