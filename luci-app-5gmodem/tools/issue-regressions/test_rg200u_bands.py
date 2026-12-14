#!/usr/bin/env python3
"""Offline band management checks for Quectel QNWPREFCFG profiles."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROFILES = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem/modemband'
CAPABILITIES = '\r\n'.join([
    'AT+QNWPREFCFG=?',
    '+QNWPREFCFG: "mode_pref",AUTO:WCDMA:LTE:NR5G:NR5G-SA:NR5G-NSA',
    '+QNWPREFCFG: "gw_band",1:8',
    '+QNWPREFCFG: "lte_band",1:3:5:8:34:38:39:40:41',
    '+QNWPREFCFG: "nr5g_band",1:5:8:28:41:77:78:79',
    '+QNWPREFCFG: "all_band_reset"',
    'OK',
])
MODEM = r'''
at_query() {
    local key tail
    [ "$1" = /dev/null ] || return 1
    case "$2" in
        'AT+QNWPREFCFG="ue_capability_band"') printf '%s\n' "$UE" ;;
        'AT+QNWPREFCFG=?') printf '%s\n' "$CAPABILITIES" ;;
        AT+QNWPREFCFG=*)
            tail=${2#AT+QNWPREFCFG=}
            key=${tail%%,*}
            key=${key//\"/}
            case "$tail" in
                *,*)
                    printf '%s\n' "$2" >> "$STATE/writes"
                    [ "$IGNORE_WRITE" = 1 ] || printf '%s\n' "${tail#*,}" > "$STATE/$key"
                    ;;
                *) printf '+QNWPREFCFG: "%s",%s\r\nOK\r\n' "$key" "$(cat "$STATE/$key")" ;;
            esac
            ;;
        *) return 1 ;;
    esac
}
. "$RES/$PROFILE"
_DEVICE=/dev/null
'''


class RG200UBandsTests(unittest.TestCase):
    def run_profile(self, body, bands='0', capabilities=CAPABILITIES, ignore_write=False, profile='2c7c0900RG200U-CN', ue=''):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            for key in ('gw_band', 'lte_band', 'nr5g_band'):
                (state / key).write_text(bands)
            env = dict(os.environ, RES=str(PROFILES), PROFILE=profile, UE=ue, STATE=tmp, CAPABILITIES=capabilities,
                       IGNORE_WRITE='1' if ignore_write else '0')
            result = subprocess.run(['busybox', 'ash', '-ec', MODEM + body],
                                    env=env, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            writes = state / 'writes'
            return result.stdout.splitlines(), writes.read_text().splitlines() if writes.exists() else []

    def test_read_supported_and_automatic_bands_for_each_radio(self):
        output, writes = self.run_profile('''
getinfo
bands3g_style
getsupportedbands3g
getbands3g
getsupportedbands
getbands
getsupportedbands5gnsa
getbands5gnsa
getsupportedbands5gsa
''')
        self.assertEqual(output, [
            'Quectel RG200U-CN', 'mask', '1 8', '1 8',
            '1 3 5 8 34 38 39 40 41', '1 3 5 8 34 38 39 40 41',
            '1 5 8 28 41 77 78 79', '1 5 8 28 41 77 78 79', 'Unsupported',
        ])
        self.assertEqual(writes, [])

    def test_each_rat_has_its_own_write_and_reset(self):
        output, writes = self.run_profile('''
setbands3g '8 1'
setbands '41 3 41'
setbands5gnsa '78 41'
getbands3g
getbands
getbands5gnsa
setbands3g default
setbands default
setbands5gnsa default
''')
        self.assertEqual(output, ['1 8', '3 41', '41 78'])
        self.assertEqual(writes, [
            'AT+QNWPREFCFG="gw_band",1:8',
            'AT+QNWPREFCFG="lte_band",3:41',
            'AT+QNWPREFCFG="nr5g_band",41:78',
            'AT+QNWPREFCFG="gw_band",0',
            'AT+QNWPREFCFG="lte_band",0',
            'AT+QNWPREFCFG="nr5g_band",0',
        ])

    def test_unlisted_bands_are_rejected_before_writing(self):
        output, writes = self.run_profile('''
if setbands '1 2'; then exit 1; fi
if setbands3g '5'; then exit 1; fi
if setbands5gnsa '2'; then exit 1; fi
if setbands '0'; then exit 1; fi
if setbands '1:3'; then exit 1; fi
''')
        self.assertEqual(output, [])
        self.assertEqual(writes, [])

    def test_incomplete_capabilities_do_not_allow_writes(self):
        output, writes = self.run_profile('''
if getsupportedbands; then exit 1; fi
if setbands '3'; then exit 1; fi
''', capabilities=CAPABILITIES.replace('1:3:5:8:34:38:39:40:41', '1:3:513'))
        self.assertEqual(output, [])
        self.assertEqual(writes, [])

    def test_write_with_unchanged_readback_is_rejected(self):
        output, writes = self.run_profile('''
if setbands5gnsa 78; then exit 1; fi
''', bands='41', ignore_write=True)
        self.assertEqual(output, [])
        self.assertEqual(writes, ['AT+QNWPREFCFG="nr5g_band",78'])

    def test_rg500q_can_expand_restricted_list_without_resetting_lte_or_nr(self):
        output, writes = self.run_profile("""
