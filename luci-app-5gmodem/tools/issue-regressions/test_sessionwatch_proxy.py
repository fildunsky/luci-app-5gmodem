import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


class SessionWatchProxy(unittest.TestCase):
    down = {'up': False, 'pending': False, 'autostart': True}

    def recover(self, status, *, proto='mbim', after_wait=None, guard=''):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'status').write_text(json.dumps(status))
            if after_wait is not None:
                (root / 'next').write_text(json.dumps(after_wait))
            if guard == 'no_sim':
                (root / 'simwait').mkdir()
                (root / 'simwait' / 'modem').touch()
            functions = '\n'.join(function(name, 'sessionwatch.sh').replace('/tmp/5gmodem', '$RUN_DIR')
                                  for name in ('_stray_iface_down', '_stray_redial', '_recover_stray_proxy'))
            stubs = r'''
standby_active() { [ "$GUARD" = standby ]; }
pidof() {
	case "$*" in
		ModemManager) [ "$GUARD" = modemmanager ] ;;
		'mbim-proxy qmi-proxy') [ "$GUARD" != no_proxy ] ;;
		*) return 1 ;;
	esac
}
uci() {
	case "$*" in
		'-q show network') [ "$GUARD" != managed_proxy ] || echo "network.extra.proto='mbimp'" ;;
		'-q get 5gmodem.@5gmodem[0].network') echo modem ;;
		'-q get network.modem.proto') echo "$PROTO" ;;
	esac
}
ubus() { [ "$GUARD" != ubus_error ] && cat "$RUN_DIR/status"; }
jsonfilter() {
	python3 -c 'import json,sys; data=json.load(sys.stdin)
for key in ("up", "pending", "autostart"):
    if key in data: print(json.dumps(data[key]))'
}
pgrep() { [ "$GUARD" = "$2" ]; }
_stray_ok() { [ "$GUARD" != cooldown ]; }
_sw_sim_ready() { [ "$GUARD" != sim_not_ready ]; }
_log() { :; }
killall() { echo "kill $1" >> "$RUN_DIR/events"; }
ifup() { echo "up $1" >> "$RUN_DIR/events"; }
sleep() { [ ! -f "$RUN_DIR/next" ] || mv "$RUN_DIR/next" "$RUN_DIR/status"; }
'''
            protocols = '\n'.join(function(name, 'lib.sh') for name in ('_proto_cls', 'proto_in', 'proto_re'))
            result = shell(stubs + protocols + '\n' + functions + '\n_recover_stray_proxy\nwait',
                           dict(os.environ, RUN_DIR=directory, PROTO=proto, GUARD=guard))
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            events = root / 'events'
            return events.read_text().splitlines() if events.exists() else []

    def test_up_or_starting_direct_links_are_untouched(self):
        for proto in ('mbim', 'qmi', 'qmiraw'):
            for status in ({**self.down, 'up': True}, {**self.down, 'pending': True}):
                with self.subTest(proto=proto, status=status):
                    self.assertEqual(self.recover(status, proto=proto), [])

    def test_a_down_autostart_link_still_recovers(self):
        for proto in ('mbim', 'qmi', 'qmiraw'):
            self.assertEqual(self.recover(self.down, proto=proto),
                             ['kill mbim-proxy', 'kill qmi-proxy', 'up modem'])

    def test_manual_unknown_or_managed_interfaces_are_untouched(self):
        for status in ({}, {**self.down, 'autostart': False}):
            self.assertEqual(self.recover(status), [])
        self.assertEqual(self.recover(self.down, proto='mbimp'), [])
        for guard in ('standby', 'modemmanager', 'managed_proxy', 'no_proxy', 'lpac', 'mbimcli',
                      'umbim', 'uqmi', r'[m]bim\.sh', r'[q]mi\.sh', 'cooldown', 'no_sim', 'ubus_error'):
            with self.subTest(guard=guard):
                self.assertEqual(self.recover(self.down, guard=guard), [])

    def test_proxy_cleanup_still_respects_sim_detection(self):
        self.assertEqual(self.recover(self.down, guard='sim_not_ready'),
                         ['kill mbim-proxy', 'kill qmi-proxy'])

    def test_delayed_redial_rechecks_if_netifd_has_already_recovered(self):
        for status in ({**self.down, 'up': True}, {**self.down, 'pending': True}):
            self.assertEqual(self.recover(self.down, after_wait=status),
                             ['kill mbim-proxy', 'kill qmi-proxy'])

    def test_cooldowns_start_at_the_first_attempt_instead_of_boot(self):
        with tempfile.TemporaryDirectory() as directory:
            definitions = '\n'.join(function(name, 'sessionwatch.sh').replace('/tmp/5gmodem', '$RUN_DIR')
                                    for name in ('_revive', '_stray_ok'))
            result = shell(definitions + r'''
_now() { echo "$NOW"; }
_log() { :; }
standby_active() { return 1; }
iface_dialing() { return 1; }
iface_up() { echo "revive $NOW"; }
COOLDOWN=180
for NOW in 30 60 150 210; do
	_revive modem down
	if _stray_ok; then echo "proxy $NOW"; fi
done
''', dict(os.environ, RUN_DIR=directory))
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertEqual(result.stdout.splitlines(), ['revive 30', 'proxy 30', 'proxy 150', 'revive 210'])

    def test_session_check_does_not_interrupt_qmi_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'qmi.sh').touch()
            check = function('check_one', 'sessionwatch.sh').replace('/tmp/5gmodem', '$RUN_DIR')
            check = check.replace('/lib/netifd/proto/', '$RUN_DIR/')
            result = shell(check + r'''
standby_active() { return 1; }
usb_path_present() { return 0; }
uci() { echo /dev/cdc-wdm0; }
proto_in() { [ "$1:$2" = uqmi:qmi ] || [ "$1:$2" = direct:qmi ]; }
_kill_stuck_uqmi() { echo "kill $1"; }
_sw_iface_stopped() { [ "$RECHECK" != pending ]; }
_sw_sim_ready() { return 0; }
_sw_run() { :; }
_revive() { echo "revive $1 $3"; }
ifstatus() { printf '{"up": false, "autostart": true, "pending": %s}\n' "$PENDING"; }
: > "$RUN_DIR/sw_down_starting"
PENDING=true
check_one 1-1 starting qmi ""
[ ! -e "$RUN_DIR/sw_down_starting" ] || exit 1
PENDING=false
check_one 1-1 stopped qmi ""
RECHECK=pending
check_one 1-1 stopped qmi ""
RECHECK=down
check_one 1-1 stopped qmi ""
check_one 1-1 stopped qmi ""
''', dict(os.environ, RUN_DIR=directory))
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertEqual(result.stdout.splitlines(), ['kill /dev/cdc-wdm0', 'revive stopped start'])

    def test_recovery_of_stopped_direct_interface_only_requests_up(self):
        with tempfile.TemporaryDirectory() as directory:
            revive = function('_revive', 'sessionwatch.sh').replace('/tmp/5gmodem', '$RUN_DIR')
            result = shell(revive + r'''
standby_active() { return 1; }
_now() { echo 30; }
_log() { :; }
_sw_iface_stopped() { [ "$PENDING" != yes ]; }
iface_dialing() { [ "$PENDING" = yes ]; }
iface_up() { echo unexpected-restart; }
ubus() { echo "$*" >> "$RUN_DIR/events"; }
PENDING=yes
_revive modem down start
_revive modem stale-context
[ ! -e "$RUN_DIR/sw_last_modem" ] || exit 1
PENDING=no
_revive modem down start
cat "$RUN_DIR/events"
''', dict(os.environ, RUN_DIR=directory))
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertEqual(result.stdout.splitlines(), ['call network.interface up {"interface":"modem"}'])

    def test_heal_pause_tracks_only_active_cell_changes(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            job = folder / 'trial-1-1'
            job.mkdir()
            (job / 'pid').write_text('123\n')
            (folder/'123').mkdir()
            (folder/'123/cmdline').write_bytes(b'/bin/sh\0/usr/share/5gmodem/cell-trial.sh\0openwrt\x001-1')
            script = function('cell_trial_active', 'health.sh').replace('/tmp/5gmodem', work).replace('/proc/', work+'/')
            for phase in ('preparing','applying','waiting','measuring','restoring','hard','soft','fallback'):
                (job/'state').write_text(phase+'\n')
                self.assertEqual(shell(script+'\ncell_trial_active 1-1 changing').returncode,
                                 int(phase in ('hard','soft','fallback')))
                self.assertEqual(shell(script+'\ncell_trial_active 1-2 changing').returncode, 1)
            (job/'state').write_text('waiting\n')
            (folder/'123/cmdline').write_bytes(b'other')
            self.assertEqual(shell(script+'\ncell_trial_active 1-1 changing').returncode, 1)

    def test_internet_watchdog_rechecks_pending_after_a_failed_probe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'modem').write_text('down 3 0 100\n')
            heal = function('heal', 'health.sh').replace('/lib/netifd/proto/', '$HDIR/protos/')
            source = function('cell_trial_active', 'health.sh') + '\n' + heal + '\n' + function('iface_dialing', 'lib.sh') + r'''
fg360_native() { return 1; }
sec_for_iface_h() { echo m_1_1; }
heal_cap() { echo 1; }
usb_path_present() { return 0; }
uptime_s() { echo 400; }
uci() {
	case "$*" in
		*network.modem.proto) echo "$PROTO" ;;
		*5gmodem.m_1_1.path) echo 1-1 ;;
	esac
}
ubus() { echo status; }
jsonfilter() {
	cat >/dev/null
	case "$2" in
		*.autostart) echo true ;;
		'@.pending') echo "$PENDING" ;;
	esac
}
_ev() { echo "$*"; }
H_HEAL=1
CFG=5gmodem
RES="$HDIR"
HEAL_COOLDOWN=300
HEAL_MAX=3
PENDING=true
heal
[ ! -e "$HDIR/modem.noproto" ] || exit 1
PENDING=false
heal
[ -f "$HDIR/modem.noproto" ]
'''
            for proto in ('mbim', 'qmi', 'qmiraw', 'modemmanager', 'fibocom', 'xmm', 'atc', 'mbimp'):
                with self.subTest(proto=proto):
                    (root / 'modem.noproto').unlink(missing_ok=True)
                    result = shell(source, dict(os.environ, HDIR=directory, PROTO=proto))
                    self.assertEqual((result.returncode, result.stderr), (0, ''))
                    self.assertEqual(result.stdout.splitlines(),
                                     [f'healing modem: protocol {proto} is not installed - healing postponed'])

    def test_autosetup_recognizes_up_and_pending_as_an_existing_dial(self):
        source = function('iface_up_or_dialing', 'lib.sh') + r'''
ubus() { printf '%s\n' "$FLAGS"; }
jsonfilter() { cat; }
for state in 'true false' 'false true' 'false false'; do
	FLAGS=$(printf '%s\n' $state)
	if iface_up_or_dialing modem; then echo keep; else echo start; fi
done
'''
        result = shell(source)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout.splitlines(), ['keep', 'keep', 'start'])

    def test_detached_health_reconnect_does_not_restart_a_new_dial(self):
        source = function('_heal_reconnect', 'health.sh') + r'''
standby_active() { return 1; }
iface_dialing() { [ "$PENDING" = yes ]; }
ifdown() { echo "down $1"; }
sleep() { PENDING=$DURING_SLEEP; }
_heal_cmd() { echo "$*"; }
PENDING=yes
_heal_reconnect modem
PENDING=no
DURING_SLEEP=yes
_heal_reconnect modem
PENDING=no
DURING_SLEEP=no
_heal_reconnect modem
'''
        result = shell(source)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout.splitlines(), ['down modem', 'down modem', 'iface_up modem'])

    def test_modemmanager_rechecks_netifd_after_checking_the_bearer(self):
        source = '\n'.join(function(name, 'lib.sh') for name in
                           ('mm_auto_allowed', 'ucinet_get', 'mm_path_matches', 'mmk_val', 'mmk_imei', 'iface_for_imei'))
        source += '\n' + function('_mm_profile_matches', 'mm-inhibit.sh')
        source += '\n' + function('_mm_ifup_if_down', 'mm-inhibit.sh') + r'''
CFG=5gmodem RES=$RUN
uci() {
	case "$*" in
		*.m_park_*.network) [ "$RACE" = swap ] && echo parked ;;
		*.network) echo modem ;;
		*parked.modem_imei) echo 123456789012345 ;;
		*parked.modem_swapped) echo 1 ;;
		*.modem_imei) [ "$RACE" = swap ] && echo 000000000000000 || echo 123456789012345 ;;
		*.auto) [ "$RACE" = manual ] && echo 0 ;;
		*.proto) echo modemmanager ;;
	esac
}
mmcli() {
	if [ "$1" = -L ]; then echo /Modem/0
	else
		echo 'modem.generic.device: /sys/test/1-1'
		echo 'modem.generic.state: registered'
		echo 'modem.3gpp.imei: 123456789012345'
	fi
}
mm_ghost_bearer() {
	[ "$RACE" != yes ] || touch "$RUN/pending"
	return 1
}
ifstatus() {
	if [ -f "$RUN/up" ]; then echo '{"up": true}'
	elif [ -f "$RUN/pending" ]; then echo '{"up": false, "pending": true}'
	else echo '{"up": false, "pending": false}'; fi
}
logger() { :; }
ifup() { printf '%s\n' "$1" > "$RUN/up"; }
sleep() { :; }
_mm_ifup_if_down 1-1
wait
[ ! -f "$RUN/1-1.ifup" ]
'''
        for race in ('yes', 'no', 'swap', 'manual'):
            with self.subTest(race=race), tempfile.TemporaryDirectory() as directory:
                setup = Path(directory, 'modemswitch.sh')
                setup.write_text('#!/bin/sh\necho "$@" > "$RUN/setup"\n')
                setup.chmod(0o700)
                result = shell(source, dict(os.environ, RUN=directory, RACE=race))
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                root = Path(directory)
                if race in ('swap', 'manual'):
                    self.assertFalse((root / 'up').exists())
                    if race == 'swap':
                        self.assertEqual((root / 'setup').read_text().strip(), 'autosetup 1-1 123456789012345')
                    else:
                        self.assertFalse((root / 'setup').exists())
                elif race == 'yes':
                    self.assertTrue((root / 'pending').is_file())
                    self.assertFalse((root / 'up').exists())
                else:
                    self.assertEqual((root / 'up').read_text(), 'modem\n')
