import contextlib
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class SmsStorage(unittest.TestCase):
    def run_storage(self, scenario, temp):
        worker = temp / 'sms_tool'
        worker.write_text(r'''#!/bin/sh
printf '%s\n' "$4" >> "$FIXTURE/commands"
if [ "$SCENARIO" = stalled ]; then
    trap '' TERM
    for fd in 5 6 7 8 9 1000; do
        [ ! -e "/proc/$$/fd/$fd" ] || printf '%s\n' "$fd" >> "$FIXTURE/inherited"
    done
    sleep 20 &
    printf '%s\n' "$!" > "$FIXTURE/descendant"
    wait
fi
[ "$4" = SM ] || exit 1
printf '%s\n' 'Storage type: SM, used: 0, total: 20'
''')
        worker.chmod(0o755)
        source = '\n'.join(function(name, 'lib.sh') for name in (
            'sms_storage_capacity', 'set_sms_storage',
        )).replace('/tmp/5gmodem/', str(temp) + '/')
        return shell(source + r'''
hl_web_port() { return 1; }
sms_sim_only_storage() { return 1; }
logger() { :; }
sleep_tick_init() { _SLEEP_TICK=0.05; _TICKS_PER_SEC=1; }
sleep() { [ "$1" = 3 ] || busybox sleep "$1"; }
uci() {
    case "$*" in
        '-q get 5gmodem.sms') echo sms ;;
        '-q get 5gmodem.sms.storage') echo ME ;;
        '-q get 5gmodem.@5gmodem[0].active_modem') echo 2-1 ;;
        '-q get 5gmodem.m_2_1.vidpid') echo 1e0e:9001 ;;
        '-q set 5gmodem.sms.storage='*) printf '%s\n' "$3" >> "$FIXTURE/uci" ;;
    esac
}
sms_apply_cpms() {
    printf '%s\n' "$2" >> "$FIXTURE/apply"
    [ "$2" = SM ] && echo 'SM|SM'
}
exec 5>"$FIXTURE/5" 6>"$FIXTURE/6" 7>"$FIXTURE/7" 8>"$FIXTURE/lock" 9>"$FIXTURE/9" 1000>"$FIXTURE/1000"
flock -n 8 || exit 2
set_sms_storage /dev/null
status=$?
exec 8>&-
exit "$status"
''', dict(os.environ, FIXTURE=str(temp), SCENARIO=scenario,
          PATH=str(temp) + ':' + os.environ['PATH']))

    def test_stalled_status_aborts_pass_and_releases_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            try:
                result = self.run_storage('stalled', temp)
                self.assertEqual(result.returncode, 124, result.stderr)
                self.assertEqual((temp / 'commands').read_text().splitlines(), ['ME'])
                self.assertFalse((temp / 'apply').exists())
                self.assertFalse((temp / 'uci').exists())
                self.assertFalse((temp / 'inherited').exists())
                self.assertFalse(list(temp.glob('bounded.*')))

                descendant = int((temp / 'descendant').read_text())
                os.kill(descendant, 0)
                lock = subprocess.run(['flock', '-n', temp / 'lock', 'true'],
                                      capture_output=True, text=True, timeout=2)
                self.assertEqual(lock.returncode, 0, lock.stderr)
            finally:
                if (temp / 'descendant').exists():
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(int((temp / 'descendant').read_text()), signal.SIGKILL)

    def test_completed_unsupported_storage_keeps_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            result = self.run_storage('unsupported', temp)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((temp / 'commands').read_text().splitlines(), ['ME', 'SM', 'ME', 'ME'])
            self.assertEqual((temp / 'apply').read_text().splitlines(), ['ME', 'SM'])
            self.assertEqual((temp / 'uci').read_text(), '5gmodem.sms.storage=SM\n')


