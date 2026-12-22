#!/usr/bin/env python3
# A field report: the operator blocked GitHub, so the in-app update could not download. The owner
# can pick a device (a VPN, a second uplink) in 5gmodem.@5gmodem[0].fetch_dev; net_fetch binds curl
# to it first and falls back to the default route when that fails or curl is missing.
import tempfile
import unittest
from pathlib import Path

from test_runtime_audit import SHARE, function, shell

STUBS = r'''
uci() { [ -n "$DEV" ] && echo "$DEV"; }
logger() { echo "LOG $*" >> "$D/log"; }
wget() { echo "wget" >> "$D/log"; [ "$WGET" = ok ] && echo direct; }
curl() {
	echo "curl $*" >> "$D/log"
	case "$*" in *"--interface lo"*) [ "$BOUND" = ok ] && echo bound ;; esac
}
command() { [ "$2" = curl ] && [ "$CURL" = 1 ]; }
net_alt_paths() { :; }
net_proxy_port() { return 1; }
'''


class FetchDev(unittest.TestCase):
    def test_metadata_can_use_unbound_curl_with_a_longer_deadline(self):
        src = STUBS + '\n' + function('_nf_remaining', 'lib.sh') + '\n' + function('net_fetch', 'lib.sh')
        result = shell(src + r"""
CURL=1 FEED=https://example.invalid
curl() { echo "$*"; }
net_fetch 7 "$FEED/latest.json" '' '' check
""")
        self.assertIn('-m 5 ', result.stdout)
        self.assertNotIn('--interface', result.stdout)

    def run_fetch(self, dev='lo', bound='ok', wget='ok', curl='1'):
        with tempfile.TemporaryDirectory() as d:
            src = (f'D={d}; DEV="{dev}"; BOUND={bound}; WGET={wget}; CURL={curl}\n' + STUBS +
                   function('_nf_wget', 'lib.sh') + '\n' + function('_nf_remaining', 'lib.sh') + '\n' +
                   function('net_fetch', 'lib.sh') + '\nnet_fetch 5 https://example.invalid/x\n')
            r = shell(src)
            log = (Path(d) / 'log').read_text() if (Path(d) / 'log').exists() else ''
            return r.stdout, log

    def test_metadata_http_errors_are_separate_from_json(self):
        with tempfile.TemporaryDirectory() as d:
            src = (f'D={d}; DEV=lo; CURL=1\n' + STUBS +
                   function('_nf_wget', 'lib.sh') + '\n' + function('_nf_remaining', 'lib.sh') + '\n' +
                   function('net_fetch', 'lib.sh') + r"""
curl() { echo 'curl: (22) The requested URL returned error: 429' >&2; return 22; }
wget() { [ "$1" = -O- ] && echo 'HTTP error 403' >&2; return 1; }
net_fetch 6 https://example.invalid/releases '' '' check "$D/errors"
""")
            result = shell(src)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            errors = (Path(d) / 'errors').read_text()
            self.assertIn('error: 429', errors)
            self.assertIn('HTTP error 403', errors)

    def test_picked_device_goes_first(self):
        out, log = self.run_fetch()
        self.assertEqual(out, 'bound')
        self.assertTrue(log.startswith('curl ') and '--interface lo' in log)
        self.assertNotIn('wget', log)

    def test_falls_back_to_the_default_route(self):
        out, log = self.run_fetch(bound='no')
        self.assertEqual(out, 'direct')
        self.assertIn('fetch through lo failed', log)

    def test_unset_bad_or_missing_device_and_no_curl_leave_wget_alone(self):
        for kw in ({'dev': ''}, {'dev': 'lo;reboot'}, {'dev': 'nosuchdev0'}, {'curl': '0'}):
            out, log = self.run_fetch(**kw)
            self.assertEqual(out, 'direct', kw)
            self.assertEqual(log, 'wget\n', kw)

    def test_check_reaches_proxy_without_waiting_for_long_direct_timeout(self):
        script = r'''
uci() { :; }
logger() { :; }
_nf_wget() { printf 'direct %s\n' "$1" >&3; echo partial; return 1; }
net_alt_paths() { echo '-x http://127.0.0.1:7890'; }
curl() { printf 'proxy %s\n' "$*" >&3; echo release; }
net_fetch 10 https://example.invalid/releases '' '' check
'''
        with tempfile.TemporaryDirectory() as d:
            log_path = Path(d) / 'log'
            result = shell(f'exec 3>"{log_path}"\n' + function('_nf_remaining', 'lib.sh') + '\n' +
                           function('net_fetch', 'lib.sh') + '\n' + script)
            direct, proxy = log_path.read_text().splitlines()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'release')
        self.assertEqual(direct, 'direct 3')
        self.assertIn('-x http://127.0.0.1:7890', proxy)
        self.assertNotIn(' -r ', proxy)


if __name__ == '__main__':
    unittest.main()
