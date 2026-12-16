#!/usr/bin/env python3
import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell
from test_hilink_poll_context import one_liner


class ZteAuth(unittest.TestCase):
    def run_action(self, action, replies, password='synthetic password', metrics=False):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'replies').write_text(json.dumps(replies))
            curl = folder / 'curl'
            curl.write_text(r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
root = Path(os.environ['CACHE_DIR'])
args = sys.argv[1:]
log = root / 'requests'
index = len(log.read_text().splitlines()) if log.exists() else 0
request = {'url': args[-1], 'query': parse_qs(urlparse(args[-1]).query),
           'data': parse_qs(args[args.index('-d')+1], keep_blank_values=True) if '-d' in args else {},
           'source': args[args.index('--interface')+1] if '--interface' in args else '',
           'cookie': args[args.index('-b')+1] if '-b' in args else ''}
with log.open('a') as stream: stream.write(json.dumps(request)+'\n')
replies = json.loads((root / 'replies').read_text())
if index >= len(replies): sys.exit(7)
reply = replies[index]
if reply.get('error'): sys.exit(7)
headers = reply.get('headers', [])
if '-c' in args and headers:
 Path(args[args.index('-c')+1]).write_text('synthetic session cookie\n')
if '-i' in args:
 sys.stdout.write('HTTP/1.1 200 OK\r\n'+'\r\n'.join(headers)+'\r\n\r\n')
body = reply.get('body', {})
sys.stdout.write(json.dumps(body) if isinstance(body, dict) else body)
''')
            curl.chmod(0o755)
            query = folder / 'jsonfilter'
            query.write_text('''#!/usr/bin/env python3
import json,sys
try:
 value=json.load(sys.stdin)
 for key in sys.argv[sys.argv.index('-e')+1].removeprefix('@.').split('.'): value=value[key]
 if value is not None: print(str(value).lower() if isinstance(value,bool) else value)
except (ValueError,KeyError,IndexError,TypeError): pass
''')
            query.chmod(0o755)
            prefix = r'''
CFG=5gmodem
UA=5gmodem
uci() { return 1; }
_hl_path() { echo "${1:-1-1}"; }
_hl_src() { echo "source-$2"; }
_zte_pass() { printf '%s' "$TEST_PASSWORD"; }
_zte_getpath() { echo goform/goform_get_cmd_process; }
_zte_setpath() { echo goform/goform_set_cmd_process; }
logger() { :; }
'''
            names = ('_web_rejected', '_zte_b64', '_zte_login_secret', '_zte_login', '_zte_get',
                     '_zte_ad', '_zte_set', '_zte_login_jar', '_zte_post_auth')
            guard = (SHARE / 'hilink.sh').read_text().split('\n_web_login_once() (', 1)[1].split('\n)', 1)[0]
            source = prefix + '\n_web_login_once() (' + guard + '\n)\n' + '\n'.join([one_liner('_sk'), one_liner('_zj')] +
                                       [function(name, 'hilink.sh') for name in names])
            if metrics:
                source += r'''
_hl_ctx() { _HC_A=192.0.2.1; return 0; }
_vidpid_for() { echo 19d2:1405; }
olax_mt60_usb() { return 1; }
sig_percent() { echo 70; }
jsafe() { printf '%s' "$1"; }
_human() { printf '%s bytes' "$1"; }
zx_battery() { return 1; }
'''
                source += function('usb_web_profile', 'lib.sh').replace('/usr/share/5gmodem', str(SHARE)) + '\n'
                source += function('_web_identity', 'hilink.sh') + '\n'
                source += function('zte_metrics_json', 'hilink.sh')
            env = dict(os.environ, CACHE_DIR=directory, TEST_PASSWORD=password, _catalog_dir=str(SHARE / "modem"),
                       PATH=directory+':'+os.environ['PATH'])
            result = shell(source+'\n'+action, env)
            self.assertEqual(result.stderr, '', result.stderr)
            requests = folder / 'requests'
            return result, [json.loads(line) for line in requests.read_text().splitlines()] if requests.exists() else [], {
                p.name: p.read_text() for p in folder.glob('ztestok_*')}

    @staticmethod
    def challenge(nonce='0123456789ABCDEF'):
        return {'body': {'LD': nonce}}

    @staticmethod
    def success():
        return {'body': {'result': '0'}, 'headers': ['Set-Cookie: stok=synthetic-token; Path=/']}

    def test_sha256_challenge_response(self):
        result, requests, files = self.run_action('_zte_login 192.0.2.1 1-2',
                                                [self.challenge(), self.success()])
        expected = hashlib.sha256((hashlib.sha256(b'synthetic password').hexdigest().upper()+
                                   '0123456789ABCDEF').encode()).hexdigest().upper()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(requests[0]['query']['cmd'], ['LD'])
        self.assertNotIn('multi_data', requests[0]['query'])
        self.assertEqual(requests[1]['data']['password'], [expected])
        self.assertTrue(any(name.endswith('.sha256') for name in files))
        self.assertTrue(all(req['source'] == 'source-1-2' for req in requests))

    def test_legacy_base64_password_remains_supported(self):
        password = 'synthetic ? password'
        result, requests, files = self.run_action('_zte_login 192.0.2.1 1-2',
                                                [{'body': {}}, self.success()], password=password)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(requests[1]['data']['password'], [base64.b64encode(password.encode()).decode()])
        self.assertFalse(any(name.endswith('.sha256') for name in files))

    def test_empty_password_uses_the_selected_auth_scheme(self):
        for challenge in (self.challenge(), {'body': {}}):
            with self.subTest(challenge=challenge):
                result, requests, _ = self.run_action('_zte_login 192.0.2.1 1-2',
                                                     [challenge, self.success()], password='')
                self.assertEqual(result.returncode, 0)
                self.assertEqual(len(requests), 2)
                self.assertNotEqual(requests[1]['data']['password'], [base64.b64encode(b'admin').decode()])

    def test_failed_login_does_not_cycle_through_password_formats(self):
        for headers in ([], ['Set-Cookie: stok=rejected; Path=/']):
            with self.subTest(headers=headers):
                result, requests, files = self.run_action(
                    '_zte_login 192.0.2.1 1-2; _zte_login 192.0.2.1 1-2',
                    [self.challenge(), {'body': {'result': '3'}, 'headers': headers}])
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(len(requests), 2)
                self.assertTrue(any(name.endswith('.fail') for name in files))
                self.assertFalse(any(name.endswith('.sha256') for name in files))

    def test_rejected_default_stays_disabled_for_this_device(self):
        result, requests, _ = self.run_action(r'''
WEB_AUTH_DIR="$CACHE_DIR/profile"
_zte_login 192.0.2.1 1-2 && exit 1
test -f "$WEB_AUTH_DIR/m_1_2.rejected" || exit 2
rm -f "$CACHE_DIR"/ztestok_*.fail
_zte_login 192.0.2.1 1-2 && exit 3
_zte_login_jar 192.0.2.1 1-2 1 && exit 4
_zte_login 192.0.2.1 1-1 || exit 5
rm "$WEB_AUTH_DIR/m_1_2.rejected"
_zte_login 192.0.2.1 1-2
''', [self.challenge(), {'body': {'result': '3'}},
      self.challenge(), self.success(), self.challenge(), self.success()])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(requests), 6)

    def test_individual_password_profile_waits_for_explicit_configuration(self):
        result, requests, _ = self.run_action(r'''
WEB_AUTH_DIR="$CACHE_DIR/profile"
. "$_catalog_dir/catalog.sh"
uci() {
    case "$3" in
        *.vidpid) echo 12d1:14dc ;;
        *.model) echo E3372-325 ;;
        *.web_pass) echo "${configured:-}" ;;
        *) return 1 ;;
    esac
}
submit() { echo called; }
_web_login_once 1-2 submit && exit 1
configured=synthetic
_web_login_once 1-2 submit
''', [])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), 'called')
        self.assertEqual(requests, [])

    def test_malformed_challenge_never_sends_password(self):
        result, requests, _ = self.run_action('_zte_login 192.0.2.1 1-2', [self.challenge('bad nonce')])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]['data'], {})

    def test_sessions_are_cached_and_separated_by_modem_path(self):
        result, requests, _ = self.run_action(
            '_zte_login 192.0.2.1 1-1; _zte_login 192.0.2.1 1-1; _zte_login 192.0.2.1 1-2',
            [self.challenge(), self.success(), self.challenge(), self.success()])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(requests), 4)
        self.assertEqual([req['source'] for req in requests], ['source-1-1']*2+['source-1-2']*2)

    def test_authenticated_control_uses_cookie_and_fresh_ad(self):
        rd = {'wa_inner_version': 'TEST_INTERNAL', 'cr_version': 'TEST_RELEASE', 'RD': 'ABCDEF01'}
        result, requests, _ = self.run_action(
            '_zte_login 192.0.2.1 1-2 >/dev/null; _zte_set 192.0.2.1 goformId=REBOOT_DEVICE "" 1-2',
            [self.challenge(), self.success(), {'body': rd}, {'body': {'result': 'success'}}])
        self.assertEqual(result.returncode, 0)
        token = hashlib.md5(b'TEST_INTERNALTEST_RELEASE').hexdigest()
        expected = hashlib.md5((token+'ABCDEF01').encode()).hexdigest()
        self.assertEqual(requests[-1]['data']['AD'], [expected])
        self.assertTrue(requests[-1]['cookie'].endswith('ztejar_192_0_2_1_1_2'))

    def test_missing_ad_data_does_not_send_control(self):
        result, requests, _ = self.run_action(
            '_zte_login 192.0.2.1 1-2 >/dev/null; _zte_set 192.0.2.1 goformId=REBOOT_DEVICE "" 1-2',
            [self.challenge(), self.success(), {'body': {}}])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(requests), 3)
        self.assertFalse(any(req['data'].get('goformId') == ['REBOOT_DEVICE'] for req in requests))

    def test_demo_webs_ip_session_retries_failure_on_ussd_initiation(self):
        result, requests, _ = self.run_action(
            "printf '%s' '-' > \"$CACHE_DIR/ztestok_192_0_2_1_1_2\"\n"
            "_zte_login_jar() { return 0; }\n"
            "_zte_post_auth 192.0.2.1 'goformId=USSD_PROCESS&USSD_operator=ussd_send&notCallback=true' 1-2",
            [{'body': {'result': 'failure'}}, {'body': {'result': 'success'}}],
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([r['data']['goformId'] for r in requests], [['USSD_PROCESS'], ['USSD_PROCESS']])

    def test_ip_session_failure_never_replays_sms_or_a_reply(self):
        for form in ('SEND_SMS', 'DELETE_SMS', 'USSD_PROCESS&USSD_operator=ussd_reply'):
            result, requests, _ = self.run_action(
                "printf '%s' '-' > \"$CACHE_DIR/ztestok_192_0_2_1_1_2\"\n"
                "_zte_login_jar() { return 0; }\n"
                f"_zte_post_auth 192.0.2.1 'goformId={form}&notCallback=true' 1-2",
                [{'body': {'result': 'failure'}}],
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(len(requests), 1)

    def test_late_ussd_result_is_polled_without_resending(self):
        setup = (SHARE / 'zte-ext.sh').read_text() + """
_hl_path() { echo 1-2; }
_addr_for() { echo 192.0.2.1; }
_zte_urlenc() { echo test; }
secname() { echo m_1_2; }
uci() { :; }
sleep() { :; }
jsafe() { echo "$1"; }
zte_ussd initiate test 1-2
"""
        result, calls, _ = self.run_action(setup, [{'body': body} for body in [
            {'net_select': 'NETWORK_auto'}, {'result': 'success'}, {'ussd_write_flag': '99'},
            {'ussd_write_flag': '16'}, {'ussd_data': 'ok', 'ussd_dcs': '15'},
        ]])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['reply'], 'ok')
        self.assertEqual(sum('goformId' in r['data'] for r in calls), 1)

    def test_zte_sms_send_confirmation(self):
        source = function('zte_sms_send', 'hilink.sh') + r'''
