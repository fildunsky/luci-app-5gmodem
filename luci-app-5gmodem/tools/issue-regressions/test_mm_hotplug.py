"""Reusing a USB port must not start a previous modem's interface (#122)."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'


def function(file, name):
    text = (ROOT / file).read_text()
    start = text.index('\n' + name + '() {') + 1
    return text[start:text.index('\n}', start) + 2]


SCRIPT = '\n'.join(function('lib.sh', name) for name in ['mm_auto_allowed', 'ucinet_get', 'mmk_val', 'mmk_imei', 'mm_path_matches', 'iface_for_imei', 'imei_for_path', 'iface_owned_by'])
SCRIPT += '\n' + '\n'.join(function('modemswitch.sh', name)
                            for name in ['mm_index_for_path', 'mm_hotplug'])
SCRIPT = SCRIPT.replace('/sys/bus/usb/devices', '.') + r"""
secname() { echo m_1_1; }
iface_hw_mac() { echo 02:00:00:00:00:01; }
sleep() {
    [ "$REPLUG" != 1 ] || echo 4 >1-1/devnum
    if [ "$1" = 2 ] && [ "$LATE" = 1 ]; then
        LIVE=123456789012345
        LATE=0
    fi
}
pidof() { return 0; }
mmcli() {
    case "$1:$2" in
        -L:) printf '/Modem/0\n/Modem/1\n' ;;
        -m:0) echo 'modem.generic.device : /sys/usb/1-10'
              echo 'modem.3gpp.imei : 000000000000000' ;;
        -m:1) echo 'modem.generic.physdev : /sys/usb/1-1'
              echo "modem.generic.equipment-identifier : $LIVE" ;;
    esac
}
uci() {
    [ "$3" != 5gmodem.m_1_1.mm_exclude ] || { echo "$EXCLUDED"; return; }
    case "$2" in
        show) cat config ;;
        get) awk -F"'" -v k="$3=" '$1==k { print $2 }' config ;;
    esac
}
ubus() {
    case "$3" in
        status) printf '%s\n' "$PROTO" "$UP" "$PENDING" "$AUTO" ;;
        up) echo "${2##*.}" ;;
    esac
}
jsonfilter() { cat; }
ifup() { echo "unexpected network reload"; }
mm_hotplug 1-1 90d5 003
:
"""


class Hotplug(unittest.TestCase):
    def starts(self, overrides=None, **options):
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp, '1-1')
            node.mkdir()
            for field, value in dict(idVendor='05c6', idProduct='90d5', devnum='3').items():
                (node / field).write_text(value + '\n')
            env = dict(os.environ, LIVE='123456789012345', UP='false', PENDING='false', AUTO='true', PROTO='modemmanager')
            current = dict(modem_imei=env['LIVE'], modem_mac='02:00:00:00:00:01',
                           modem_path='1-1', device='/sys/usb/1-1', proto='modemmanager')
            current.update(overrides or {})
            config = {'modem': dict(current, modem_imei='000000000000000'), 'modem2': current}
            Path(tmp, 'config').write_text("5gmodem.m_1_1.imei='000000000000000'\n" + ''.join(f"network.{i}.{k}='{v}'\n"
                for i, data in config.items() for k, v in data.items()))
            env.update(options)
            return subprocess.check_output(['busybox', 'ash', '-c', SCRIPT],
                                           cwd=tmp, env=env, text=True).splitlines()

    def test_poller_does_not_assign_a_second_interface(self):
        src = (ROOT / '5gmodem.sh').read_text()
        start = src.index('\n\t\t\t_old_imei=', src.index('not writing it into section'))
        code = src[start:src.index('\n\t\t\t;;', start)]
        script = r"""
