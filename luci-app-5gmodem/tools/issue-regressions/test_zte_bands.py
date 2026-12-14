#!/usr/bin/env python3
import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class ZteBandRouting(unittest.TestCase):
    def web_lock(self, action, lte='0x45', umts='0x81', ignore=False):
        # Exercise the actual mask conversion and read-back with a fake WebUI.
        with tempfile.TemporaryDirectory() as directory:
            program = '\n'.join(function(name, 'hilink.sh') for name in
                                ('_hl_hexsplit', '_mask_to_bands', '_bands_to_mask'))
            program += r'''
. "$TEST_SHARE/zte-ext.sh"
sleep() { :; }
_hl_path() { echo 1-2; }
_hl_ctx() { _HC_A=192.0.2.1; }
uci() {
    case "$2" in
        get) cat "$D/$3" 2>/dev/null ;;
        set) printf '%s' "${3#*=}" > "$D/${3%%=*}" ;;
    esac
}
_zte_get_auth() { echo mock; }
_zj() {
    case "$2" in
        lte_band_lock) cat "$D/lte" ;;
        wcdma_band_lock) cat "$D/umts" ;;
    esac
}
_zte_post_auth() {
    printf '%s\n' "$2" >> "$D/posts"
    if [ "$IGNORE" = 0 ]; then
        rest=${2#*&lte_band_lock=}
        printf '%s' "${rest%%&*}" > "$D/lte"
        case "$rest" in *'&wcdma_band_lock='*) printf '%s' "${rest#*&wcdma_band_lock=}" > "$D/umts" ;; esac
    fi
    echo '{"result":"success"}'
}
'''
            root = Path(directory)
            for key, value in (('lte', lte), ('umts', umts), ('posts', '')):
                (root / key).write_text(value)
            result = shell(program + action, dict(os.environ, TEST_SHARE=str(SHARE), D=directory,
                                                  IGNORE=str(int(ignore))))
            self.assertEqual(result.stderr, '')
            return result, (root / 'posts').read_text().splitlines()

    def test_web_locks_keep_the_other_radio_and_restore_the_observed_list(self):
        result, posts = self.web_lock('zte_setbands 3 1-2; zte_setbands_3g 8 1-2; '
                                      'zte_setbands default 1-2; zte_setbands_3g default 1-2')
        self.assertEqual([json.loads(line)['success'] for line in result.stdout.splitlines()], [True] * 4)
        self.assertEqual([post.split('&', 1)[1] for post in posts], [
            'lte_band_lock=0x4&wcdma_band_lock=0x81', 'lte_band_lock=0x4&wcdma_band_lock=0x80',
            'lte_band_lock=0x45&wcdma_band_lock=0x80', 'lte_band_lock=0x45&wcdma_band_lock=0x81'])

    def test_unknown_3g_mask_is_never_fabricated(self):
        result, posts = self.web_lock('zte_setbands 3 1-2', umts='')
        self.assertTrue(json.loads(result.stdout)['success'])
        self.assertEqual(posts, ['goformId=SET_NETWORK_BAND_LOCK&lte_band_lock=0x4'])
        for args in (dict(umts='invalid'), dict(lte=''), dict(lte='0x1')):
            result, posts = self.web_lock('zte_setbands 3 1-2', **args)
            self.assertFalse(json.loads(result.stdout)['success'])
            self.assertEqual(posts, [])

    def test_web_lock_rejects_success_without_a_matching_readback(self):
        result, posts = self.web_lock('zte_setbands 3 1-2', ignore=True)
        self.assertFalse(json.loads(result.stdout)['success'])
        self.assertEqual(len(posts), 1)

    def classify(self, configured='', kind='hilink', vidpid='19d2:1405', detected='zte', at=''):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            probe = folder / 'probe'
            probe.write_text('#!/bin/sh\necho "$*" >> "$TEST_TRACE"\nprintf "%s" "$TEST_DETECTED"\n')
            probe.chmod(0o755)
            source = function('_bands_hilink_api', 'bands.sh').replace(
                '/usr/share/5gmodem/hilink.sh', str(probe))
            prefix = '''
_bs_sec=m_1_2
_bs_am=1-2
_bs_at="$TEST_AT"
uci() {
 case "$*" in
  *hl_api) printf '%s' "$TEST_CONFIGURED" ;;
  *kind) printf '%s' "$TEST_KIND" ;;
  *vidpid) printf '%s' "$TEST_VIDPID" ;;
 esac
}
jsonfilter() { cat; }
'''
            env = dict(os.environ, TEST_TRACE=str(folder / 'trace'), TEST_AT=at,
                       TEST_CONFIGURED=configured, TEST_KIND=kind,
                       TEST_VIDPID=vidpid, TEST_DETECTED=detected)
            lookup = function('usb_web_profile', 'lib.sh').replace('/usr/share/5gmodem', str(SHARE))
            result = shell(prefix + lookup + '\nusb_web_profile "$TEST_VIDPID"\n_bs_web=$USB_WEB_API\n'
                           + source + '\n_bands_hilink_api', env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, '')
            trace = (folder / 'trace').read_text() if (folder / 'trace').exists() else ''
            return result.stdout, trace

    def test_missing_zte_classification_is_detected_read_only(self):
        self.assertEqual(self.classify(), ('zte', 'probe 1-2\n'))

    def test_existing_classification_does_not_probe(self):
        self.assertEqual(self.classify(configured='zte'), ('zte', ''))
        self.assertEqual(self.classify(configured='tenda'), ('tenda', ''))

    def test_other_devices_and_at_ports_do_not_probe(self):
        for changes in ({'kind': 'modem'}, {'vidpid': '0000:0000'}, {'at': '/dev/null'}):
            with self.subTest(changes=changes):
                self.assertEqual(self.classify(**changes), ('', ''))

    def test_non_zte_response_is_not_promoted_to_zte(self):
        self.assertEqual(self.classify(detected='tenda')[0], 'tenda')
        self.assertEqual(self.classify(detected='')[0], '')

    def test_debug_compositions_read_real_supported_and_enabled_bands(self):
        for profile in ('19d21602', '19d21603'):
            with self.subTest(profile=profile):
                source = '''
RES="$TEST_SHARE/modemband"
. "$RES/$TEST_PROFILE"
_DEVICE=/dev/null
awk() { /usr/bin/awk "$@"; }
sms_tool() {
 case "$*" in
  *at+zlteamtband?) echo '+ZLTEAMTBAND:197,0,8,0,160,0,192,0' ;;
  *at+zlteband?) echo '+ZLTEBAND:69,0,0,0,0,0,0,0' ;;
  *) echo unexpected-write >&2; return 1 ;;
 esac
}
getsupportedbands
getbands
'''
                result = shell(source, dict(os.environ, TEST_SHARE=str(SHARE), TEST_PROFILE=profile))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, '')
                self.assertEqual(result.stdout.splitlines(), ['1 3 7 8 20 38 40', '1 3 7'])


if __name__ == '__main__':
    unittest.main()
