"""Simulate netifd recovery with no access to real interfaces or USB ports."""
import subprocess
import tempfile
import unittest
from test_runtime_audit import function


class Recovery(unittest.TestCase):
    def run_case(self, script):
        functions = '\n'.join(function(name, 'health.sh') for name in
                              ('_recovery_note', '_silent_recovery', '_wds_state', 'judge'))
        functions = functions.replace('/sys/class/net/', '$HDIR/sys/').replace('/var/lock/', '$HDIR/')
        functions = functions.replace('[ -c "$wdm" ]', '[ "$wdm" = /dev/cdc-wdm9 ]')
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(['busybox', 'ash', '-ec', functions + r"""
HDIR=$PWD
HEAL_COOLDOWN=300 H_FAILN=3 H_OKN=5 H_RTGT=test
mkdir -p sys/nic/statistics sys/nic/device/usbmisc/cdc-wdm9
echo 42 >sys/nic/statistics/rx_packets
curl() { exit 49; }
probe_restricted() { [ "$limited" = yes ]; }
iface_dev() { echo nic; }
iface_dialing() { [ "$busy" = yes ]; }
cell_trial_active() { [ "$trial" = yes ]; }
uptime_s() { echo 9999; }
_ev() { :; }
_heal_start() { echo "$*"; }
fuser() { [ "$held" = yes ]; }
uci() { echo /dev/cdc-wdm9; }
readlink() { echo /usb/1-2:1.4; }
ifstatus() { echo dummy; }
jsonfilter() {
    cat >/dev/null
    case "$*" in *cid_4*) echo "$WDS_IDS";; *) echo qmiraw true "${pending:-false}" true nic ;; esac
}
uqmi() {
    [ "$*" = "-s -d /dev/cdc-wdm9 -t 2000 --set-client-id wds,16 --get-data-status" ] || exit 52
    echo "$WDS_ANSWER"
}
check() { _silent_recovery mobile 1-2 qmiraw "$1"; }
WDS_IDS=16 WDS_ANSWER=disconnected
""" + script], cwd=tmp, capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
            return result.stdout.splitlines()

    def test_silent_backoff_and_budget_survive_gone(self):
        result = self.run_case("""
echo 'down 126 0 0 1' > mobile
touch mobile.nodata
check 100
check 189
check 190
cat .recovery_mobile
echo 'gone 0 0 0 198' > mobile
judge mobile 1 43
test -s mobile.nodata
check 489
check 490
check 1389
check 1390
check 3190
check 9999
cat .recovery_mobile
for n in 1 2 3 4; do judge mobile 1 43; done
test ! -e mobile.nodata
test ! -e .recovery_mobile
""")
        self.assertEqual(result, ['_heal_reconnect mobile', 'lost 490'] + ['_heal_reconnect mobile'] * 3 + ['exhausted 0'])

    def test_whitelist_incoming_manual_or_pending(self):
        self.assertEqual(self.run_case("""
check 100
limited=yes check 200
cat .recovery_mobile
echo 55 >sys/nic/statistics/rx_packets
check 300
cat .recovery_mobile
check 370
trial=yes check 500
busy=yes check 600
"""), ['limited 0', 'traffic 390'])

    def test_overflow_is_a_delta_and_never_overrides_limited_service(self):
        self.assertEqual(self.run_case("""
WDS_ANSWER=connected
echo 5 >sys/nic/statistics/rx_over_errors
check 100
echo 6 >sys/nic/statistics/rx_over_errors
limited=yes check 200
cat .recovery_mobile
check 210
echo 7 >sys/nic/statistics/rx_over_errors
check 290
cat .recovery_mobile
check 590
cat .recovery_mobile
"""), ['limited 0', '_heal_reconnect mobile', 'overflow 590', '_heal_reconnect mobile', 'silent 1490'])

    def test_query_is_bounded_and_not_a_second_owner(self):
        self.assertEqual(self.run_case("""
_wds_state mobile 1-2 nic
WDS_ANSWER=connected _wds_state mobile 1-2 nic
! _wds_state mobile 1-3 nic
! pending=true _wds_state mobile 1-2 nic
! held=yes _wds_state mobile 1-2 nic
! WDS_IDS='' _wds_state mobile 1-2 nic
! WDS_IDS=bad _wds_state mobile 1-2 nic
! WDS_ANSWER=unknown _wds_state mobile 1-2 nic
"""), ['lost', 'connected'])

    def test_backup_slows_retries_even_when_wds_reports_connected(self):
        self.assertEqual(self.run_case("""
_h_anyup=1 WDS_ANSWER=connected
check 500
check 600
check 900
cat .recovery_mobile
"""), ['_heal_reconnect mobile', 'silent 1200'])

    def test_backup_hard_limit_and_up_race(self):
        src = '\n'.join(function(name, 'health.sh') for name in ('heal', '_recovery_note', 'judge'))
        src += r"""
HDIR=$PWD CFG=5gmodem RES=$PWD
H_HEAL=1 H_HEALWIFI=0 H_FAILN=3 H_OKN=2 HEAL_MAX=6 HEAL_COOLDOWN=300
fg360_native() { return 1; }
cell_trial_active() { return 1; }
iface_dialing() { return 1; }
iface_up_or_dialing() { [ "$pending" = yes ]; }
sec_for_iface_h() { echo unit; }
ucinet_has() { return 1; }
heal_cap() { echo 2; }
usb_path_present() { return 0; }
iface_dev() { echo ''; }
uptime_s() { echo "$now"; }
uci() { case "$3" in *.path) echo 1-2;; *.kind) echo hilink;; esac; }
jsonfilter() { cat >/dev/null; case "$2" in *.autostart) echo true ;; esac; }
mmcli() { :; }
_ev() { :; }
_heal_start() { echo "${1##*/} $2"; }
echo 'up 0 10 5 10' > backup
echo 'down 10 0 0 10' > modem
echo '1 100 1' > modem.heal
now=500
heal
test ! -e .hard_modem || exit 1
rm backup
now=900 pending=yes
heal
test ! -e .hard_modem || exit 1
pending=no
heal
test -e .hard_modem || exit 1
now=1250
heal
judge modem 1 5
test -e .hard_modem || exit 1
judge modem 1 5
test ! -e .hard_modem
"""
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(['busybox','ash','-c',src], cwd=tmp, capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stderr), (0,''), result.stdout)
            self.assertEqual(result.stdout.splitlines(), ['_heal_reconnect modem', 'hilink.sh reboot', '_heal_reconnect modem'])

    def test_hotplug_and_sessionwatch_share_mm_restart_guard(self):
        src = function('_mm_reset_allowed','lib.sh').replace('/tmp/5gmodem/health','$PWD')
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['busybox','ash','-ec',src + """
_mm_reset_allowed mobile
echo 'down 0 1 4 200' >mobile
! _mm_reset_allowed mobile
echo 'gone 0 0 0 200' >mobile
echo 'up 0 2 4 300' >wan
! _mm_reset_allowed mobile
rm wan
_mm_reset_allowed mobile
touch .hard_mobile
! _mm_reset_allowed mobile
"""],cwd=tmp,check=True)
