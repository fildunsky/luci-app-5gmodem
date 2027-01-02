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
            '_global_ipv6', 'is_wifi_iface', 'wifi_secs_for', 'wifi_target', 'wifi_reload_allowed',
            'wifi_recover', 'wifi_recheck',
            '_heal_cmd', '_heal_start', '_heal_reconnect', 'heal', 'judge', '_silent_recovery', '_recovery_note',
            'base_metric', 'enforce', '_rt4_args', '_watchdog_round'
        )).replace('/sys/class/net/', '$HDIR/.net/').replace('/tmp/5gmodem/', '$HDIR/.') + '\n' + function('uplink_manual_blocked', 'lib.sh') + r'''
access_round() { :; }
round() { _HDUMP=$(ubus call network.interface dump); }
CFG=5gmodem
H_HEALWIFI=1 H_HEAL=0 H_FO=1 H_OKN=2 PEN=1000 HEAL_MAX=6 HEAL_COOLDOWN=300
_WLDUMP_DONE=1
_WLDUMP="wireless.phy7=wifi-device
wireless.phy8=wifi-device
wireless.ap.network='${AP_NET:-inside}'
wireless.ap.device='$AP'
wireless.mesh.network='backhaul'
wireless.mesh.device='$AP'
wireless.station.network='client'
wireless.station.device='phy7'"
[ -z "$MULTI" ] || _WLDUMP="$_WLDUMP
wireless.extra.network='client'
wireless.extra.device='phy8'"
uci() {
    [ "$1" != show ] || { echo "$_WLDUMP"; return; }
    case "$3" in
        wireless.ap.mode) echo ap;;
        wireless.mesh.mode) echo mesh;;
        wireless.*.mode) echo sta;;
        wireless.station.device) echo phy7;;
        wireless.extra.device) echo phy8;;
        wireless.ap.device) echo "$AP";;
        wireless.station.disabled) echo "$STA_DISABLED";;
        wireless.phy7.disabled) echo "$RADIO_DISABLED";;
        wireless.phy8.disabled) echo "$OTHER_DISABLED";;
        network.client.disabled) echo "$NET_DISABLED";;
        network.client.auto) echo "$NET_AUTO";;
        *.manual_selected) echo "$SELECTED";;
        *.manual) echo "$MANUAL";;
    esac
}
jsonfilter() {
    local source
    read -r source
    case "$source:$2" in
        stopped:*phy7*autostart) echo false;;
        pending:*phy7*pending) echo true;;
        wireless:*phy7*autostart) echo "$RADIO_AUTO";;
        wireless:*phy7*disabled) echo "$RADIO_FLAG";;
        wireless:*phy7*pending) echo "$RADIO_PENDING";;
        wireless:*phy7*station*ifname) echo "$STA";;
        wireless:*phy8*extra*ifname) echo "$EXTRA";;
        wireless:*phy8*autostart) echo "$OTHER_AUTO";;
        wireless:*autostart) printf '%s\n' "$RADIO_AUTO" "$OTHER_AUTO";;
        wireless:*disabled) printf '%s\n' "$RADIO_FLAG" "$RADIO_PENDING";;
        network:*autostart) echo "$AUTO";;
        network:*pending) echo "$NET_PENDING";;
        network:*up) echo "$NET_UP";;
        network:*device) echo "${DEV:-$STA}";;
        *ipv4-address*) echo "$IP";;
    esac
}
uptime_s() { echo "$NOW"; }
fg360_native() { return 1; }
mm_registered_now() { return 1; }
GONE_HEAL_MIN=180
standby_active() { return 1; }
iface_dialing() { return 1; }
sleep() {
    case "$STOP_LATER" in
        radio) RADIO_AUTO=false;;
        station) STA_DISABLED=1;;
        network) AUTO=false;;
    esac
    :
}
_ev() { :; }
log() { echo "$*" >> "$HDIR/.calls"; }
ifup() { log ifup "$@"; }
ifdown() { log ifdown "$@"; }
iface_recovery_id() { echo current; }
iface_up() { log iface_up "$1"; }
wifi() { log wifi "$@"; }
iw() { if [ "$3" = link ]; then echo Connected; else log iw "$@"; fi; }
ubus() {
    case "$*" in
        'call network.interface dump') echo network; return ;;
        'call network.wireless status')
            [ -z "$STATUS_FAIL" ] || return 1
            if [ -n "$WORKER_CHANGE" ] && [ -f "$HDIR/.seen" ]; then echo "$WORKER_CHANGE"
            else touch "$HDIR/.seen"; echo wireless; fi
            return ;;
        'call network.wireless down '*) RADIO_AUTO=false ;;
        'call network.wireless up '*) RADIO_AUTO=true ;;
    esac
    log ubus "$@"
    [ "$2" != wpa_supplicant.sta7 ] || [ -z "$FAIL" ]
}
ucinet_snapshot() { :; }
ucinet_has() { case "$1" in client|cellular|fiber|other) return 0 ;; esac; return 1; }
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
        (self.root / '.seen').unlink(missing_ok=True)
        env = dict(HDIR=str(self.root), NOW=str(now), AP='phy7', BASE='110',
                   AUTO='true', RADIO_AUTO='true', OTHER_AUTO='true', PATH=os.environ['PATH'])
        env.update(options)
        result = shell(self.script + commands + '\nwait\n', env)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return calls.read_text().splitlines()

    def test_admin_stops_block_every_stage_and_reset_history(self):
        for status in ('gone', 'down'):
            self.link('client', status)
            for opts in (dict(RADIO_AUTO='false'), dict(RADIO_DISABLED='1'), dict(RADIO_FLAG='true'),
                         dict(STA_DISABLED='1'), dict(AUTO='false'), dict(AUTO='', NET_DISABLED='1'),
                         dict(AUTO='', NET_AUTO='0')):
                with self.subTest(status=status, options=opts):
                    for step in (0, 1, 2, 3):
                        self.state.write_text(f'{step} 100 3\n')
                        for now in (1000, 1300, 1600):
                            self.assertEqual(self.cycle(now, STA='sta7', **opts), [])
                            self.assertFalse(self.state.exists())
        self.state.write_text('3 100 6\n')
        self.assertEqual(self.cycle(1800, RADIO_AUTO='false'), [])
        self.assertIn('ubus call network.interface.client down', self.cycle(1801, NET_AUTO='0'))
        self.assertEqual(self.state.read_text(), '1 1801 1\n')

    def test_no_device_and_old_status_without_autostart(self):
        for auto in ('true', ''):
            self.state.unlink(missing_ok=True)
            opts = dict(RADIO_AUTO=auto, AUTO=auto, STA='')
            self.assertIn('ubus call network.interface.client up', self.cycle(1000, **opts))
            self.assertIn('ubus call network.wireless up {"device":"phy7"}', self.cycle(1300, **opts))
            calls = self.cycle(1600, **opts)
            self.assertIn('ubus call network reload', calls)
            self.assertNotIn('wifi up', calls)

    def test_runtime_start_on_older_netifd_overrides_no_boot(self):
        self.assertIn('ubus call network.interface.client up',
                      self.cycle(1000, AUTO='', NET_UP='true', NET_AUTO='0'))

    def test_pending_or_unavailable_status_defers_recovery(self):
        self.state.write_text('2 100 1\n')
        for opts in (dict(RADIO_PENDING='true'), dict(NET_PENDING='true'), dict(STATUS_FAIL='1')):
            self.assertEqual(self.cycle(1000, **opts), [])
            self.assertEqual(self.state.read_text(), '2 100 1\n')

    def test_choose_enabled_station_and_protect_other_stopped_radio(self):
        opts = dict(AP_NET='client', AP='phy9', MULTI='1', STA='sta7', EXTRA='sta8', RADIO_AUTO='false')
        calls = self.cycle(1000, **opts)
        self.assertIn('wpa_supplicant.sta8', calls[0])
        for now in (1300, 1600):
            calls = self.cycle(now, **opts)
            self.assertIn('ubus call network.wireless up {"device":"phy8"}', calls)
            self.assertNotIn('ubus call network reload', calls)
            self.assertNotIn('wifi up', calls)
        self.assertEqual(self.cycle(1900, OTHER_AUTO='false', **opts), [])
        self.assertFalse(self.state.exists())
        self.assertIn('wpa_supplicant.sta8', self.cycle(2000, MULTI='1', EXTRA='sta8', STA='sta7', DEV='sta8')[0])

    def test_unrelated_radio_stays_stopped_during_escalation(self):
        for opts in (dict(OTHER_AUTO='false'), dict(OTHER_DISABLED='1')):
            self.state.write_text('3 100 2\n')
            calls = self.cycle(1000, **opts)
            self.assertIn('ubus call network.wireless up {"device":"phy7"}', calls)
            self.assertNotIn('ubus call network reload', calls)
            self.assertNotIn('wifi up', calls)

    def test_change_between_decision_and_worker_is_not_charged(self):
        self.state.write_text('2 100 1\n')
        self.assertEqual(self.cycle(1000, WORKER_CHANGE='pending'), [])
        self.assertEqual(self.state.read_text(), '2 100 1\n')
        self.assertEqual(self.cycle(1000, WORKER_CHANGE='stopped'), [])
        self.assertFalse(self.state.exists())

    def test_manual_stop_during_wait_cancels_delayed_interface_up(self):
        for stop in ('radio', 'station', 'network'):
            for step in (1, 2, 3):
                with self.subTest(stop=stop, step=step):
                    self.state.write_text(f'{step} 100 1\n')
                    calls = self.cycle(1000, STOP_LATER=stop, STA='sta7')
                    self.assertTrue(calls)
                    self.assertNotIn('ubus call network.interface.client up', calls)
                    self.assertFalse(self.state.exists())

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
        self.assertEqual(self.cycle(1000, BASE='90'), ['ubus call network.interface.client down', 'ubus call network.interface.client up'])
        self.assertEqual(self.cycle(1010, BASE='90'), [])
        for t, fail in ((1300, ''), (1600, '1'), (1900, '')):
            calls = self.cycle(t, BASE='90', STA='sta7', FAIL=fail)
            self.assertIn('REASSOCIATE', calls[0])
            self.assertEqual(calls[1:], (['iw dev sta7 disconnect'] if fail else [])
                             + ['ubus call network.interface.client up'])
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
        self.assertEqual(self.cycle(1300, BASE='90'), ['ubus call network.interface.client down', 'ubus call network.interface.client up'])
        self.assertEqual(self.cycle(1600, BASE='120'), [])
        self.assertFalse(self.state.exists())

    def test_manual_exclusions_selection_and_persistent_demotion(self):
        self.link('fiber', 'up')
        self.assertEqual(self.cycle(1000, MANUAL='client', BASE='90'), [])
        (self.root / 'client.demoted').touch()
        self.assertEqual(self.cycle(1300, BASE='90'), [])
        self.assertEqual(self.cycle(1600, MANUAL='client', SELECTED='client', BASE='90'),
                         ['ubus call network.interface.client down', 'ubus call network.interface.client up'])
        (self.root / 'client.demoted').unlink()
        (self.root / 'fiber.demoted').touch()
        self.assertEqual(self.cycle(1900), ['ubus call network.interface.client down', 'ubus call network.interface.client up'])

    def test_manual_backup_matches_route_policy_for_modem_recovery(self):
        (self.root / 'cellular').write_text('down 3 0 0 100\n')
        self.link('client', 'up')
        check = '''
