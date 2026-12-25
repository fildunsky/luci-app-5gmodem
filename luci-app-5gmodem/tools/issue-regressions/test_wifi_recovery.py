import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


class WifiRecovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'client.heal'
        self.script = '\n'.join(function(name, 'health.sh') for name in (
            '_global_ipv6', 'is_wifi_iface', 'wifi_secs_for', 'wifi_sta_count', 'wifi_radio_for',
            '_heal_cmd', '_heal_start', '_heal_reconnect', 'heal', 'judge', '_silent_recovery', '_recovery_note',
            'base_metric', 'enforce', '_rt4_args', '_watchdog_round'
        )).replace('/sys/class/net/', '$HDIR/.net/').replace('/tmp/5gmodem/', '$HDIR/.') + '\n' + function('uplink_manual_blocked', 'lib.sh') + r'''
access_round() { :; }
round() { :; }
CFG=5gmodem
H_HEALWIFI=1 H_HEAL=0 H_FO=1 H_OKN=2 PEN=1000 HEAL_MAX=6 HEAL_COOLDOWN=300
_WLDUMP_DONE=1
_WLDUMP="wireless.station.network='client'
wireless.station.device='phy7'
wireless.ap.network='inside'
wireless.ap.device='$AP'
wireless.mesh.network='backhaul'
wireless.mesh.device='$AP'"
[ -z "$MULTI" ] || _WLDUMP="$_WLDUMP
wireless.extra.network='client'"
uci() { case "$3" in
    wireless.*.mode) echo sta;;
    *.manual_selected) echo "$SELECTED";;
    *.manual) echo "$MANUAL";;
esac; }
jsonfilter() {
    case "$2" in
        *.autostart) echo "$AUTO";;
        *.device) echo "$STA";;
        *ipv4-address*) echo "$IP";;
    esac
}
uptime_s() { echo "$NOW"; }
fg360_native() { return 1; }
mm_registered_now() { return 1; }
GONE_HEAL_MIN=180
standby_active() { return 1; }
iface_dialing() { return 1; }
sleep() { :; }
_ev() { :; }
log() { echo "$*" >> "$HDIR/.calls"; }
ifup() { log ifup "$@"; }
ifdown() { log ifdown "$@"; }
iface_up() { log iface_up "$@"; }
wifi() { log wifi "$@"; }
iw() { if [ "$3" = link ]; then echo Connected; else log iw "$@"; fi; }
ubus() { log ubus "$@"; [ "$2" != wpa_supplicant.sta7 ] || [ -z "$FAIL" ]; }
ucinet_snapshot() { :; }
ucinet_get() { [ "$2" = metric ] || return; case "$1" in client|cellular) echo "$BASE";; other) echo 80;; *) echo 100;; esac; }
iface_dev() { echo "dev-$1"; }
uplink_drop_main_defaults() { :; }
mbim_dns_fix() { :; }
ip() { :; }
_ensure_defaults() { :; }
_move_defaults() { [ -z "$ROUTES" ] || log metric "$3" "$2"; }
_dns_demote() { :; }
uplink_notify() { :; }
'''
        self.link('client', 'gone')

    def link(self, name, status, since=10):
        (self.root / name).write_text(f'{status} 0 0 0 {since}\n')

    def cycle(self, now, commands='_watchdog_round heal', **options):
        calls = self.root / '.calls'
        calls.write_text('')
        env = dict(HDIR=str(self.root), NOW=str(now), AP='phy7', BASE='110',
                   PATH=os.environ['PATH'])
        env.update(options)
        result = shell(self.script + commands + '\nwait\n', env)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return calls.read_text().splitlines()

    def test_working_path_protects_shared_and_dedicated_radios(self):
        self.link('fiber', 'up')
        for ap in ('phy7', 'phy9'):
            for count in (5, 6):
                with self.subTest(ap=ap, count=count):
                    self.state.write_text(f'3 3143 {count}\n')
                    for t in range(3200, 6500, 300):
                        self.assertEqual(self.cycle(t, AP=ap, STA='sta7'), [])
                        self.assertFalse(self.state.exists())

    def test_equal_or_lower_priority_waits_for_natural_recovery(self):
        self.link('fiber', 'up')
        for metric in ('100', '110'):
            self.link('client', 'down')
            self.assertEqual(self.cycle(1000, BASE=metric, ROUTES='1'),
                             [f'metric client {1000 + int(metric)}', 'metric fiber 100'])
            self.assertEqual(self.cycle(1300, BASE=metric, STA='sta7'), [])
            self.assertFalse(self.state.exists())
            self.assertEqual(self.cycle(1400, 'judge client 1 4; judge client 1 4; _watchdog_round heal',
                                        BASE=metric, ROUTES='1'),
                             [f'metric client {metric}', 'metric fiber 100'])

    def test_preferred_station_soft_reassociate_and_restore_priority(self):
        self.link('fiber', 'up')
        self.link('client', 'down')
        self.assertEqual(self.cycle(1000, BASE='90'), ['ifdown client', 'iface_up client'])
        self.assertEqual(self.cycle(1010, BASE='90'), [])
        for t, fail in ((1300, ''), (1600, '1'), (1900, '')):
            calls = self.cycle(t, BASE='90', STA='sta7', FAIL=fail)
            self.assertIn('REASSOCIATE', calls[0])
            self.assertEqual(calls[1:], (['iw dev sta7 disconnect'] if fail else [])
                             + ['iface_up client'])
            self.assertEqual(self.state.read_text(), f'2 {t} 0\n')
        self.assertEqual(self.cycle(2000, 'judge client 1 4; judge client 1 4; _watchdog_round heal',
                                    BASE='90', ROUTES='1'), ['metric client 90', 'metric fiber 100'])
        self.cycle(2900, 'judge client 1 4')
        self.assertFalse(self.state.exists())

    def test_best_of_multiple_paths_and_live_priority_changes(self):
        self.link('other', 'up')
        self.link('fiber', 'up')
        self.assertEqual(self.cycle(1000, BASE='90'), [])
        self.link('other', 'gone')
        self.assertEqual(self.cycle(1300, BASE='90'), ['ifdown client', 'iface_up client'])
        self.assertEqual(self.cycle(1600, BASE='120'), [])
        self.assertFalse(self.state.exists())

    def test_manual_exclusions_selection_and_persistent_demotion(self):
        self.link('fiber', 'up')
        self.assertEqual(self.cycle(1000, MANUAL='client', BASE='90'), [])
        (self.root / 'client.demoted').touch()
        self.assertEqual(self.cycle(1300, BASE='90'), [])
        self.assertEqual(self.cycle(1600, MANUAL='client', SELECTED='client', BASE='90'),
                         ['ifdown client', 'iface_up client'])
        (self.root / 'client.demoted').unlink()
        (self.root / 'fiber.demoted').touch()
        self.assertEqual(self.cycle(1900), ['ifdown client', 'iface_up client'])

    def test_loss_of_last_path_starts_fresh_budget_then_escalates(self):
        self.link('fiber', 'up')
        self.state.write_text("3 950 6\n")
        self.assertEqual(self.cycle(1000), [])
        self.link('fiber', 'down', 1010)
        self.assertEqual(self.cycle(1010), ['ifdown client', 'iface_up client'])
        self.assertEqual(self.state.read_text(), '2 1010 1\n')
        self.assertEqual(self.cycle(1309), [])
        self.assertIn('ubus call network.wireless down {"device":"phy7"}', self.cycle(1310))
        self.assertIn('ubus call network reload', self.cycle(1610))
        self.link('fiber', 'up')
        self.assertEqual(self.cycle(1910), [])
        self.assertFalse(self.state.exists())

    def test_passive_wifi_does_not_suppress_modem_reconnect(self):
        self.link('fiber', 'up')
        self.link('cellular', 'down')
        stats = self.root / '.net/dev-cellular/statistics'
        stats.mkdir(parents=True)
        (stats / 'rx_packets').write_text('123')
        script = r"""
H_HEAL=1
RES="$HDIR"
sec_for_iface_h() { [ "$1" = cellular ] && echo slot; }
uci() { case "$3" in *.mode) echo sta;; *.slot.path) echo 1-1;; esac; }
heal_cap() { echo 1; }
cell_trial_active() { return 1; }
usb_path_present() { return 0; }
_watchdog_round heal
"""
        # A first good sample during the failback window must veto healing.
        self.assertEqual(self.cycle(800, script, IP='192.0.2.3'), [])
        self.assertFalse((self.root / 'cellular.nodata').exists())
        (self.root / 'cellular').write_text('down 3 0 0 10\n')
        self.assertEqual(self.cycle(900, script, IP='192.0.2.3'), [])
        calls = self.cycle(1000, script, IP='192.0.2.3')
        self.assertEqual(calls, ['ifdown cellular', 'iface_up cellular'])
        self.assertFalse(self.state.exists())

    def test_only_station_retains_limit_and_multi_station_guard(self):
        self.state.write_text('3 600 5\n')
        calls = self.cycle(1000, MULTI='1')
        self.assertIn('ubus call network.wireless up {"device":"phy7"}', calls)
        self.assertNotIn('ubus call network reload', calls)
        self.assertEqual(self.cycle(1400), [])

    def test_manual_stop_live_association_and_common_outage(self):
        self.link('client', 'down')
        self.assertEqual(self.cycle(1000, AUTO='false'), [])
        self.assertEqual(self.cycle(1000, IP='192.0.2.1', STA='sta7'), [])
        self.link('fiber', 'down')
        self.assertEqual(self.cycle(1000), [])
        self.assertFalse(self.state.exists())

    def test_keep_last_never_routes_through_dead_preferred_link(self):
        self.link('client', 'down')
        self.link('fiber', 'up')
        def metrics(now, command):
            return {name: int(metric) for _, name, metric in
                    (row.split() for row in self.cycle(now, command + '; enforce', ROUTES='1'))}
        self.assertEqual(metrics(1000, 'H_FB=demote; judge client 1 4; judge client 1 4'),
                         {'client': 1110, 'fiber': 100})
        values = metrics(1100, 'H_FB=demote; H_FAILN=2; judge fiber 0; judge fiber 0')
        self.assertGreater(values['fiber'], values['client'])
        self.assertEqual(metrics(1200, 'H_FB=restore'), {'client': 110, 'fiber': 1100})
        self.assertFalse((self.root / 'client.demoted').exists())

    def test_registration_fast_path_obeys_retry_cooldown(self):
        (self.root / 'client').unlink()
        self.link('cellular', 'gone', 990)
        command = """
H_HEAL=1; RES="$HDIR"
sec_for_iface_h() { echo slot; }
uci() { case "$3" in *.slot.path) echo 1-1;; *.slot.kind) echo serial;; esac; }
heal_cap() { echo 1; }
cell_trial_active() { return 1; }
usb_path_present() { return 0; }
mm_registered_now() { return 0; }
heal_radio_off() { return 1; }
_watchdog_round heal"""
        self.assertTrue(self.cycle(1000, command))
        for now in (1030, 1150, 1299):
            self.assertEqual(self.cycle(now, command), [])
        self.assertTrue(self.cycle(1300, command))
