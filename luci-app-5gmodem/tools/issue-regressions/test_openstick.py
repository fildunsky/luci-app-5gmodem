import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_android_samsung import Stand
from test_runtime_audit import SHARE


PARSER = SHARE / 'openstick-api.uc'


class OpenStickDetection(unittest.TestCase):
    def test_rndis_replaces_cached_serial_modem(self):
        with tempfile.TemporaryDirectory() as d:
            device = Stand(d, '18d1', 'd001')
            (device.usb / 'product').write_text('HandsomeMod Device\n')
            device.rndis()
            record, = device.listmodems(
                "5gmodem.m_1_1.model='UFI003 (MSM8916)'\n"
                "5gmodem.m_1_1.vidpid='05c6:90b4'\n"
                "5gmodem.m_1_1.at_port='/dev/ttyUSB0'\n")
            self.assertEqual((record['model'], record['vidpid'], record['tether']),
                             ('AI OpenStick', '18d1:d001', 'router'))
            self.assertEqual((record['tty'], record['net']), ([], ['usb0']))
            device.serial()
            result = device.run('openstick_netdev "' + str(device.usb) + '"',
                                ('lib.sh', ('openstick_netdev',)))
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')

    def test_argv_works_without_javascript_destructuring(self):
        # The ucode interpreter shipped with OpenWrt rejects this at parse time.
        self.assertNotRegex(PARSER.read_text(), r'\b(?:let|const)\s*\[')


