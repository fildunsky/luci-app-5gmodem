import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_script(self, source, **env):
        result = shell("ucinet_has() { return 1; }\n" + source, dict(PATH=os.environ['PATH'], HDIR=str(self.root), **env))
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return result.stdout.splitlines()

    def session(self, script, **env):
        source = '\n'.join(function(name, 'sessionwatch.sh') for name in (
            'check_one', '_session_address', '_sw_still_noip', '_iface_ip', '_ctx_active', '_modem_ip'
        )).replace('/tmp/5gmodem', '$HDIR').replace('/lib/netifd', '$HDIR/netifd')
        return self.run_script(source + r'''
RES=$HDIR
standby_active() { return 1; }
_now() { echo 10; }
_kernel_proto() { [ "$1" != fibocom ]; }
uci() { case "$3" in *.device) echo /dev/fixture;; *.proto) echo qmi;; esac; }
ifstatus() {
    if [ "$1" = data_6 ] && [ -f "$HDIR/late" ]; then echo child; return; fi
    [ "$1" = data ] || return 1
    case "$STATE" in
        pending) echo '{"up": false,"pending": true}' ;;
        down) echo '{"up": false,"pending": false}' ;;
        *) echo '{"up": true,"pending": false}' ;;
    esac
}
jsonfilter() {
    read -r status
    case "$2" in
        @.up) printf 'true\n%s\n' "${PENDING:-false}" ;;
        @.data.pdp_cid) echo "$CID" ;;
        *ipv4-address*)
            if [ "$status" = child ]; then echo 2001:db8::1
            elif [ "$STATE" = live ]; then echo 192.0.2.3
            else echo fe80::1; fi ;;
    esac
}
_sw_run() {
    [ "$STATE" != late ] || touch "$HDIR/late"
    if [ "$STATE" = lost ]; then echo disconnected; else echo connected; fi
}
_log() { echo "$*"; }
_revive() { echo restart; }
profile_get() { echo r11e; }
at_lock() { :; }
at_unlock() { :; }
at_query() {
    echo "$2" >> "$HDIR/calls"
    case "$2" in
        *CGACT*) printf '+CGACT: 1,0\n+CGACT: 2,%s\n' "${ACTIVE:-1}" ;;
        *CGPADDR=2) printf '+CGPADDR: 2,"%s"\n' "${IP:-192.0.2.3}" ;;
    esac
}
''' + script + '\n:', **env)

    def test_qmi_requires_consecutive_connected_samples(self):
        for state in ('pending', 'down', 'lost'):
            self.assertEqual(self.session('''
for STATE in noip noip "$BREAK" noip; do check_one fixture data qmi ""; done
''', BREAK=state), [])
            flag = self.root / 'sw_qmistuck_data'
            self.assertEqual(flag.read_text(), '1')
            flag.unlink()
        self.assertIn('reinitializing', self.session(
            'for STATE in noip noip noip; do check_one fixture data qmi ""; done')[0])

    def test_recheck_before_recovery(self):
        for pending, state in [('true', 'noip'), ('false', 'late')]:
            self.assertEqual(self.session('''
for STATE in noip noip "$LAST"; do check_one fixture data qmi ""; done
''', PENDING=pending, LAST=state), [])

    def test_actual_data_context_and_unknown_old_session(self):
        cmd = 'STATE=live; check_one fixture data fibocom /dev/null'
        self.assertEqual(self.session(cmd), [])
        self.assertFalse((self.root / 'calls').exists())
        self.assertEqual(self.session(cmd, CID='2'), [])
        self.assertEqual((self.root / 'calls').read_text().splitlines(), ['AT+CGPADDR=2', 'AT+CGACT?'])
        self.assertEqual(self.session(cmd, CID='2', ACTIVE='0'), ['restart'])
        self.assertEqual(self.session(cmd, CID='2', IP='0.0.0.0'), [])
        self.assertEqual(self.session(cmd, CID='2', IP='192.0.2.50'), ['restart'])

    def test_teardown_retries_incomplete_dump_routes_and_dns(self):
        for failure in ('ubus','partial','dns','add','del','read'):
            with self.subTest(failure=failure):
                # Use a separate state directory, never the system resolver.
                source = '\n'.join(function(n, 'health.sh') for n in ('_teardown', '_move_defaults', '_dns_restore'))
                result = self.run_script(source.replace('/tmp/resolv.conf.d/resolv.conf.auto', '$RESOLVER') + r'''
RESOLVER="$HDIR/resolv"
HDIR="$HDIR/state-$FAIL"
mkdir "$HDIR"
: > "$RESOLVER"
echo data > "$HDIR/.dns_data"
[ "$FAIL" = dns ] || echo down > "$HDIR/data"
ubus() { [ "$FAIL" != ubus ] && echo dump; }
jsonfilter() {
    case "$2" in
       *dns-server*) [ "$FAIL" = dns ] || echo 192.0.2.1 ;;
       *) [ "$FAIL" = partial ] || echo data ;;
    esac
}
ucinet_get() { :; }
iface_dev() { echo net; }
base_metric() { echo 10; }
ip() {
    case "$*" in
        '-4 route show default') [ "$FAIL" = read ] && return 1; echo 'default dev net metric 900' ;;
        '-4 route del'*) [ "$FAIL" != del ] ;;
    esac
}
route_add_default() { RAD_METRIC=10; [ "$FAIL" != add ]; }
killall() { :; }
_ev() { :; }
logger() { echo restored; }
_teardown && exit 1
[ -d "$HDIR" ] || exit 2
echo pending
echo down > "$HDIR/data"
FAIL=
_teardown || exit 3
[ ! -d "$HDIR" ]
''', FAIL=failure)
                self.assertEqual(result, ['pending','restored'])

    def test_dns_children_restore_independently(self):
        path = self.root / 'resolv'
        path.write_text('# Interface wan\nnameserver 192.0.2.1\n# Interface data_6\nnameserver 2001:db8::1\n')
        source = '\n'.join(function(name, 'health.sh') for name in ('_dns_demote', '_dns_restore'))
        result = self.run_script(source.replace('/tmp/resolv.conf.d/resolv.conf.auto', str(path)) + r'''
_HDUMP=fixture
killall() { echo reload; }
_ev() { :; }
jsonfilter() { case "$2" in *data_6*) echo 2001:db8::1;; esac; }
_dns_demote data
[ -f "$HDIR/.dns_data" ] && ! grep -q data_6 "$HDIR/resolv" || exit 1
printf '# Interface data_4\nnameserver 192.0.2.2\n' >> "$HDIR/resolv"
_dns_restore data
_dns_restore data
''')
        self.assertEqual(result, ['reload', 'reload'])
        self.assertEqual(path.read_text().count('nameserver'), 3)
        self.assertEqual(path.read_text().count('2001:db8::1'), 1)
        self.assertFalse((self.root / '.dns_data').exists())

    def test_v6_only_child_bound_probes(self):
        source = function('_global_ipv6', 'health.sh') + '\n' + function('iface_dev', 'health.sh') + '\n' + function('probe_dev', 'health.sh')
        result = self.run_script(source + r'''
jsonfilter() { case "$2" in *data_6*) echo net6;; esac; }
ip() { [ "$1" != -6 ] || echo ' inet6 2001:db8::2/64 scope global'; }
ping() { echo "$*" >> "$HDIR/calls"; }
curl() { echo "$*" >> "$HDIR/calls"; echo 0.012000; }
H_TGT=192.0.2.1
probe_dev "$(iface_dev data)" || exit 1
echo "$H_MS"
cat "$HDIR/calls"
''')
        self.assertEqual(result[0], '12')
        self.assertTrue(result[1].startswith('-6 -I net6 '))
        self.assertIn('--interface if!net6', result[-1])
        self.assertIn('https://[2a02:6b8::feed:0ff]/', result[-1])
