"""Private proc and command fixtures. Never talk to a real WDM port."""
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from test_runtime_audit import SHARE, function, shell


class ProxyGuard(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.unix = self.root / 'unix'
        self.calls = self.root / 'calls'
        self.guard = self.root / 'mbim-client.sh'
        self.guard.write_text((SHARE / self.guard.name).read_text().replace(
            '/tmp/5gmodem', folder.name).replace('/proc/net/unix', str(self.unix)))
        for cmd in ('mbimcli', 'qmicli'):
            exe = self.root / cmd
            exe.write_text('''#!/bin/sh
# The reader lock must still be held after exec.
if flock -n mbimp-clients.lock true; then exit 7; fi
echo "${0##*/} $*" >> calls
''')
            exe.chmod(0o755)
        self.listener = '00: 00000002 00000000 00010000 0001 01 123 @mbim-proxy\n'

    def client(self, *args):
        return subprocess.run(['busybox', 'ash', self.guard, *args], cwd=self.root, timeout=3,
                              env=dict(os.environ, PATH=str(self.root) + ':' + os.environ['PATH'])).returncode

    def test_require_listening_socket_even_on_disconnect(self):
        for row in ('', self.listener.replace('00010000', '00000000'), self.listener.replace('mbim', 'qmi')):
            self.unix.write_text(row)
            self.assertNotEqual(self.client('-p', '--disconnect=0'), 0)
            self.assertNotEqual(self.client('--qmi', '-p', '--device-open-mbim'), 0)
        self.assertFalse(self.calls.exists())

    def test_readers_can_overlap_but_cannot_race_release(self):
        self.unix.write_text(self.listener)
        with (self.root / 'mbimp-clients.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertNotEqual(self.client('-p', '--disconnect=0'), 0)
            self.assertFalse(self.calls.exists())
            fcntl.flock(lock, fcntl.LOCK_SH)
            self.assertEqual(self.client('-p', '--query-device-caps'), 0)
        self.assertEqual(self.client('--qmi', '-p', '--device-open-mbim'), 0)
        self.assertEqual(self.calls.read_text().splitlines(),
                         ['mbimcli -p --query-device-caps', 'qmicli -p --device-open-mbim'])

    def test_shared_profiles_and_foreign_models(self):
        source = f'_catalog_dir="{SHARE}/modem"\n. "$_catalog_dir/catalog.sh"\n'
        source += function('_vendor_by_vid', 'lib.sh') + '\n' + function('_model_vendor_ok', 'lib.sh')
        result = shell(source + """
for pid in 00b3 00b7 00b8 00b9 00f1 00f2 00f3 00f4; do
    _model_vendor_ok 'DELL T99W175' "1e2d:$pid" || exit 1
    _model_vendor_ok 'Foxconn T99W175' "1e2d:$pid" || exit 2
    if [ "$pid" != 00b7 ]; then
        ! _model_vendor_ok 'Huawei E3372' "1e2d:$pid" || exit 7
    fi
done
_model_vendor_ok 'Compal RXM-G1' 1e2d:00b7 || exit 3
_model_vendor_ok 'Thales MV31-W' 1e2d:ffff || exit 4
! _model_vendor_ok 'DELL T99W175' 1e2d:ffff || exit 5
! _model_vendor_ok 'DELL T99W175' 12d1:ffff || exit 6
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_hotplug_burst_keeps_one_waiter_and_one_followup(self):
        case = (SHARE / 'health.sh').read_text().split('\nevent)\n')[1].split('\ndnsfix)')[0]
        case = case.replace('/tmp/5gmodem', str(self.root))
        event = self.root / 'event'
        event.write_text('''H_EN=1
HDIR=$PWD
standby_active() { return 1; }
wan_nets() { echo "wan wwan"; }
uptime_s() { echo 10; }
_watchdog_round() { echo round >> rounds; }
case "$1" in event)
''' + case + '\nesac\n')
        def launch(iface):
            return subprocess.Popen(['busybox', 'ash', event, 'event', iface], cwd=self.root)
        with (self.root / 'health.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            workers = [launch('wan' if i % 2 else 'wwan') for i in range(8)]
            for _ in range(200):
                if sum(p.poll() is None for p in workers) <= 1:
                    break
                time.sleep(.01)
            waiting = sum(p.poll() is None for p in workers)
        for p in workers:
            self.assertEqual(p.wait(timeout=3), 0)
        self.assertEqual(waiting, 1)
        self.assertEqual(launch('wwan').wait(timeout=3), 0)
        self.assertEqual(len((self.root / 'rounds').read_text().splitlines()), 2)
