"""Simulate delayed, stale, filtered and replaced FM350 links after GTACT."""
from pathlib import Path
import tempfile
import unittest

from test_radio_reconnect import WORKERS
from test_runtime_audit import shell


STUBS = r"""
_bs_am=1-2 _bs_sec=m_1_2 _AVIDPID=0e8d7127 _sbg_how=mode
_DEVICE=/dev/ttyUSB7 PROFILE_PROTO=fibocom
tty_usbpath() { echo 1-2; }
readlink() { echo "/usb/${path:-1-2}/1-2:1.0"; }
uci() {
    case "$3" in
      5gmodem.m_1_2.network) echo wan2 ;;
      network.wan2.modem_path) echo 1-2 ;;
      network.wan2.proto) echo fibocom ;;
      network.wan2.auto) echo "${auto:-1}" ;;
      5gmodem.health.targets) echo 192.0.2.1 ;;
    esac
}
ifstatus() { [ "$1" = wan2 ] && echo status; }
jsonfilter() {
    cat >/dev/null
    case "$2" in
        @.proto) printf 'fibocom\ntrue\n' ;;
        @.pending) echo "${pending:-false}" ;;
        @.up) echo true ;;
        @.l3_device) echo wwan2 ;;
        *ipv4-address*) echo 192.0.2.11 ;;
    esac
}
curl() { echo "$*" >> tcp; [ "$traffic" = tcp ] && echo 0.125000; }
ip() { [ "$v6" = yes ] && echo "inet6 2001:db8::1/64 scope global"; }
ping() { echo "$*" >> probes; [ "$traffic" = ok ]; }
at_query() {
    echo "$2" >> queries
    [ "$reply_ip" = empty ] || echo "+CGPADDR: 1,\"$reply_ip\",\"::\""
}
logger() { :; }
ubus() { echo "$2 $3" >> cycles; }
sleep() {
    [ "$1" = 5 ] || return 0
    ticks=$((ticks+1))
    [ "$ticks" = 2 ] || return 0
    case "$change" in
        replaced) echo 9 > devnum ;;
        superseded) echo other > "$_ri_token" ;;
        working) traffic=ok ;;
        fresh) reply_ip=192.0.2.11 ;;
        manual) auto=0 ;;
    esac
}
echo 8 > devnum
reply_ip=192.0.2.22
"""


class FM350Reconnect(unittest.TestCase):
    def simulate(self, scenario='', count=0):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = WORKERS.replace('/tmp/5gmodem/', tmp + '/').replace(
                '/sys/bus/usb/devices/$_bs_am/devnum', tmp + '/devnum')
            result = shell(f'cd {tmp}\n' + script + STUBS + scenario + """
_ri_claim && [ "$_ri_gen" = 8 ] && _ri_fm_check
""")
            self.assertEqual(result.returncode, 0, result.stderr)
            def lines(name):
                return (root / name).read_text().splitlines() if (root / name).exists() else []
            self.assertEqual(lines('cycles'), ['network.interface.wan2 down', 'network.interface.wan2 up'] * count)
            for args in lines('probes'):
                self.assertEqual(args, '-I wwan2 -c 1 -W 2 192.0.2.1')
            for args in lines('tcp'):
                self.assertIn('--interface if!wwan2 ', args)
            self.assertTrue(set(lines('queries')) <= {'AT+CGPADDR=1'})
            return len(lines('probes'))

    def test_persistent_mismatch_one_retry(self):
        self.assertGreater(self.simulate(count=1), 2)

    def test_filtered_transient_busy_or_manual(self):
        for state in ('reply_ip=192.0.2.11', 'reply_ip=empty', 'v6=yes', 'reply_ip=192.0.2.3x', 'change=working', 'change=fresh',
                      'change=manual', 'change=superseded', 'change=replaced'):
            with self.subTest(state=state):
                self.simulate(state)

    def test_filtered_ping_with_working_tcp(self):
        self.assertEqual(self.simulate('traffic=tcp'), 1)

    def test_pending_or_sibling(self):
        for state in ('pending=true', 'path=1-1'):
            self.assertEqual(self.simulate(state), 0)
