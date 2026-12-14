"""Exercise shared band writers with synthetic AT transcripts under BusyBox."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'
SOURCE = (ROOT / 'bands.sh').read_text()
MASKS = SOURCE[SOURCE.index('hextobands() {'):SOURCE.index('_bandtxt_set() {')]


def invoke(profile, action, reply='', model='SIM7600E', cap=''):
    script = MASKS + """
. "$RES/$PROFILE"
_DEVICE=/dev/null
_PORT_OK=1
exec 3>&2
awk() { busybox awk "$@"; }
sms_tool() {
    case "$4" in
        AT+CGMM) echo CGMM >&3; echo "$MODEL" ;;
        AT#BND=\\?) echo "$CAP" ;;
        AT#BND\\?|at#bnd\\?) echo "$REPLY" ;;
        AT+CNBP\\?|at^syscfgex\\?) echo read >&3; echo "$REPLY" ;;
        *) echo "$4" >&3; echo OK ;;
    esac
}
if command -v bands_read_snapshot >/dev/null; then bands_read_snapshot; fi
""" + action
    return subprocess.run(['busybox', 'ash', '-c', script], text=True, capture_output=True,
                          timeout=5, env=dict(PATH='/usr/bin:/bin', RES=str(ROOT / 'modemband'),
                                              PROFILE=profile, MODEL=model, REPLY=reply, CAP=cap))


class BandPreservation(unittest.TestCase):
    def test_hotplug_new_simcom_family_on_same_port(self):
        p = invoke('1e0e9001', """
getsupportedbands5gnsa
getinfo
MODEL=SIM8200EA-M2
bands_read_snapshot
getinfo
getsupportedbands3g
setbands '3 7'
""")
        self.assertEqual(p.stdout.splitlines(), ['Unsupported', 'SIMCOM SIM7600E',
                                                'SIMCOM SIM8200EA-M2', 'Unsupported', 'OK'])
        self.assertEqual(p.stderr.splitlines(), ['CGMM', 'CGMM', 'AT+CSYSSEL="lte_band",3:7'])

    def test_unidentified_simcom_does_not_assume_5g(self):
        p = invoke('1e0e9001', "getsupportedbands5gsa; setbands '1 3'", model='ERROR')
        self.assertEqual(p.stdout.strip(), 'Unsupported')
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(p.stderr.strip(), 'CGMM')

    def test_simcom_short_and_wide_masks(self):
        for model in ('SIM7100E', 'SIM7600E', 'SIM7906', 'SIM7912G-M2'):
            with self.subTest(model=model):
                wide = model.startswith('SIM79')
                lte_mask = sum(1 << (band - 1) for band in (1, 3, 7))
                lte = ('4' + '0' * 46 + '2' if wide else '') + f'{lte_mask:016X}'
                mode = f'{0x0002_0000_0040_0180:016X}'
                answer = f'+CNBP: 0x0x{mode},0x{lte},0x3F'
                p = invoke('1e0e9001', 'setbands 3', answer, model)
                self.assertEqual(p.stderr.splitlines(), ['CGMM', 'read',
                                 f'AT+CNBP=0x{mode},0x{4:0{len(lte)}x}'])
                p = invoke('1e0e9001', 'setbands3g 8', answer, model)
                self.assertEqual(p.stderr.splitlines(), ['CGMM', 'read',
                                 f'AT+CNBP=0x0002000000000180,0x{lte}'])

    def test_simcom_preserves_other_rat_masks_on_2g_write(self):
        p = invoke('1e0e9001', 'setbands2g 1800', '+CNBP: 0x0002000000400380,0x0080')
        self.assertEqual(p.stderr.splitlines(), ['CGMM', 'read', 'AT+CNBP=0x0002000000400080,0x0080'])

    def test_no_simcom_write_on_failed_or_partial_read(self):
        for answer in ('ERROR', '+CNBP: 0x1', '+CNBP: 0x1,0x', '+CNBP: ?,0x01'):
            for verb in ('setbands 3', 'setbands2g 900', 'setbands3g 1'):
                with self.subTest(answer=answer, verb=verb):
                    p = invoke('1e0e9001', verb, answer)
                    self.assertNotEqual(p.returncode, 0)
                    self.assertEqual(p.stderr.splitlines(), ['CGMM', 'read'])

    def test_huawei_keeps_roaming_service_and_other_mask(self):
        answer = '^SYSCFGEX: "0302",2000004400000,1,2,85,,'
        for profile in ('12d11506', '12d1155e', '12d11566'):
            p = invoke(profile, 'setbands 3', answer)
            self.assertEqual(p.stderr.splitlines(), ['read', 'at^syscfgex="0302",2000004400000,1,2,4,,'])
        p = invoke('12d11506', 'setmode 4', answer)
        self.assertEqual(p.stderr.splitlines(), ['read', 'at^syscfgex="03",2000004400000,1,2,85,,'])

    def test_meig_requires_and_retains_second_lte_mask(self):
        answer = '^SYSCFGEX: "00",2000004400000,3,2,85'
        p = invoke('2dee4d57', 'setbands 1', answer + ',2,,,0')
        self.assertEqual(p.stderr.splitlines(), ['read', 'at^syscfgex="00",2000004400000,3,2,1,2,,'])
        p = invoke('2dee4d57', 'setbands 1', answer)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(p.stderr.strip(), 'read')

    def test_no_syscfgex_write_on_failed_read(self):
        for profile, action in [('12d11506', 'setmode 2'), ('12d1155e', 'setbands 3'),
                                ('2dee4d57', 'setbands 1')]:
            p = invoke(profile, action, 'ERROR')
            self.assertNotEqual(p.returncode, 0)
            self.assertEqual(p.stderr.strip(), 'read')

    def test_telit_ext_requires_an_extension_field(self):
        p = invoke('1bc71040', 'setbands 66', '#BND: 0,11,45')
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(p.stderr)
        p = invoke('1bc71040', 'setbands 66', '#BND: 0,11,45,42')
        self.assertEqual(p.stderr.strip(), 'at#bnd=0,11,0,2')

    def test_telit_sa_update_respects_mmwave_and_nsa_masks(self):
        for model, tail, expected in [('FN980', '3,1,2,4', '3,0,2000,4'),
                                      ('FN990', '1,2', '0,2000')]:
            prefix = '0,21,45,42,11,1,'
            p = invoke('1bc71070', 'setbands5gsa 78', '#BND: ' + prefix + tail, model)
            self.assertEqual(p.returncode, 0)
            self.assertEqual(p.stderr.splitlines()[-1], 'AT#BND=' + prefix + expected)

    def test_telit_no_write_if_capabilities_missing_or_layout_changed(self):
        now = '#BND: 0,21,45,42,11,1,1,2'
        cap = '#BND: (0),(0-21),(45),(42),(11),(1),(3),(1),(2),(4)'
        for op, answer in [('setbands5gsa default', 'ERROR'), ('setbands5gnsa default', ''),
                           ('setbands5gsa 78', cap)]:
            p = invoke('1bc71070', op, now, 'FN980', answer)
            self.assertNotEqual(p.returncode, 0)
            self.assertNotIn('AT#BND=', p.stderr)
