"""Reusing a CDC NCM device name must not keep the previous USB port in netifd."""
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class SharedUsbId(unittest.TestCase):
    def test_driver_is_local_to_selected_usb_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path, driver in (('1-1', 'cdc_ncm'), ('2-1', 'cdc_mbim'), ('2-2', 'qmi_wwan_q')):
                dev = Path(tmp) / path
                dev.mkdir()
                (dev / 'idVendor').write_text('8087')
                (dev / 'idProduct').write_text('095a')
                port = Path(tmp) / (path + ':1.0')
                (port / 'net/wwan0').mkdir(parents=True)
                (port / 'driver').symlink_to('/drivers/' + driver)
            code = function('usb_data_proto', 'lib.sh').replace('/sys/bus/usb/devices', tmp)
            result = shell(code + '\nfor path in 1-1 2-1 2-2 2-3 ""; do usb_data_proto "$path" || echo none; done')
            self.assertEqual(result.stdout.splitlines(), ['ncm', 'mbim', 'qmi', 'none', 'none'])

    def test_fibocom_profiles_prefer_reported_bands_and_distinguish_models(self):
        script = (SHARE / 'modemband/8087095a').read_text() + r'''
sms_tool() {
    case "$4" in
        at+xact=?) echo "$BANDS_REPLY" ;;
        at+gmm) echo "$MODEL" ;;
    esac
}
_DEVICE=/dev/null
getsupportedbands
'''
        for model, extra, absent in (('L850-GL', '11', '14'), ('L860-GL', '14', '71'),
                                      ('L860-GL-16', '71', '11')):
            with self.subTest(model=model):
                result = shell(script, dict(MODEL=model, PATH='/usr/bin:/bin'))
                self.assertIn(extra, result.stdout.split())
                self.assertNotIn(absent, result.stdout.split())
                result = shell(script, dict(MODEL=model, BANDS_REPLY='+XACT: 101,103,107', PATH='/usr/bin:/bin'))
                self.assertEqual(result.stdout.strip(), '1 3 7')

    def test_compal_qmi_model_aliases_do_not_fall_through_to_foxconn(self):
        script = function('is_compal', 'iscompal.sh') + r'''
qmicli() { return 1; }
qmicli_p() { printf "Model: '%s'\n" "$MODEL"; }
is_compal fake-test-device /dev/null
'''
        for model in ('RXMG1', 'RXM-G1', 'SG500M2-X', 'VOS_5G', 'T99W175'):
            with self.subTest(model=model):
                result = shell(script, dict(MODEL=model, PATH='/usr/bin:/bin'))
                self.assertEqual(result.returncode, int(model == 'T99W175'))


