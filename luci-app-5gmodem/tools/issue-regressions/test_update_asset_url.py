#!/usr/bin/env python3
# In-app updates sat at 5% and 0 bytes while a manual download worked. github.com answers the
# browser_download_url with a Content-Security-Policy line over 4 KB, and uclient-fetch (wget on
# OpenWrt) waits for the end of a header line longer than its 4 KB buffer until the timeout.
# After a Pages failure the updater should use the asset API address with
# "Accept: application/octet-stream", and net_fetch must pass that header on every path.
import os
import re
import tempfile
import unittest
from pathlib import Path

from test_runtime_audit import SHARE, function, shell

LOG_ARGS = '''#!/bin/sh
printf '%s\\n' "$(basename "$0") $*" >> "$LOG"
o=""
proxy=0
while [ $# -gt 0 ]; do
	case "$1" in -qO|-o) o="$2"; shift ;; -x) proxy=1; shift ;; esac
	shift
done
[ "$(basename "$0")" = wget ] && [ "$MODE" = direct_fails ] && exit 4
if [ "$(basename "$0")" = curl ] && [ "$MODE" = curl_idle ] && [ "$proxy" = 0 ]; then
	printf 'incomplete' > "$o"
	exit 28
fi
[ "$o" = /dev/null ] && exit 0
if [ -n "$o" ] && [ "$o" != - ]; then printf 'pkg' > "$o"; else printf 'pkg'; fi
'''


class UpdateAssetUrl(unittest.TestCase):
    def test_updater_uses_api_asset_address(self):
        src = (SHARE / 'update.sh').read_text()
        self.assertIn('release_fetch "$NAME" 120 "$F"', src)
        self.assertIn('release_fetch "$MTK_NAME" 60 "$MTK_FILE"', src)
        self.assertIn('release_fetch "notes-$2.txt" 7 "" check', src)
        fn = function('release_fetch', 'update.sh')
        self.assertLess(fn.index("].url"), fn.index('].browser_download_url'))
        self.assertIn("Accept: application/octet-stream", fn)

    def test_slow_pages_leaves_only_remaining_time_for_api(self):
        with tempfile.TemporaryDirectory() as d:
            src = '\n'.join(function(name, 'update.sh') for name in
                            ('release_json', 'release_fetch'))
            src += '\n' + function('_nf_remaining', 'lib.sh')
            src += f'\nTMP="{d}"\n' + r"""
API=api/latest
FEED=pages
# Model a Pages request which has already used all but two seconds.
check_deadline() { read -r now _ </proc/uptime; echo $((${now%%.*} + 2)); }
release_tag() { [ -z "$1" ] || echo v99.0; }
release_source() { echo pages; }
jsonfilter() { cat >/dev/null; echo api; }
net_fetch() {
    case "$2" in api/*) echo "$1" >> "$TMP/budgets" ;; esac
    return 1
}
release_json fresh
J=release
release_fetch notes-ru.txt 7 "" check
"""
            shell(src)
            budgets = (Path(d) / 'budgets').read_text().splitlines()
            self.assertEqual(len(budgets), 2)
            self.assertTrue(all(0 < int(t) <= 2 for t in budgets))

    def run_fetch(self, mode, out, header='Accept: application/octet-stream', transfer=''):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'bin').mkdir()
            for name in ('wget', 'curl'):
                f = d / 'bin' / name
                f.write_text(LOG_ARGS)
                f.chmod(0o755)
            env = dict(os.environ, PATH=f'{d / "bin"}:{os.environ["PATH"]}', LOG=str(d / 'log'), MODE=mode)
            target = str(d / 'out') if out else ''
            src = '\n'.join([
                'logger() { :; }',
                f'wget() {{ {d / "bin" / "wget"} "$@"; }}',  # busybox ash prefers its own wget applet
                'net_proxy_port() { echo 7890; }',
                'net_alt_paths() { echo "-x http://127.0.0.1:7890"; }',
                function('_nf_wget', 'lib.sh'), function('_nf_remaining', 'lib.sh'), function('net_fetch', 'lib.sh'),
                f'net_fetch 120 https://api.example/assets/1 "{target}" "{header}" "{transfer}"; echo "rc=$?"',
                f'[ ! -f "{target}" ] || cat "{target}"',
            ])
            r = shell(src, env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout, (d / 'log').read_text().splitlines()

    def test_header_on_direct_path(self):
        for out in (True, False):
            stdout, log = self.run_fetch('ok', out)
            self.assertIn('rc=0', stdout)
            self.assertEqual(len(log), 1, log)
            self.assertIn('--header=Accept: application/octet-stream', log[0])

    def test_header_on_fallback_paths(self):
        for out in (True, False):
            stdout, log = self.run_fetch('direct_fails', out)
            self.assertIn('rc=0', stdout)
            curls = [l for l in log if l.startswith('curl ')]
            self.assertEqual(len(curls), 2, log)  # probe and download
            for l in curls:
                self.assertIn('-H Accept: application/octet-stream', l)

    def test_package_download_prefers_curl_with_a_short_idle_limit(self):
        stdout, log = self.run_fetch('ok', True, transfer='download')
        self.assertEqual(stdout.strip(), 'rc=0\npkg')
        self.assertEqual(len(log), 1, log)
        self.assertTrue(log[0].startswith('curl '), log)
        self.assertIn('--connect-timeout 8 --speed-limit 1 --speed-time 10 -m 120', log[0])

    def test_idle_package_download_retries_through_proxy(self):
        stdout, log = self.run_fetch('curl_idle', True, transfer='download')
        self.assertEqual(stdout.strip(), 'rc=0\npkg')
        self.assertEqual(len(log), 3, log)
        self.assertTrue(all(line.startswith('curl ') for line in log), log)
        self.assertIn('-x http://127.0.0.1:7890', log[2])
        self.assertIn('--speed-time 10', log[2])
        self.assertIn('-H Accept: application/octet-stream', log[2])

    def test_wget_without_curl_stops_waiting_for_first_byte(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            script = '\n'.join((
                function('_nf_wget', 'lib.sh'),
                'wget() { exec /bin/sleep 5; }',
                f'sleep() {{ echo "$1" >> "{tmp}/ticks"; /bin/sleep 0.02; }}',
                f'_nf_watch="{tmp}/missing"',
                '_nf_wget 120 && exit 1',
                'exit 0',
            ))
            result = shell(script)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((tmp / 'ticks').read_text().splitlines(), ['2'] * 6)

    def test_no_header_by_default(self):
        for mode in ('ok', 'direct_fails'):
            stdout, log = self.run_fetch(mode, True, header='')
            self.assertIn('rc=0', stdout)
            for l in log:
                self.assertNotIn('--header', l)
                self.assertNotIn(' -H ', l)
                self.assertNotIn('  ', l)  # an empty argument shows as a double space
                self.assertFalse(l.endswith(' '), l)

if __name__ == '__main__':
    unittest.main()