bands3g_style
getsupportedbands3g
getbands3g
setbands3g '19 1 1'
getbands3g
setbands3g default
if setbands3g 7; then exit 1; fi
""", profile='2c7c0800RG500Q-EA', capabilities='OK', bands='1:8')
        self.assertEqual(output, ['mask', '1 2 3 4 5 6 8 19', '1 8', '1 19'])
        self.assertEqual(writes, ['AT+QNWPREFCFG="gw_band",1:19',
                                  'AT+QNWPREFCFG="gw_band",1:2:3:4:5:6:8:19'])

    def test_profile_without_fixed_list_respects_capabilities_and_checks_readback(self):
        output, writes = self.run_profile("""
getsupportedbands3g
if setbands3g 19; then exit 1; fi
if setbands3g 8; then exit 1; fi
""", profile='2c7c0800RM500Q-GL', bands='1', ignore_write=True)
        self.assertEqual(output, ['1 8'])
        self.assertEqual(writes, ['AT+QNWPREFCFG="gw_band",8'])

    def test_sibling_requires_capabilities_and_current_gw_band(self):
        sibling = '2c7c0801'
        for caps, current in [('OK', '1:8'), (CAPABILITIES, ''), (CAPABILITIES, '1:bad')]:
            with self.subTest(current=current):
                output, writes = self.run_profile("""
if getsupportedbands3g; then exit 1; fi
if setbands3g 8; then exit 1; fi
""", profile=sibling, capabilities=caps, bands=current)
                self.assertEqual((output, writes), ([], []))
        output, writes = self.run_profile("""
getsupportedbands3g
setbands3g 8
getbands3g
""", profile=sibling, bands='1')
        self.assertEqual(output, ['1 8', '8'])
        self.assertEqual(writes, ['AT+QNWPREFCFG="gw_band",8'])

    def test_ue_capability_selects_only_wcdma_from_multiple_lists(self):
        output, writes = self.run_profile("""
getsupportedbands3g
setbands3g default
""", profile='2c7c0800RM500Q-GL', bands='1',
            ue='+QNWPREFCFG: "lte_band",3:7\r\n+QNWPREFCFG: "gw_band",1:5:8')
        self.assertEqual(output, ['1 5 8'])
        self.assertEqual(writes, ['AT+QNWPREFCFG="gw_band",1:5:8'])

    def test_rg500q_selection_never_shrinks_the_supported_list(self):
        full = '1 2 3 4 5 6 8 19'
        for ue in ('+QNWPREFCFG: "WCDMA",1', '+QNWPREFCFG: "WCDMA",1:5', ''):
            with self.subTest(ue=ue):
                output, writes = self.run_profile("""
snapshot() {
    bands3g_snapshot || exit 1
    echo "$_B3_SUPPORTED;$_B3_ENABLED"
}
snapshot
setbands3g 1
snapshot
setbands3g '3 8 19'
snapshot
setbands3g default
snapshot
""", profile='2c7c0800RG500Q-EA', ue=ue, bands=full.replace(' ', ':'))
                self.assertEqual(output, [f'{full};{active}' for active in (full, '1', '3 8 19', full)])
                self.assertEqual(writes, ['AT+QNWPREFCFG="gw_band",1',
                                          'AT+QNWPREFCFG="gw_band",3:8:19',
                                          'AT+QNWPREFCFG="gw_band",1:2:3:4:5:6:8:19'])

    def test_rg500q_preserves_advertised_extras_and_requires_readback(self):
        output, writes = self.run_profile("""
bands3g_snapshot
echo "$_B3_ADVERTISED;$_B3_SUPPORTED;$_B3_ENABLED"
if setbands3g 7; then exit 1; fi
if setbands3g 19; then exit 1; fi
setbands3g '1 8'
""", profile='2c7c0800RG500Q-EA', ue='+QNWPREFCFG: "WCDMA",1:9', bands='1:8', ignore_write=True)
        self.assertEqual(output, ['1 9;1 2 3 4 5 6 8 9 19;1 8'])
        self.assertEqual(writes, ['AT+QNWPREFCFG="gw_band",19'])

    def test_unknown_band_or_missing_readback_stays_unavailable(self):
        for profile, current in [('2c7c0800RG500Q-EA', '1:11'), ('2c7c0800RG500Q-EA', ''),
                                 ('2c7c0801', '1:5:8')]:
            output, writes = self.run_profile("""
if bands3g_snapshot; then exit 1; fi
if setbands3g 1; then exit 1; fi
""", profile=profile, bands=current)
            self.assertEqual((output, writes), ([], []))

    def test_no_live_at_does_not_probe_capabilities(self):
        output, writes = self.run_profile("""
_PORT_OK=0
at_query() { echo unexpected >> "$STATE/writes"; }
if getsupportedbands3g; then exit 1; fi
if setbands3g 8; then exit 1; fi
""", profile='2c7c0800RG500Q-EA')
        self.assertEqual((output, writes), ([], []))


if __name__ == '__main__':
    unittest.main()
