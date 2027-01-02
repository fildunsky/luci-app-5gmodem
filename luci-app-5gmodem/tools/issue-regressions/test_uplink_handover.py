"""Reproduce the two standby paths without touching the host network."""
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import ROOT, SHARE, function, shell


class Handover(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_ash(self, script, **env):
        result = shell(script, dict(os.environ, DIR=str(self.root), **env))
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return result.stdout.splitlines()

    def test_primary_ignores_dead_and_source_specific_routes(self):
        lines = self.run_ash(function('uplink_primary', 'uplink.sh') + '''
ip() {
    echo 'default from 2001:db8::/64 dev other metric 1'
    echo 'default via 192.0.2.1 dev wifi metric 10 linkdown'
    echo 'default via 192.0.2.2 dev wired metric 20 dead'
    echo 'default dev wwan1 metric 110'
    echo 'default dev wwan0 metric 100'
}
uplink_primary
uplink_primary metric
''')
        self.assertEqual(lines, ['wwan0', '100'])

    def test_proxy_restart_only_on_stable_primary(self):
        script = (ROOT / 'root/etc/hotplug.d/5gmodem-uplink/70-5gmodem-clash').read_text()
        script = script.replace('/usr/share/5gmodem', str(SHARE)).replace('/etc/init.d', str(self.root))
        script = script.replace('/opt/clash/.ssclash', str(self.root))
        script = script.replace('/tmp/5gmodem', str(self.root)).replace(') &\nexit 0', ')\nexit 0')
        script = '''
ip() { echo "default dev $LIVE metric 110"; }
uci() {
    case "$2:$3" in
        show:5gmodem) echo '5gmodem.@svcwidget[0]=svcwidget' ;;
        get:*.service) echo "$SVC" ;;
        get:*.restart_on_uplink) echo "$OPT" ;;
    esac
}
logger() { :; }
sleep() { [ -z "$STOP" ] || touch "$DIR/stopped"; }
''' + script
        for service in ('clash', 'ssclash'):
            mock = self.root / service
            mock.write_text('''#!/bin/sh
case "$1" in
    running) [ ! -e "$DIR/stopped" ] ;;
    restart) echo "$SVC" >> "$DIR/actions" ;;
esac
''')
            mock.chmod(0o755)
            record = self.root / 'actions'
            (self.root / 'uplink.primary').write_text('data_4 eth2\n')
            args = dict(ACTION='primary', PREVIOUS_DEVICE='phy0-sta0', DEVICE='eth2',
                        LIVE='eth2', SVC=service, OPT='1')
            for change in (dict(OPT='0'), dict(ACTION='ifup'), dict(DEVICE=''),
                           dict(PREVIOUS_DEVICE='eth2'), dict(LIVE='wifi'), dict(STOP='1')):
                self.run_ash(script, **{**args, **change})
                self.assertFalse(record.exists(), change)
            (self.root / 'stopped').unlink()
            if service == 'ssclash':
                (self.root / 'enabled').write_text('0')
                self.run_ash(script, **args)
                self.assertFalse(record.exists())
                (self.root / 'enabled').write_text('1')
            self.run_ash(script, **args)
            self.run_ash(script, **args)
            self.assertEqual(record.read_text().splitlines(), [service])
            record.unlink()

    def test_no_deletion_without_replacement_in_same_table(self):
        routes = self.run_ash(function('_del_default_family', 'netpri.sh') + '''
ip() {
    case "$*" in
        *del*) echo "$*" ;;
        *"table 77") echo 'default dev eth0.1 metric 90' ;;
        *) echo 'default dev eth0X1 metric 1'
           echo 'default dev eth0.1 metric 90'
           echo 'default dev eth0.1 metric 110' ;;
    esac
}
_del_default_family -4 eth0.1 "main 77" 110
''')
        self.assertEqual(routes, ['-4 route del default dev eth0.1 metric 90'])

    def test_watchdog_matches_device_literally(self):
        moves = self.run_ash(function('_move_defaults', 'health.sh') + '''
ucinet_get() { :; }
ip() {
    case "$*" in
        "-4 route show default") echo 'default dev eth0X1 metric 20'
            echo 'default dev eth0.1 metric 100' ;;
    esac
}
route_add_default() { echo "$*"; RAD_METRIC=$3; }
_move_defaults eth0.1 100 data
''')
        self.assertEqual(moves, [])

    def test_failed_snapshot_is_not_an_outage(self):
        code = '\n'.join(function(n, 'health.sh') for n in ('round', '_watchdog_round'))
        for status in ('0', '1'):
            (self.root / 'modem').write_text('up 0 1 4 100\n')
            self.assertEqual(self.run_ash(code + '''
HDIR=$DIR
ubus() { return "$STATUS"; }
jsonfilter() { :; }
ucinet_snapshot() { :; }
standby_active() { return 1; }
access_round() { echo probe; }
enforce() { echo enforce; }
_heal_cmd() { echo heal; }
_watchdog_round heal
''', STATUS=status), [])
            self.assertEqual((self.root / 'modem').read_text(), 'up 0 1 4 100\n')

    def test_stopped_recheck_honors_manual_down_and_protocol_change(self):
        fn = function('_sw_iface_stopped', 'sessionwatch.sh').replace('/tmp/5gmodem', str(self.root))
        self.assertEqual(self.run_ash(fn + '''
uci() { case "$3" in *.proto) echo "$PROTO";; *.auto) echo "$AUTO";; esac; }
ifstatus() { echo fixture; }
jsonfilter() { printf 'false\\nfalse\\n%s\\n' "$START"; }
_proto=qmi
for row in qmi:1:true qmi:0:true qmi:1:false modemmanager:1:true; do
    PROTO=${row%%:*}; AUTO=${row#*:}; AUTO=${AUTO%:*}; START=${row##*:}
    if _sw_iface_stopped data; then echo "$row"; fi
done
'''), ['qmi:1:true'])

    def test_only_same_protocol_error_can_override_autostart(self):
        fn = function('_sw_iface_stopped', 'sessionwatch.sh').replace('/tmp/5gmodem', str(self.root))
        out = self.run_ash(fn + r'''
uci() { :; }
ifstatus() { echo fixture; }
jsonfilter() { printf 'false\nfalse\nfalse\n%s\n' "$ERR"; }
_swerr=NO_DEVICE
for ERR in "" NO_DEVICE OTHER; do
    if _sw_iface_stopped data; then echo "$ERR"; fi
done
''')
        self.assertEqual(out, ['NO_DEVICE'])

    def test_no_evict_from_unrelated_table(self):
        replay = (SHARE/'netpri.sh').read_text()
        replay = replay[replay.index('_policy_dev() {'):replay.index('_rerank_iface_routes() {')]
        commands = self.run_ash(replay + r"""
uci() { [ "$3" != network.mobile.ip4table ] || echo 77; }
ucinet_get() { [ "$2" != ip4table ] || echo 77; }
ucinet_has() { return 1; }
ifup_state() { [ "$2" != '@["l3_device"]' ] || echo 'eth0.1'; }
is_p2p_dev() { return 1; }
route_add_default() { echo "unexpected add"; return 1; }
logger() { :; }
ip() {
    case "$*" in
        *del*) echo "$*" ;;
        *"table 77") echo 'default dev other metric 90'
                     echo 'default dev eth0X1 metric 100' ;;
        *) echo 'default dev other metric 90'
           echo 'default dev eth0.1 metric 100' ;;
    esac
}
_rerank_default_route mobile 90 eth0.1 "other eth0.1" && exit 1
:
""")
        self.assertEqual(commands, [])

    def test_metric_swap_keeps_both_routes_even_when_add_fails(self):
        src = (SHARE/'netpri.sh').read_text()
        code = function('route_add_default','lib.sh') + '\n' + src[src.index('_policy_dev() {'):src.index('_rerank_iface_routes() {')]
        fixture = r"""
uci() { :; }
ucinet_get() { :; }
ucinet_has() { return 1; }
ifup_state() {
    case "$1:$2" in
        cell_4:*l3_device*) echo wwan0 ;;
        home:*l3_device*) echo wifi0 ;;
        home:*0.0.0.0*nexthop*) echo 192.0.2.1 ;;
        cell_4:*0.0.0.0*nexthop*) echo 198.51.100.1 ;;
    esac
}
logger() { :; }
is_p2p_dev() { return 1; }
ip() {
    case "$*" in
        "-4 route show default") cat "$DIR/routes" ;;
        "-4 route add default"*)
            [ "$FAIL" != yes ] || return 1
            if grep -q " metric ${10}$" "$DIR/routes"; then echo "File exists" >&2; return 2; fi
            echo "default via $6 dev $8 metric ${10}" >> "$DIR/routes" ;;
        "-4 route del default"*)
            sed -i "/ dev $6 metric ${8}$/d" "$DIR/routes"
            for dev in wwan0 wifi0; do
                grep -q " dev $dev " "$DIR/routes" || touch "$DIR/lost"
            done ;;
    esac
}
_rerank_default_route cell 100 wwan0 "wifi0 wwan0"
if [ "$FAIL" != yes ]; then
    _rerank_default_route home 110 wifi0 "wifi0 wwan0"
    _retry_metrics
fi
sort "$DIR/routes"
"""
        for fail in ['yes', 'no']:
            (self.root/'routes').write_text('default via 192.0.2.1 dev wifi0 metric 100\ndefault via 198.51.100.1 dev wwan0 metric 110\n')
            wifi, cell = (100,110) if fail=='yes' else (110,100)
            self.assertEqual(self.run_ash(code+fixture, FAIL=fail),[
                f'default via 192.0.2.1 dev wifi0 metric {wifi}',
                f'default via 198.51.100.1 dev wwan0 metric {cell}'])
            self.assertFalse((self.root/'lost').exists())

    def test_clash_group_name_encoded_as_one_url_component(self):
        body = function('_clash_ping', 'netpri.sh').replace('/opt/clash/', str(self.root) + '/')
        body = body.replace('/etc/clash/', str(self.root) + '/')
        result = self.run_ash(r'''
hexdump() { busybox hexdump "$@"; }
curl() {
    case "$*" in
        *"/proxies") echo groups ;;
        *"/proxies/%D0%90%20%2F%20%42/delay?"*) echo '{"delay":27}' ;;
    esac
}
jsonfilter() { read -r line && [ "$line" = groups ] && printf 'GLOBAL\nА / B\n'; }
''' + body + '\n_clash_ping example.invalid\n')
        self.assertEqual(result, ['{"ok":1,"ms":27,"via":"proxy"}'])

    def test_previous_uplink_probe_is_not_published(self):
        branch = (SHARE / 'netpri.sh').read_text().split('\nping)\n', 1)[1].split('\n\t_TG_CIDR_PKG=', 1)[0]
        branch = branch.replace('/tmp/5gmodem', str(self.root)).replace('/usr/share/5gmodem/netpri.sh', str(self.root / 'fake.sh'))
        branch = branch.replace('/usr/share/5gmodem/check-history.sh', str(SHARE / 'check-history.sh'))
        (self.root / 'fake.sh').write_text('''#!/bin/sh
[ "$SWITCH" != yes ] || echo 'mobile eth2' > "$DIR/uplink.primary"
echo '{"ok":1,"ms":79}'
''')
        for change in ('yes', 'no'):
            (self.root / 'uplink.primary').write_text('wifi wlan0\n')
            result = self.run_ash('set -- ping example.invalid\n' + branch.replace('exit 0\n\tfi', 'wait\n\tfi'), SWITCH=change)
            self.assertTrue(result)
            cache = self.root / 'ping/example.invalid.json'
            self.assertEqual(cache.exists(), change == 'no')
            history = self.root / 'ping/recent'
            self.assertEqual(history.exists(), change == 'no')
            if change == 'no':
                self.assertEqual(history.read_text().split()[1:], ['example.invalid', '79'])
                self.run_ash('set -- ping example.invalid\n' + branch)
                self.assertEqual(len(history.read_text().splitlines()), 1)
            self.assertFalse((self.root / 'ping/example.invalid.lock').exists())

    def test_inflight_at_recovery_checks_the_same_link_and_context(self):
        code = '\n'.join(function(n, 'sessionwatch.sh') for n in ('_sw_same_session', '_revive'))
        result = self.run_ash(code.replace('/tmp/5gmodem', '$DIR') + r'''
uci() { case "$3" in *.proto) echo "$PROTO";; *.disabled) echo "$DISABLED";; esac; }
standby_active() { return 1; }
_now() { echo 120; }
iface_dialing() { return 1; }
ifstatus() { echo "$STATE"; }
jsonfilter() {
    read -r status
    case "$2" in
      @.up) case "$status" in
          stopped) printf 'false\nfalse\nfalse\n' ;;
          pending) printf 'true\ntrue\ntrue\n' ;;
          *) printf 'true\nfalse\ntrue\n' ;;
      esac ;;
      @.l3_device) case "$status" in
          swapped) printf 'other\n2\n' ;;
          changed) printf 'data\n1\n' ;;
          newip) printf 'data\n2\n192.0.2.2\n' ;;
          *) printf 'data\n2\n192.0.2.1\n' ;;
      esac ;;
      @.uptime) case "$status" in
          original) echo 10 ;;
          reset) echo 1 ;;
          recycled) echo 11 ;;
          *) echo 18 ;;
      esac ;;
    esac
}
iface_up() { echo "$STATE $PROTO"; }
_log() { :; }
_proto=fibocom
_sw_st=original
COOLDOWN=180
PROTO=fibocom
_sw_observed=112
for STATE in stopped pending swapped changed newip reset recycled; do _revive modem stale active; done
STATE=live
DISABLED=1 _revive modem stale active
PROTO=modemmanager _revive modem stale active
[ ! -e "$DIR/sw_last_modem" ] || exit 1
_revive modem stale active
''')
        self.assertEqual(result, ['live fibocom'])
