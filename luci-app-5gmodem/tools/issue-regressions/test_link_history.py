import json
import tempfile
import unittest

from test_runtime_audit import function, shell


class LinkHistory(unittest.TestCase):
    def run_history(self, actions):
        with tempfile.TemporaryDirectory() as tmp:
            src = '\n'.join(function(name, 'lib.sh') for name in ('uplink_is_hidden', 'uplink_manual_blocked'))
            src += '\n' + function('base_metric', 'health.sh')
            src += '\n' + function('_link_history', 'health.sh')
            src += '\n' + function('_link_history_json', 'stats.sh')
            src += r"""
HDIR=/tmp/5gmodem/health; DIR=/tmp/5gmodem/stats
H_INT=30; CFG=test
mkdir -p "$HDIR"
_history_devices='wifi:wlan0 cell:wwan0 second:wwan1'
ucinet_get() {
    [ "$2" = metric ] || return
    case "$1" in wifi) echo 10 ;; cell) echo 20 ;; *) echo 30 ;; esac
}
ucinet_has() { return 1; }
conf() { :; }
uci() { echo "$ON"; }
uptime_s() { echo "$T"; }
date() { echo "$((T + 100))"; }
jsonfilter() { cat >/dev/null; echo true; }
ip() { [ "$*" = '-6 route show default' ] && echo 'default via fe80::1 dev wwan1 metric 20'; }
echo 'up 0 2 10 5' >"$HDIR/wifi"
echo 'up 0 3 23 5' >"$HDIR/cell"
echo 'up 0 8 34 5' >"$HDIR/second"
echo 'wifi wlan0' > /tmp/5gmodem/uplink.primary
""" + actions + '\n_link_history_json'
            result = shell(src.replace('/tmp/5gmodem', tmp))
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stderr, '')
            return json.loads(result.stdout)

    def test_backup_limited_failback_manual_ipv6_and_no_redundant_records(self):
        history = self.run_history(r"""
T=100; _link_history
T=130; _link_history
echo 'down 3 0 0 140' >"$HDIR/wifi"
echo 'cell_4 wwan0' > /tmp/5gmodem/uplink.primary
echo 'limited - 130 wwan0 5 limited' > "$HDIR/.access_cell"
T=160; _link_history
echo 'wifi wlan0' > /tmp/5gmodem/uplink.primary
echo 'up 0 10 12 170' >"$HDIR/wifi"
echo wifi >"$HDIR/.chosen_full"
echo 'full - 180 wlan0 170 full' > "$HDIR/.access_wifi"
T=190; _link_history
H_MAN='wifi cell'; _e_selected=cell
echo 'cell_6 wwan0' > /tmp/5gmodem/uplink.primary
T=220; _link_history
echo ' ' > /tmp/5gmodem/uplink.primary
T=250; _link_history
ON=0; T=280; _link_history
""")
        self.assertEqual(history['until'], 250)
        events = history['events']
        self.assertEqual([r[0] for r in events], [100, 160, 190, 220, 250])
        self.assertEqual(events[1][2], 'wifi:down:idle cell:limited:backup second:up:idle')
        self.assertIn('wifi:full:preferred', events[2][2])
        self.assertIn('wifi:manual:idle cell:limited:selected', events[3][2])
        self.assertIn('second:up:backup', events[4][2])

    def test_gap_bound_and_hidden_interface(self):
        history = self.run_history(r"""
for T in $(seq 1 66); do
    if [ "$((T%2))" = 0 ]; then H_MAN=wifi; else H_MAN=""; fi
    _link_history
done
T=500; _link_history
_ST_HIDDEN=cell
""")
        self.assertLessEqual(len(history['events']), 64)
        self.assertEqual(history['events'][-2], [66, 0, ''])
        self.assertNotIn('cell:', str(history))
        self.assertNotIn('wwan0', str(history))
