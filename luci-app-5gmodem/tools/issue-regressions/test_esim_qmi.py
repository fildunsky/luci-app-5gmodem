import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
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
        binary = lpac / 'lpac'
        binary.write_text('''#!/bin/sh
printf '%s %s %s\\n' "$LPAC_APDU" "$LPAC_APDU_QMI_DEVICE" "$*" >> "$TEST_CALLS"
printf '{"type":"lpa","payload":{"code":%s,"data":{"eidValue":"00000000000000000000000000000000"}}}\\n' "$TEST_CODE"
''')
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
        get:5gmodem.*.active_modem) echo "$TEST_ACTIVE" ;;
        get:5gmodem.m_*.esim_show) cat "$TEST_SHOW" 2>/dev/null ;;
        get:5gmodem.m_*.vidpid) echo "$TEST_VIDPID" ;;
        get:5gmodem.m_usb0) echo modem ;;
        get:5gmodem.m_usb0.network) echo "$TEST_INTERFACE" ;;
        set:5gmodem.m_*.esim_show=*) printf '%s\n' "${2##*=}" > "$TEST_SHOW" ;;
        delete:5gmodem.m_*.esim_show) rm -f "$TEST_SHOW" ;;
        commit:5gmodem) : ;;
        get:network.wan.proto) echo "$TEST_PROTO" ;;
        get:network.other.proto) echo modemmanager ;;
        get:lpac.mbim.slot) echo 1 ;;
        show:5gmodem) echo "5gmodem.m_usb0.path='usb0'" ;;
        show:network)
            printf "network.wan.device='/dev/null'\nnetwork.other.device='/dev/zero'\n" ;;
        *) return 1 ;;
    esac
}
jsonfilter() {
    case "$2" in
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
ubus() { printf '{"%s": true}\n' "$TEST_LINK"; }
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

    def run_esim(self, action, *args, **overrides):
        env = dict(os.environ, TEST_CALLS=str(self.calls), TEST_INTERFACE='wan',
                   TEST_PROTO='qmi', TEST_LINK='up', TEST_NODE='/dev/null',
                   TEST_DRIVER='qmi_wwan', TEST_MANUAL='', TEST_CODE='0', ESIM_READONLY='1',
                   TEST_SHOW=str(self.show), TEST_ACTIVE='usb0', TEST_VIDPID='2c7c:030b', TEST_PRODUCT='')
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

    def test_uses_at_bridge_when_uqmi_plugin_is_missing(self):
        self.uqmi_plugin.unlink()
        output, _ = self.run_esim('apduinfo')
        self.assertIn('selected APDU backend: bridge\n', output)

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
