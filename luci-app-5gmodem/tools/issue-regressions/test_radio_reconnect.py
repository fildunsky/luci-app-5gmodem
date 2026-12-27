"""Exercise the actual ash workers with fake AT, UCI and network interfaces."""
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


SOURCE = (SHARE / 'bands.sh').read_text()
WORKERS = (SOURCE[SOURCE.index('_celllock_effective()'):SOURCE.index('_bands_live()')] +
           '\n'.join(function(name, 'bands.sh') for name in
                     ('active_modem', '_bands_after_write', '_bands_set_bg')))
STUBS = r"""
_bs_am=1-1
_bs_sec=m_1_1
. "$RES/$PROFILE"
_DEVICE=/dev/null
_bands_qmi_mode() { return 2; }
_bands_kick() { :; }
_bands_flush() { :; }
_persist_mode() { :; }
logger() { :; }
uci() {
    case "$*" in
        '-q get 5gmodem.m_1_1.network') echo wan1 ;;
        '-q get 5gmodem.m_1_2.network') echo wan2 ;;
        '-q get network.wan1.modem_path') echo "${BINDING:-1-1}" ;;
        '-q get network.wan2.modem_path') echo 1-2 ;;
        *'.auto') echo "${AUTO:-1}" ;;
        *'get 5gmodem.m_1_1.celllock') cat saved ;;
        *'set 5gmodem.m_1_1.celllock='*) echo "${3#*=}" > saved ;;
        *'delete 5gmodem.m_1_1.celllock') : > saved ;;
    esac
}
at_lock() {
    exec 8>at.lock
    flock 8
    _AT_LOCK_HELD=null
}
at_unlock() {
    flock -u 8
    exec 8>&-
    unset _AT_LOCK_HELD
}
check_port() {
    if [ -n "$_AT_LOCK_HELD" ] || ! flock -n at.lock true; then echo blocked >> trace; fi
}
ubus() { check_port; echo "$2 $3" >> trace; }
sms_tool() {
    case "$4" in
        *mode_pref*,*) echo "$4" >> trace ;;
        *common/4g*,*) [ "$FAIL" != 1 ] || return 1; [ "$FAIL" != 2 ] || echo ERROR ;;
        *common/4g*) echo "+QNWLOCK: \"common/4g\",$LOCK" ;;
        *save_ctrl*) : ;;
        *) echo "unexpected $4" >> trace; return 1 ;;
    esac
}
at_query() {
    check_port
    echo "$2" >> trace
    case "$2" in
        AT+CGREG\?) echo "+CGREG: 2,${UMTS:-5},\"0010\"" ;;
        AT+C5GREG\?) echo '+C5GREG: 2,1' ;;
        AT+CEREG\?) echo "+CEREG: 2,${LTE:-1}" ;;
        AT) echo OK ;;
        *) return 1 ;;
    esac
}
sleep() {
    check_port
    if [ "$1" = "$WAIT" ]; then
        : > waiting
        for i in $(seq 1 200); do [ -f release ] && break; /bin/sleep .01; done
    fi
}
BANDS_ACTIVE_MODEM=$_bs_am
: > trace
echo 'cell 1300 0' > saved
"""


