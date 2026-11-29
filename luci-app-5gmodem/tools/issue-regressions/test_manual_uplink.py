import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


class ManualUplink(unittest.TestCase):
    def enforce(self, states, selected='', shared=False):
        with tempfile.TemporaryDirectory() as path:
            for iface, state in states.items():
                (Path(path) / iface).write_text(f'{state} 0 0 0 0\n')
            setup = '''
CFG=5gmodem; H_FO=1; PEN=1000
uci() {
	case "$3" in
		*.manual) echo wg ;;
		*.manual_selected) printf '%s\\n' "$SELECTED" ;;
	esac
}
ucinet_snapshot() { :; }
iface_dev() {
	if [ "$1" = wg ] && [ "$SHARED" = 1 ]; then echo wan-dev; else echo "$1-dev"; fi
}
base_metric() { case "$1" in wan) echo 10 ;; wg) echo 20 ;; esac; }
ip() {
	case "$*" in
		*-4*'addr show'*) echo ' inet 192.0.2.1/24' ;;
		*'route del'*) printf 'prune %s\\n' "$*"; return 1 ;;
		*) return 1 ;;
	esac
}
_rt4_args() { :; }
_rt6_args() { :; }
_nd_gw() { echo 192.0.2.254; }
route_add_default() { echo "restore $1 $2 $3"; }
_ev() { :; }
mbim_dns_fix() { :; }
_move_defaults() { echo "route $*"; }
_dns_demote() { :; }
_dns_restore() { :; }
uplink_notify() { :; }
'''
            helpers = [
                function('uplink_manual_blocked', 'lib.sh'),
                function('uplink_drop_main_defaults', 'lib.sh'),
                function('_ensure_defaults', 'health.sh'),
                function('enforce', 'health.sh'),
            ]
            result = shell('\n'.join([setup, *helpers, 'enforce']),
                           dict(os.environ, HDIR=path, SELECTED=selected, SHARED=str(int(shared))))
            self.assertEqual(result.returncode, 0, result.stderr)
            return result

    def test_manual_route_stays_out_when_wan_is_down_or_absent(self):
        for states in ({'wan': 'down', 'wg': 'up'}, {'wg': 'up'}, {'wan': 'up', 'wg': 'up'}):
            with self.subTest(states=states):
                result = self.enforce(states)
                self.assertNotIn('restore -4 wg-dev', result.stdout)
                for family in ('-4', '-6'):
                    self.assertIn(f'prune {family} route del default dev wg-dev table main',
                                  result.stdout)
                if states.get('wan') == 'up':
                    self.assertIn('restore -4 wan-dev 10', result.stdout)

    def test_explicit_selection_can_restore_manual_route(self):
        result = self.enforce({'wg': 'up'}, selected='wg')
        self.assertIn('restore -4 wg-dev 20', result.stdout)
        self.assertNotIn('prune', result.stdout)

    def test_shared_device_route_is_preserved(self):
        result = self.enforce({'wan': 'up', 'wg': 'up'}, shared=True)
        self.assertIn('restore -4 wan-dev 10', result.stdout)
        self.assertNotIn('prune', result.stdout)


if __name__ == '__main__':
    unittest.main()
