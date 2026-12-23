"""Exercise the shared OpenWrt init script without a real procd or modem."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2] / 'root'
SHARE = ROOT / 'usr/share/5gmodem'


class InhibitService(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.init = (ROOT / 'etc/init.d/5gmodem-mm-inhibit').read_text()
        self.init = self.init.replace('. /usr/share/5gmodem/netonly.sh', ':')
        watch = (SHARE / 'sessionwatch.sh').read_text()
        self.tick = watch[watch.index('_sw_mm_package()'):watch.rindex('case "$1" in')]
        self.tick = self.tick.replace('/etc/init.d/5gmodem-mm-inhibit', './svc')
        svc = self.directory / 'svc'
        svc.write_text("""#!/bin/sh
echo "$1" >> calls
case "$1" in
 enabled) test ! -f disabled ;;
 running) test -f running ;;
esac
""")
        svc.chmod(0o755)

    def shell(self, script):
        script = script.replace('/usr/sbin/ModemManager', './ModemManager')
        result = subprocess.run(['sh', '-c', script], cwd=self.directory,
                                capture_output=True, text=True, timeout=4)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_boot_without_package_then_install_and_network_only(self):
        lines = self.shell(self.init + """
netonly_active() { test -f netonly; }
procd_open_instance() { echo open; }
procd_set_param() { echo "$*"; }
procd_close_instance() { echo close; }
start_service
touch ModemManager
start_service
chmod +x ModemManager
echo installed
start_service
touch netonly
start_service
""")
        self.assertEqual(lines, ['installed', 'open',
                         'command /usr/share/5gmodem/mm-inhibit.sh',
                         'respawn', 'stdout 0', 'stderr 0', 'close'])

    def test_install_remove_reinstall_and_stable_ticks(self):
        self.assertEqual(self.shell(self.tick + """
_sw_mm_installed=0
_sw_mm_package
_sw_mm_package
touch ModemManager && chmod +x ModemManager
_sw_mm_package
_sw_mm_package
rm ModemManager
_sw_mm_package
_sw_mm_package
touch ModemManager && chmod +x ModemManager
_sw_mm_package
cat calls
"""), ['enabled', 'running', 'start', 'stop', 'enabled', 'running', 'start'])

    def test_does_not_restart_running_or_disabled_service(self):
        self.assertEqual(self.shell(self.tick + """
touch ModemManager running && chmod +x ModemManager
_sw_mm_installed=0
_sw_mm_package
touch disabled
_sw_mm_installed=0
_sw_mm_package
cat calls
"""), ['enabled', 'running', 'enabled'])

    def test_worker_exits_when_binary_disappears(self):
        worker = (SHARE / 'mm-inhibit.sh').read_text().split('\n*)\n\t_last_pid=')[-1]
        script = """
pidof() { return 1; }
inhibit_pass() { echo check; }
mm_recover_missing() { echo recover; }
sleep() { echo sleep; rm -f ModemManager; }
worker() {
case "" in
*) _last_pid=""" + worker + """
}
worker
touch ModemManager && chmod +x ModemManager
worker
"""
        self.assertEqual(self.shell(script), ['check', 'recover', 'sleep'])
