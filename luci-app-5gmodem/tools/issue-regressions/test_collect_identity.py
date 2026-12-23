"""Exercise the actual BusyBox worker and filter with a synthetic report."""
import json
from pathlib import Path
import tempfile
import time
import unittest
import subprocess

from test_runtime_audit import ROOT, SHARE


class ReportIdentity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / 'collect.sh'
        body = (SHARE / 'collect.sh').read_text()
        # Hold a collection open on demand without touching the host's modem.
        stub = r'''
report() {
    echo '1/9 system' > "$STEP"
    if [ -f hold ]; then
        for n in $(seq 1 200); do [ -f hold ] || break; sleep 0.02; done
    fi
    _report_header
    echo "SIM 123456789012345"
    echo '+CGDCONT: 0,"IP","example","198.51.100.40",0,0'
    echo '+CGPADDR: 1,"192.0.2.3","2001:db8::1"'
    echo '+CGCONTRDP: 1,4,"example",203.0.113.8.255.255.255.0,203.0.113.1'
    echo '+XDNS: 1,"192.0.2.53","2001:db8::"'
    echo 'Firmware: 1.2.3.4'
    [ ! -f truncate ] && echo "===== end of report ====="
}
apk() { [ ! -f opkg ] && echo 'luci-app-5gmodem-lite-4.2.0-r1 noarch'; }
opkg() { echo 'luci-app-5gmodem - 4.2.0-r1'; }
ip() { :; }
uci() { :; }
'''
        body = body[:body.index('\nreport() {')] + stub + body[body.index('\n_proto_names() {'):]
        body = body.replace('/tmp/5gmodem', str(self.root)).replace('/usr/share/5gmodem', str(self.root))
        body = body.replace('\n\tsleep 1\n', '\n\t:\n')
        self.script.write_text(body)
        (self.root / 'lib.sh').touch()

    def call(self, *args):
        return subprocess.run(['busybox', 'ash', self.script, *args], cwd=self.root, timeout=6,
                              capture_output=True, text=True)

    def state(self, *args):
        result = self.call(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def start(self, mode):
        st = self.state('start', mode)
        self.assertEqual(st['state'], 'running')
        self.assertEqual(st['mode'], mode)
        self.assertRegex(st['id'], '^[0-9a-f]{32}$')
        return st['id']

    def wait(self, job, mode, expected='done'):
        for _ in range(150):
            st = self.state('status', job, mode)
            if st.get('state') != 'running':
                break
            time.sleep(.02)
        self.assertEqual(st['state'], expected)
        if expected == 'done':
            self.assertEqual((st['id'], st['mode']), (job, mode))
        for _ in range(100):
            if not (self.root / 'reports' / f'{job}.{mode}.step').exists():
                break
            time.sleep(.01)

    def deny(self, *args):
        result = self.call('download', *args)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_busy_and_replaced(self):
        hold = self.root / 'hold'
        hold.touch()
        try:
            job = self.start('full')
            self.assertEqual(self.state('start', 'anon'), {'state': 'busy'})
            self.assertEqual(self.state('start', 'full'), {'state': 'busy'})
            self.assertEqual(self.state('status', job, 'full')['state'], 'running')
            self.assertEqual(self.state('status', job, 'anon')['state'], 'idle')
            self.deny(job, 'full')
        finally:
            hold.unlink()
        self.wait(job, 'full')
        self.assertIn('123456789012345', self.call('download', job, 'full').stdout)
        self.deny(job, 'anon')
        self.deny('0' * 32, 'full')
        new = self.start('anon')
        self.assertNotEqual(new, job)
        self.wait(new, 'anon')
        self.deny(job, 'full')
        self.deny(new, 'full')
        text = self.call('download', new, 'anon').stdout
        self.assertTrue(text.startswith(f'5gmodem-report {new} anon\n'))
        self.assertIn('123456xxxxxxxxx', text)
        self.assertNotIn('123456789012345', text)
        other = self.start('full')
        self.wait(other, 'full')
        self.deny(new, 'anon')

    def test_unassigned_pdp_addresses_and_source(self):
        for mode in ('full', 'anon'):
            job = self.start(mode)
            self.wait(job, mode)
            text = self.call('download', job, mode).stdout
            variant = 'Lite' if mode == 'full' else 'Full'
            self.assertIn('OpenWrt · LuCI · ' + variant, text)
            self.assertIn('4.2.0-r1', text)
            (self.root / 'opkg').touch()
            self.assertIn('Firmware: 1.2.3.4', text)
            self.assertIn('+CGDCONT: 0,"IP","example"', text)
            for address in ('198.51.100.40', '192.0.2.3', '203.0.113.8', '203.0.113.1', '192.0.2.53', '2001:db8:'):
                self.assertEqual(address in text, mode == 'full', address)

    def test_no_legacy_or_partial_download(self):
        (self.root / 'diag.txt').write_text('legacy')
        for args in [(), ('bad', 'anon'), ('a' * 32, 'wrong'), ('a' * 32, 'anon')]:
            self.deny(*args)
        (self.root / 'truncate').touch()
        job = self.start('anon')
        self.wait(job, 'anon', 'idle')
        self.deny(job, 'anon')
        self.assertNotIn('/tmp/5gmodem/diag.txt',
                         (ROOT / 'root/usr/share/rpcd/acl.d/luci-app-5gmodem.json').read_text())

    def test_sync_and_broken_filter(self):
        self.assertIn('123456789012345', self.call('run').stdout)
        self.assertIn('123456xxxxxxxxx', self.call('run', 'anon').stdout)
        self.script.write_text(self.script.read_text().replace('_anon_rules() {', '_anon_rules() {\n return 1'))
        job = self.start('anon')
        self.wait(job, 'anon', 'idle')
        self.deny(job, 'anon')