_hl_path() { echo 1-2; }
_addr_for() { echo 192.0.2.1; }
_zte_login() { :; }
_zte_ucs2hex() { echo 0061; }
_zte_smstime() { echo '00;+00'; }
_zte_urlenc() { echo "$1" | sed 's/;/%3B/g; s/+/%2B/g'; }
_zte_post_auth() { case "$2" in *'sms_time=00%3B%2B00&'*) echo success ;; *) return 1 ;; esac; }
_zte_get() { echo "$STATUS"; }
_zj() { [ "$1" = '{}' ] || echo "$1"; }
uptime_s() { echo 1; }
sleep() { :; }
zte_sms_send '+000' test 1-2
'''
        for status, expected in [('3', True), ('2', False), ('1', False), ('', False), ('{}', True)]:
            result = shell(source, dict(os.environ, STATUS=status))
            self.assertEqual(result.returncode == 0, expected, result.stderr)
            self.assertIs(json.loads(result.stdout)['success'], expected)

    def test_legacy_control_keeps_its_request_format(self):
        result, requests, _ = self.run_action(
            '_zte_set 192.0.2.1 goformId=REBOOT_DEVICE "" 1-2',
            [{'body': {'result': 'success'}}])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(requests), 1)
        self.assertNotIn('AD', requests[0]['data'])

    def test_expired_session_is_reauthenticated_once(self):
        rd = {'wa_inner_version': 'TEST_INTERNAL', 'cr_version': 'TEST_RELEASE', 'RD': 'ABCDEF01'}
        result, requests, _ = self.run_action(
            '_zte_login 192.0.2.1 1-2 >/dev/null; _zte_post_auth 192.0.2.1 goformId=REBOOT_DEVICE 1-2',
            [self.challenge(), self.success(), {'body': {}}, self.challenge('1234ABCD'),
             self.success(), {'body': rd}, {'body': {'result': 'success'}}])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(len(requests), 7)
        self.assertEqual(sum(req['data'].get('goformId') == ['LOGIN'] for req in requests), 2)
        self.assertEqual(sum(req['data'].get('goformId') == ['REBOOT_DEVICE'] for req in requests), 1)

    def test_known_sha256_device_does_not_fall_back_after_nonce_error(self):
        result, requests, _ = self.run_action(
            '_zte_login 192.0.2.1 1-2 >/dev/null; _zte_login_jar 192.0.2.1 1-2 0',
            [self.challenge(), self.success(), {'body': {}}])
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(requests), 3)

    def test_legacy_username_password_login_is_preserved(self):
        result, requests, _ = self.run_action('_zte_login_jar 192.0.2.1 1-2 1',
            [{'body': {}}, {'body': {'result': '0'}}])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(requests[1]['data']['password'],
                         [base64.b64encode(b'admin\nsynthetic password').decode()])

    def test_login_restores_band_signal_and_connection_duration(self):
        public = {'ppp_status': 'ppp_connected', 'network_type': 'LTE', 'signalbar': '3'}
        private = dict(public, hardware_version='MF79N-TEST', lte_rsrp='-95.5 dBm',
                       rsrq='-10.5', Z_SINR='16.2', lte_band='B3', realtime_time='000128')
        result, requests, _ = self.run_action('zte_metrics_json 1-2',
            [{'body': public}, self.challenge(), self.success(), {'body': private}], metrics=True)
        self.assertEqual(result.returncode, 0)
        data = json.loads(result.stdout)
        self.assertEqual([data['rsrp'], data['rsrq'], data['sinr'], data['pband']],
                         ['-95.5', '-10.5', '16.2', 'B3'])
        self.assertEqual(data['conn_time_sec'], '128')
        self.assertEqual(data['conn_time'], '0d, 00:02:08')
        self.assertEqual(len(requests), 4)

    def test_mobile_counters_only_fill_missing_values_on_connected_zx(self):
        body = dict(ppp_status='ppp_connected', network_type='LTE', hardware_version='GW510U-TEST',
                    lte_rsrp='-80', realtime_rx_bytes='0', realtime_time='000009')
        setup = """
_vidpid_for() { echo 19d2:0581; }
_tk() { echo test; }
zx_wan_stats() { echo '88|100|2048'; }
zte_metrics_json 1-2
"""
        result, _, _ = self.run_action(setup, [{'body': body}], metrics=True)
        row = json.loads(result.stdout)
        self.assertEqual((row['conn_time_sec'], row['rx_bytes'], row['tx_bytes']), ('9', '0', '2048'))
        self.assertIs(row['data_connected'], True)
        result, _, _ = self.run_action(setup, [{'body': dict(body, ppp_status='ppp_disconnected')}], metrics=True)
        row = json.loads(result.stdout)
        self.assertNotIn('tx_bytes', row)
        self.assertNotIn('conn_time_sec', row)
        self.assertIs(row['data_connected'], False)

    def test_zx_stats_keep_missing_fields_in_place_and_ignore_noise(self):
        source = function('zx_wan_stats', 'hilink.sh') + r"""
cat() { echo mock; }
adb() { return 1; }
_adb_foreign() { return 1; }
_adb_to() {
    case "$2" in
        devices) printf 'mock\tdevice\n' ;;
        -s) printf 'unexpected\r\n%s\r\n' "$test_row" ;;
    esac
}
test_row='000081||4096'
zx_wan_stats 1-1
test_row='broken|1024|unknown'
zx_wan_stats 1-1
"""
        result = shell(source)
        self.assertEqual(result.stdout.splitlines(), ['81||4096', '|1024|'])

    def test_a_lost_or_ambiguous_messaging_reply_never_resends_the_request(self):
        for form in ('SEND_SMS', 'DELETE_SMS', 'USSD_PROCESS'):
            for reply in ({'error': True}, {'body': ''}, {'body': {'result': 'failure'}}):
                with self.subTest(form=form, reply=reply):
                    result, requests, _ = self.run_action(
                        "_zte_login_jar() { return 0; }\n"
                        f"_zte_post_auth 192.0.2.1 'goformId={form}&notCallback=true' 1-2",
                        [reply, {'body': {'result': 'success'}}])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual([r['data']['goformId'] for r in requests], [[form]])

    def test_message_retries_only_after_denial_or_failed_preflight(self):
        for preflight in (False, True):
            with self.subTest(preflight=preflight):
                rd = {'RD': 'ABC123', 'wa_inner_version': 'TEST'}
                replies = [{'body': {'result': 'unauthorized'}}]
                setup = ''
                if preflight:
                    setup = ': > "$CACHE_DIR/ztestok_192_0_2_1_1_2.sha256"\n'
                    replies = [{'body': {}}, {'body': rd}]
                result, requests, _ = self.run_action(
                    setup + "_zte_login_jar() { return 0; }\n"
                    "_zte_post_auth 192.0.2.1 'goformId=SEND_SMS&notCallback=true' 1-2",
                    replies + [{'body': {'result': 'success'}}])
                self.assertEqual(result.returncode, 0)
                self.assertEqual(sum(r['data'].get('goformId') == ['SEND_SMS'] for r in requests),
                                 1 if preflight else 2)

    def test_config_js_password_encode_new_false_switches_to_base64_with_ad(self):
        public = {'modem_main_state': 'modem_init_complete', 'ppp_status': 'ppp_disconnected',
                  'wa_inner_version': 'BD_TEST_V1'}
        private = dict(public, lte_rsrp='-95', signalbar='4')
        rd = 'FEDCBA9876543210'
        result, requests, files = self.run_action(
            "zte_metrics_json 1-2\n"
            "_zte_post_auth 192.0.2.1 'goformId=DELETE_SMS&msg_id=1;' 1-2\n",
            [
                {'body': public},
                {'body': 'define({PASSWORD_ENCODE_NEW:!1})'},
                self.success(),
                {'body': private},
                {'body': {'RD': rd, 'wa_inner_version': 'BD_TEST', 'cr_version': '_V1'}},
                {'body': {'result': 'success'}},
            ],
            metrics=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(json.loads(lines[0])['rsrp'], '-95')
        self.assertEqual(json.loads(lines[1])['result'], 'success')
        self.assertIn('ztestok_192_0_2_1_1_2.b64', files)
        self.assertNotIn('ztestok_192_0_2_1_1_2.fail', files)
        self.assertEqual(sum(r['data'].get('goformId') == ['LOGIN'] for r in requests), 1)
        self.assertEqual(requests[2]['data']['password'][0],
                         base64.b64encode(b'synthetic password').decode())
        delete_req = requests[5]
        self.assertEqual(delete_req['data']['goformId'], ['DELETE_SMS'])
        ad_token = hashlib.md5(b'BD_TEST_V1').hexdigest()
        self.assertEqual(delete_req['data']['AD'], [
            hashlib.md5((ad_token + rd).encode()).hexdigest()
        ])
        self.assertTrue(delete_req['cookie'])

    def test_zte_ext_mode_and_ucs2_ussd(self):
        ext = (SHARE / 'zte-ext.sh').read_text()
        setup = (
            "_addr_for() { echo 192.0.2.1; }\n"
            "secname() { echo m_1_2; }\n"
            "uci() { echo MF79RU; }\n"
            "_zte_urlenc() { printf '%s' \"$1\"; }\n"
            "jsafe() { printf '%s' \"$1\"; }\n"
            + ext + "\n"
            "zte_setmode 1 1-2\n"
            "zte_ussd initiate '*100#' 1-2 || true\n"
            "zte_ussd initiate '*100#' 1-2\n"
        )
        result, requests, _ = self.run_action(setup, [
            {'body': {'net_select': 'Only_LTE', 'net_priority': ''}},
            {'body': {'result': 'failure'}},
            self.challenge(),
            self.success(),
            {'body': {'RD': 'R1', 'wa_inner_version': 'W', 'cr_version': 'C'}},
            {'body': {'result': 'failure'}},
            {'body': {'RD': 'R2', 'wa_inner_version': 'W', 'cr_version': 'C'}},
            {'body': {'result': 'success'}},
            {'body': {'net_select': 'Only_LTE'}},
            {'body': {'net_select': 'WCDMA_AND_LTE'}},
            {'body': {'RD': 'R3', 'wa_inner_version': 'W', 'cr_version': 'C'}},
            {'body': {'result': 'success'}},
            {'body': {'ussd_write_flag': '16'}},
            {'body': {'ussd_data': '04110430043b', 'ussd_dcs': '8', 'ussd_action': '0'}},
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(lines[0], {'success': True})
        self.assertIn('4G Only', lines[1]['error'])
        self.assertEqual(lines[2], {'actionRequired': False, 'reply': 'Бал'})
        mode_posts = [r['data'].get('BearerPreference', [''])[0] for r in requests if 'BearerPreference' in r['data']]
        self.assertEqual(mode_posts, ['WCDMA_AND_LTE', 'WCDMA_AND_LTE', 'NETWORK_auto'])

    def test_offline_mode_retry_is_scoped_and_restores_data(self):
        source = (SHARE / 'zte-ext.sh').read_text() + r'''