class SmsReceiveStorage(unittest.TestCase):
    def test_only_confirmed_sim_reception_is_cached_per_tty_node(self):
        helper = function('sms_sim_only_storage', 'lib.sh')
        helper = helper.replace('/sys/bus/usb/devices', '$FIXTURE/sys').replace('/tmp/5gmodem', '$FIXTURE/runtime')
        for reply, confirmed in (
            ('+CPMS: ("SM"),("SM"),("SM")', True),
            ('+CPMS: ("ME","SM"),("SM"),("SM")', True),
            ('+CPMS: ("SM","ME"),("SM"),("SM","ME")', False),
            ('+CPMS: ("SM"),("SM"),("ME")', False),
            ('+CPMS: ("ME"),("SM"),("SM")', False),
            ('+CPMS: ("SM"),("SM")', False),
            ('ERROR', False),
            ('', False),
        ):
            with self.subTest(reply=reply), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                device = root / 'sys/2-1'
                device.mkdir(parents=True)
                for name, value in (('idVendor', '1234'), ('idProduct', '7127')):
                    (device / name).write_text(value + '\n')
                (root / 'ttyUSB3').symlink_to('/dev/null')
                (root / 'tty-id').write_text('1:3:100\n')
                result = shell(helper + r'''
port="$FIXTURE/ttyUSB3"
is_devpath() { [ "$1" = "$port" ]; }
stat() { cat "$FIXTURE/tty-id"; }
tty_usbpath() { echo 2-1; }
hl_web_port() { return 1; }
mm_assembling() { return 1; }
at_long_busy() { return 1; }
at_query() { [ "$2" = 'AT+CPMS=?' ] && [ -n "$REPLY" ] && printf '%s\n' "$REPLY"; }
sms_sim_only_storage "$port" probe; echo "probe=$?"
sms_sim_only_storage "$port"; echo "cache=$?"
echo 1:3:101 > "$FIXTURE/tty-id"
sms_sim_only_storage "$port"; echo "new-device=$?"
sms_sim_only_storage "$port" learn; echo "generic-learn=$?"
echo 0e8d > "$FIXTURE/sys/2-1/idVendor"
sms_sim_only_storage "$port" learn
sms_sim_only_storage "$port"; echo "fm350-learned=$?"
''', env=dict(os.environ, FIXTURE=directory, REPLY=reply))
                rc = 0 if confirmed else 1
                self.assertEqual(result.stdout, f'probe={rc}\ncache={rc}\nnew-device=1\ngeneric-learn=1\nfm350-learned=0\n')

    def test_confirmed_sim_only_uses_sim_without_changing_shared_preference(self):
        result = shell(function('set_sms_storage', 'lib.sh') + r'''
hl_web_port() { return 1; }
sms_tool() { :; }
sms_sim_only_storage() { [ "$2" = probe ]; }
sms_apply_cpms() { echo "$2" >&2; [ "$2" = SM ] && echo 'SM|SM'; }
uci() {
    case "$*" in
        '-q get 5gmodem.sms') echo sms ;;
        '-q get 5gmodem.sms.storage') echo ME ;;
        '-q get 5gmodem.sms.storage_touched') echo 1 ;;
        '-q set 5gmodem.sms.storage=SM'|'-q commit 5gmodem') echo "$*" ;;
    esac
}
set_sms_storage /dev/null
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'SM\n')

    def test_archive_and_live_inbox_use_the_same_confirmed_sim_storage(self):
        bridge = (SHARE / 'smsbridge.sh').read_text()
        policy = bridge.split('\n_SMS_SIM_ONLY=""\n', 1)[1].split('\nif [ "$BOX" = "queue-run" ]', 1)[0]
        self.assertLess(bridge.index('_SMS_SIM_ONLY=""'), bridge.index('_live_fresh && _LIVE_HIT=1'))
        for box, proxy_mm, expected in (
            ('recv', '0', 'SM|1\n'),
            ('archive-run', '0', 'SM|1\n'),
            ('status', '0', 'SM|1\n'),
            ('recv', '1', 'ME|\n'),
        ):
            with self.subTest(box=box, proxy_mm=proxy_mm):
                result = shell(r'''
_via_mm() { return 1; }
_port_proxy_mm() { [ "$PROXY_MM" = 1 ]; }
sms_sim_only_storage() { [ "$1" = /dev/ttyUSB3 ]; }
STORE=ME; PORT=/dev/ttyUSB3
''' + policy + '\nprintf "%s|%s\\n" "$STORE" "$_SMS_SIM_ONLY"',
                               env=dict(os.environ, BOX=box, PROXY_MM=proxy_mm))
                self.assertEqual(result.stdout, expected)
