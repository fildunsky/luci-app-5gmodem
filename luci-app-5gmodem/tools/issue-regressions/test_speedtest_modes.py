"""Run the OpenWrt worker in an isolated cache, with no external requests."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Thread
import time
import unittest

from test_runtime_audit import ROOT, SHARE


class SpeedModes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.script = self.root / 'speedtest.sh'
        source = (SHARE / 'speedtest.sh').read_text()
        # The fixture does not run public IP discovery or kill system processes.
        source = source.replace('/tmp/5gmodem', temp.name).replace(
            '. /usr/share/5gmodem/extip-common.sh', r"""
uci() {
    case "$3" in
        *.speedtest_mode) echo "$TEST_MODE" ;;
        *.speedtest_secs) echo "$SECONDS_OVERRIDE" ;;
        *.speedtest_url) echo "$ENDPOINT/down" ;;
        *.speedtest_up_url) echo "$ENDPOINT/up" ;;
    esac
}
_url4() { :; }
_ccurl() { :; }
_parse4() { echo 192.0.2.1; }
_parsecc() { echo XX; }
pgrep() { return 1; }
curl() {
    case "$*" in
        *"$ENDPOINT/"*) ;;
        *) return 1 ;;
    esac
    echo "$*" >>"$TEST_DIR/log"
    if [ "$REAL" = 1 ]; then
        command curl -q --noproxy '*' "$@"
    elif [ "$TEST_MODE" = quick ]; then
        if [ "$2" = 5gmodem-speedtest ] && [ "$3" = --range ]; then
            echo "result 25000000 2.0 206" >&2
        else
            cat >/dev/null
            echo "4000000 4000000 1.01 0.01 200"
            [ "$CANCEL" != 1 ] || touch "$TEST_DIR/st_stop"
        fi
    elif [ "$3" = -o ]; then
        echo "10000000 200"
        echo 15 >"$TEST_DIR/uptime"
    else
        cat >/dev/null
        echo "262144 262144 0.3 0.1 200"
        echo 30 >"$TEST_DIR/uptime"
    fi
}
""")
        (self.root / 'uptime').write_text('0')
        self.script.write_text(source.replace('/proc/uptime', str(self.root / 'uptime')))

    def run_mode(self, mode='', seconds='', endpoint=None, cancel=False):
        env = dict(os.environ, TEST_DIR=str(self.root), TEST_MODE=mode,
                   SECONDS_OVERRIDE=seconds, ENDPOINT=endpoint or 'http://example.invalid',
                   REAL=str(int(endpoint is not None)), CANCEL=str(int(cancel)))
        command = ['busybox', 'ash'] if shutil.which('busybox') else ['sh']
        start = subprocess.check_output(command + [str(self.script), 'start'], env=env, timeout=6)
        self.assertEqual(json.loads(start)['secs'], 12 if mode == 'quick' else int(seconds or 15))
        for _ in range(160):
            result = json.loads((self.root / 'speedtest.json').read_text())
            if not result['running']:
                return result, (self.root / 'log').read_text().splitlines()
            time.sleep(.05)
        self.fail('worker did not finish')

    def test_default_and_explicit_full_preserve_duration(self):
        for mode, seconds in [('', ''), ('full', '9')]:
            (self.root / 'uptime').write_text('0')
            (self.root / 'log').write_text('')
            result, calls = self.run_mode(mode, seconds)
            self.assertEqual(result['ok'], 1)
            self.assertEqual(result['down_mbps'], 80)
            self.assertGreater(result['up_mbps'], 0)
            self.assertEqual(len(calls), 2)
            for request in calls:
                self.assertIn('--max-time ' + (seconds or '15'), request)
                self.assertNotIn('--range', request)

    def test_quick_uses_caps_and_cancel_during_upload(self):
        result, calls = self.run_mode('quick', '30', cancel=True)
        self.assertEqual(result.get('cancelled'), 1)
        self.assertEqual(len(calls), 2)
        self.assertIn('--range 0-24999999', calls[0])
        self.assertIn('4000000 %{size_upload}', calls[1])
        self.assertTrue(all('--max-time 12' in req for req in calls))

    @unittest.skipUnless(shutil.which('curl'), 'requires curl')
    def test_quick_ignoring_range_and_rejecting_post(self):
        # Even with Range ignored the streaming client must not read the whole file.
        seen = []
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                seen.append(self.headers.get('Range'))
                self.send_response(200)
                self.send_header('Content-Length', '80000000')
                self.end_headers()
                sent = 0
                try:
                    while sent < 80000000:
                        self.wfile.write(bytes(64000))
                        sent += 64000
                except OSError:
                    pass
                seen.append(sent)

            def do_POST(self):
                seen.append(len(self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(413)
                self.end_headers()

        with ThreadingHTTPServer(('127.0.0.1', 0), Server) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                result, calls = self.run_mode('quick', endpoint='http://127.0.0.1:%d' % server.server_port)
            finally:
                server.shutdown()
        self.assertEqual(len(calls), 2)
        self.assertEqual(seen[0], 'bytes=0-24999999')
        self.assertTrue(25000000 <= seen[1] < 80000000, seen)
        self.assertEqual(seen[2], 4000000)
        self.assertGreater(result['down_mbps'], 0)
        self.assertIsNone(result['up_mbps'])
        self.assertEqual(result['up_error'], 'http-413')

    def test_settings_offer_both_modes(self):
        js = (ROOT / 'htdocs/luci-static/resources/view/modem5g/5gsettings.js').read_text()
        field = js.split("sts.option(form.ListValue, 'speedtest_mode'")[1].split('o.rmempty')[0]
        self.assertIn("o.value('quick'", field)
        self.assertIn("o.value('full'", field)
        self.assertIn("o.default = 'full'", field)