@unittest.skipUnless(shutil.which('ucode'), 'ucode with the fs module is required')
class OpenStickResponses(unittest.TestCase):
    def parse(self, payload, *args):
        result = subprocess.run(['ucode', str(PARSER), *args], input=json.dumps(payload),
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_paired_trial_rpc(self):
        data = dict(modem=dict(present=True, cell_trials=True))
        args = ('snapshot', '', '1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2', '')
        self.assertTrue(self.parse(data, *args, '0525:a4a2')['cell_trials'])
        self.assertFalse(self.parse(data, *args)['cell_trials'])
        tool = ['ucode', str(SHARE / 'usb-client.uc')]
        subprocess.run(tool + ['native','celltrial'], input=json.dumps(data), text=True, check=True)
        self.assertNotEqual(subprocess.run(tool + ['native','celltrial'],
                            input='{"modem":{"present":true,"native_controls":true}}', text=True).returncode, 0)
        report = 'done\n1/1\n1900 0 yes 1900 0 -89 2.4 50 - - 100'
        self.assertEqual(subprocess.check_output(tool + ['value'], input=json.dumps(dict(value=report)),
                                                 text=True), report)
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            script = (SHARE/'bands.sh').read_text().replace('/tmp/5gmodem',work).replace(
                '/etc/5gmodem-private/usb/', work+'/').replace('/usr/share/5gmodem/',work+'/')
            (root/'bands.sh').write_text(script)
            (root/'m_1_1.json').write_text('{}')
            bridge = root/'openstick.sh'
            bridge.write_text('#!/bin/sh\necho "$@"\n')
            bridge.chmod(0o700)
            call = ['busybox','ash',str(root/'bands.sh'),'celltrial','scan','ping','keep','1900:0','for=1-1']
            self.assertEqual(subprocess.check_output(call, text=True).strip(),
                             '1-1 native celltrial scan ping keep 1900:0')
            self.assertFalse((root/'trial-1-1').exists())

    def test_paired_snapshot_and_multipart_sms(self):
        data = dict(modem=dict(present=True, native_controls=True, at_supported=True),
                    measurements=dict(s1band='B3', battery='70', pmimo='2', iface='other', ipaddr='other'))
        args = ('snapshot', '', '1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2', '')
        row = self.parse(data, *args, '0525:a4a2')
        self.assertEqual((row['s1band'], row['battery'], row['pmimo']), ('B3','70','2'))
        self.assertEqual((row['iface'], row['ipaddr']), ('modem', '192.0.2.2'))
        self.assertEqual((row['hl_modes'], row['usb_at']), ('1', True))
        self.assertNotIn('battery', self.parse(data, *args))
        with tempfile.TemporaryDirectory() as d:
            inbox = [dict(id='0', text='Fixture', reference=5, part=2, total=2)]
            msg, = self.parse(inbox, 'sms', 'in', str(Path(d)/'ids'))['msg']
            self.assertEqual((msg['reference'], msg['part'], msg['total']), (5, 2, 2))

    def test_native_bands_use_exact_luci_arguments_and_no_write_retry(self):
        bands = (SHARE/'bands.sh').read_text()
        bands = bands[bands.index('# Forward LuCI'):bands.index('if [ "$(active_modem)" = ccci ]')]
        client = (SHARE/'openstick.sh').read_text()
        native = client[client.index('case "$action" in'):client.index('\n\tsnapshot|bands)')]+ '\nesac\n'
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/'m_1_1.json').write_text('{}')
            (root/'bridge').write_text("""#!/bin/sh
paired=1
helper="$RES/usb-client.uc"
base=$PWD
work=$PWD
action=$2
modem_status() { return 0; }
request() {
    echo "$3" >> requests
    test "$reject" != 1 || return 1
    echo '{"value":{"state":"done","id":"123"}}' > body
}
""" + native)
            (root/'bridge').chmod(0o700)
            shell = 'active_modem() { echo 1-1; }\n' + bands.replace('/etc/5gmodem-private/usb', d).replace(
                '/usr/share/5gmodem/openstick.sh', './bridge') + '\necho legacy'
            for enabled, reject, expected in [(False, False, 0), (True, False, 0), (True, True, 1)]:
                (root/'status').write_text(json.dumps(dict(modem=dict(present=True, native_controls=enabled))))
                result = subprocess.run(['busybox','ash','-c', shell, 'test','setall','lte=1 3','2g=900'],
                                        cwd=d, capture_output=True, text=True, timeout=5,
                                        env=dict(os.environ, RES=str(SHARE), reject=str(int(reject))))
                self.assertEqual(result.returncode, expected, result.stderr)
                if not enabled:
                    self.assertEqual(result.stdout.strip(), 'legacy')
                    self.assertFalse((root/'requests').exists())
                else:
                    if not reject:
                        self.assertEqual(json.loads(result.stdout)['state'], 'done')
                    self.assertEqual(json.loads((root/'requests').read_text()),
                                     dict(action='setall', args=['lte=1 3','2g=900']))
                    (root/'requests').unlink()

    def test_status_and_network_modes(self):
        data = {'modem': {'present': True, 'connected': True, 'technology': 'lte',
                          'operator': 'Demo', 'signal': 75, 'mode': '4g',
                          'available': ['auto', '2g', '3g', '4g']}}
        info = self.parse(data, 'snapshot', '', '1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2')
        self.assertEqual([info[k] for k in ('path', 'iface', 'netdev', 'gateway', 'ipaddr')],
                         ['1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2'])
        self.assertEqual((info['signal'], info['operator_name'], info['mode']), ('75', 'Demo', 'LTE'))
        modes = self.parse(data, 'bands')
        self.assertEqual(modes['currentmode'], '4')
        self.assertEqual([item['label'] for item in modes['modes']], ['Auto', '2G', '3G', '4G'])
        self.assertEqual((modes['nobandctl'], modes['supported'], modes['enabled']), (1, [], []))
        self.assertNotIn('radio_metrics', info)

    def test_bridge_radio_sim_and_connected_bearer(self):
        data = {
            'modem': {'present': True, 'connected': True, 'technology': 'lte', 'operator_code': '00101',
                      'home_code': '001002', 'imei': '000000000000000', 'imsi': '000000000000000',
                      'iccid': '00000000000000000000', 'firmware': 'demo'},
            'qmi': {'rssi': -83, 'rsrp': -95, 'rsrq': -8, 'sinr': 15, 'band': 'B3', 'earfcn': 1300,
                    'pci': 0, 'cid': 256, 'enbid': 1, 'tac': 42, 'bs_distance': 100,
                    'neighbors': [None, {'band': 'B7', 'pci': 12, 'earfcn': 3100, 'rsrp': -99}]},
            'bearer': {'connected': True, 'duration': 7384, 'rx_bytes': 120, 'tx_bytes': 60,
                       'apn': 'test', 'ip_type': 'ipv4v6'}
        }
        info = self.parse(data, 'snapshot', '', '1-1', 'modem', 'usb0', '192.0.2.1', '192.0.2.2', '2001:db8::1')
        self.assertEqual([info[k] for k in ('mode', 'pband', 'pci', 'csq', 'cid_hex', 'tac_hex')],
                         ['LTE | B3', 'B3', '0', '15', '100', '2A'])
        self.assertEqual([info[k] for k in ('operator_mcc', 'operator_mnc', 'home_mnc')], ['001', '01', '002'])
        self.assertEqual(info['ipaddr6'], '2001:db8::1')
        self.assertEqual(info['neighbors'][0]['pci'], '12')
        # Both ucode and compact shell snapshots must reach the cell export.
        source = (SHARE / 'telemetry.sh').read_text()
        block = source[source.index('_nb=$('):source.index('printf', source.index('_nb=$('))]
        for separators in ((',', ':'), (', ', ': ')):
            result = subprocess.run(['busybox', 'ash', '-c', '_SNAP=/dev/stdin\n_J=""\n' + block + '\necho "$_J"'],
                                    input=json.dumps(info, separators=separators), text=True, capture_output=True, timeout=5)
            self.assertEqual(json.loads('{' + result.stdout + '}')['nbrs'], info['neighbors'])
        self.assertEqual((info['conn_time_sec'], info['rx'], info['tx']), ('7384', '120 B', '60 B'))
        for key in ('imei', 'imsi', 'iccid', 'firmware'):
            self.assertEqual(info[key], data['modem'][key])
        data['bearer']['connected'] = False
        info = self.parse(data, 'snapshot')
        self.assertFalse({'rx', 'tx', 'conn_time', 'conn_time_sec', 'iface_apn'} & info.keys())

    def test_band_controls_require_supported_and_current_lists(self):
        data = {'modem': {'present': True, 'supported_bands': ['eutran-7', 'utran-8', 'eutran-3']}}
        for cur in (None, [], ['unknown'], ['eutran-3'], ['utran-8', 'eutran-5'], ['any', 'utran-8']):
            with self.subTest(current=cur):
                data['modem']['current_bands'] = cur
                self.assertEqual(self.parse(data, 'bands')['nobandctl'], 1)
        data['modem']['current_bands'] = ['any']
        bands = self.parse(data, 'bands')
        self.assertEqual(bands['enabled'], [3, 7])
        self.assertEqual(bands['enabled3g'], [8])
        self.assertEqual(self.parse(data, 'snapshot')['hl_modes'], '1')
        data['modem']['current_bands'] = ['utran-8', 'eutran-7']
        bands = self.parse(data, 'bands')
        self.assertEqual(bands['supported'], [{'band': 3}, {'band': 7}])
        self.assertEqual(bands['enabled'], [7])
        self.assertNotIn('nobandctl', bands)
        data['modem']['present'] = False
        self.assertEqual(self.parse(data, 'bands')['nobandctl'], 1)

    def test_modem_temperature_and_cpu_clusters(self):
        data = {'modem': {'present': True}, 'temperatures': [
            {'name': 'Ядра 2–3', 'celsius': 45}, {'name': 'Ядра 0–1', 'celsius': 43},
            {'name': 'Графика', 'celsius': 41}, {'name': 'Модем', 'celsius': 39},
            {'name': 'Доп. термозона SoC', 'celsius': 51}, None]}
        info = self.parse(data, 'snapshot')
        self.assertEqual(info['mtemp'], '39 &deg;C')
        self.assertCountEqual(info['temps'].split(), ['modem=39', 'cpu=45', 'gpu=41'])
        self.assertNotIn('temps', self.parse(data, 'bands'))
        for value in (None, '45', 255):
            data['temperatures'][3]['celsius'] = value
            info = self.parse(data, 'snapshot')
            self.assertNotIn('mtemp', info)
            self.assertNotIn('temps', info)

    def test_incoming_and_outgoing_sms(self):
        data = [{'id': 'demo', 'text': 'Sample', 'time': '2026-01-02T03:04:05Z'}]
        self.assertEqual(self.parse(data, 'count'), 1)
        with tempfile.TemporaryDirectory() as d:
            seen = set()
            for direction in ('in', 'out'):
                ids = Path(d) / direction
                msg, = self.parse(data, 'sms', direction, str(ids))['msg']
                self.assertEqual(msg['content'], 'Sample')
                self.assertEqual(json.loads(ids.read_text())[str(msg['index'])], 'demo')
                seen.add(msg['index'])
            self.assertEqual(len(seen), 2)


