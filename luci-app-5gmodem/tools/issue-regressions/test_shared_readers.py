"""Queue, cache and connection generation checks with two independent devices."""
import json
from pathlib import Path
import tempfile
import unittest

from test_mbim_dns import STUBS
from test_runtime_audit import ROOT, SHARE, function, shell


class SharedReaders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def script(self, code):
        result = shell(('D=/tmp/5gmodem\n' + code).replace('/tmp/5gmodem', str(self.tmp)))
        self.assertEqual(result.stderr, '')
        self.assertEqual(result.returncode, 0)
        return result.stdout.strip()

    def test_gps_rechecks_owner_after_waiting_for_port_lock(self):
        code = function('at_query','lib.sh') + r"""
AT_LOCK_FD=8 AT_TARGET_PATH=1-1 AT_TARGET_DEVNUM=3
at_lock() { echo locked >> "$D/log"; }
at_unlock() { echo released >> "$D/log"; }
tty_usbpath() { echo "$OWNER"; }
modem_generation() { echo 4; }
sms_tool() { echo unexpected >> "$D/log"; }
for OWNER in 1-2 1-1; do
    at_query /dev/null AT 1 1 2>/dev/null && exit 1
done
cat "$D/log"
"""
        self.assertEqual(self.script(code).splitlines(), ['locked','released']*2)

    def test_console_never_replays_even_after_busy_or_replacement(self):
        tail = (SHARE/'atcmd.sh').read_text().split('\nAT_REQUIRE_LOCK=1\n')[1]
        script = function('at_query', 'lib.sh') + r"""
AT_LOCK_FD=8
AT_REQUIRE_LOCK=1
TMO=1 CMD=AT
at_lock() { [ "$1" != /dev/null ]; }
at_unlock() { :; }
sleep_tick_init() { _TICKS_PER_SEC=10; _SLEEP_TICK=0.1; }
sms_tool() { echo "$2" >> "$D/sent"; echo OK; }
request() (
    PORT=$1
    AT_PORT_INSTANCE=$2
""" + tail + """
)
request /dev/null "" 2>"$D/error"; echo $?
request /dev/zero changed 2>"$D/changed"; echo $?
request /dev/zero "$(ls -i /dev/zero)"; echo $?
"""
        self.assertEqual(self.script(script), "2\n1\nOK\n0")
        self.assertEqual((self.tmp/'error').read_text().strip(), 'port busy')
        self.assertEqual((self.tmp/'sent').read_text(), '/dev/zero\n')

    def test_hilink_simultaneous_readers_and_invalid_refresh(self):
        source = (SHARE/'5gmodem.sh').read_text()
        block = source[source.index('\n\t_hl_cache="/tmp/5gmodem/hilink_metrics_$_MKEY"'):].split('\nfi\n', 1)[0]
        stub = self.tmp/'hilink.sh'
        stub.write_text("""#!/bin/sh
d=${0%/*}
echo "$2" >> "$d/queries"
touch "$d/started.$2"
for i in 1 2 3 4 5 6 7 8 9 10; do
    [ -f "$d/started.a" ] && [ -f "$d/started.b" ] && break
    sleep 0.05
done
[ -f "$d/started.a" ] && [ -f "$d/started.b" ] || exit 1
sleep 0.1
[ ! -f "$d/fail" ] || { echo '{bad}'; exit 0; }
[ ! -f "$d/swap" ] || echo 7 > "$d/usb/$2/devnum"
printf '{"rx":0,"iface":"%s"}\\n' "$2"
""")
        stub.chmod(0o755)
        for key in ('a', 'b'):
            node = self.tmp/'usb'/key
            node.mkdir(parents=True)
            (node/'devnum').write_text('2\n')
        code = '\n'.join(function(name, '5gmodem.sh') for name in ('_hl_instance', '_hl_fresh', '_publish_locked', '_publish_snapshot', '_snapshot_current'))
        code += r"""
RES=$D
uptime_s() { echo "$NOW"; }
jsonfilter() { if [ "$2" = @ ]; then grep -q '"iface":'; else cat >/dev/null; fi; }
uci() { :; }
_active_onbus() { echo 1; }
_history_record() { echo "$_MKEY" >> "$D/history"; }
read_modem() (
_MKEY=$1; _POLL_AM=$1; _hl_sec=m_$1; CACHE=$D/$1; STAMP=$D/$1.time
""" + block + r"""
)
NOW=100
for n in 1 2 3 4; do read_modem a > "$D/result$n" & done
read_modem b > "$D/resultb" & wait
read_modem a >/dev/null
NOW=108
touch "$D/fail"
read_modem a > "$D/stale"
NOW=131
read_modem a > "$D/expired"
rm "$D/fail"; touch "$D/swap"
read_modem b > "$D/replaced"
"""
        self.script(code.replace('/sys/bus/usb/devices', str(self.tmp/'usb')))
        self.assertEqual(sorted((self.tmp/'queries').read_text().splitlines()), list('aaabb'))
        self.assertEqual(sorted((self.tmp/'history').read_text().splitlines()), ['a', 'b'])
        for i in ('1','2','3','4','b'):
            self.assertEqual(json.loads((self.tmp/('result'+i)).read_text())['iface'], 'b' if i == 'b' else 'a')
        self.assertEqual(json.loads((self.tmp/'stale').read_text())['iface'], 'a')
        self.assertIn('error', json.loads((self.tmp/'expired').read_text()))
        self.assertEqual(json.loads((self.tmp/'replaced').read_text()), {})
        self.assertEqual((self.tmp/'b.time').read_text().strip(), '100')

    def test_mbim_generation_child_events_legacy_and_ipv6(self):
        hook = (ROOT/'root/etc/hotplug.d/iface/60-5gmodem-health').read_text()
        event = hook[hook.index('case "$INTERFACE"'):hook.index('( /usr/share/5gmodem/health.sh event')]
        for ipv6 in (False, True):
            with self.subTest(ipv6=ipv6):
                stubs = STUBS
                if ipv6:
                    stubs = stubs.replace('tmodem_4', 'tmodem_6').replace('ipv4-address','ipv6-address')
                    stubs = stubs.replace('10.0.0.56','2001:db8::1').replace('ipv4dnsserver: 10.0.53.', 'ipv6dnsserver: 2001:db8::')
                result = self.script(stubs + function('mbim_lost_dns','lib.sh') + """
event() {
""" + event + """
}
echo "- 192.0.2.1" > "$D/mbimdns.tmodem"
echo unrelated > "$D/mbimdns.other"
INTERFACE=tmodem; event
mbim_lost_dns tmodem; echo
logread() { echo 'netifd: tmodem (300): ipv4dnsserver: 192.0.2.53'; }
mbim_lost_dns tmodem; echo
INTERFACE=tmodem_""" + ('6' if ipv6 else '4') + """
event
mbim_lost_dns tmodem; echo
cat "$D/mbimdns.other"
""")
                first = '2001:db8::1 2001:db8::2' if ipv6 else '10.0.53.1 10.0.53.2'
                self.assertEqual(result.splitlines(), [first, first, '192.0.2.53', 'unrelated'])

    def test_mbim_background_disabled_and_generation_change(self):
        code = STUBS + function('mbim_lost_dns','lib.sh') + r"""
MODE=nolog
at_query() { touch "$D/at"; }
mbim_lost_dns tmodem || echo skip
logread() { echo next > "$D/mbimdns.tmodem.session"; echo 'netifd: tmodem (7): ipv4dnsserver: 192.0.2.5'; }
mbim_lost_dns tmodem || echo skip
"""
        self.assertEqual(self.script(code.replace('*.at_port)', '*.no_at) echo 1 ;; *.at_port)')), 'skip\nskip')
        self.assertFalse((self.tmp/'at').exists())

    def test_ussd_timeout_capability_and_single_send(self):
        source = (SHARE/'ussd.sh').read_text()
        attempt = source[source.index('\t_try() {'):].split('\n\tNEED3G=', 1)[0]
        code = r"""
PORT=/dev/null; CODE=TEST; USSD_WAIT=45
_ussd_present() { return 0; }
uci() { :; }
at_lock() { :; }
at_unlock() { :; }
sleep() { /bin/sleep 0.01; }
sms_tool() {
    if [ "$1" = -h ]; then [ "$NEW" = 1 ] && echo ' -t <seconds> wait'; return 1; fi
    echo "$*" >> "$D/log"
    case " $* " in *" -t 43 "*) deadline=43 ;; *) deadline=10 ;; esac
    [ "$DELAY" -gt "$deadline" ] || echo ok
}
""" + attempt + r"""
for NEW in 0 1; do
    for DELAY in 9 12 46; do _try; echo "${OUT:-timeout}"; done
done
"""
        self.assertEqual(self.script(code).splitlines(), ['ok','timeout','timeout','ok','ok','timeout'])
        calls = (self.tmp/'log').read_text().splitlines()
        self.assertEqual(len(calls), 6)
        self.assertTrue(all(' -t ' not in line for line in calls[:3]))

    def test_recover_after_no_response_and_protect_external_lock_during_trial(self):
        src = f"RES={SHARE/'modemband'}\n" + r"""
. "$RES/_quectel_common"
_DEVICE=/dev/null
sms_tool() {
    if [ -f "$D/ready" ]; then echo '+QNWLOCK: "common/4g",1,1749,0'; fi
}
getcelllock
touch "$D/ready"
getcelllock
CELL_TRIAL_OWNER=1
_qnl_can_write cell 1860 1 || echo protected
"""
        self.assertEqual(self.script(src).splitlines(), ['unknown readonly', 'cell 1749 0', 'protected'])

    def test_explicit_suffixed_interface_is_independent(self):
        hook = (ROOT/'root/etc/hotplug.d/iface/60-5gmodem-health').read_text()
        event = hook[hook.index('case "$INTERFACE"'):hook.index('( /usr/share/5gmodem/health.sh event')]
        dnsfix = (SHARE/'health.sh').read_text().split('\ndnsfix)\n')[1].split('exit 0')[0]
        src = STUBS.replace('*network.tmodem.proto)', '*network.tmodem.proto|*network.tmodem_6.proto)')
        src += 'INTERFACE=tmodem_6\necho original > "$D/mbimdns.tmodem.session"\n' + event
        src += 'cat "$D/mbimdns.tmodem.session"\ntest -s "$D/mbimdns.tmodem_6.session" && echo new\n'
        src += 'mbim_dns_fix() { echo "$1"; }\nset -- dnsfix "$INTERFACE"\n' + dnsfix
        self.assertEqual(self.script(src).splitlines(), ['original', 'new', 'tmodem_6'])

    def test_mbim_never_queries_at_port_reused_by_another_modem(self):
        src = STUBS.replace('*.at_port) echo /dev/null', '*.modem_path) echo 1-2 ;; *.at_port) echo /dev/ttyUSB2')
        src += function('mbim_lost_dns','lib.sh') + r"""
MODE=nolog
ls() { echo "123 $2"; }
tty_usbpath() { echo 1-3; }
at_query() { touch "$D/at"; }
mbim_lost_dns tmodem || echo skip
"""
        self.assertEqual(self.script(src), 'skip')
        self.assertFalse((self.tmp/'at').exists())

    def test_mbim_uses_unique_owner_when_old_modem_still_references_network(self):
        src = STUBS + function('uplink_modem_owner','lib.sh') + '\n' + function('mbim_lost_dns','lib.sh')
        src += r"""
MODE=nolog
uplink_modem_map() { echo "tmodem=m_old tmodem=m_new"; }
usb_path_present() { [ "$1" = 1-2 ] || [ "$BOTH" = 1 ]; }
uci5g_get() {
    case "$1.$2" in m_new.path) echo 1-2 ;; m_old.path) echo 1-1 ;; esac
}
uci() {
    case "$*" in
        *tmodem.proto) echo mbim ;;
        *m_new.at_port) echo /dev/ttyUSB3 ;;
        *m_old.at_port) echo /dev/ttyUSB2 ;;
        *m_new.path) echo 1-2 ;;
        *m_old.path) echo 1-1 ;;
    esac
}
ls() { echo "123 $2"; }
tty_usbpath() { echo 1-2; }
at_query() {
    echo "$1" >> "$D/calls"
    echo '+CGCONTRDP: 1,5,"test","10.0.0.56.255.255.255.0","","192.0.2.1",""'
}
mbim_lost_dns tmodem; echo
BOTH=1
mbim_lost_dns tmodem || echo skip
"""
        self.assertEqual(self.script(src).splitlines(), ['192.0.2.1', 'skip'])
        self.assertEqual((self.tmp/'calls').read_text().splitlines(), ['/dev/ttyUSB3'])