class FibocomRebind(unittest.TestCase):
    def run_event(self, action, **opts):
        opts = dict(dict(OLD='2-1', USB='2-1', NET_PROTO='fibocom', TARGET='1-1',
                         RECORDED='000000000000000', IMEI='123456789012345',
                         FLAGS='false\ntrue\ntrue', AUTO='1', DISABLED='0'), **opts)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dev = root / 'sys/bus/usb/devices'
            (dev / '1-1:1.0/net/wwan2').mkdir(parents=True)
            (dev / '1-1:1.0/tty/ttyACM0').mkdir(parents=True)
            (root / 'sys/class/net/wwan2').mkdir(parents=True)
            if not opts.get('GONE'):
                (dev / '1-1').mkdir()
            if opts.get('BOTH'):
                (dev / '2-1').mkdir()
            for name in ('ensureports.sh', 'modemswitch.sh'):
                (root / name).write_text('#!/bin/sh\nexit 0\n')
                (root / name).chmod(0o755)
            code = '\n'.join((SHARE / 'msw' / f).read_text() for f in ('iface.sh', 'setup.sh'))
            code += '\n' + function('iface_user_off', 'msw/hilink.sh')
            for f in ('mm_auto_allowed', 'iface_owned_by', 'stamp_iface_owner', 'iface_up_or_dialing', 'usb_path_present'):
                code += '\n' + function(f, 'lib.sh')
            code += '\n' + function('_fibocom_atport', '../../../lib/netifd/proto/fibocom.sh')
            code = code.replace('/sys/', tmp + '/sys/').replace('/tmp/5gmodem/', tmp + '/')
            code = code.replace('. /usr/share/5gmodem/noatports.sh', 'tty_no_at() { return 1; }')
            result = shell(code + r'''
CFG=5gmodem
RUNTIME=$USB
exec 3>&1
fg360_native() { return 1; }
soc_modem_node() { return 1; }
is_hilink() { return 1; }
is_tether() { return 1; }
iface_for_imei() { return 1; }
iface_for_path() { echo modem; }
imei_for_path() { echo "$IMEI"; }
iface_hw_mac() { echo 02:00:00:00:00:01; }
ensure_section() { echo m_1_1; }
active_path() { :; }
at_for_path() { :; }
proto_in() { [ "$1" = mm ] && [ "$2" = modemmanager ]; }
ucinet_get() { uci -q get "network.$1.$2"; }
apply_mm_state() { echo "check-mm $OLD" >&3; }
note_foreign_uci() { :; }
logger() { :; }
sms_tool() { [ "$2" = /dev/ttyACM0 ] && [ "$4" = AT ]; }
uci() {
    [ "$1" != -q ] || shift
    case "$1:$2" in
        get:5gmodem.m_1_1.network) echo modem ;;
        get:network.modem) echo interface ;;
        get:network.modem.proto) echo "$NET_PROTO" ;;
        get:network.modem.device) echo wwan2 ;;
        get:network.modem.modem_path) echo "$OLD" ;;
        get:network.modem.usbpath) echo "$USB" ;;
        get:network.modem.modem_imei) echo "$RECORDED" ;;
        get:network.modem.modem_mac) iface_hw_mac ;;
        get:network.modem.auto) echo "$AUTO" ;;
        get:network.modem.disabled) echo "$DISABLED" ;;
        set:network.modem.modem_imei=*) RECORDED=$(echo "$2" | cut -d= -f2) ;;
        set:network.modem.modem_path=*) OLD=$(echo "$2" | cut -d= -f2) ;;
        set:network.modem.usbpath=*) USB=$(echo "$2" | cut -d= -f2) ;;
        delete:network.modem.auto) AUTO=1 ;;
        commit:network) [ -z "$FAIL" ] ;;
        get:*) return 1 ;;
    esac
}
ubus() {
    [ "$1" != -S ] || shift
    case "$2:$3" in
        network:reload)
            if [ -n "$BUSY" ]; then BUSY=; echo failed >&3; return 1; fi
            RUNTIME=$USB; [ -n "$USB" ] || RUNTIME=$OLD; echo reload >&3 ;;
        network.interface.modem:status) printf '%s\n' "$FLAGS" ;;
        network.interface.modem:up) echo up >&3 ;;
        *) echo "unexpected $*" >&3 ;;
    esac
}
jsonfilter() { if [ "$#" = 4 ]; then head -2; else cat; fi; }
ifup() { echo ifup >&3; }
ifstatus() { echo '{"pending": true, "up": false}'; }
case "$ACTION" in
    setup) setup_one_modem "$TARGET" ;;
    resolve) ensure_iface "$TARGET" m_1_1 ;;
    both) setup_one_modem "$TARGET" && ensure_iface "$TARGET" m_1_1 ;;
    retry)
        for pass in 1 2 3; do
            if [ "$pass" = 1 ] && [ "$FIRST" = setup ]; then
                setup_one_modem "$TARGET"
            else
                ensure_iface "$TARGET" m_1_1
            fi
            rc=$?
            retry=0
            [ ! -f "$RES/fibo_reload_modem" ] || retry=1
            echo "pass=$pass rc=$rc paths=$OLD,$USB runtime=$RUNTIME retry=$retry" >&3
        done ;;
    owner) iface_owned_by modem "$TARGET" "$IMEI" && echo accepted ;;
esac
echo "rc=$? owner=$RECORDED paths=$OLD,$USB runtime=$RUNTIME auto=$AUTO at=$(_fibocom_atport "$RUNTIME" "" || echo NO_AT_PORT)"
''', dict(RES=tmp, PATH='/usr/bin:/bin', ACTION=action, **opts))
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            return result.stdout.splitlines()

    def test_mm_move_checks_owner_and_does_not_duplicate_a_pending_dial(self):
        opts = dict(NET_PROTO='modemmanager', RECORDED='123456789012345')
        for action in ('setup', 'resolve'):
            lines = self.run_event(action, **opts)
            self.assertEqual(lines[0], 'check-mm 1-1')
            self.assertNotIn('ifup', lines)
            for flag in (dict(DISABLED='1'), dict(AUTO='0')):
                lines = self.run_event(action, **opts, **flag)
                self.assertIn('paths=2-1,2-1', lines[-1])
                self.assertFalse(any('check-mm' in line or 'ifup' in line for line in lines))

    def test_pending_reloads_once_on_adoption_or_resolve(self):
        for action in ('setup', 'resolve', 'both'):
            for old, usb in (('2-1', '2-1'), ('1-1', '2-1'), ('2-1', '')):
                with self.subTest(action=action, old=old, usb=usb):
                    out = self.run_event(action, OLD=old, USB=usb)
                    self.assertEqual(out[:-1], ['reload'])
                    self.assertIn('owner=123456789012345 paths=1-1,' + ('1-1' if usb else '') +
                                  ' runtime=1-1', out[-1])
                    self.assertIn('at=/dev/ttyACM0', out[-1])

    def test_failed_reload_retries_the_already_saved_path_once_without_ifup(self):
        for first in ('setup', 'resolve'):
            for imei in ('000000000000000', '123456789012345'):
                with self.subTest(first=first, same_device=imei == '000000000000000'):
                    out = self.run_event('retry', FIRST=first, IMEI=imei, BUSY='1')
                    self.assertEqual(out[:-1], [
                        'failed',
                        'pass=1 rc=1 paths=1-1,1-1 runtime=2-1 retry=1',
                        'reload',
                        'pass=2 rc=0 paths=1-1,1-1 runtime=1-1 retry=0',
                        'pass=3 rc=0 paths=1-1,1-1 runtime=1-1 retry=0',
                    ])
                    self.assertIn(f'owner={imei} paths=1-1,1-1 runtime=1-1', out[-1])
                    self.assertIn('at=/dev/ttyACM0', out[-1])

    def test_no_parallel_redial(self):
        for flags, events in (('true\nfalse\ntrue', ['reload']), ('false\nfalse\ntrue', ['reload']),
                              ('false\nfalse\nfalse', ['reload', 'up']), ('', ['reload'])):
            self.assertEqual(self.run_event('setup', FLAGS=flags)[:-1], events)

    def test_no_change_to_unchanged_pending_or_other_protocols(self):
        for action in ('setup', 'resolve'):
            for opts in (dict(OLD='1-1', USB='1-1'), dict(OLD='1-1', USB=''),
                         dict(NET_PROTO='dhcp'), dict(GONE='1')):
                self.assertEqual(self.run_event(action, **opts)[:-1], [])

    def test_shared_factory_mac_never_takes_a_live_modem(self):
        for action in ('owner', 'resolve'):
            out = self.run_event(action, BOTH='1')
            self.assertEqual(out[:-1], [])
            self.assertIn('owner=000000000000000 paths=2-1,2-1', out[-1])

    def test_manual_off_and_failed_commit_do_not_start_network(self):
        for action in ('setup', 'resolve'):
            for opts in (dict(AUTO='0'), dict(DISABLED='1'), dict(FAIL='1')):
                out = self.run_event(action, FLAGS='false\nfalse\nfalse', **opts)
                self.assertEqual(out[:-1], [])
                if 'AUTO' in opts:
                    self.assertIn('auto=0', out[-1])
                if 'FAIL' not in opts:
                    self.assertIn('owner=000000000000000', out[-1])
                if 'FAIL' in opts:
                    self.assertIn('rc=1', out[-1])