NR_IMEI=123456789012345 AMP_SEC=m_1_1 _POLL_AM=1-1
iface_for_imei() { echo modem; }
uci() {
    case "$2:$3" in
      get:5gmodem.m_1_1.imei) echo 000000000000000 ;;
      get:5gmodem.m_1_1.network) echo modem3 ;;
      get:network.modem3.modem_path) echo 1-1 ;;
      get:network.modem3.modem_imei) echo "$STAMP" ;;
      set:*) echo "$3" ;;
    esac
}
""" + code
        for stamp in ('', '000000000000000'):
            result = subprocess.check_output(['busybox','ash','-c',script], text=True,
                                             env=dict(os.environ, STAMP=stamp))
            self.assertEqual(result, '')

    def test_returning_mm_profile_wins_over_the_usb_slot(self):
        # Exercise the real parking and migration routines with a file-backed UCI stub.
        script = SCRIPT.split('mm_hotplug 1-1 90d5 003')[0] + '\n'
        script += (ROOT / 'msw/identity.sh').read_text().replace('/etc/5gmodem-private/', './')
        script += r"""
CFG=5gmodem
MM_RESTORE_IMEI=$LIVE
uci() {
    case "$2" in
      get) awk -F"'" -v k="$3=" '$1==k { print $2; found=1 } END { exit !found }' config ;;
      show) cat config ;;
      set|delete)
        key=${3%%=*}
        awk -F"'" -v k="$key=" '$1!=k' config >next
        if [ "$2" = set ]; then printf "%s='%s'\n" "$key" "${3#*=}" >>next; fi
        mv next config ;;
    esac
}
modem_serial() { :; }
stub_serial_known() { return 1; }
purge_path_caches() { :; }
prune_parks() { :; }
active_path() { :; }
modem_product() { echo fixture; }
modem_vidpid() { echo 413c:81d7; }
logger() { :; }
ifdown() { echo "$1" >>stopped; }
iface_owned_by modem3 1-1 "$LIVE" && exit 2
ensure_section 1-1 || exit 3
uci -q get 5gmodem.m_1_1.network
uci -q get 5gmodem.m_park_000000000000000.network
uci -q get network.modem3.modem_imei
uci -q get network.modem3.modem_swapped
cat stopped
"""
        for previous in ('413c:81d7', '413c:81e4'):
            with self.subTest(previous=previous), tempfile.TemporaryDirectory() as tmp:
                Path(tmp, 'config').write_text(f"""5gmodem.m_1_1='modem'
5gmodem.m_1_1.path='1-1'
5gmodem.m_1_1.vidpid='{previous}'
5gmodem.m_1_1.imei='000000000000000'
5gmodem.m_1_1.network='modem3'
5gmodem.m_park_123456789012345='modem'
5gmodem.m_park_123456789012345.imei='123456789012345'
5gmodem.m_park_123456789012345.network='modem'
network.modem3='interface'
network.modem3.proto='modemmanager'
network.modem3.modem_imei='000000000000000'
network.modem3.modem_path='1-1'
network.modem3.modem_mac='02:00:00:00:00:01'
network.modem.modem_imei='123456789012345'
""")
                result = subprocess.run(['busybox','ash','-c',script], cwd=tmp, capture_output=True,
                                        text=True, env=dict(os.environ, LIVE='123456789012345'))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(),
                                 ['m_1_1','modem','modem3','000000000000000','1','modem3'])

    def test_only_live_owner(self):
        self.assertEqual(self.starts(), ['modem2'])
        for key, value in dict(auto='0', disabled='1', modem_swapped='1', modem_stale='1',
                               modem_parked='1', device='/sys/usb/2-1', proto='qmi', modem_imei='').items():
            with self.subTest(key=key):
                self.assertEqual(self.starts({key: value}), [])

    def test_cached_identity_and_shared_mac_do_not_grant_ownership(self):
        self.assertEqual(self.starts(LIVE=''), [])
        self.assertEqual(self.starts(LIVE='', LATE='1'), ['modem2'])
        self.assertEqual(self.starts(dict(modem_imei='000000000000000')), [])

    def test_skip_active_or_stale(self):
        for opts in (dict(EXCLUDED='1'), dict(UP='true'), dict(PENDING='true'), dict(REPLUG='1'),
                     dict(AUTO='false'), dict(PROTO='qmi')):
            self.assertEqual(self.starts(**opts), [])


if __name__ == '__main__':
    unittest.main()