@unittest.skipUnless(shutil.which('ucode'), 'ucode with the fs module is required')
class OpenStickBandWrites(unittest.TestCase):
    def apply(self, lte, umts, after, *, initial=('eutran-7', 'utran-8'), delayed=False):
        source = (SHARE / 'openstick.sh').read_text()
        functions = source[source.index('modem_status() {'):source.index('case "$action" in')]
        fragment = r'''
base=$PWD
work=$PWD
uptime_s() { echo 100; }
sleep() { :; }
request() {
    case "$1 $2" in
        'GET status') cat "$step" > body; step=after ;;
        'POST bands') echo "$3" >> writes; step=$next ;;
        *) exit 2 ;;
    esac
}
step=before
set_bands "$1" "$2"
'''
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name, cur in [('before', initial), ('after', after), ('status', ['any'])]:
                modem = {'present': True, 'current_bands': cur,
                         'supported_bands': ['utran-1', 'utran-8', 'eutran-3', 'eutran-7']}
                (path / name).write_text(json.dumps({'modem': modem}))
            (path / 'stamp').write_text('100')
            result = subprocess.run(['busybox', 'ash', '-c', functions + fragment, 'test', lte, umts],
                                    cwd=path, text=True, capture_output=True, timeout=5,
                                    env=dict(os.environ, RES=str(SHARE), next='before' if delayed else 'after'))
            self.assertEqual(result.stderr, '')
            writes = path / 'writes'
            return result.returncode, [json.loads(row) for row in writes.read_text().splitlines()] if writes.exists() else []

    def test_only_changed_family_is_modified_and_readback_bypasses_cache(self):
        self.assertEqual(self.apply('', '1', ['utran-1', 'eutran-7'], delayed=True),
                         (0, [{'lte': '7', '3g': '1'}]))
        self.assertEqual(self.apply('3', '', ['utran-8', 'eutran-3']), (0, [{'lte': '3', '3g': '8'}]))
        self.assertEqual(self.apply('default', 'default', ['any']), (0, [{'lte': '3 7', '3g': '1 8'}]))
        self.assertEqual(self.apply('3', '', ['utran-8', 'utran-1', 'eutran-3'], initial=['any']),
                         (0, [{'lte': '3', '3g': '1 8'}]))

    def test_skips_unchanged_and_rejects_bad_writes_and_wrong_readback(self):
        self.assertEqual(self.apply('7', '', []), (0, []))
        self.assertEqual(self.apply('20', '', []), (1, []))
        self.assertEqual(self.apply('', '1', [], initial=[]), (1, []))
        for wrong in (['utran-8', 'eutran-7'], ['utran-1', 'eutran-3'], []):
            self.assertEqual(self.apply('3', '', wrong), (1, [{'lte': '3', '3g': '8'}]))


