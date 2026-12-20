"""Run the collector's port selection and watchdog dispatch under BusyBox."""
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class BackgroundAT(unittest.TestCase):
    def poll(self, pinned, disabled, busy=False):
        source = (SHARE / '5gmodem.sh').read_text()
        block = source[source.index('_SN_DEVICE_GEN='):source.index('lt4220_mbim_port()')]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('detect', 'registry', 'atprobe', 'listmodems'):
                script = root / (name + '.sh')
                reply = '' if name == 'atprobe' else 'echo /dev/null'
                script.write_text(f'#!/bin/sh\necho {name} >> "$RES/events"\n{reply}\n')
                script.chmod(0o755)
            (root / 'atlock.sh').write_text("""
at_lock() { echo lock >> "$RES/events"; [ -z "$BUSY" ]; }
""")
            result = shell(r"""
DEVICE=/dev/zero
_POLL_AM=1-2
_hl_sec=m_1_2
uci() { [ "$3" = 5gmodem.m_1_2.no_at ] && echo "$OFF"; }
modem_generation() { echo 1; }
jsonfilter() { [ "$2" = '@.at_port' ] && echo /dev/null; }
proto_in() { return 1; }
lt4220_mm_qmi_port() { :; }
at_dialer_busy() { echo dialer >> "$RES/events"; return 1; }
_snapshot_age() { echo 2; }
serve_cache() { echo cached; }
""" + block.replace('/tmp/5gmodem', tmp) + '\necho "poll:$DEVICE"\n',
                           dict(RES=tmp, _PINNED='1' if pinned else '', OFF=disabled,
                                BUSY='1' if busy else '', PATH='/usr/bin:/bin'))
            self.assertEqual(result.returncode, 0, result.stderr)
            events = root / 'events'
            return result.stdout.strip(), events.read_text().splitlines() if events.exists() else []

    def test_disabled_never_selects_locks_or_probes_even_if_busy(self):
        for pinned in (False, True):
            with self.subTest(pinned=pinned):
                self.assertEqual(self.poll(pinned, '1', busy=True), ('poll:', []))

    def test_default_poll_still_locks_and_honors_contention(self):
        for pinned, selector in ((False, 'detect'), (True, 'registry')):
            for setting in ('', '0'):
                with self.subTest(pinned=pinned, setting=setting):
                    events = [selector, 'dialer', 'lock']
                    self.assertEqual(self.poll(pinned, setting, busy=True), ('cached', events))
                    self.assertEqual(self.poll(pinned, setting), ('poll:/dev/null', events + ['listmodems', 'atprobe']))

    def test_watchdog_preserves_link_checks_and_other_modems(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = function('check_once', 'sessionwatch.sh').replace('/tmp/5gmodem', tmp)
            result = shell(script + """
_REG_FLAT='1-1 m_1_1 wan mbim /dev/null direct
1-2 m_1_2 wan2 atc /dev/zero at
1-3 m_1_3 wan3 qmi /dev/full direct'
_watched_proto() { return 0; }
_kernel_proto() { [ "$1" != atc ]; }
uci5g_get() { [ "$1" != m_1_3 ] && [ "$2" = no_at ] && echo 1; }
check_one() { echo "$2:$4"; }
check_once
""")
            self.assertEqual(result.stdout.splitlines(), ['wan:', 'wan2:', 'wan3:/dev/full'])

    def test_hybrid_skips_at_overlay_but_keeps_web_status(self):
        src = function('zte_metrics_json', 'hilink.sh')
        block = src[src.index('_zx_mode=$USB_WEB_MODE'):src.index('if [ -n "$_zx_nosim" ]; then')]
        with tempfile.TemporaryDirectory() as tmp:
            result = shell(r"""
uptime_s() { echo 101; }
echo '100 16,257,0,1,00101,9,1300,3,51,22,0 8 -73 ppp_connected' > "$CACHE_DIR/zxat_test"
CFG=5gmodem
_HLP=1-2
USB_WEB_MODE=hybrid
_ntype=LTE
_pps=ppp_connected
_tk() { echo test; }
uci() { case "$3" in 5gmodem.m_1_2.no_at) echo 1 ;; *.at_port) echo /dev/null ;; esac; }
at_query() { touch "$CACHE_DIR/queried"; }
""" + block + '\necho "$_ntype:$_pps:$_zpband"\n', dict(CACHE_DIR=tmp, PATH='/usr/bin:/bin'))
            self.assertEqual(result.stdout.strip(), 'LTE:ppp_connected:')
            self.assertFalse((Path(tmp) / 'queried').exists())