class RadioReconnect(unittest.TestCase):
    def run_ash(self, body, profile='2c7c0800RG500Q-EA'):
        with tempfile.TemporaryDirectory() as tmp:
            source = WORKERS.replace('/tmp/5gmodem/', tmp + '/')
            source = source.replace('/sys/bus/usb/devices/', tmp + '/bus/').replace('[ -c "$dev" ]', '[ -c /dev/null ]')
            env = dict(os.environ, D=tmp, PROFILE=profile, RES=str(SHARE / 'modemband'))
            result = shell('cd "$D" || exit 1\n' + source + '\n' + STUBS + body + '\nwait\n', env)
            self.assertEqual(result.returncode, 0, result.stderr)
            trace = (Path(tmp) / 'trace').read_text().splitlines()
            self.assertNotIn('blocked', trace)
            return result.stdout.splitlines(), trace

    def test_wds_recovery_only_for_a_confirmed_loss_on_every_client(self):
        for config, expected in (
                ('', True), ('PROFILE_PROTO=qmiraw', True),
                ('C4=; C6=8', True), ('C6=8', True),
                ('PROFILE_OWNER=mm', False), ('PROFILE_PROTO=mbim', False),
                ('_BAND_RECOVERY=', False), ('_BANDS_APPLY_LIVE=reconnect', False),
                ('C4=', False), ('C4=invalid', False), ('AUTO=0', False),
                ('BINDING=2-1', False), ('STATE=pending', False),
                ('WDS=connected', False), ('WDS=unknown', False),
                ('WDS=error', False), ('WDS=transient', False),
                ('C6=8; WDS=ipv6', False), ('WDS=replaced', False),
                ('WDS=standby', False), ('WDS=simwait', False)):
            with self.subTest(config=config):
                script = function('_bands_kick', 'bands.sh') + r'''
_BANDS_APPLY_LIVE=1
_BAND_RECOVERY=wds
PROFILE_PROTO=qmi PROFILE_OWNER=direct C4=7 C6= STATE=up WDS=down
mkdir -p bus/1-1:1.0/usbmisc/cdc-wdm0 simwait
uci() {
    case "$3" in
        5gmodem.m_1_1.network) echo wan1 ;;
        network.wan1.modem_path) echo "$BINDING" ;;
        network.wan1.proto) echo "$PROFILE_PROTO" ;;
        network.wan1.auto) echo "$AUTO" ;;
        network.wan1.device) echo /dev/cdc-wdm0 ;;
    esac
}
ifstatus() { [ "$1" = wan1 ]; }
jsonfilter() {
    case "$2" in
        @.proto) printf '%s\ntrue\n%s\ntrue\n' "$PROFILE_PROTO" "$([ "$STATE" = pending ] && echo true || echo false)" ;;
        @.data.cid_4) echo "$C4" ;;
        @.data.cid_6) echo "$C6" ;;
    esac
}
uqmi() {
    check_port
    [ "$1:$2:$3:$6:$8" = "-s:-d:/dev/cdc-wdm0:--set-client-id:--get-data-status" ] || return 1
    case "$WDS:$7" in
        ipv6:wds,8|connected:*) echo '"connected"'; return ;;
        transient:*) [ ! -f once ] || { echo '"connected"'; return; }; : >once ;;
        unknown:*) echo '"unknown"'; return ;;
        error:*) return 1 ;;
        replaced:*) echo new > "$_ri_token" ;;
        standby:*) touch standby ;;
        simwait:*) touch simwait/wan1 ;;
    esac
    echo '"disconnected"'
}
''' + config + '\nat_lock; _bands_kick'
                _, trace = self.run_ash(script, profile='1bc71040')
                self.assertEqual(trace, ['network.interface.wan1 down', 'network.interface.wan1 up']
                                 if expected else [])

    def test_registration_matches_profile_not_mode_number(self):
        for mode, domain in [('1', 'CGREG'), ('2', 'CEREG'), ('4', 'C5GREG')]:
            with self.subTest(mode=mode):
                _, trace = self.run_ash('at_lock; _bands_set_bg mode setmode ' + mode)
                self.assertEqual(trace[1:], ['AT+' + domain + '?', 'network.interface.wan1 down',
                                             'network.interface.wan1 up'])
        output, _ = self.run_ash(r'''
. "$RES/_fibocom_fm350_common"
_fm350_no_nr() { return 1; }
_ri_domains 4
_ri_domains 14
. "$RES/2cd20001"
_ri_domains 5
''')
        self.assertEqual(output, ['CEREG CGREG', 'C5GREG', 'CEREG'])

    def test_auto_falls_back_to_packet_registration_and_respects_data_off(self):
        _, trace = self.run_ash('LTE=11; AUTO=0; at_lock; _bands_set_bg mode setmode 0')
        self.assertEqual(trace[1:], ['AT+CEREG?', 'AT+CGREG?', 'network.interface.wan1 down'])

    def test_rapid_3g_to_lte_before_and_during_teardown(self):
        for initial in ('UMTS=2; WAIT=2', 'UMTS=1; WAIT=3'):
            with self.subTest(initial=initial):
                _, trace = self.run_ash(initial + r"""
at_lock; _bands_set_bg mode setmode 1
first=$!
for i in $(seq 1 200); do [ -f waiting ] && break; /bin/sleep .01; done
[ -f waiting ] || exit 1
WAIT=0
at_lock; _bands_set_bg mode setmode 2
wait "$!"
: > release
wait "$first"
""")
                self.assertEqual([x for x in trace if x.startswith('network.')],
                                 ['network.interface.wan1 down', 'network.interface.wan1 up'])
                self.assertEqual([x for x in trace if x.startswith('AT+')], ['AT+CGREG?', 'AT+CEREG?'])

    def test_registration_timeout_still_attempts_recovery(self):
        _, trace = self.run_ash('LTE=2; at_lock; _bands_set_bg mode setmode 2')
        self.assertEqual(trace.count('AT+CEREG?'), 40)
        self.assertEqual(trace[-2:], ['network.interface.wan1 down', 'network.interface.wan1 up'])

    def test_rejected_mode_does_not_restart_the_interface(self):
        _, trace = self.run_ash(r"""
sms_tool() { echo ERROR; }
at_lock; _bands_set_bg mode setmode 1
""")
        self.assertEqual(trace, [])

    def test_fm350_lock_result_does_not_depend_on_optional_band_restore(self):
        output, _ = self.run_ash(r"""
_fibocom_band_at() { [ "$1" != "$FAIL" ]; }
_fm350_reapply_bands() { return 1; }
_celllock_write cell 1500 123
cat saved
FAIL=AT+EMMCHLCK=0
_celllock_write off || echo rejected
cat saved
""", profile="0e8d7127")
        self.assertEqual(output, ['cell 1500 123', 'rejected', 'cell 1500 123'])

    def test_rebound_interface_is_untouched(self):
        _, trace = self.run_ash('BINDING=1-2; at_lock; _bands_set_bg mode setmode 2')
        self.assertEqual(trace[1:], ['AT+CEREG?'])

    def test_second_modem_does_not_cancel_first(self):
        _, trace = self.run_ash(r'''
_ri_claim
( _bs_am=1-2; _bs_sec=m_1_2; _ri_claim; _reconnect_iface CEREG )
_reconnect_iface CGREG
''')
        self.assertIn('network.interface.wan1 up', trace)
        self.assertIn('network.interface.wan2 up', trace)

    def test_cell_lock_releases_port_before_reconnect(self):
        output, trace = self.run_ash(r'''
at_lock
LOCK=1,1500,0
_celllock_write cell 1500 0 && _reconnect_iface CEREG
cat saved
''')
        self.assertEqual(output, ['cell 1500 0'])
        self.assertEqual(trace, ['AT+CEREG?', 'network.interface.wan1 down', 'network.interface.wan1 up'])

    def test_off_beats_stale_lock_and_rejection_does_not_replace_it(self):
        output, _ = self.run_ash(r'''
LOCK=0
_celllock_effective
_celllock_write cell 1500 123 || echo mismatch
LOCK=1,1500,123
FAIL=1; _celllock_write cell 1500 123 || echo transport
FAIL=2; _celllock_write cell 1500 123 || echo rejection
cat saved
LOCK=1,1500
_celllock_effective
FAIL=0; LOCK=0; _celllock_write off
[ -s saved ] || echo cleared
''')
        self.assertEqual(output, ['off', 'mismatch', 'transport', 'rejection', 'cell 1300 0',
                                  'Unsupported', 'cleared'])

    def test_ec200a_live_lock_and_watchdog_ownership(self):
        output, trace = self.run_ash(r'''
sms_tool() {
    echo "$4" >> trace
    case "$4" in
        *common/4g*,0) echo 0,0,0 > live ;;
        *common/4g*) echo "+QNWLOCK: \"common/4g\",$(cat live)" ;;
    esac
}
echo 1,1400,0 > live
_celllock_effective
_release_expected="cell 1300 0"
_celllock_write off || echo protected
cat saved
echo 1,1300,0 > live
_celllock_write off && echo released
_celllock_effective
''', profile='2c7c6005EC200A-EL')
        self.assertEqual(output, ['cell 1400 0', 'protected', 'cell 1300 0', 'released', 'off'])
        self.assertEqual(trace.count('at+qnwlock="common/4g",0'), 1)
        self.assertEqual(trace.index('at+qnwlock="common/4g",0'), 4)

    def test_write_only_modem_keeps_recovery_control(self):
        output, _ = self.run_ash(r'''
_CELLLOCK_READBACK=
_CELLLOCK_WRITEONLY=1
getcelllock() { echo off; }
_celllock_effective
: > saved
_celllock_effective
''')
        self.assertEqual(output, ['cell 1300 0 remembered', 'off unlockable'])


if __name__ == '__main__':
    unittest.main()
