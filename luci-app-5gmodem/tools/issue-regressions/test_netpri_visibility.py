import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class NetpriVisibility(unittest.TestCase):
    def test_dynamic_dhcp_child_uses_modem_metric_in_watchdog_and_editor(self):
        common = '\n'.join(function(name, 'lib.sh') for name in (
            'uplink_policy_net', 'extra_uplink_nets', 'uplink_nets',
        )) + '\n' + function('base_metric', 'health.sh') + r'''
uci() {
    case "$*" in
        'show firewall') echo "firewall.@zone[1].name='wan'" ;;
        '-q get firewall.@zone[1].network') echo "$MEMBERS" ;;
    esac
}
ucinet_has() { case " $CONFIG " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
ucinet_get() {
    case "$1.$2" in
        wifi.metric) echo 100 ;;
        modem.metric) echo 110 ;;
        modem_4.metric) ucinet_has "$1" && echo 120 ;;
        modem.defaultroute) echo "$DEFAULT" ;;
    esac
}
ip() { echo 'default via 192.0.2.1 dev wwan0 metric 110'; }
ubus() { echo dump; }
jsonfilter() {
    cat >/dev/null
    case "$2" in
        '@.interface[@.l3_device="wwan0"].interface') printf '%s\n' $CANDIDATES ;;
        '@.interface[@.interface="modem_4"].route[@.mask=0].target') echo 0.0.0.0 ;;
    esac
}
'''
        for script in ('health.sh', 'netpri.sh'):
            source = common + function('wan_nets', script) + r'''
for net in $(wan_nets); do printf '%s=%s ' "$net" "$(base_metric "$net")"; done
'''
            for members, candidates, config, default, expected in (
                ('wifi modem modem', 'modem modem_4', 'modem', '1', 'wifi=100 modem=110'),
                ('wifi modem_6', '', 'modem', '1', 'wifi=100 modem=110'),
                ('wifi modem modem_6', '', 'modem modem_6', '1', 'wifi=100 modem=110 modem_6=0'),
                ('wifi modem_4 modem_6 modem', 'modem_4 modem', 'modem', '1', 'wifi=100 modem=110'),
                ('wifi', 'modem_4', 'modem', '1', 'wifi=100 modem=110'),
                ('wifi', 'modem_4', 'modem', '0', 'wifi=100'),
                ('wifi modem', 'modem modem_4', 'modem modem_4', '1', 'wifi=100 modem=110 modem_4=120'),
            ):
                with self.subTest(script=script, members=members, config=config, default=default):
                    result = shell(source, dict(os.environ, MEMBERS=members, CANDIDATES=candidates,
                                                CONFIG=config, DEFAULT=default))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, '')
                    self.assertEqual(result.stdout.strip(), expected)

    def test_dynamic_ipv6_child_applies_parent_metric_to_both_default_routes(self):
        source = '\n'.join(function(name, script) for name, script in (
            ('uplink_policy_net', 'lib.sh'), ('base_metric', 'health.sh'),
            ('_move_defaults', 'health.sh'),
        )) + r'''
ucinet_has() { [ "$1" = modem ]; }
ucinet_get() { [ "$1.$2" != modem.metric ] || echo 110; }
ip() {
    case "$*" in
        '-4 route show default') echo 'default via 192.0.2.1 dev wwan0' ;;
        '-6 route show default') echo 'default via fe80::1 dev wwan0 metric 1024' ;;
    esac
}
route_add_default() { echo "$1 $2 $3 $4"; RAD_METRIC=$3; }
net=$(uplink_policy_net modem_6)
_move_defaults wwan0 "$(base_metric "$net")" "$net"
'''
        result = shell(source)
        self.assertEqual(result.stderr, '')
        self.assertEqual(result.stdout.splitlines(), [
            '-4 wwan0 110 192.0.2.1', '-6 wwan0 110 fe80::1',
        ])

    def test_extra_uplinks_follow_netifd_route_ownership(self):
        source = function('extra_uplink_nets', 'lib.sh') + r'''
ip() { echo 'default via 192.0.2.1 dev br-test metric 1000'; }
ubus() { echo dump; }
jsonfilter() {
    read -r dump
    test "$dump" = dump || exit 1
    case "$2" in
        '@.interface[@.l3_device="br-test"].interface') printf '%s\n' $CANDIDATES ;;
        '@.interface[@.interface="'*'"].route[@.mask=0].target')
            name=$(echo "$2" | cut -d'"' -f2)
            case " $OWNERS " in *" $name "*) echo 0.0.0.0 ;; *) echo :: ;; esac ;;
    esac
}
ucinet_get() {
    [ "$2" = defaultroute ] || exit 1
    [ "$1" != auxiliary ] || echo 0
}
extra_uplink_nets 'wan wan6'
'''
        for candidates, owners, expected in (
            ('lan auxiliary', 'auxiliary', ''),
            ('auxiliary lan', 'auxiliary', ''),
            ('auxiliary', 'auxiliary', ''),
            ('lan', '', ''),
            ('lan', 'lan', 'lan'),
            ('lan wired', 'wired', 'wired'),
            ('wired lan', 'wired', 'wired'),
            ('lan wan', 'wan', ''),
            ('wired wan', 'wired wan', ''),
        ):
            with self.subTest(candidates=candidates, owners=owners):
                result = shell(source, dict(os.environ, CANDIDATES=candidates, OWNERS=owners))
                self.assertEqual(result.stderr, '')
                self.assertEqual(result.stdout.strip(), expected)

    def run_command(self, source, command, hidden='wg0 awg0'):
        guard = function('uplink_is_hidden', 'lib.sh')
        script = '''
uci() {
	case "$*" in
		*hidden_uplinks*) printf '%s\\n' "$HIDDEN" ;;
		'-q commit network') [ "$FAIL_RERANK" != 3 ] ;;
		'-q set network.'*) printf 'uci %s\\n' "$*" >&2 ;;
	esac
}
''' + guard + '\n' + source + '\n'
        args = ' '.join(command)
        return shell(f"set -- {args}\n{script}", dict(os.environ, HIDDEN=hidden))

    def test_native_redial_keeps_card_but_not_lease(self):
        src = (SHARE/'netpri.sh').read_text()
        start = src.index('if [ "$_np_hst" = gone ]')
        block = src[start:src.index('_np_gr=120',start)]
        for proto,iface,health,want in [('telstra','wan','gone','down:'),
                                        ('telstra','wan','up','up:lease'),
                                        ('telstra','usb','gone','gone:lease'),
                                        ('qmi','wan','gone','gone:lease')]:
            code = 'fg360_telstra() { [ "$PROTO" = telstra ]; }\n' + block + 'echo "$_np_hst:$ip"'
            res = shell(code,dict(os.environ,PROTO=proto,n=iface,t='modem',ip='lease',_np_hst=health))
            self.assertEqual(res.stdout.strip(),want)

    def test_api_filters_before_sampling_and_rejects_direct_selection(self):
        source = (SHARE / 'netpri.sh').read_text()
        cases = source[source.index('\n_netpri_health() {'):]
        stubs = '''
ifdump_snapshot() { :; }
ifmap_build() { :; }
uci5g_snapshot() { :; }
ucinet_snapshot() { :; }
ucimap_build() { :; }
lm_snapshot() { :; }
uptime_s() { echo 10; }
uci5g_get() { :; }
uci5g_sec_snapshot() { :; }
uci5g_sec_get() { :; }
ms_map_build() { :; }
live_dev() {
	if [ "$1" = metric ]; then echo 10; else echo "${ACTIVE_DEV:-wg-device}"; fi
}
_iface_by_dev() { case "$1" in wg-device) echo wg0 ;; wan-device) echo wan ;; esac; }
wan_nets() { echo 'wan wg0 awg0 wwan'; }
wan_nets_cache() { :; }
_lm() { :; }
ucinet_has() { return 0; }
_if_scan() { case "$1" in wan|wwan) : ;; *) echo "unexpected probe $1" ;; esac; }
ucinet_get() {
	case "$2:$1" in
		proto:*) echo wireguard ;;
		metric:wg0) echo 10 ;;
		metric:awg0) echo 30 ;;
	esac
}
iface_type() { echo other; }
iface_ip() { echo 192.0.2.10; }
ifup_state() {
	case "$1" in wg0) echo wg-device ;; awg0) echo awg-device ;; *) echo "$1-device" ;; esac
}
_default_metrics() {
	[ "$2" != "$NO_ROUTE" ] || return 1
	case "$2" in
		wg-device) echo "$HIDDEN_METRIC" ;;
		*) echo 100 ;;
	esac
}
manual_uplink_select() { :; }
uplink_manual_blocked() { return 1; }
note_foreign_uci() { :; }
uplink_notify() { :; }
_rerank_default_route() {
	printf 'route %s %s %s %s\\n' "$1" "$2" "$3" "$4" >&2
	[ "$FAIL_RERANK" = 1 ] && return 1
	[ "$FAIL_RERANK" != 2 ] || return 0
	if [ "$2" -lt "$ACTIVE_METRIC" ]; then ACTIVE_DEV=$3; ACTIVE_METRIC=$2; fi
}
_rerank_iface_routes() { :; }
netpri_clear_demoted() { :; }
modem_section() { :; }
label_for() { echo "$1"; }
json_esc() { printf '%s' "$1"; }
jsonfilter() { :; }
_metric_base() { echo 10; }
''' + "\nnetpri_hidden() { uplink_is_hidden \"$1\" \"$_NP_HIDDEN\"; }\n_NP_HIDDEN=$HIDDEN\n"
        helpers = '\n'.join(function(name, 'netpri.sh') for name in (
            'netpri_prepare_rank', 'netpri_promote_before_commit', '_policy_dev', '_retry_metrics',
            'netpri_main_route_device', 'netpri_fixed_device', 'netpri_rank_slot', 'netpri_save_failed', 'netpri_apply_plan'))
        def run(*command, active='wg-device', hidden_metric=10, no_route='none', fail_rerank=0, hidden='wg0 awg0'):
            setup = f'ACTIVE_METRIC=999 ACTIVE_DEV={active} HIDDEN_METRIC={hidden_metric} NO_ROUTE={no_route} FAIL_RERANK={fail_rerank}\n'
            return self.run_command(setup + stubs + helpers + cases, command, hidden)
        rows = json.loads(run('list').stdout)
        self.assertEqual([r['iface'] for r in rows if 'iface' in r], ['wan', 'wwan'])
        self.assertEqual(rows[-1], {'event': '', 'visibility': True, 'hidden_active': 'wg0'})
        self.assertEqual(json.loads(run('status').stdout)['active'], '')
        choices = {r['iface']: r for r in json.loads(run('visibility').stdout)}
        self.assertEqual(set(choices['wg0']), {'iface', 'proto', 'visible'})
        self.assertFalse(choices['wg0']['visible'])
        self.assertEqual(run('op', 'wg0', 'fresh').stdout, '')
        for cmd in [('set', 'wg0'), ('order', '--select', 'wg0', 'wan'), ('adoptzone', 'wg0')]:
            self.assertNotEqual(run(*cmd).returncode, 0)

        for cmd in [('set', 'wan'), ('order', '--select', 'wan', 'wwan')]:
            for options in ({'hidden_metric': 0}, {'no_route': 'wan-device'}):
                blocked = run(*cmd, **options)
                self.assertEqual(json.loads(blocked.stdout)['error'], 'cannot switch away from hidden interface')
                self.assertEqual(blocked.stderr, '')
            for active, first in [('wg-device', 9), ('wan-device', 9)]:
                allowed = run(*cmd, active=active)
                self.assertEqual(allowed.returncode, 0, allowed.stderr)
                for iface, metric in [('wan', first), ('wwan', 40)]:
                    self.assertIn(f'network.{iface}.metric={metric}', allowed.stderr)
                    self.assertIn(f'route {iface} {metric} {iface}-device', allowed.stderr)
                self.assertNotIn('wg0', allowed.stderr)
                self.assertNotIn('awg-device', allowed.stderr)
            for failure in (0, 1, 2, 3):
                result = run(*cmd, active='wwan-device', hidden='', fail_rerank=failure)
                reply = json.loads(result.stdout)
                self.assertEqual(result.returncode == 0, not failure, result.stderr)
                self.assertEqual(reply['saved'], failure != 3)
                if failure != 3:
                    self.assertEqual(reply['switched'], not failure)
                if failure == 1:
                    self.assertNotIn('route wwan ', result.stderr)
        self.assertNotEqual(run('order', '--select', 'gone', 'wan').returncode, 0)
        drag = run('order', 'wwan', 'wan', active='wan-device')
        self.assertEqual(drag.returncode, 0, drag.stderr)
        self.assertIn('network.wwan.metric=9', drag.stderr)
        self.assertNotIn('awg-device', drag.stderr)
        failed = run('order', '--select', 'wan', 'wwan', fail_rerank=1)
        self.assertEqual(json.loads(failed.stdout)['error'], 'cannot switch away from hidden interface')
        self.assertNotIn('uci -q set network.', failed.stderr)



    def test_hiding_active_link_uses_available_visible_default(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'wan').write_text('down 0 0 0 0\n')
            setup = """
ifdump_snapshot() { :; }
ifmap_build() { :; }
live_dev() { echo wg-dev; }
_iface_by_dev() { echo wg0; }
netpri_hidden() { [ "$1" = wg0 ]; }
uci() { :; }
ucinet_get() { echo "$CONFIGURED_METRIC"; }
wan_nets() { echo 'wg0 wan wwan'; }
uplink_manual_blocked() { return 1; }
netpri_main_route_device() {
	[ "$1" != wwan ] || [ "$HAS_ALTERNATE" = 1 ] || return 1
	echo "$1-dev"
}
_default_metrics() { echo 20; }
choose_next() { printf 'selected %s\\n' "$*" >&2; }
"""
            select = function('netpri_reselect_after_hide', 'netpri.sh')
            select = select.replace('/tmp/5gmodem/health/', temp + '/')
            select = select.replace('"$0" order --select', 'choose_next')
            for metric, alternate, expected in [(10, 1, 'selected wwan'), (0, 1, ''), (10, 0, '')]:
                with self.subTest(metric=metric, alternate=alternate):
                    source = f'CONFIGURED_METRIC={metric} HAS_ALTERNATE={alternate}\n'
                    result = self.run_command(source + setup + select + '\nnetpri_reselect_after_hide ""', [])
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr.strip(), expected)

    def test_history_excludes_hidden_interface_even_on_direct_request(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            for iface in ['wg0', 'wan', 'wg01']:
                (data / f'ping.{iface}').write_text('100 12\n')
                (data / f'ping.{iface}.label').write_text(f'{iface}\n')
                (data / f'traffic.{iface}.2026-11').write_text('20 30\n')
            src = (SHARE / 'stats.sh').read_text()
            src = src.replace('DIR=/tmp/5gmodem/stats', f'DIR={temp}').replace('. "$RES/lib.sh" 2>/dev/null', '')
            result = self.run_command(src, ['bundle'])
            self.assertEqual(result.returncode, 0, result.stderr)
            bundle = json.loads(result.stdout)
            self.assertEqual(set(bundle['list']['ping']), {'wan', 'wg01'})
            self.assertEqual(set(bundle['list']['labels']), {'ping.wan', 'ping.wg01'})
            self.assertEqual(set(bundle['series']), {'ping.wan', 'ping.wg01'})
            self.assertEqual(set(bundle['traffic']), {'wan|2026-11', 'wg01|2026-11'})
            result = self.run_command(src, ['series', 'ping.wg0'])
            self.assertEqual(json.loads(result.stdout)['series'], [])
            result = self.run_command(src, ['series', 'ping.wg0'], hidden='')
            self.assertEqual(json.loads(result.stdout)['series'], [[100, 12]])