class OpenStickApplyResult(unittest.TestCase):
    def test_login_or_busy_bridge_does_not_cache_missing_controls(self):
        source = (SHARE / 'bands.sh').read_text()
        block = source[source.index('if [ "$1" = "mgmtjson" ];'):source.index('_sa_resfile() {')]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / '1-1.2').mkdir()
            (root / 'lib.sh').write_text('openstick_netdev() { test "$1" = "$PWD/1-1.2"; }\n')
            bridge = root / 'openstick.sh'
            bridge.write_text("""#!/bin/sh
test "$1/$2" = "1-1.2/bands" && test -f ready || exit 1
echo '{"currentmode":"1","enabled":[3,7],"enabled3g":[1,8]}'
""")
            bridge.chmod(0o755)
            bands = root / 'bands.sh'
            bands.write_text("""#!/bin/sh
active_modem() { echo 1-1.2; }
uci() { :; }
""" + block.replace('/usr/share/5gmodem', d).replace('/sys/bus/usb/devices', d)
                         .replace('/tmp/5gmodem', d))
            bands.chmod(0o755)

            def read(action):
                return json.loads(subprocess.check_output([str(bands), action], cwd=d, timeout=5))

            self.assertEqual(read('mgmtjson')['bands'], {'pending': 1})
            self.assertFalse((root / 'bands_1-1.2').exists())
            # A pre-upgrade negative entry must not mask a newly authenticated bridge.
            for suffix, value in [('', '{"nobandctl":1}'), ('.t', Path('/proc/uptime').read_text().split('.')[0]),
                                  ('.m', ''), ('.p', '')]:
                (root / ('bands_1-1.2' + suffix)).write_text(value)
            (root / 'ready').touch()
            self.assertEqual(read('mgmtjson')['bands']['enabled'], [3, 7])
            self.assertEqual(read('jsonrefresh')['enabled3g'], [1, 8])
            (root / 'ready').unlink()
            self.assertEqual(read('json'), {'pending': 1})

    def test_combined_mode_and_bands_report(self):
        source = (SHARE / 'bands.sh').read_text()
        block = source[source.index('_sa_resfile() {'):source.index('if [ "$_bs_am" = mt60 ]')]
        block = block.replace('. /usr/share/5gmodem/lib.sh;', '').replace('/usr/share/5gmodem/openstick.sh', 'bridge')
        stubs = '''
active_modem() { echo 1-1; }
uci() { :; }
openstick_netdev() { echo usb0; }
_bands_flush() { :; }
bridge() {
    case "$2" in
        setmode) [ "$3" = 4 ] ;;
        setbands) [ "$3/$4" = "3 7/8" ] && [ "$reject" = 0 ] ;;
        *) exit 2 ;;
    esac
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            for reject in ('0', '1'):
                result = subprocess.run(['busybox', 'ash', '-c', stubs + block.replace('/tmp/5gmodem', tmp),
                                         'test', 'setall', 'lte=3 7', '3g=8', 'mode=4'],
                                        env=dict(os.environ, reject=reject), capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['state'], 'done')
                self.assertCountEqual(report['applied'], ['mode'] if reject == '1' else ['mode', 'lte', '3g'])
                self.assertCountEqual([e['what'] for e in report['failed']], ['lte', '3g'] if reject == '1' else [])


class OpenStickGnss(unittest.TestCase):
    def test_caps_status_and_power_via_bridge(self):
        from test_gps import GPS, NMEA_FIX, mm_location_get, stub_bin
        from test_runtime_audit import shell

        with tempfile.TemporaryDirectory() as d:
            t = Path(d)
            (t / 'res').mkdir(); (t / 'tmp').mkdir(); (t / 'bin').mkdir()
            dev = t / 'sys/bus/usb/devices/1-1'
            (dev / '1-1:1.0/net/usb0').mkdir(parents=True)
            (dev / 'idVendor').write_text('18d1\n')
            (dev / 'idProduct').write_text('d001\n')
            (dev / 'product').write_text('HandsomeMod Device\n')
            (t / 'res/lib.sh').write_text(
                'secname() { echo m_1_1; }\n'
                'is_devpath() { return 0; }\n'
                'openstick_netdev() { [ -d "$1/1-1:1.0/net/usb0" ] && echo usb0; }\n'
            )
            (t / 'res/openstick.sh').write_text(f'''#!/bin/sh
