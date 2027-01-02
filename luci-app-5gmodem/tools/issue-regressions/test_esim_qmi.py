import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem/esim.sh'


class EsimQmiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.calls = root / 'calls'
        self.show = root / 'visibility'
        self.runtime = root / 'runtime'
        lpac = root / 'lpac'
        drivers = lpac / 'driver'
        drivers.mkdir(parents=True)
        self.uqmi_plugin = drivers / 'driver_apdu_uqmi.so'
        self.uqmi_plugin.touch()
        self.qmi_plugin = drivers / 'driver_apdu_qmi.so'
        self.qmi_plugin.touch()
        binary = lpac / 'lpac'
        binary.write_text('''#!/bin/sh
printf '%s %s %s\\n' "$LPAC_APDU" "$LPAC_APDU_QMI_DEVICE" "$*" >> "$TEST_CALLS"
printf '{"type":"lpa","payload":{"code":%s,"data":{"eidValue":"00000000000000000000000000000000"}}}\\n' "$TEST_CODE"
''')
        binary.write_text(binary.read_text() + '[ -z "$TEST_SWITCH" ] || touch "$TEST_CALLS.switched"\n')
        binary.chmod(0o755)
        (root / 'esim-apdu-bridge.sh').write_text('cat > "$2"\n')
        listmodems = root / 'listmodems.sh'
        listmodems.write_text('#!/bin/sh\nprintf "%s\\n" "$TEST_PRODUCT"\n')
        listmodems.chmod(0o755)
        for name, body in {
            'simslot.sh': """printf '%s\n' '{"slots":[{"id":"1","label":"SIM1"},{"id":"2","label":"eSIM"}]}'""",
            'atprobe.sh': 'exit 0',
            'registry.sh': 'echo "{}"',
        }.items():
            path = root / name
            path.write_text(f'#!/bin/sh\n{body}\n')
            path.chmod(0o755)
        (root / 'esimcaps.sh').write_text(SCRIPT.with_name('esimcaps.sh').read_text().replace(
            '/usr/share/5gmodem/modem/catalog.sh', str(root / 'catalog.sh')))
        (root / 'catalog.sh').write_text((SCRIPT.parent / 'modem/catalog.sh').read_text().replace(
            '/usr/share/5gmodem', str(SCRIPT.parent)))
        (root / 'atlock.sh').write_text(r'''
uci() {
    [ "$1" != -q ] || shift
    case "$1:$2" in
        get:5gmodem.*.esim_apdu) printf '%s\n' "$TEST_MANUAL" ;;
        get:5gmodem.*.active_modem)
            if [ -e "$TEST_CALLS.switched" ]; then echo usb1; else echo "$TEST_ACTIVE"; fi ;;
        get:5gmodem.*.esim_http) echo "$TEST_HTTP" ;;
        get:5gmodem.@*.network) echo wan ;;
        get:5gmodem.m_*.esim_show) cat "$TEST_SHOW" 2>/dev/null ;;
        get:5gmodem.m_*.vidpid) echo "$TEST_VIDPID" ;;
        get:5gmodem.m_usb0) echo modem ;;
        get:5gmodem.m_usb1.network) echo other ;;
        get:5gmodem.m_usb0.network) echo "$TEST_INTERFACE" ;;
        set:5gmodem.m_*.esim_show=*) printf '%s\n' "${2##*=}" > "$TEST_SHOW" ;;
        delete:5gmodem.m_*.esim_show) rm -f "$TEST_SHOW" ;;
        commit:5gmodem) : ;;
        get:network.wan.proto) echo "$TEST_PROTO" ;;
        get:network.extra.proto) echo qmiraw ;;
        get:network.extra.disabled) echo "$TEST_DISABLED" ;;
        get:network.extra.auto) echo 0 ;;
        get:network.wan.device) echo /dev/null ;;
        get:lpac.*.uim_slot) echo "$TEST_UIM" ;;
        get:network.other.proto) echo modemmanager ;;
        get:lpac.mbim.slot) echo 1 ;;
        show:5gmodem) echo "5gmodem.m_usb0.path='usb0'" ;;
        show:network)
            printf "network.wan.device='/dev/null'\nnetwork.other.device='/dev/zero'\n"
            [ -z "$TEST_EXTRA" ] || echo "network.extra.device='$TEST_EXTRA'" ;;
        *) return 1 ;;
    esac
}
jsonfilter() {
    case "$2" in
        @.l3_device) cat >/dev/null; echo wwan0 ;;
        @.up) [ "$TEST_LINK" = down ] && printf 'false\nfalse\n'; return ;;
        *.product) cat ;;
        *.tty*) cat >/dev/null; [ -n "$TEST_AT" ] && echo /dev/zero ;;
        @.active) cat >/dev/null; echo "${TEST_SLOT:-1}" ;;
        *eSIM*) cat >/dev/null; echo 2 ;;
        @.profiles.payload.code) cat >/dev/null; echo "$TEST_CODE" ;;
        *) return 1 ;;
    esac
}
at_lock() { [ "$TEST_AT" != busy ]; }
at_unlock() { :; }
sms_tool() {
    printf '%s\n' "$4" >> "$TEST_CALLS"
    case "$4:$TEST_AT" in
        'AT+CCHO='*:euicc) echo '+CCHO: 1' ;;
        'AT+CCHO='*:exhausted)
            if grep -qx 'AT+CCHC=10' "$TEST_CALLS"; then echo '+CCHO: 1'; else echo ERROR; fi ;;
        *) echo ERROR ;;
    esac
}
ubus() {
    case "$2" in
        network.interface.extra) printf '{"%s":true}\n' "$TEST_EXTRA_LINK" ;;
        *) printf '{"%s": true}\n' "$TEST_LINK" ;;
    esac
}
ip() { case "$1" in -4) echo "$TEST_V4" ;; -6) echo "$TEST_V6" ;; esac; }
curl() {
    [ -z "$TEST_OFFLINE" ] || return 1
    case "$*" in *example.invalid*) [ -z "$TEST_SMDP_DOWN" ] ;; *) return 0 ;; esac
}
mmcli() { echo "unexpected mmcli" >> "$TEST_CALLS"; return 1; }
logger() { :; }
pidof() { return 1; }
uqmi() { :; }
# Never open a host MBIM proxy when probing a synthetic slot.
mbimcli() {
    case "$*" in
        *--ms-query-device-slot-mappings) echo "Executor '0': slot '0'" ;;
        *) echo "unexpected mbimcli" >> "$TEST_CALLS"; return 1 ;;
    esac
}
qmicli() { printf 'qmicli %s\n' "$*" >> "$TEST_CALLS"; }
ifdown() { printf 'ifdown %s\n' "$*" >> "$TEST_CALLS"; }
ifup() { printf 'ifup %s\n' "$*" >> "$TEST_CALLS"; }
killall() { :; }
sleep() { command sleep 0.02; }
''')
        (root / 'unix').write_text('')
        script = SCRIPT.read_text().replace('/tmp/5gmodem', str(self.runtime))
        script = script.replace('/proc/net/unix', str(root / 'unix'))
        script = script.replace('/usr/lib/lpac', str(lpac)).replace('/usr/share/5gmodem', str(root))
        # Feed the detected device/driver at the same boundary as the real modem registry and sysfs.
        markers = 'case "$1" in\nreapply)'
        script = script.replace(markers, '''
esim_wdm() { printf '%s\\n' "$TEST_NODE"; }
_wdm_driver() { printf '%s\\n' "$TEST_DRIVER"; }

''' + markers)
        self.script = root / 'esim.sh'
        self.script.write_text(script)
        self.script.chmod(0o755)

    def run_esim(self, action, *args, **overrides):
        env = dict(os.environ, TEST_CALLS=str(self.calls), TEST_INTERFACE='wan',
                   TEST_PROTO='qmi', TEST_LINK='up', TEST_NODE='/dev/null',
                   TEST_DRIVER='qmi_wwan', TEST_MANUAL='', TEST_CODE='0', ESIM_READONLY='1',
                   TEST_SHOW=str(self.show), TEST_ACTIVE='usb0', TEST_VIDPID='2c7c:030b', TEST_PRODUCT='')
        env['TEST_ROOT'] = str(self.runtime.parent)
        env.update(overrides)
        self.calls.unlink(missing_ok=True)
        result = subprocess.run(['sh', str(self.script), action, *args], env=env, text=True,
                                capture_output=True, check=True, timeout=10)
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        return result.stdout, calls

    def test_same_node_direct_qmi_uses_uqmi(self):
        for proto in ('qmi', 'qmiraw'):
            for state in ('up', 'pending', 'down'):
                with self.subTest(proto=proto, state=state):
                    output, calls = self.run_esim('apduinfo', TEST_PROTO=proto, TEST_LINK=state)
                    self.assertIn('selected APDU backend: uqmi\n', output)
                    self.assertEqual(calls, [])
        for manual in ('qmi', 'uqmi'):
            output, _ = self.run_esim('apduinfo', TEST_MANUAL=manual)
            self.assertIn('selected APDU backend: uqmi\n', output)
        output, _ = self.run_esim('apduinfo', TEST_MANUAL='mbim', TEST_DRIVER='')
        self.assertIn('selected APDU backend: uqmi\n', output)

    def test_modemmanager_and_duplicate_direct_qmi(self):
        for disabled, state, device, expected in [
            ('1', 'down', '/dev/null', 'qmi'),
            ('true', 'missing', '/dev/null', 'qmi'),
            ('1', 'pending', '/dev/null', 'uqmi'),
            ('1', 'up', '/dev/null', 'uqmi'),
            ('0', 'down', '/dev/null', 'uqmi'),
            ('', 'up', '/dev/zero', 'qmi'),
        ]:
            for manual in ('', 'qmi'):
                with self.subTest(disabled=disabled, state=state, device=device, manual=manual):
                    report, calls = self.run_esim('apduinfo', TEST_PROTO='modemmanager',
                        TEST_MANUAL=manual, TEST_EXTRA=device, TEST_DISABLED=disabled, TEST_EXTRA_LINK=state)
                    self.assertIn(f'selected APDU backend: {expected}\n', report)
                    self.assertEqual(calls, [])
        self.qmi_plugin.unlink()
        report, _ = self.run_esim('apduinfo', TEST_PROTO='modemmanager', TEST_MANUAL='qmi')
        self.assertIn('selected APDU backend: uqmi\n', report)

    def test_legacy_openwrt_uqmi_keeps_second_device_and_slot(self):
        root = self.runtime.parent
        binary = root / 'lpac'
        binary.rename(root / 'plugins')
        binary.write_text("""#!/bin/sh
set -e
echo "$LPAC_APDU $LPAC_QMI_DEV $LPAC_HTTP $*" >> "$TEST_CALLS"
uqmi -s -d "$LPAC_QMI_DEV" uqmi -s -d /dev/cdc-wdm0 --get-client-id uim
uqmi -s -d "$LPAC_QMI_DEV" --set-client-id uim,1 --uim-slot 1 --uim-apdu-send 00
echo '{"type":"lpa","payload":{"code":0,"data":{"eidValue":"00000000000000000000000000000000"}}}'
exit 0
LPAC_QMI_DEV
uqmi -s -d /dev/cdc-wdm0 --get-client-id uim
curl_easy_perform
""")
        binary.chmod(0o755)
        shutil.copytree(SCRIPT.parent / 'lpac-compat', root / 'lpac-compat')
        lock = root / 'atlock.sh'
        lock.write_text(lock.read_text().replace('uqmi() { :; }', ''))
        client = root / 'uqmi'
        client.write_text('#!/bin/sh\necho "$*" >> "$TEST_CALLS"\n')
        client.chmod(0o755)
        options = dict(TEST_PROTO='dhcp', TEST_MANUAL='qmi', TEST_NODE='/dev/zero',
                       TEST_UIM='2', TEST_HTTP='bridge', PATH=f"{root}:{os.environ['PATH']}")
        report, _ = self.run_esim('httpinfo', **options)
        self.assertIn('curl is built into the binary', report)
        commands = ['-s -d /dev/zero --get-client-id uim',
                    '-s -d /dev/zero --set-client-id uim,1 --uim-slot 2 --uim-apdu-send 00']
        result, calls = self.run_esim('status-probe', **options)
        self.assertEqual(json.loads(result)['active'], 1)
        self.assertEqual(calls, ['uqmi /dev/zero curl chip info'] + commands)
        result, calls = self.run_esim('dump', **options)
        self.assertEqual(json.loads(result)['profiles']['payload']['code'], 0)
        self.assertEqual(calls, ['uqmi /dev/zero stdio chip info'] + commands +
                         ['uqmi /dev/zero stdio profile list'] + commands)

    def test_switch_during_failed_request_stops_retries(self):
        result, calls = self.run_esim('dump', TEST_SWITCH='1', TEST_CODE='1')
        self.assertEqual(calls, ['uqmi /dev/null chip info'])
        self.assertIn('modem changed', result)
        self.assertFalse((self.runtime / 'esimdump_usb1').exists())

    def test_mm_probe_requires_consent_even_after_cached_success(self):
        opts = dict(TEST_PROTO='modemmanager', TEST_EXTRA='/dev/null', TEST_DISABLED='1',
                    TEST_V4='default dev wwan0', TEST_MANUAL='qmi')
        self.runtime.mkdir()
        (self.runtime / 'esimstat_usb0').write_text('{"available":1,"active":1}\n')
        output, calls = self.run_esim('status-cached', **opts)
        self.assertEqual(json.loads(output), {'unknown': 1})
        self.assertEqual(calls, [])
        result, calls = self.run_esim('status-probe', **opts)
        self.assertEqual(json.loads(result)['takeover'], 1)
        self.assertEqual(json.loads(result)['sole'], 1)
        self.assertEqual(calls, [])
        report, calls = self.run_esim('apduinfo', **opts)
        self.assertIn('Only default uplink', report)
        self.assertEqual(calls, [])
        for action in ('dump', 'notifications'):
            result, calls = self.run_esim(action, **opts)
            self.assertEqual(json.loads(result)['payload']['message'], 'mm_owns')
            self.assertEqual(calls, [])

    def test_mm_active_without_confirmed_inhibit_fails_closed(self):
        opts = dict(TEST_PROTO='modemmanager', ESIM_READONLY='0', TEST_AT='euicc')
        for backend in ('qmi', 'at', 'bridge'):
            result, calls = self.run_esim('dump', TEST_MANUAL=backend, **opts)
            self.assertEqual(json.loads(result)['payload']['message'], 'mm_owns')
            self.assertEqual(calls, [])

    def test_mm_inhibit_is_per_modem_and_expires_only_after_download(self):
        root = self.runtime.parent
        lock = root / 'atlock.sh'
        lock.write_text(lock.read_text().replace(
            'mmcli() { echo "unexpected mmcli" >> "$TEST_CALLS"; return 1; }',
            'cut() { case "$*" in */proc/uptime) echo 1000 ;; *) command cut "$@" ;; esac; }'))
        switch = root / 'modemswitch.sh'
        switch.write_text('#!/bin/sh\n[ "$*" = "mmindex usb0" ] && echo 3\n')
        switch.chmod(0o755)
        mmcli = root / 'mmcli'
        mmcli.write_text("""#!/bin/sh
[ "$*" = "-m 3 --inhibit-device" ] || exit 1
echo "inhibit 3" >> "$TEST_CALLS"
# Bounded in case an assertion aborts the test before expiry.
n=0
while [ "$n" -lt 100 ] && [ -d "$TEST_ROOT" ]; do
    sleep 0.05; n=$((n+1))
done
""")
        mmcli.chmod(0o755)
        binary = root / 'lpac/lpac'
        # Simulate the idle timer elapsing while lpac is still downloading.
        binary.write_text(binary.read_text().replace('#!/bin/sh\n', """#!/bin/sh
if [ "$2" = download ]; then
    echo 0 > "$TEST_STAMP"
    sleep 0.2
    [ -s "$TEST_STAMP" ] || exit 1
fi
"""))
        stamp = self.runtime / 'esim_mminh_usb0_.t'
        opts = dict(TEST_PROTO='modemmanager', TEST_EXTRA='/dev/null', TEST_DISABLED='1',
                    TEST_MANUAL='qmi', TEST_STAMP=str(stamp), ESIM_READONLY='0',
                    PATH=f"{root}:{os.environ['PATH']}")
        result, calls = self.run_esim('download', '1$example.invalid$TEST', **opts)
        self.assertEqual(json.loads(result)['payload']['code'], 0)
        self.assertEqual(calls, ['inhibit 3', 'qmi /dev/null profile download -a 1$example.invalid$TEST',
                                 'qmi /dev/null notification process -a -r', 'qmi /dev/null profile list'])
        self.assertGreater(int(stamp.read_text()), 0)
        # Use the same modem index file for A only. B must still ask for consent.
        opts['TEST_ACTIVE'] = 'usb1'
        opts['TEST_NODE'] = '/dev/zero'
        opts['TEST_INTERFACE'] = 'other'
        result, _ = self.run_esim('status-probe', **opts)
        self.assertEqual(json.loads(result)['takeover'], 1)
        stamp.write_text('0\n')
        for _ in range(100):
            if not stamp.exists():
                break
            time.sleep(.02)
        self.assertFalse(stamp.exists())

    def test_sole_uplink_checks_exact_device_and_both_families(self):
        for v4, v6, sole in [
            ('default dev wwan0', '', 1),
            ('', 'default dev wwan0 metric 1', 1),
            ('default dev wwan0', 'default dev wwan0 metric 1', 1),
            ('default dev wwan0', 'default dev eth0', 0),
            ('default dev wwan0\ndefault dev eth0 metric 2', '', 0),
            ('default dev wwan01', '', 0),
            ('', '', 0),
        ]:
            with self.subTest(v4=v4, v6=v6):
                result, calls = self.run_esim('netcheck', '1$example.invalid$TEST', TEST_V4=v4, TEST_V6=v6)
                self.assertEqual(json.loads(result)['sole'], sole)
                self.assertEqual(calls, [])

    def test_general_https_does_not_confirm_operator_connectivity(self):
        for offline, net in [('', 1), ('1', 0)]:
            result, calls = self.run_esim('netcheck', '1$example.invalid$TEST', TEST_SMDP_DOWN='1',
                                          TEST_OFFLINE=offline, TEST_HTTP='bridge')
            self.assertEqual(json.loads(result)['net'], net)
            if net:
                self.assertEqual(json.loads(result)['smdp'], 0)
            self.assertEqual(calls, [])

    def test_page_and_detached_worker_never_follow_another_modem(self):
        for action, args, opts in [
            ('for=usb1', ['dump'], {}),
            ('for=usb1', ['download-bg', '1$example.invalid$TEST'], {}),
            ('download', ['1$example.invalid$TEST'], dict(ESIM_EXPECT='usb1_')),
        ]:
            result, calls = self.run_esim(action, *args, ESIM_READONLY='0', **opts)
            self.assertEqual(json.loads(result)['payload']['message'], 'modem changed')
            self.assertEqual(calls, [])
        (self.runtime / 'esim_dlresult_usb0_').write_text('{"type":"lpa","payload":{"code":0}}')
        (self.runtime / 'esim_progress_usb0_.log').write_text('first modem')
        result, _ = self.run_esim('download-status', TEST_ACTIVE='usb1')
        self.assertEqual(json.loads(result), {'dlstate': 'idle'})
        result, _ = self.run_esim('progress', TEST_ACTIVE='usb1')
        self.assertEqual(result, '')

    def test_replug_on_same_usb_path_invalidates_worker_and_profile_cache(self):
        root = self.runtime.parent
        usb = root / 'usb'
        device = usb / '1-1'
        device.mkdir(parents=True)
        (device / 'devnum').write_text('2\n')
        self.runtime.mkdir()
        (self.runtime / 'usb_event_1_1_').write_text('10\n')
        self.script.write_text(self.script.read_text().replace('/sys/bus/usb/devices', str(usb)))
        opts = dict(TEST_ACTIVE='1-1', TEST_MANUAL='qmi')
        result, calls = self.run_esim('dump', **opts)
        self.assertIn('profile list', calls[-1])
        result, _ = self.run_esim('dump-cached', **opts)
        self.assertIn('profiles', json.loads(result))
        # The new attachment reused the same port name and USB number.
        (self.runtime / 'usb_event_1_1_').write_text('11\n')
        result, _ = self.run_esim('dump-cached', **opts)
        self.assertEqual(json.loads(result), {})
        result, calls = self.run_esim('download', '1$example.invalid$TEST', ESIM_EXPECT='1_1_2-10', **opts)
        self.assertEqual(json.loads(result)['payload']['message'], 'modem changed')
        self.assertEqual(calls, [])

    def test_legacy_client_rejects_replaced_usb_and_unexpected_device(self):
        root = self.runtime.parent
        device = root / 'usb/1-1'
        device.mkdir(parents=True)
        (device / 'devnum').write_text('2\n')
        self.runtime.mkdir()
        adapter = root / 'adapter'
        adapter.write_text((SCRIPT.parent / 'lpac-compat/uqmi').read_text()
                           .replace('/sys/bus/usb/devices', str(root / 'usb'))
                           .replace('/tmp/5gmodem', str(self.runtime)))
        env = dict(os.environ, LPAC_USB_PATH='1-1', LPAC_USB_GEN='2-0', LPAC_USB_KEY='1_1',
                   LPAC_QMI_DEV='/dev/zero', LPAC_UQMI_BIN=shutil.which('echo'))
        def call(*args):
            return subprocess.run(['sh', str(adapter), '-s', '-d', '/dev/zero', *args],
                                  env=env, text=True, capture_output=True, timeout=3)
        self.assertEqual(call('--get-client-id', 'uim').returncode, 0)
        self.assertNotEqual(call('-d', '/dev/null', '--get-client-id', 'uim').returncode, 0)
        (device / 'devnum').write_text('3\n')
        self.assertNotEqual(call('--get-client-id', 'uim').returncode, 0)

    def test_missing_node_and_stale_at_cache_do_not_borrow_other_modem(self):
        script = self.script.read_text()
        # Restore the actual resolver, allow the simulated global /dev/null node.
        script = script.replace('esim_wdm() { printf \'%s\\n\' "$TEST_NODE"; }',
                                '_is_wdm_node() { [ -c "$1" ]; }')
        self.assertIn('_is_wdm_node() { [ -c', script)
        self.script.write_text(script)
        self.runtime.mkdir()
        (self.runtime / 'esim_port_usb0_').write_text('/dev/zero\n')
        result, calls = self.run_esim('apduinfo', TEST_MANUAL='qmi')
        self.assertIn('selected APDU backend: bridge\n', result)
        self.assertEqual(calls, [])
        _, calls = self.run_esim('dump', TEST_MANUAL='qmi')
        self.assertEqual(calls, [])

    def test_direct_download_failure_never_resets_slot_or_runs_proxy(self):
        result, calls = self.run_esim('download', '1$example.invalid$TEST', TEST_PROTO='qmiraw',
                                      TEST_CODE='1', ESIM_READONLY='0', TEST_AT='euicc')
        self.assertEqual(json.loads(result)['payload']['code'], 1)
        self.assertTrue(calls)
        self.assertTrue(all(call.startswith('uqmi /dev/null ') for call in calls))

    def test_uses_at_bridge_when_uqmi_plugin_is_missing(self):
        self.uqmi_plugin.unlink()
        output, _ = self.run_esim('apduinfo')
        self.assertIn('selected APDU backend: bridge\n', output)

    def test_direct_dialer_is_untouched_even_when_falling_back_to_at(self):
        self.uqmi_plugin.unlink()
        for proto in ('qmi', 'qmiraw'):
            _, calls = self.run_esim('dump-free', TEST_PROTO=proto, TEST_AT='euicc',
                                     TEST_LINK='down', ESIM_READONLY='0')
            self.assertIn('stdio  profile list', calls)
            self.assertFalse(any(c.startswith(('ifdown', 'ifup', 'qmicli', 'unexpected mmcli')) for c in calls))

    def test_other_modem_and_mbim_keep_their_transport(self):
        output, _ = self.run_esim('apduinfo', TEST_INTERFACE='other', TEST_NODE='/dev/zero')
        self.assertIn('selected APDU backend: qmi\n', output)
        output, _ = self.run_esim('apduinfo', TEST_PROTO='mbim', TEST_DRIVER='cdc_mbim')
        self.assertIn('selected APDU backend: bridge\n', output)
        output, _ = self.run_esim('apduinfo', TEST_PROTO='mbim', TEST_DRIVER='cdc_mbim', TEST_LINK='down')
        self.assertIn('selected APDU backend: mbim\n', output)

    def test_probe_and_refresh_use_uqmi_without_proxy_even_on_retry(self):
        result, calls = self.run_esim('status-probe')
        self.assertEqual(json.loads(result), {'available': 1, 'active': 1})
        self.assertEqual(calls, ['uqmi /dev/null chip info'])

        for code in (0, 1):
            with self.subTest(code=code):
                result, calls = self.run_esim('dump', TEST_CODE=str(code))
                self.assertEqual(json.loads(result)['profiles']['payload']['code'], code)
                self.assertEqual(calls, ['uqmi /dev/null chip info'] * (code + 1)
                                 + ['uqmi /dev/null profile list'] * (code + 1))

    def test_auto_visibility_reuses_successful_probe_without_opening_channel(self):
        result, calls = self.run_esim('status')
        self.assertEqual(json.loads(result)['available'], 0)
        self.assertEqual(calls, [])

        result, calls = self.run_esim('status-probe')
        self.assertEqual(json.loads(result), {'available': 1, 'active': 1})
        self.assertEqual(calls, ['uqmi /dev/null chip info'])
        (self.runtime / 'esimdump_usb0').write_text('{"profiles":[]}\n')

        for mode, available in [('0', 0), ('1', 1), ('auto', 1)]:
            with self.subTest(mode=mode):
                result, calls = self.run_esim('setshow', mode)
                self.assertEqual(json.loads(result), {'result': 'ok'})
                self.assertEqual(calls, [])
                result, calls = self.run_esim('status')
                self.assertEqual(json.loads(result)['available'], available)
                self.assertEqual(calls, [])
        result, _ = self.run_esim('status-cached')
        self.assertEqual(json.loads(result), {'available': 1, 'active': 1})
        result, _ = self.run_esim('dump-cached')
        self.assertEqual(json.loads(result), {'profiles': []})
        result, calls = self.run_esim('status', TEST_ACTIVE='usb1')
        self.assertEqual(json.loads(result)['available'], 0)
        self.assertEqual(calls, [])

    def test_em060k_visibility_is_specific_to_the_model_and_usb_id(self):
        for model, vidpid, available in [
            ('EM060K-GL', '2c7c:030b', 1), ('EM06', '2c7c:030b', 0),
            ('EM060K-GL', '0000:0000', 0), ('RM520N-GL', '2c7c:0801', 1),
        ]:
            with self.subTest(model=model, vidpid=vidpid):
                result, calls = self.run_esim('status', TEST_PRODUCT=model, TEST_VIDPID=vidpid)
                self.assertEqual(json.loads(result)['available'], available)
                self.assertEqual(calls, [])

    def test_removable_euicc_is_available_and_profiles_load_on_slot_one(self):
        opts = dict(TEST_PROTO='dhcp', TEST_NODE='', TEST_DRIVER='', TEST_MANUAL='at',
                    TEST_AT='euicc', TEST_VIDPID='2c7c:0900')
        result, calls = self.run_esim('status-probe', **opts)
        self.assertEqual(json.loads(result), {'available': 1, 'active': 1})
        self.assertEqual(calls, ['AT+CCHO="A0000005591010FFFFFFFF8900000100"', 'AT+CCHC=1'])
        result, calls = self.run_esim('dump', **opts)
        self.assertEqual(json.loads(result)['profiles']['payload']['code'], 0)
        self.assertIn('at  profile list', calls)
        self.assertFalse(any(call.startswith(('qmicli', 'ifdown')) for call in calls))

    def test_slot_hint_is_kept_for_ordinary_sim_and_active_esim_still_works(self):
        opts = dict(TEST_PROTO='dhcp', TEST_NODE='', TEST_DRIVER='', TEST_MANUAL='at')
        result, calls = self.run_esim('status-probe', TEST_AT='sim', **opts)
        self.assertEqual(json.loads(result), {'available': 0, 'active': 0, 'reason': 'slot'})
        self.assertFalse(any(call.startswith('AT+CCHC') for call in calls))
        result, _ = self.run_esim('status-probe', TEST_AT='euicc', TEST_SLOT='2', **opts)
        self.assertEqual(json.loads(result), {'available': 1, 'active': 1})

    def test_at_probe_does_not_bypass_channel_ownership(self):
        opts = dict(TEST_MANUAL='at', TEST_AT='euicc')
        for proto, reason in [('mbim', 'uplink'), ('modemmanager', 'modemmanager')]:
            with self.subTest(proto=proto):
                result, calls = self.run_esim('status-probe', TEST_PROTO=proto, **opts)
                self.assertEqual(json.loads(result)['reason'], reason)
                self.assertEqual(calls, [])

    def test_native_qmi_and_mbim_can_probe_without_at(self):
        for driver, proto, backend in [('qmi_wwan', 'dhcp', 'qmi'),
                                       ('cdc_mbim', 'mbim', 'mbim')]:
            with self.subTest(driver=driver):
                result, calls = self.run_esim('status-probe', TEST_DRIVER=driver, TEST_PROTO=proto,
                                              TEST_MANUAL=backend, TEST_LINK='down')
                self.assertEqual(json.loads(result), {'available': 1, 'active': 1})
                self.assertIn(f'{backend} {"/dev/null" if backend == "qmi" else ""} chip info', calls)
                self.assertFalse(any(call.startswith('AT+') for call in calls))

    def test_missing_proxy_is_not_cached_as_missing_esim(self):
        params = dict(TEST_DRIVER='cdc_mbim', TEST_PROTO='mbimp', TEST_MANUAL='mbim')
        result, calls = self.run_esim('status-probe', **params)
        self.assertEqual(json.loads(result)['reason'], 'uplink')
        self.assertEqual(calls, [])
        self.assertFalse((self.runtime / 'esimstat_usb0').exists())
        (self.runtime.parent / 'unix').write_text('00: 0 0 00010000 0001 01 22 @mbim-proxy\n')
        result, calls = self.run_esim('status-probe', **params)
        self.assertEqual(json.loads(result)['available'], 1)
        self.assertIn('mbim  chip info', calls)

    def test_pending_mbim_does_not_probe(self):
        _, calls = self.run_esim('status-probe', TEST_DRIVER='cdc_mbim', TEST_PROTO='mbim',
                                 TEST_MANUAL='mbim', TEST_LINK='pending')
        self.assertFalse(any('chip info' in call for call in calls))

    def test_at_channel_cleanup_still_recovers_an_exhausted_esim(self):
        result, calls = self.run_esim('status-probe', TEST_MANUAL='at', TEST_NODE='',
                                      TEST_PROTO='dhcp', TEST_AT='exhausted', TEST_SLOT='2')
        self.assertEqual(json.loads(result), {'available': 1, 'active': 1})
        self.assertIn('AT+CCHC=10', calls)

    def test_busy_at_port_does_not_send_apdus(self):
        result, calls = self.run_esim('dump', TEST_MANUAL='at', TEST_AT='busy',
                                      TEST_PROTO='dhcp', TEST_NODE='')
        self.assertEqual(json.loads(result)['payload']['message'], 'port busy')
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
