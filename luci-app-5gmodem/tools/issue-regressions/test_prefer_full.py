import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class PreferFull(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 1200
        self.source = '\n'.join(function(n, 'health.sh') for n in (
            '_global_ipv6', 'probe_dev', 'probe_restricted', '_access_http', '_access_sample', '_access_update', 'access_round',
            'round', 'judge', 'restricted_mark', 'enforce', 'base_metric', '_rt4_args'
        )) + '\n' + function('uplink_manual_blocked', 'lib.sh') + r'''
PEN=1000 H_FAILN=3 H_OKN=2 H_FO=1 H_PREFER_FULL=1 H_RTGT=192.0.2.1
H_TGT='77.88.8.8 1.1.1.1'
conf() { uci -q get "cfg.health.$1"; }
uptime_s() { echo "$NOW"; }
ucinet_snapshot() { :; }
ucinet_get() {
    [ "$2" = metric ] || return 1
    case "$1" in cell) echo 100;; wire) echo 110;; spare) echo 120;; esac
}
uci() {
    case "$3" in *.manual_selected) echo "$SELECTED";; *.manual) echo "$MANUAL";; esac
}
wan_nets() { echo "$LINKS"; }
iface_dev() { [ "$1" != "$ABSENT" ] && [ "$1" = "${1%_4}" ] && echo "$1"; }
link_result() {
    case "$1" in cell) result=$CELL;; wire) result=$WIRE;; spare) result=$SPARE;; esac
}
ping() {
    link_result "$2"
    [ "$result" = failed ] || echo "1 packets received, 0% packet loss"
}
curl() {
    case "$*" in *time_connect*) echo 0.000000; return 28;; *--noproxy*) ;; *) echo 0.000000; return 28;; esac
    echo "$*" >> "$HDIR/.calls"
    while [ "$1" != --interface ] && [ "$#" -gt 0 ]; do shift; done
    link_result "${2#if!}"
    case "$*" in
        *ya.ru*) echo 200:0.001; return;;
        *github.com*) [ "$result" != github ] || { echo 200:0.001; return; };;
        *google.com*) [ "$result" != google ] || { echo 204:0.001; return; };;
    esac
    case "$result" in
        full) echo 200:0.001;;
        dns) echo 000:0.000000; return 6;;
        dns_timeout) echo 000:0.000000; return 28;;
        tls) echo 000:0.001; return 60;;
        portal) echo 403:0.001;;
        *) echo 000:0.001; return 28;;
    esac
}
fw_zone_check() { :; }
_ev() { :; }
ip() { :; }
ubus() { echo '{"interface":[{"interface":"cell"}]}'; }
jsonfilter() { grep -q '"interface":"cell"' && echo cell; }
mbim_dns_fix() { :; }
uplink_drop_main_defaults() { :; }
uplink_notify() { :; }
_dns_demote() { :; }
_ensure_defaults() { :; }
_move_defaults() { echo "$3 $2"; }
'''

    def test_card_reads_only_the_requested_cached_verdict(self):
        src = (SHARE / 'netpri.sh').read_text()
        cases = src[src.index('\n_netpri_health() {'):src.index('\nvisibility)')] + '\nesac\n'
        cases = cases.replace('/tmp/5gmodem/health', '$HDIR')
        stubs = r"""
set -- verdict "$IFACE"
netpri_hidden() { [ "$1" = hidden ]; }
uci5g_sec_snapshot() { :; }
uci5g_sec_get() { case "$1" in enabled) echo "$ON";; failover) echo 1;; esac; }
uptime_s() { echo 1200; }
_np_wlsnap() { :; }
uplink_manual_blocked() { return 1; }
"""

        def query(iface, enabled='1'):
            res = shell(stubs + cases, dict(PATH=os.environ['PATH'], HDIR=str(self.root),
                                            IFACE=iface, ON=enabled))
            self.assertEqual((res.returncode, res.stderr), (0, ''))
            return json.loads(res.stdout)

        for name in ['cell', 'wire', 'hidden']:
            (self.root / name).write_text('up 0 2 45 100\n')
        (self.root / '.access_cell').write_text('limited - 1200 wwan0 100 limited\n')
        self.assertEqual(query('cell'), [dict(iface='cell', health='up', hms=45, limited=True)])
        self.assertNotIn('limited', query('wire')[0])
        self.assertEqual(query('cell', '0'), [dict(iface='cell')])
        for name in ['hidden', 'absent', '../cell', '']:
            self.assertEqual(query(name), [])
        (self.root / 'cell').write_text('down 3 0 0 1150\n')
        (self.root / 'cell.heal').write_text('1 1190 2\n')
        row = query('cell')[0]
        self.assertNotIn('limited', row)
        self.assertEqual((row['health'], row['healstep'], row['healfor']), ('down', 1, 10))

    def cycle(self, cell='limited', wire='full', commands='', seconds=60, **kwargs):
        self.now += seconds
        env = dict(PATH=os.environ['PATH'], HDIR=str(self.root), LINKS='cell wire',
                   CELL=cell, WIRE=wire, NOW=str(self.now))
        env.update(kwargs)
        res = shell(self.source + commands + '\nround; access_round; enforce', env)
        self.assertEqual((res.returncode, res.stderr), (0, ''))
        return {name: int(metric) for name, metric in
                (line.split() for line in res.stdout.splitlines())}

    def test_confirm_then_restore_without_changing_health_or_failback(self):
        self.assertEqual(self.cycle()['cell'], 100)
        routes = self.cycle(commands='H_FB=demote')
        self.assertGreater(routes['cell'], routes['wire'])
        self.assertEqual((self.root / 'cell').read_text().split()[0], 'up')
        self.assertFalse((self.root / 'cell.demoted').exists())
        self.assertGreater(self.cycle('full')['cell'], 110)
        self.assertEqual(self.cycle('full')['cell'], 100)

    def test_all_limited_or_single_link_keep_order(self):
        for _ in range(3):
            self.assertEqual(self.cycle(wire='limited'), {'cell': 100, 'wire': 110})
        self.assertEqual(self.cycle(LINKS='cell'), {'cell': 100})

    def test_outage_and_return_use_normal_thresholds(self):
        self.cycle()
        self.cycle()
        for _ in range(2):
            self.assertGreater(self.cycle(wire='failed')['cell'], 110)
        self.assertEqual(self.cycle(wire='failed'), {'cell': 100, 'wire': 1110})
        self.assertEqual(self.cycle()['cell'], 100)
        self.assertEqual(self.cycle()['cell'], 100)
        self.assertGreater(self.cycle()['cell'], 110)
        self.assertEqual(self.cycle(ABSENT='wire'), {'cell': 100})

    def test_only_confirmed_full_candidate_counts(self):
        self.cycle()
        for _ in range(2):
            routes = self.cycle(wire='limited', LINKS='cell wire spare', SPARE='full')
        self.assertGreater(routes['cell'], 120)
        self.assertGreater(routes['wire'], 120)
        self.assertEqual(self.cycle(wire='limited')['cell'], 100)
        self.cycle('full', 'limited')
        self.assertEqual(self.cycle('full', 'limited'), {'cell': 100, 'wire': 110})

    def test_rate_limit_and_binding(self):
        self.cycle()
        calls = (self.root / '.calls').read_text().splitlines()
        self.assertEqual(len(calls), 5)
        for call in calls:
            self.assertIn('--noproxy * --interface if!', call)
            self.assertNotIn(' -k ', call)
        self.assertEqual(self.cycle(seconds=30)['cell'], 100)
        self.assertEqual(len((self.root / '.calls').read_text().splitlines()), 5)
        self.assertGreater(self.cycle(seconds=30)['cell'], 110)

    def test_ambiguous_failures_and_one_reachable_external_target(self):
        for status in ('dns', 'dns_timeout', 'tls', 'portal', 'github', 'google'):
            for _ in range(2):
                self.assertEqual(self.cycle(status)['cell'], 100)
                self.assertNotEqual((self.root / '.access_cell').read_text().split()[0], 'limited')

    def test_no_probes_when_disabled_or_alone(self):
        self.cycle(LINKS='cell')
        self.cycle(MANUAL='wire')
        for cmd in ('H_FO=0', 'H_PREFER_FULL=0', 'H_RTGT=""',
                    'command() { return 1; }'):
            self.cycle(commands=cmd)
        self.assertFalse((self.root / '.calls').exists())

    def test_ambiguous_result_does_not_restore_limited_primary(self):
        self.cycle()
        self.cycle()
        for status in ('dns', 'tls', 'portal'):
            self.assertGreater(self.cycle(status)['cell'], 110)

    def test_old_full_result_cannot_start_a_new_switch(self):
        for _ in range(2):
            self.cycle('full', 'full')
        for _ in range(2):
            self.assertEqual(self.cycle('limited', 'tls')['cell'], 100)
        self.assertGreater(self.cycle()['cell'], 110)
        self.assertGreater(self.cycle(wire='dns')['cell'], 110)

    def test_indicator_api_does_not_change_health(self):
        self.cycle()
        self.cycle()
        script = (SHARE / 'netpri.sh').read_text()
        start = script.index(r'_np_h=",\"health')
        end = script.index('if [ -f "/tmp/5gmodem/health/$n.heal"', start)
        snippet = script[start:end].replace('/tmp/5gmodem/health', '$HDIR')
        for name, state, flag in [('cell', 'up', True), ('wire', 'up', False),
                                  ('cell', 'down', False)]:
            result = shell(snippet + 'echo "$_np_h"', dict(os.environ, HDIR=str(self.root),
                           n=name, _np_hst=state, _HEALTH_FO='1'))
            data = json.loads('{"test":1' + result.stdout + '}')
            self.assertEqual(data['health'], state)
            self.assertEqual(data.get('limited', False), flag)

    def test_keep_manual_and_demoted_links_out(self):
        self.cycle()
        self.assertEqual(self.cycle(MANUAL='wire'), {'cell': 100})
        self.assertEqual(self.cycle(MANUAL='cell', SELECTED='cell')['cell'], 100)
        (self.root / 'wire.demoted').touch()
        self.assertEqual(self.cycle(), {'cell': 100, 'wire': 1110})

    def test_opt_out_and_disabled_failover(self):
        self.cycle()
        for setting in ('H_FO=0', 'H_PREFER_FULL=0', 'H_RTGT=""'):
            self.assertEqual(self.cycle(commands=setting)['cell'], 100)

    def test_interrupted_confirmation_and_removed_interface(self):
        self.cycle()
        self.cycle('dns')
        self.assertEqual(self.cycle()['cell'], 100)
        self.assertGreater(self.cycle()['cell'], 110)
        self.cycle(LINKS='wire')
        self.assertEqual(self.cycle()['cell'], 100)

    def test_config_default_opt_out_and_validation(self):
        source = (SHARE / 'health.sh').read_text().replace('. "$RES/lib.sh"', '''
uci5g_sec_snapshot() { :; }
uci5g_sec_get() { [ "$1" = prefer_full ] && echo "$VALUE"; }
uci() { [ "$2" != set ] || echo "$3"; return 0; }
set -- "$ACTION" "prefer_full=$VALUE"
''')
        for val, expected in (('', 1), ('0', 0), ('1', 1)):
            res = shell(source, dict(os.environ, ACTION='getconf', VALUE=val))
            self.assertEqual(json.loads(res.stdout)['prefer_full'], expected)
        for val in ('0', '1', 'invalid'):
            res = shell(source, dict(os.environ, ACTION='setconf', VALUE=val))
            self.assertEqual(res.returncode, int(val == 'invalid'))
            self.assertEqual('5gmodem.health.prefer_full=' + val in res.stdout, val != 'invalid')