T={t}
echo "$*" >> "$T/os_calls"
case "$2" in
	gps-status)
		[ -f "$T/boot" ] && {{ echo '{{"supported":false,"enabled":false}}'; exit 0; }}
		[ -f "$T/timeout" ] && exit 1
		if [ -f "$T/os_on" ]; then
			cat "$T/os_status_on"
		else
			echo '{{"supported":true,"enabled":false,"location":{{}}}}'
		fi ;;
	gps-on)
		[ -f "$T/refuse" ] && {{ echo '{{"ok":false}}'; exit 0; }}
		touch "$T/os_on"; echo '{{"ok":true}}' ;;
	gps-off) rm -f "$T/os_on"; echo '{{"ok":true}}' ;;
esac
''')
            (t / 'res/openstick.sh').chmod(0o755)
            (t / 'os_status_on').write_text(json.dumps({
                'supported': True, 'enabled': True,
                'location': json.loads(mm_location_get(NMEA_FIX, '55.752220', '37.615560', '152.400000', '093357.00')),
            }))
            (t / 'bin/ubus').write_text('#!/bin/sh\nexit 1\n'); (t / 'bin/ubus').chmod(0o755)
            (t / 'bin/uci').write_text(f'''#!/bin/sh
T={t}
case "$*" in
	*active_modem) echo 1-1 ;;
	*m_1_1.kind) echo tether ;;
	*m_1_1.vidpid) echo 18d1:d001 ;;
	"-q set"*gps_on=1) touch "$T/want" ;;
	"-q delete"*gps_on) rm -f "$T/want" ;;
	*gps_on) [ -f "$T/want" ] && echo 1 ;;