H_HEAL=1
sec_for_iface_h() { log check "$1"; return 1; }
_watchdog_round heal
log routes "$_e_cnt" "${_e_anyup:-0}" recovery "$_h_cnt" "${_h_anyup:-0}" down "$_h_dcnt"
'''
        self.assertEqual(self.cycle(1000, check, MANUAL='client'),
                         ['check cellular', 'routes 1 0 recovery 1 0 down 1'])
        for options in ({}, dict(MANUAL='client', SELECTED='client')):
            self.assertEqual(self.cycle(1000, check, **options),
                             ['check cellular', 'routes 2 1 recovery 2 1 down 1'])
        # A manual link going down at the same time is not a common outage.
        self.link('client', 'down', 110)
        self.assertEqual(self.cycle(1000, check, MANUAL='client'),
                         ['check cellular', 'routes 1 0 recovery 1 0 down 1'])
        self.assertEqual(self.cycle(1000, check, MANUAL='client cellular'),
                         ['routes 0 0 recovery 0 0 down 0'])

    def test_loss_of_last_path_starts_fresh_budget_then_escalates(self):
        self.link('fiber', 'up')
        self.state.write_text("3 950 6\n")
        self.assertEqual(self.cycle(1000), [])
        self.link('fiber', 'down', 1010)
        self.assertEqual(self.cycle(1010), ['ubus call network.interface.client down', 'ubus call network.interface.client up'])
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
