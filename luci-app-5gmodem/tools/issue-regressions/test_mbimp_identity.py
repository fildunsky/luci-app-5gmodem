"""Run the netifd handler against synthetic devices and a private process table."""
import re
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import ROOT, shell


class MbimpIdentity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = 'INCLUDE_ONLY=1\n' + (ROOT / 'root/lib/netifd/proto/mbimp.sh').read_text()
        self.source = self.source.replace('/tmp/5gmodem', tmp.name).replace('/sys/class/', tmp.name + '/class/')
        self.source = self.source.replace('/proc/$pid/stat', tmp.name + '/stat')
        self.source = self.source.replace('/proc/uptime', tmp.name + '/time')
        (self.root / 'time').write_text('0.0 0\n')
        node = self.root / 'class/usbmisc/cdc-wdm7'
        usb = self.root / '1-1'
        node.mkdir(parents=True)
        (usb / '1-1:1.0').mkdir(parents=True)
        (usb / 'devnum').write_text('8\n')
        (node / 'device').symlink_to(usb / '1-1:1.0')
        self.source += f'\ncd {tmp.name}\n' + r"""
_MBIMP_DEV=/dev/cdc-wdm7
_MBIMP_ID=$(_mbimp_identity "$_MBIMP_DEV")
sleep() { read -r n _ < time; echo "$((${n%%.*} + $1)).0 0" > time; }
pidof() { case "$1" in mbim-proxy) echo 987654 ;; *) [ "$busy" = yes ] ;; esac; }
kill() { echo "signal $*"; }
"""

    def check(self, code, expected):
        p = shell(self.source + code)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(re.sub(r'\[[0-9]+\]', '[PID]', p.stdout.strip()), expected, p.stderr)

    def test_only_cold_profile_retries_caps(self):
        probe = r"""
_mbimp_cli() {
    echo attempt >> calls
    [ "$(wc -l < calls)" -lt 3 ] || echo 'Device ID'
}
"""
        self.check(probe + '_mbimp_caps 1e2d:00b3 && wc -l < calls', '3')
        self.check(probe + ': > calls; ! _mbimp_caps 413c:81d7 && wc -l < calls', '1')
        self.check('echo 0.0 0 > time; _mbimp_cli() { return 1; }; ! _mbimp_caps 1e2d:00b3 && cat time', '34.0 0')

    def test_replug_cancels_pending_commands(self):
        self.check(r"""
_mbimp_run() { echo call >> calls; echo 9 > 1-1/devnum; return 1; }
_mbimp_caps 1e2d:00b3
_mbimp_cli 15 --disconnect=0
wc -l < calls
""", '1')

    def test_netifd_owns_down_notification(self):
        self.check(r"""
uci_get_state() { case "$3" in mbimp_device) echo /dev/null ;; *) echo "$_MBIMP_ID" ;; esac; }
uci_revert_state() { echo clear "$3"; }
proto_kill_command() { echo stop; }
proto_send_update() { echo bad; }
mbimcli() { :; }
_mbimp_run() { echo invalid > dispatched; }
proto_mbimp_teardown wan
[ ! -e dispatched ]
""", 'MBIM+MM[PID] Stopping network\nstop\nclear mbimp_device\nclear mbimp_identity')

    def test_only_last_owner_releases_proxy(self):
        (self.root / 'stat').write_text('0 ' * 21 + '123\n')
        start = r"""
_mbimp_proxy acquire wan "$_MBIMP_ID"
echo "987654 123" > mbimp-proxy/owner
"""
        self.check(start + r"""
_mbimp_proxy acquire wan2 "2-1:1.0/5/cdc-wdm8"
_mbimp_proxy release wan "$_MBIMP_ID"
test -e mbimp-proxy/use.wan2
""", '')
        self.check(r"""
_mbimp_proxy release wan2 "2-1:1.0/5/cdc-wdm8"
""", '')
        for guard in ('busy=yes', 'echo "987654 99" > mbimp-proxy/owner', 'rm mbimp-proxy/owner'):
            self.check(start + guard + '\n_mbimp_proxy release wan "$_MBIMP_ID"', '')
        self.check(start + '_mbimp_proxy release wan "$_MBIMP_ID"', 'signal -TERM 987654')

    def test_invalid_owner_is_forgotten_without_adopting_an_existing_proxy(self):
        (self.root / 'stat').write_text('0 ' * 21 + '123\n')
        self.check(r"""
mkdir -p mbimp-proxy
for stale in "987654 100" "987653 123" "broken"; do
    echo "$stale" > mbimp-proxy/owner
    echo 987654 > mbimp-proxy/pid
    _mbimp_proxy acquire wan "$_MBIMP_ID"
    [ ! -e mbimp-proxy/owner ] && [ ! -e mbimp-proxy/pid ] || exit 1
    _mbimp_proxy release wan "$_MBIMP_ID"
done
""", '')

    def test_reader_blocks_retirement_but_not_other_registrations(self):
        (self.root / 'stat').write_text('0 ' * 21 + '123\n')
        self.check(r"""
_mbimp_proxy acquire wan "$_MBIMP_ID"
echo "987654 123" > mbimp-proxy/owner
exec 5>mbimp-clients.lock
flock -s 5 || exit 1
_mbimp_proxy_locked release wan "$_MBIMP_ID" 9>lock 8>mbimp-clients.lock
[ "$?" = 2 ] && [ -s mbimp-proxy/owner ] || exit 1
_mbimp_proxy acquire wan2 "2-1:1.0/5/cdc-wdm8"
exec 5>&-
_mbimp_proxy_locked release wan "$_MBIMP_ID" orphan "$deferred_owner" 9>lock 8>mbimp-clients.lock
[ -s mbimp-proxy/use.wan2 ] && [ -s mbimp-proxy/owner ]
""", '')

    def test_reap_after_mm_exit_never_signals_a_foreign_daemon(self):
        (self.root / 'stat').write_text('0 ' * 21 + '123\n')
        self.check(r"""
_mbimp_proxy acquire wan "$_MBIMP_ID"
echo "987654 123" > mbimp-proxy/owner
busy=yes
_mbimp_proxy release wan "$_MBIMP_ID"
[ -s mbimp-proxy/owner ] || exit 1
_mbimp_reap_idle wan "$_MBIMP_DEV"
busy=no
_mbimp_reap_idle wan "$_MBIMP_DEV"
[ ! -e mbimp-proxy/owner ]
""", 'signal -TERM 987654')

    def test_removal_requires_matching_port_and_missing_device(self):
        (self.root / 'stat').write_text('0 ' * 21 + '123\n')
        self.check(r"""
_mbimp_proxy acquire wan "$_MBIMP_ID"
echo "987654 123" > mbimp-proxy/owner
_mbimp_removed wan 1-1:1.0 cdc-wdm7
mv class/usbmisc/cdc-wdm7 removed
_mbimp_removed wan 1-2:1.0 cdc-wdm7
test -e mbimp-proxy/use.wan && echo retained
_mbimp_removed wan 1-1:1.0 cdc-wdm7
""", 'retained\nsignal -TERM 987654')

    def test_exclusion_is_per_profile(self):
        source = (ROOT / 'root/usr/share/5gmodem/mkiface.sh').read_text()
        select = source[source.index('_mki_proxy_excluded=""'):source.index('ATP=$(_mk_atport)', source.index('_mki_proxy_excluded=""'))]
        self.check(r"""
uci() { echo 1; }
for profile in mbimp:1e2d:00b3 mbimp:1bc7:1071 modemmanager:1e2d:00b3; do
    PROTO=${profile%%:*}
    _mki_vp=${profile#*:}
    _MM_WANT=1
""" + select + """
    echo "$_MM_WANT"
done
""", '0\n1\n1')

    def test_hotplug_waits_only_for_local_command_channel(self):
        path = self.root / 'usb/1-1'
        for n in (2, 4, 5, 6):
            (path / f'1-1:1.{n}/ttyUSB{n}').mkdir(parents=True)
        for key, value in (('idVendor', '1e2d'), ('idProduct', '00b3'), ('devnum', '7')):
            (path / key).write_text(value + '\n')
        text = (ROOT / 'root/etc/hotplug.d/usb/71-5gmodem-resolve').read_text()
        worker = text[text.index('_wait_fox_at()'):text.index('\n(\n\t_wait_fox_at')]
        worker = worker.replace('/sys/bus/usb/devices', str(self.root / 'usb'))
        worker = worker.replace('/proc/uptime', 'time').replace('/tmp/5gmodem', str(self.root))
        worker = worker.replace('/usr/share/5gmodem/atprobe.sh', 'probe')
        worker = worker.replace('. /usr/share/5gmodem/lib.sh', ':').replace('. /usr/share/5gmodem/atlock.sh', ':')
        stubs = r"""
ACTION=add DEVPATH=/usb/1-1
bg_at_off() { [ "$disabled" = yes ]; }
uci() { echo 1; }
tty_usbpath() { echo "${owner:-1-1}"; }
profile_at_blocked() { return 1; }
dial_port_for_path() { :; }
mm_owns_path() { return 1; }
at_lock() { echo lock "$@"; }
at_unlock() { echo unlock; }
probe() { echo probe "$@"; read -r n _ < time; [ "${n%%.*}" -ge 2 ]; }
"""
        attempt = 'lock /dev/ttyUSB2 nowait\nprobe /dev/ttyUSB2 model\nunlock'
        self.check(worker + stubs + '_wait_fox_at', attempt + '\n' + attempt)
        self.check(worker + stubs + 'disabled=yes; _wait_fox_at', '')
        self.check(worker + stubs + 'owner=1-2; _wait_fox_at', '')
        (path / 'idProduct').write_text('00b7\n')
        self.check(worker + stubs + '_wait_fox_at', '')

    def test_deferred_cleanup_rechecks_owner_and_clients(self):
        (self.root / 'stat').write_text('0 ' * 21 + '123\n')
        self.check(r"""
pidof() {
    case "$1" in
        mbim-proxy) echo 987654 ;;
        mbimcli) [ -e querying ] ;;
        *) return 1 ;;
    esac
}
_mbimp_proxy acquire wan "$_MBIMP_ID"
echo "987654 123" > mbimp-proxy/owner
touch querying
_mbimp_proxy_locked release wan "$_MBIMP_ID" 9>lock 8>mbimp-clients.lock
[ "$?" = 2 ] || exit 1
rm querying
_mbimp_proxy_locked release wan "$_MBIMP_ID" orphan 987654/99 9>lock 8>mbimp-clients.lock
_mbimp_proxy acquire wan "$_MBIMP_ID"
_mbimp_proxy_locked release wan "$_MBIMP_ID" orphan "$deferred_owner" 9>lock 8>mbimp-clients.lock
[ -s mbimp-proxy/use.wan ] && echo retained
_mbimp_proxy release wan "$_MBIMP_ID"
""", 'retained\nsignal -TERM 987654')

    def test_setup_and_teardown_stay_on_original_device(self):
        node = self.root / '1-1/1-1:1.0'
        (node / 'net/wwan7').mkdir(parents=True)
        (node / 'usbmisc/cdc-wdm7').mkdir(parents=True)
        (node.parent / 'idVendor').write_text('1e2d\n')
        (node.parent / 'idProduct').write_text('00b3\n')
        (self.root / 'cdc-wdm7').symlink_to('/dev/null')
        self.source = self.source.replace('/dev/${_p##*/}', str(self.root) + '/${_p##*/}')
        self.source = self.source.replace('/usr/share/5gmodem/', str(self.root) + '/')
        stubs = r"""
MBIMP_KEEPER=/bin/true
json_get_vars() {
    device="$PWD/cdc-wdm7"
    devpath="$binding"
    apn=example
    dhcp=0 dhcpv6=0
}
json_get_var() { ipv6=0; }
uci() { echo 1-1; }
uci_set_state() { echo "$4" > "$3"; }
uci_get_state() { cat "$3"; }
uci_revert_state() { :; }
proto_set_available() { :; }
proto_notify_error() { echo "$2" >> operations; }
proto_init_update() { echo "$1 $2" >> operations; }
proto_send_update() { echo "update $1" >> operations; }
proto_run_command() { :; }
proto_kill_command() { :; }
_mbimp_mm_detach() { :; }
mbimcli() { :; }
_mbimp_run() {
    case "$6" in
        --query-device-caps) echo 'Device ID' ;;
        --query-subscriber-ready-status) echo "Ready state: 'initialized'" ;;
        --query-registration-state) echo "Register state: 'home'" ;;
        --query-packet-service-state) echo "Packet service state: 'attached'" ;;
        --connect=*) echo connect >> operations; echo "Activation state: 'activated'"; echo "IP type: 'ipv4'" ;;
        --query-ip-configuration=0) [ "$swap" != 1 ] || echo 9 > 1-1/devnum ;;
        --disconnect=0) echo disconnect >> operations ;;
    esac
}
: > operations
"""
        self.check(stubs + r"""
binding="$PWD/1-1/1-1:1.0"
proto_mbimp_setup wan >/dev/null && proto_mbimp_teardown wan >/dev/null || exit 1
cat operations
""", 'connect\nwwan7 1\nupdate wan\ndisconnect')
        self.check(stubs + r"""
binding="$PWD/1-2/1-2:1.0"
proto_mbimp_setup wan >/dev/null
cat operations
""", 'NO_DEVICE')
        self.check(stubs + r"""
swap=1
proto_mbimp_setup wan >/dev/null
cat operations
""", 'connect\nNO_DEVICE')