esac
''')
            (t / 'bin/uci').chmod(0o755)
            env = dict(stub_bin(t), GPS_RES=str(t / 'res'), GPS_TMP=str(t / 'tmp'), GPS_SYS=str(t / 'sys'))
            def poll():
                (t / 'tmp/gnss_last_m_1_1.json').unlink(missing_ok=True)
                return json.loads(shell(f'sh {GPS} status', env=env).stdout)

            (t / 'boot').touch()
            self.assertEqual(poll()['busy'], 1)
            (t / 'boot').unlink()
            self.assertEqual(poll()['busy'], 1)
            os.utime(t / 'tmp/gnss_caps_m_1_1.neg', (1, 1))
            caps = json.loads(shell(f'sh {GPS} caps', env=env).stdout)
            self.assertEqual((caps['supported'], caps['family'], caps['source']), (1, 'openstick', 'openstick'))
            st_off = poll()
            self.assertEqual((st_off['state'], st_off['source'], st_off['fix']), ('off', 'mm', None))
            (t / 'refuse').touch()
            self.assertEqual(json.loads(shell(f'sh {GPS} on', env=env).stdout)['ok'], 0)
            self.assertFalse((t / 'want').exists())
            (t / 'refuse').unlink()
            self.assertEqual(json.loads(shell(f'sh {GPS} on', env=env).stdout)['ok'], 1)
            st_on = json.loads(shell(f'sh {GPS} status', env=env).stdout)
            self.assertEqual((st_on['state'], st_on['fix'], st_on['lat'], st_on['lon'], st_on['sats']),
                             ('on', 3, 55.75222, 37.61556, 9))
            (t / 'timeout').touch()
            self.assertFalse(poll()['state'])
            (t / 'timeout').unlink()
            (t / 'os_on').unlink()
            (t / 'refuse').touch()
            (t / 'os_calls').write_text('')
            for _ in range(3):
                self.assertEqual(poll()['state'], 'off')
            self.assertEqual((t / 'os_calls').read_text().count('gps-on'), 1)
            os.utime(t / 'tmp/gnss_osretry_m_1_1', (1, 1))
            (t / 'refuse').unlink()
            self.assertEqual(poll()['state'], 'on')
            self.assertEqual(poll()['fix'], 3)
            self.assertEqual(json.loads(shell(f'sh {GPS} off', env=env).stdout)['ok'], 1)
            self.assertFalse((t / 'os_on').exists())
            self.assertFalse((t / 'want').exists())