_addr_for() { echo 192.0.2.1; }
_zte_get_auth() { echo "$2"; }
_zj() {
    case "$2" in
        result) echo "$1" ;;
        wa_inner_version) echo "$FW" ;;
        ppp_status) if [ "$1" = ppp_status ]; then echo "$AFTER"; else echo "$BEFORE"; fi ;;
    esac
}
_zte_post_auth() {
    key=$(echo "$2" | cut -d'&' -f1 | cut -d= -f2)
    echo "$key" >> "$LOG"
    case "$key" in
        SET_BEARER_PREFERENCE) echo "$REASON"; return 1 ;;
        DISCONNECT_NETWORK) return "$STOP" ;;
    esac
}
sleep() { :; }
zte_setmode 4 1-2
'''
        write, stop, start = 'SET_BEARER_PREFERENCE', 'DISCONNECT_NETWORK', 'CONNECT_NETWORK'
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / 'calls'
            for overrides, expected in [
                    ({'FW': 'OTHER'}, [write]), ({'REASON': 'unauthorized'}, [write]),
                    ({'BEFORE': 'ppp_connecting'}, [write]), ({'REASON': ''}, [write]),
                    ({'STOP': '1'}, [write, stop]), ({'AFTER': ''}, [write, stop, start]),
                    ({}, [write, stop, write, start])]:
                log.write_text('')
                env = dict(os.environ, FW='OLAX_F90_TEST', REASON='failure', STOP='0',
                           BEFORE='ppp_connected', AFTER='ppp_disconnected', LOG=str(log))
                result = shell(source, {**env, **overrides})
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertEqual(log.read_text().splitlines(), expected)

    def test_olax_f90_metrics_and_disconnect_mode_retry(self):
        hilink = (SHARE / 'hilink.sh').read_text()
        ext = (SHARE / 'zte-ext.sh').read_text()
        m_end = hilink.index('\n}\n', hilink.index('zte_metrics_json() {')) + 3
        metrics_fn = hilink[hilink.index('zte_metrics_json() {'):m_end]
        helpers = (
            "_hl_path() { echo 1-2; }\n"
            "_hl_ctx() { _HC_A=192.0.2.1; _HC_D=''; _HC_S=''; }\n"
            "_addr_for() { echo 192.0.2.1; }\n"
            "_web_identity() { :; }\n"
            "_vidpid_for() { echo 19d2:0536; }\n"
            "olax_mt60_usb() { return 1; }\n"
            "zx_debug_usable() { return 1; }\n"
            "zx_battery() { :; }\n"
            "usb_web_profile() { USB_WEB_MODE=''; }\n"
            "sig_percent() { echo 80; }\n"
            "secname() { echo m_1_2; }\n"
            "uci() { echo ''; }\n"
            "_human() { printf '%s' \"$1\"; }\n"
            "_zte_urlenc() { printf '%s' \"$1\"; }\n"
            "jsafe() { printf '%s' \"$1\"; }\n"
        )
        m_setup = (SHARE / 'extip-common.sh').read_text() + helpers + ext + "\n" + metrics_fn + "\nzte_metrics_json 1-2\n"
        m_res, _, _ = self.run_action(m_setup, [{
            'body': {
                'modem_main_state': 'modem_init_complete',
                'ppp_status': 'ppp_connected',
                'network_type': 'LTE',
                'network_provider_fullname': 'TestNet',
                'lte_rsrp': '-85',
                'rssi': '-60',
                'wa_inner_version': 'OLAX_F90_P42U17_06',
                'ziccid': '8900000000000000001',
                'wan_ipaddr': '198.51.100.10',
                'ipv6_wan_ipaddr': '2001:db8::10',
                'imei': '123456789012345',
                'sim_imsi': '001010123456789',
            }
        }])
        self.assertEqual(m_res.returncode, 0, m_res.stderr)
        metrics = json.loads(m_res.stdout.strip())
        self.assertEqual(metrics['modem'], 'Olax F90')
        self.assertEqual(metrics['iccid'], '8900000000000000001')
        self.assertEqual(metrics['ipaddr'], '198.51.100.10')
        self.assertEqual(metrics['ipaddr6'], '2001:db8::10')

        rd = {'RD': 'R1', 'wa_inner_version': 'W', 'cr_version': 'C'}
        s_setup = helpers + ext + "\nzte_setmode 2 1-2\n"
        s_res, s_reqs, _ = self.run_action(s_setup, [
            {'body': {'net_select': 'Only_LTE', 'net_priority': 'LTE_preferred', 'ppp_status': 'ppp_connected',
                      'wa_inner_version': 'OLAX_F90_TEST'}},
            {'body': {'result': 'failure'}},
            self.challenge(),
            self.success(),
            {'body': rd},
            {'body': {'result': 'failure'}},
            {'body': rd},
            {'body': {'result': 'success'}},
            {'body': {'ppp_status': 'ppp_disconnected'}},
            {'body': rd},
            {'body': {'result': 'success'}},
            {'body': rd},
            {'body': {'result': 'success'}},
        ])
        self.assertEqual(s_res.returncode, 0, s_res.stderr)
        self.assertEqual(json.loads(s_res.stdout.strip()), {'success': True})
        goforms = [r['data'].get('goformId', [''])[0] for r in s_reqs if 'goformId' in r['data']]
        self.assertEqual(goforms, [
            'SET_BEARER_PREFERENCE',
            'LOGIN',
            'SET_BEARER_PREFERENCE',
            'DISCONNECT_NETWORK',
            'SET_BEARER_PREFERENCE',
            'CONNECT_NETWORK',
        ])


if __name__ == '__main__':
    unittest.main()
