"""Overlapping names, routing tables and modem ownership under BusyBox ash."""
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


def parts(script, *names):
    return '\n'.join(function(name, script) for name in names) + '\n'


class Isolation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def check(self, code, **env):
        result = shell('''
ucinet_has() { case " $CONFIG " in *" $1 "*) return 0 ;; esac; return 1; }
''' + code + '\n:', dict(os.environ, DIR=str(self.root), HDIR=str(self.root), **env))
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return result.stdout.splitlines()

    def test_ip_in_priority_card_is_not_a_prefix_search(self):
        code = parts('netpri.sh', 'iface_ip', '_ifmap_get', 'ifup_state') + """
_IFNL='
'
_IFMAP='cell|false||
cell_backup|true|other|192.0.2.98
cell_4|true|usb0|192.0.2.2'
iface_ip cell
"""
        self.assertEqual(self.check(code, CONFIG='cell cell_backup'), ['192.0.2.2'])
        self.assertEqual(self.check(code, CONFIG='cell cell_backup cell_4'), [])

    def test_own_interface_with_suffix_keeps_its_identity(self):
        code = parts('lib.sh', 'uplink_policy_net') + parts('netpri.sh','_iface_by_dev') + """
_IFNL='
'
_IFMAP='cell_4|true|usb0|192.0.2.2'
_iface_by_dev usb0
"""
        self.assertEqual(self.check(code, CONFIG='cell cell_4'), ['cell_4'])
        self.assertEqual(self.check(code, CONFIG='cell'), ['cell'])

    def test_session_and_health_do_not_borrow_a_separate_network(self):
        code = parts('health.sh', 'iface_dev', '_nd_gw') + parts('sessionwatch.sh', '_session_address') + r'''
ifstatus() { [ "$1" = data_4 ] || return 1; echo child; }
jsonfilter() {
    read -r input
    case "$2" in
        *data_4*l3_device*) echo wwan2 ;;
        *data_4*nexthop*) echo 192.0.2.1 ;;
        *ipv4-address*) [ "$input" != child ] || echo 192.0.2.3 ;;
    esac
}
echo "device=$(iface_dev data),gateway=$(_nd_gw data 0.0.0.0 _4),ip=$(_session_address data parent)"
'''
        self.assertEqual(self.check(code, CONFIG='data data_4'), ['device=,gateway=,ip='])
        self.assertEqual(self.check(code, CONFIG='data'), ['device=wwan2,gateway=192.0.2.1,ip=192.0.2.3'])

    def test_independent_dns_is_not_removed_or_injected(self):
        path = self.root/'resolv'
        initial = '# Interface data_4\nnameserver 192.0.2.1\n# Interface data_6\nnameserver 2001:db8::1\n'
        path.write_text(initial + '# Interface wan\nnameserver 192.0.2.100\n')
        code = parts('health.sh','_dns_demote','_dns_restore').replace('/tmp/resolv.conf.d/resolv.conf.auto', str(path)) + r'''
_HDUMP=fixture
killall() { :; }
_ev() { :; }
jsonfilter() { case "$2" in *data_4*) echo 192.0.2.1 ;; *data_6*) echo 2001:db8::1 ;; esac; }
_dns_demote "$DOWN"
grep '^nameserver' "$DIR/resolv"
'''
        self.assertEqual(self.check(code, DOWN='data', CONFIG='wan data data_4'),
                         ['nameserver 192.0.2.1', 'nameserver 192.0.2.100'])
        path.write_text(initial)
        self.assertEqual(self.check(code, DOWN='data_4', CONFIG='data data_4'), ['nameserver 2001:db8::1'])
        self.check(code + '\n_dns_restore data', DOWN='', CONFIG='data data_4')
        self.assertNotIn('192.0.2.1', path.read_text())

    def test_explicit_ipv6_table_is_not_a_dynamic_sibling(self):
        code = parts('netpri.sh', '_route_tables', '_rerank_iface_routes') + parts(
            'health.sh', '_rt6_args', '_move_defaults') + r'''
uci() { [ "$3" != network.data_6.ip6table ] || echo 77; }
ucinet_get() { uci -q get "network.$1.$2"; }
ip() { case "$*" in *"table 77"*) echo "$*" >> "$DIR/lookups" ;; esac; }
echo "parent=$(_route_tables -6 data):$(_rt6_args data)"
echo "separate=$(_route_tables -6 data_6):$(_rt6_args data_6)"
_move_defaults wwan0 100 data
_rerank_iface_routes wwan0 100 data
[ ! -s "$DIR/lookups" ] || cat "$DIR/lookups"
'''
        self.assertEqual(self.check(code, CONFIG='data data_6'),
                         ['parent=main:', 'separate=main 77:table 77'])

    def test_late_dns_data_is_retried(self):
        path = self.root/'resolv'
        path.write_text('# Interface wan\nnameserver 192.0.2.100\n# Interface data_6\nnameserver 2001:db8::1\n')
        code = parts('health.sh','_dns_demote','_dns_restore').replace('/tmp/resolv.conf.d/resolv.conf.auto', str(path)) + r'''
_HDUMP=fixture
killall() { :; }
_ev() { :; }
jsonfilter() { case "$2" in *data_6*) [ "$READY" = 1 ] && echo 2001:db8::2 ;; esac; }
_dns_demote data
_dns_restore data
READY=1
[ ! -f "$HDIR/.dns_data" ] || _dns_restore data
'''
        self.check(code, CONFIG='wan data')
        self.assertIn('nameserver 2001:db8::2', path.read_text())
        self.assertFalse((self.root/'.dns_data').exists())

    def test_apn_success_requires_a_real_address_of_this_interface(self):
        code = parts('modemswitch.sh','_autoapn_ip4') + r'''
ubus() { case "$2" in *.cell) echo 0.0.0.0 ;; *.cell_4) echo 192.0.2.55 ;; esac; }
jsonfilter() { cat; }
_autoapn_ip4 cell
'''
        self.assertEqual(self.check(code, CONFIG='cell'), ['192.0.2.55'])
        self.assertEqual(self.check(code, CONFIG='cell cell_4'), [])

    def test_operator_probe_avoids_reassigned_or_reserved_tty(self):
        # Use real character device nodes, with all modem I/O replaced.
        code = parts('netpri.sh', '_operator_port', 'operator_probe').replace('/tmp/5gmodem/', '$DIR/').replace(
            '/usr/share/5gmodem/listmodems.sh', '/bin/sh') + r'''
is_modem() { return 0; }
modem_section() { echo m_a; }
uci5g_get() { :; }
ucinet_get() { echo dhcp; }
modem_path_for() { echo 1-1; }
modem_atport_for() { echo /dev/null; }
tty_usbpath() { case "$1" in /dev/null) echo "$SAVED_OWNER" ;; /dev/zero) echo 1-1 ;; esac; }
dial_port_for_path() { echo "$DIAL"; }
tty_poll_unsafe() { [ "$1" = "$UNSAFE" ]; }
_lm() { echo /dev/zero; }
jsonfilter() { cat; }
drop_dial_port() { shift; echo "$@"; }
opname_pretty() { echo "$2"; }
_npri_at() { echo "$1" >> "$DIR/calls"; echo '+COPS: 0,0,"Example"'; }
: > "$DIR/calls"
operator_probe data
cat "$DIR/calls"
'''
        self.assertEqual(self.check(code, SAVED_OWNER='1-1'), ['/dev/null'])
        self.assertEqual(self.check(code, SAVED_OWNER='1-2'), ['/dev/zero'])
        self.assertEqual(self.check(code, SAVED_OWNER='1-2', DIAL='/dev/zero'), [])
        self.assertEqual(self.check(code, SAVED_OWNER='1-2', UNSAFE='/dev/zero'), [])

    def test_watchdog_and_cards_agree_on_single_owner(self):
        helpers = parts('lib.sh', 'uplink_modem_map', 'uplink_modem_owner') + parts('registry.sh', '_flat')
        code = helpers + parts('health.sh','sec_for_iface_h') + parts('netpri.sh','ms_map_build','modem_section') + r"""
CFG=5gmodem
uci5g_snapshot() { :; }
ucinet_snapshot() { :; }
_uci5g_dump() { cat <<'FIXTURE'
5gmodem.m_a=modem
5gmodem.m_a.network='data'
5gmodem.m_b=modem
5gmodem.m_b.network='data'
FIXTURE
}
uci() {
    case "$*" in
        'show 5gmodem') _uci5g_dump ;;
        *network.data.modem_imei) echo "$WANT" ;;
        *network.data.modem_path) echo "$PATH_HINT" ;;
        *5gmodem.m_a.network|*5gmodem.m_b.network) echo data ;;
        *5gmodem.m_a.path) echo 1-1 ;;
        *5gmodem.m_b.path) echo 1-2 ;;
        *5gmodem.m_a.imei) echo synthetic-a ;;
        *5gmodem.m_b.imei) echo synthetic-b ;;
    esac
}
ucinet_get() { uci -q get "network.$1.$2"; }
uci5g_get() { uci -q get "5gmodem.$1.$2"; }
usb_path_present() { case "$PRESENT_PATHS" in *" $1 "*) return 0 ;; esac; return 1; }
_all_paths() { printf '%s\n' $PRESENT_PATHS; }
secname() { case "$1" in 1-1) echo m_a ;; 1-2) echo m_b ;; esac; }
tty_poll_unsafe() { return 1; }
_owner() { echo us; }
ms_map_build
echo "$(sec_for_iface_h data):$(modem_section data)"
_flat | awk '$3=="data" {print $2}'
"""
        for paths, want, hint, result in (
            ('1-2', '', '', 'm_b'),
            ('1-1 1-2', 'synthetic-b', '', 'm_b'),
            ('1-1 1-2', '', '1-1', 'm_a'),
            ('1-1 1-2', '', '', ''),
            ('1-1 1-2', 'synthetic-unknown', '', ''),
            ('1-2', 'synthetic-a', '', ''),
        ):
            with self.subTest(paths=paths, want=want, hint=hint):
                self.assertEqual(self.check(code, PRESENT_PATHS=' '+paths+' ', WANT=want, PATH_HINT=hint),
                                 [result+':'+result] + ([result] if result else []))
