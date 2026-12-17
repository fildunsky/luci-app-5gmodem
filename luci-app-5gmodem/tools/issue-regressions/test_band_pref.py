#!/usr/bin/env python3
"""Offline Foxconn band and network mode regressions for issues #67, #105 and #122."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PROFILES = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem/modemband'
PROFILE = (PROFILES / '_qualcomm_sdx55_common').read_text().replace(
    '. "$RES/_foxconn_band_pref"', (PROFILES / '_foxconn_band_pref').read_text())
EN = '1,2,3,5,7,8,12,20,25,28,38,40,41,66,77,78,79'
OFF = '48,71'


class BandPrefTests(unittest.TestCase):
    def run_profile(self, reply):
        with tempfile.TemporaryDirectory() as tmp:
            script = PROFILE.replace('/tmp/5gmodem/', tmp + '/') + '''
_DEVICE=/dev/fake
sms_tool() { printf '%s' "$REPLY"; }
printf 'enabled=%s\\n' "$(getbands5gnsa)"
printf 'supported=%s\\n' "$(getsupportedbands5gnsa)"
'''
            p = subprocess.run(['busybox', 'ash', '-c', script],
                env={**os.environ, 'REPLY': reply}, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            return dict(line.split('=', 1) for line in p.stdout.splitlines())

    def test_reply_layouts(self):
        lines = ['AT^BAND_PREF?', 'LTE,Enable Bands :1,3,7',
                 'NR5G,Enable Bands :' + EN, 'NR5G,Disable Bands:' + OFF, 'OK']
        cases = {
            'reported': '\r\n'.join(lines),
            'wrapped': '\r\n'.join(lines).replace('Bands :' + EN, 'Bands :1,\r\n' + EN[2:]),
            'cr_only': '\r'.join(lines),
            'prefixed': '\n'.join('^BAND_PREF: ' + line if ',Enable' in line or ',Disable' in line else line for line in lines),
            'joined_sections': '\n'.join([lines[0], ' '.join(lines[1:4]), lines[4]]),
        }
        enabled = EN.replace(',', ' ')
        supported = ' '.join(str(n) for n in sorted(map(int, (EN + ',' + OFF).split(','))))
        for name, reply in cases.items():
            with self.subTest(name=name):
                d = self.run_profile(reply)
                self.assertEqual(d['enabled'], enabled)
                self.assertEqual(d['supported'], supported)

    def run_foxconn(self, vidpid, mode, reply, reject=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / '_qualcomm_sdx55_common').write_text(PROFILE.replace('/tmp/5gmodem/', tmp + '/'))
            (path / 'alias').write_text((PROFILES / vidpid).read_text().replace(
                '. /usr/share/5gmodem/iscompal.sh', 'is_compal() { return 1; }'))
            script = r'''
            . "$RES/alias"
            _DEVICE=/dev/fake
            logger() { :; }
            sms_tool() {
                case "$4" in
                    'AT^SLMODE?') printf 'AT^SLMODE?\r\n%s\r\nOK\r\n' "$MODE" ;;
                    'AT^BAND_PREF?') echo read >> "$RES/reads"; printf '%s' "$REPLY" ;;
                    *) echo "$4" >> "$RES/writes"; echo "$WRITE_REPLY" ;;
                esac
            }
            (
                bands_read_snapshot
                printf 'mode=%s\n' "$(getmode)"
                printf 'nsa=%s\n' "$(getbands5gnsa)"
                printf 'supported_nsa=%s\n' "$(getsupportedbands5gnsa)"
                printf 'sa=%s\n' "$(getbands5gsa)"
                printf 'supported_sa=%s\n' "$(getsupportedbands5gsa)"
                printf 'split=%s\n' "$(bands_split_nr && echo yes || echo no)"
                printf 'reads=%s\n' "$(wc -l < "$RES/reads")"
            )
            setbands5gnsa 78 >/dev/null
            printf 'set_nsa=%s\n' "$?"
            setbands5gsa default >/dev/null
            printf 'reset_sa=%s\n' "$?"
            '''
            result = subprocess.run(['busybox', 'ash', '-c', script], text=True, capture_output=True,
                env={**os.environ, 'RES': tmp, 'MODE': mode, 'REPLY': reply,
                     'WRITE_REPLY': 'ERROR' if reject else 'OK'})
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            writes = path / 'writes'
            return (dict(line.split('=', 1) for line in result.stdout.splitlines()),
                    writes.read_text().splitlines() if writes.exists() else [])

    def test_t99w368_reported_lite_reply(self):
        nr = '1,2,3,5,7,8,12,13,14,18,20,25,26,28,30,38,40,41,48,53,66,70,71,75,76,77,78,79'
        reply = '\r\n'.join(['AT^BAND_PREF?', 'WCDMA,Enable Bands :1,2,4,5,8,',
            'LTE,Enable Bands :1,3,40,', f'NR5G_NSA,Enable Bands :{nr},',
            'NR5G_NSA,Disable Bands:', f'NR5G_SA,Enable Bands :{nr},',
            'NR5G_SA,Disable Bands:', 'OK'])
        data, _ = self.run_foxconn('05c69025', '+SLMODE:1,0', reply)
        expected = nr.replace(',', ' ')
        self.assertEqual(data, dict(mode='0', nsa=expected, supported_nsa=expected,
            sa=expected, supported_sa=expected, split='yes', reads='1', set_nsa='0', reset_sa='0'))

    def test_split_masks_stay_independent_and_rejected_writes_fail(self):
        reply = '\n'.join(['NR5G_NSA,Enable Bands :40,78,', 'NR5G_NSA,Disable Bands:41,',
            'NR5G_SA,Enable Bands :41,', 'NR5G_SA,Disable Bands:78,79,', 'OK'])
        data, writes = self.run_foxconn('05c69025', '+SLMODE:1,7', reply, reject=True)
        self.assertEqual(data, dict(mode='7', nsa='40 78', supported_nsa='40 41 78',
            sa='41', supported_sa='41 78 79', split='yes', reads='1', set_nsa='1', reset_sa='1'))
        self.assertEqual(writes, ['AT^BAND_PREF=NR5G_NSA,2,78', 'AT^BAND_PREF=NR5G_SA,2,41,78,79'])

    def test_default_is_scoped_to_one_radio_technology(self):
        for profile, prefix, nr in [('1e2d00b7', '^', 'NR5G'), ('0489e0f0', '+', 'NR5G_NSA')]:
            reply = '\r\n'.join(['WCDMA,Enable Bands:8, WCDMA,Disable Bands:1,',
                                 'LTE,Enable Bands:3, LTE,Disable Bands:1,7,',
                                 f'{nr},Enable Bands:78,', f'{nr},Disable Bands:40,',
                                 'OK'])
            script = r"""
            . "$RES/$PROFILE"
            _DEVICE=/dev/null
            exec 3>&2
            sms_tool() {
                case "$4" in
                    *BAND_PREF\?)
                        if [ -f "$STATE" ]; then
                            echo "$REPLY" | sed 's/Enable Bands:3, LTE,Disable Bands:1,7,/Enable Bands:1,3,7, LTE,Disable Bands:/'
                        else printf '%s\n' "$REPLY"; fi ;;
                    *BAND_PREF=LTE,*) touch "$STATE"; echo "$4" >&3; echo OK ;;
                    *) echo "$4" >&3; echo OK ;;
                esac
            }
            setbands default && setbands3g default && setbands5gnsa default
            """
            for complete in (True, False):
                tmp = tempfile.TemporaryDirectory()
                self.addCleanup(tmp.cleanup)
                p = subprocess.run(['busybox', 'ash', '-c', script], text=True, capture_output=True,
                                   env=dict(PATH='/usr/bin:/bin', RES=str(PROFILES), PROFILE=profile,
                                            STATE=tmp.name + '/written', REPLY=reply if complete else reply.split('LTE,Disable')[0]))
                if complete:
                    self.assertEqual(p.returncode, 0)
                    self.assertEqual(p.stderr.splitlines(),
                                     [f'AT{prefix}BAND_PREF=LTE,2,1,3,7',
                                      f'AT{prefix}BAND_PREF=WCDMA,2,1,8',
                                      f'AT{prefix}BAND_PREF={nr},2,40,78'])
                else:
                    self.assertNotEqual(p.returncode, 0)
                    self.assertFalse(p.stderr)

    def test_mv32_uses_reported_lte_bands_and_resets_sa_only(self):
        reply = '\r\n'.join(['LTE,Enable Bands:3', 'LTE,Disable Bands:53,70',
                             'NR5G_SA,Enable Bands:78', 'NR5G_SA,Disable Bands:40',
                             'NR5G_NSA,Enable Bands:1', 'NR5G_NSA,Disable Bands:3', 'OK'])
        script = r"""
        . "$RES/0489e0f0"
        _DEVICE=/dev/null
        exec 3>&2
        sms_tool() {
            case "$4" in
                *BAND_PREF\?) printf '%s\n' "$REPLY" ;;
                *) echo "$4" >&3; echo OK ;;
            esac
        }
        bands_read_snapshot
        getsupportedbands
        setbands5gsa default
        """
        p = subprocess.run(['busybox', 'ash', '-ec', script], text=True, capture_output=True,
                           env=dict(PATH='/usr/bin:/bin', RES=str(PROFILES), REPLY=reply))
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.splitlines(), ['3 53 70'])
        self.assertEqual(p.stderr.splitlines(), ['AT+BAND_PREF=NR5G_SA,2,40,78'])

    def test_t99w175_retains_combined_nr_mask(self):
        nr = '1,2,3,5,7,8,12,20,25,28,38,41,66,71,77,78,79'
        reply = f'NR5G,Enable Bands :{nr},\r\nNR5G,Disable Bands:\r\nOK\r\n'
        data, writes = self.run_foxconn('1e2d00b7', '^SLMODE:1,0', reply)
        expected = nr.replace(',', ' ')
        self.assertEqual(data, dict(mode='0', nsa=expected, supported_nsa=expected,
            sa='Unsupported', supported_sa='Unsupported', split='no', reads='1', set_nsa='0', reset_sa='1'))
        self.assertEqual(writes, ['AT^BAND_PREF=NR5G,2,78'])


if __name__ == '__main__':
    unittest.main()
