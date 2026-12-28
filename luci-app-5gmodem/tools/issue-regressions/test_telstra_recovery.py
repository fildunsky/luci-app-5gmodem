"""Exercise the native recovery branch under ash with no network or device access."""
import os
import tempfile
import unittest
from pathlib import Path

from test_runtime_audit import function, shell


class TelstraRecovery(unittest.TestCase):
    def exercise(self, script='', **options):
        with tempfile.TemporaryDirectory() as tmp:
            src = '\n'.join(function(name, 'health.sh') for name in
                            ('heal', '_heal_telstra', '_telstra_session', 'judge'))
            src += '\n' + function('uplink_manual_blocked', 'lib.sh')
            src = src.replace('/sys/class/net/', '$HDIR/.net/').replace('/tmp/5gmodem/health.', '$HDIR/.')
            src = src.replace('/tmp/5gmodem/metrics_ccci_.json', '$HDIR/.snapshot')
            # Strict ash builds reject hyphens in shell function names.
            src = src.replace("telstra-cli ", "mock_telstra_cli ")
            src += r"""
CFG=5gmodem H_HEAL=1 H_HEALWIFI=0 H_FAILN=3 H_OKN=5 H_PG=1
GONE_HEAL_MIN=180 HEAL_MAX=6 HEAL_COOLDOWN=300
clock_now=1000
mkdir -p "$HDIR/.net/ccmni1/statistics"
echo 1 > "$HDIR/.net/ccmni1/carrier"
rx() { echo "$1" > "$HDIR/.net/ccmni1/statistics/rx_packets"; }
rx 10
echo "down 3 0 0 900" > "$HDIR/wan"
_ev() { :; }
fg360_native() { return 0; }
fg360_native_iface() { echo wan; }
fg360_telstra() { test -z "$STOCK"; }
uptime_s() { echo "$clock_now"; }
sec_for_iface_h() { echo m_ccci; }
uci() { case "$3" in
    *.path) echo "${PATH_ID-ccci}";;
    *.heal) echo "$CAP";;
    *.auto) echo "$AUTO";;
    *.airplane) echo "$AIR";;
    *.disabled) echo "$DISABLED";;
esac; }
probe_proxy() { test -n "$PROXY"; }
standby_active() { test -n "$STANDBY"; }
cell_trial_active() { test -n "$TRIAL"; }
iface_dev() { echo ccmni1; }
iface_up_or_dialing() { test -n "$DIALING"; }
jsonfilter() { if [ "$1" = -i ]; then cat "$2"; else cat; fi; }
[ -z "$SWAP" ] || echo "$SWAP" > "$HDIR/.snapshot"
[ -z "$EARLY" ] || echo "up 1 0 0 900" > "$HDIR/wan"
ubus() {
    case "$3" in
        status) echo "${STATUS-telstra true false true ccmni1 600}";;
        down) echo "$2 down" >> "$HDIR/.calls"; test -z "$REJECT";;
        up) echo "$2 up" >> "$HDIR/.calls"; test -z "$FAIL_UP";;
        *) echo "unexpected $*";;
    esac
}
mock_telstra_cli() {
    [ -z "$BUSY" ] || return 75
    if [ -n "$TRAFFIC" ]; then rx 11; fi
    if [ -n "$RESTART" ]; then echo 0 > "$HDIR/.net/ccmni1/carrier"; fi
    echo "MIPC_NW_REGISTER_STATE_${REG-HOME}"
}
heal
clock_now=1061
""" + script + '\nheal\n'
            result = shell(src, dict(os.environ, HDIR=tmp, **options))
            self.assertEqual(result.stderr, '')
            self.assertEqual(result.stdout, '')
            calls = Path(tmp)/".calls"
            return (calls.read_text().splitlines() if calls.exists() else []), (Path(tmp)/'wan.heal').exists()

    def test_swap_only_recovers_failed_old_session(self):
        failed = 'clock_now=1020; echo "down 3 0 0 1019" > "$HDIR/wan"'
        old = 'telstra true false true ccmni1 90'
        self.assertEqual(self.exercise(failed, SWAP='990', EARLY='1', STATUS=old),
                         (['network.interface.wan down', 'network.interface.wan up'], True))
        for swap in ('', 'bad', '500', '1050'):
            self.assertEqual(self.exercise(failed, SWAP=swap, EARLY='1', STATUS=old), ([],False))
        for flag in ('BUSY','TRAFFIC','DISABLED','STANDBY','TRIAL','AIR'):
            self.assertEqual(self.exercise(failed, SWAP='990', EARLY='1', STATUS=old, **{flag:'1'}), ([],False))
        for script in ('clock_now=1020', failed+'; rx 11', failed+'; clock_now=1005',
                       failed+'; STATUS="telstra true false true ccmni1 22"',failed+'; judge wan 1 5'):
            self.assertEqual(self.exercise(script, SWAP='990', EARLY='1', STATUS=old), ([],False))

    def test_registered_silent_session_only(self):
        for state in ('HOME', 'ROAMING'):
            self.assertEqual(self.exercise('heal; clock_now=1062', REG=state, CAP='power'),
                             (['network.interface.wan down', 'network.interface.wan up'], True))
        self.assertEqual(self.exercise(REJECT='yes'), (['network.interface.wan down'], False))
        self.assertEqual(self.exercise(FAIL_UP='1', DIALING='1')[0],
                         ['network.interface.wan down', 'network.interface.wan up'])

    def test_failed_up_retried_only_if_idle(self):
        self.assertEqual(self.exercise(FAIL_UP='1'),
                         (['network.interface.wan down', 'network.interface.wan up',
                           'network.interface.wan up'], True))

    def test_incomplete_probes_and_device_changes(self):
        for setup in ('H_RTGT=192.0.2.1; command() { return 1; }',
                      'iface_dev() { echo ccmni2; }',
                      'echo "900 ccmni2:10" > "$HDIR/.silent_wan"',
                      'echo "down 1 0 0 900" > "$HDIR/wan"',
                      'echo "down 0 1 20 900" > "$HDIR/wan"'):
            with self.subTest(setup=setup):
                self.assertEqual(self.exercise(setup), ([], False))

    def test_skip(self):
        for key in ('STOCK', 'DISABLED', 'AIR', 'PROXY', 'TRIAL', 'STANDBY', 'BUSY', 'TRAFFIC', 'RESTART'):
            with self.subTest(key=key):
                self.assertEqual(self.exercise(**{key:'1'}), ([], False))
        for opt in [dict(AUTO='0'), dict(REG='SEARCHING'), dict(CAP='none'), dict(PATH_ID='1-1')]:
            self.assertEqual(self.exercise(**opt), ([], False))
        for state in ('', 'telstra true true true ccmni1 600', 'telstra true false false ccmni1 600',
                      'telstra false false true ccmni1 600', 'telstra true false true ccmni1 15',
                      'dhcp true false true ccmni1 600', 'telstra true false true eth0 600'):
            self.assertEqual(self.exercise(STATUS=state), ([], False))

    def test_hysteresis_traffic_and_budget(self):
        for setup in ('clock_now=1059', 'rx 11', 'H_HEAL=0', 'H_MAN=wan',
                      'echo "gone 0 0 0 950" > "$HDIR/wan"',
                      'judge wan 1 12', 'judge wan 1 12; judge wan 0 ""; judge wan 0 ""; judge wan 0 ""'):
            with self.subTest(setup=setup):
                self.assertEqual(self.exercise(setup), ([], False))
        for state in ('1 900 1', '1 1 6'):
            self.assertEqual(self.exercise('echo "'+state+'" > "$HDIR/wan.heal"'), ([], True))


if __name__ == '__main__':
    unittest.main()
