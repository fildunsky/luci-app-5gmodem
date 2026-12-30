"""Cross-platform profile decisions with an isolated AT port and synthetic USB bus."""
from pathlib import Path
import json
import re
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from connection import NetworkError
from direct_link import Device, Owner
from profile_audit import profiles
from profile_catalog import RES, handler, resolve, shell_functions, stage_profiles, valid
from profile_runtime import run_profile
from usb_rules import read_layout

CAT = RES / 'modem'
BANDS = (RES / 'bands.sh').read_text()
FUNCTIONS = '\n'.join(shell_functions(BANDS, ('_band_load', '_band_identity', '_band_resolve',
                                             '_band_variant', '_band_single_usb')))
SELECT = BANDS[BANDS.index('_band_pending=\nif [ -n "$_AMP" ]'):
               BANDS.index('if [ -n "$_PROFILE_LOADED$_band_pending" ]')]


def ash(body, directory=RES, **values):
    script = '''_catalog_dir=$ROOT/modem
. "$_catalog_dir/catalog.sh"
awk() { busybox awk "$@"; }
''' + body
    return subprocess.run(['busybox', 'ash', '-c', script], text=True, capture_output=True,
                          timeout=5, check=True, env=dict(PATH='/usr/bin:/bin', LC_ALL='C',
                                                          ROOT=str(directory), **values)).stdout.strip()


def select(key, model='', revision='', product='USB', port='ok', directory=RES):
    body = FUNCTIONS + '''
RES=$ROOT/modemband
_AMP=test-usb
_DEVICE=/dev/null
_PORT_OK=1
_AT_LOCK_HELD=null
_AVIDPID=$CODE
_APROD=$PRODUCT
case "$PORT" in busy) _PORT_OK=0 ;; unlocked) _AT_LOCK_HELD=other ;; esac
jsonfilter() { echo qmi; }
tty_no_at() { [ "$PORT" = denied ]; }
at_query() { return 1; }
sms_tool() {
    echo "$4" >> "$TRACE"
    case "$4" in AT+CGMM) echo "$MODEL" ;; AT+CGMR) echo "$REV" ;; esac
}
''' + SELECT + '''
[ -z "$_band_pending" ] || _band_variant
if [ "$_PROFILE_LOADED" = 1 ]; then
    [ "$_DEVICE" = /dev/null ] || exit 3
    echo "$_found"
fi
'''
    with TemporaryDirectory() as work:
        trace = Path(work) / 'calls'
        result = ash(body, directory, CODE=key[4:], PRODUCT=product, MODEL=model, REV=revision,
                     PORT=port, TRACE=str(trace))
        return result or None, trace.read_text().splitlines() if trace.exists() else []


class Catalog(unittest.TestCase):
    def test_all_handlers_registered_and_every_reference_exists(self):
        names = set('''metrics bands variants exact_vendor base_variant gps mm_gsv mm_wwan_nas web web_debug web_radio label generic_label xmm_switch at_layout fcc fastboot carrier_note usbmode_fix repair fibocom mm_at mm_only slots sms_if sms_primary cnmi ussd esim
            usb_dial esim_reset prefer probe family recovery_probe band_via band_access band_fallback band_recovery nas_access mode_via
            usb_at usb_mode usb_bands usb_sms driver newid coldplug data adb debug_ports tether web_login web_account
            PROFILE_USB_CONFIG_COUNT PROFILE_USB_BOOT_CONFIG PROFILE_USB_MBIM_CONFIG PROFILE_QMI_AT_CONFIG
            PROFILE_USB_QMI_IFACE PROFILE_USB_AT_IFACE PROFILE_USB_SERIAL PROFILE_USB_ECM_IFACE
            PROFILE_MBIM_NAS PROFILE_IDLE_MBIM_RESET PROFILE_TS_SENSORS PROFILE_USB_CONTEXT'''.split())
        rows = set()
        for line in (CAT / 'catalog.tsv').read_text().splitlines():
            if not line or line.startswith('#'):
                continue
            key, when, values = line.split('\t')
            self.assertTrue(valid(key) or re.fullmatch('vendor/[a-f0-9]{4}', key), line)
            self.assertNotIn((key, when), rows)
            rows.add((key, when))
            if when != '-':
                self.assertIn((key, '-'), rows)
                for term in when.split(','):
                    self.assertRegex(term, r'^(proto|owner|model|module|firmware|family|product)=[a-zA-Z0-9_|.-]+$')
            props = dict(v.split('=', 1) for v in values.split())
            self.assertEqual(len(values.split()), len(props))
            self.assertFalse(props.keys() - names, line)
            for value in props.values():
                self.assertRegex(value, r'^[-a-zA-Z0-9_.,/]+$')
            if 'metrics' in props:
                self.assertTrue(valid(props['metrics']) and (CAT / props['metrics']).is_file(), line)
            if 'bands' in props:
                self.assertTrue((RES / 'modemband' / props['bands']).is_file(), line)
            if 'variants' in props:
                for suffix in props['variants'].split(','):
                    self.assertTrue((RES / 'modemband' / (key[4:] + suffix)).is_file(), line)
            if any(k.startswith('PROFILE_USB_') and k != 'PROFILE_USB_CONTEXT' for k in props):
                self.assertEqual(when, '-')
                self.assertIsNotNone(read_layout(CAT / key))
        for key, model, bands, filename in profiles():
            fields = resolve(key, model)
            self.assertEqual(fields.get('bands' if bands else 'metrics'), filename if bands else key, key)

    def test_transport_owner_and_model_constraints(self):
        for proto in ('qmi', 'qmiraw', 'mbim'):
            for owner in ('direct', 'mm'):
                for model in ('RXM-G1', 'T99W175'):
                    row = resolve('usb/05c690d5', model, proto=proto, owner=owner)
                    compal = model == 'RXM-G1'
                    self.assertEqual(row['bands'], '05c690d6' if compal else '05c690d5')
                    self.assertEqual(row['metrics'], 'usb/' + row['bands'])
                    self.assertEqual(row['slots'], 'ceiswitchsim' if compal else 'qmi')
                    self.assertEqual(row['esim_reset'], '0' if compal else '1')
                    self.assertEqual(row.get('mm_only') == '1', compal or proto == 'mbim')
                    self.assertEqual(row.get('band_access') == 'read', compal and owner == 'direct')
                    telit = resolve('usb/1bc71040', proto=proto, owner=owner)
                    self.assertEqual(telit.get('band_recovery') == 'wds', owner == 'direct' and proto in ('qmi', 'qmiraw'))
                    hp = resolve('usb/03f00857', proto=proto, owner=owner)
                    self.assertEqual('band_fallback' in hp, owner == 'direct' and proto != 'mbim')
        for code in ('19d20558', '19d21557', '12d10000'):
            self.assertEqual(resolve('usb/' + code)['web_debug'], 'enable')
        for code in ('19d20581', '19d20536'):
            self.assertEqual(resolve('usb/' + code)['web_debug'], 'ready')
        self.assertNotIn('web_debug', resolve('usb/19d20565'))
        self.assertEqual(resolve('usb/0489e0b4')['mm_at'], 'dedicated')
        self.assertEqual(resolve('usb/0e8d7127')['sms_if'], '06')
        self.assertEqual(resolve('usb/0e8d7127')['ussd'], 'off')
        self.assertEqual(resolve("soc/05c68916")["mm_gsv"], "1")
        self.assertNotIn("mm_gsv", resolve("usb/05c68916"))
        self.assertNotIn('sms_if', resolve('usb/0e8d7126'))
        self.assertEqual(resolve('usb/2c7c0800')['gps'], 'quectel')
        self.assertEqual(resolve('usb/2c7c0800')['esim'], '1')

    def test_compal_gnss_policy_in_factory_and_shared_configurations(self):
        self.assertEqual(resolve('usb/05c69063')['gps'], 'compal')
        for key in ('usb/05c690d5', 'usb/05c690d6', 'usb/05c69025', 'usb/1e2d00b7'):
            self.assertEqual(resolve(key, product='RXM-G1')['gps'], 'compal')
            self.assertEqual(resolve(key, family='foxconn')['gps'], 'foxconn')
            self.assertEqual(resolve(key, 'T99W175', product='Compal')['gps'], 'foxconn')
            for identity in (dict(model='SG500M2-X'), dict(product='Tri Cascade'),
                             dict(revision='+CGMR: RXM-G1.0'), dict(product='VOS_5G')):
                for proto, owner in (('qmi', 'mm'), ('mbim', 'direct'), ('rndis', 'direct')):
                    row = resolve(key, proto=proto, owner=owner, **identity)
                    self.assertEqual((row['family'], row['gps'], row['metrics']),
                                     ('compal', 'compal', 'usb/05c690d6'))
                    self.assertEqual(row.get('band_access') == 'read', owner == 'direct')

    def test_compal_extra_compositions_require_positive_identity(self):
        for key in ('usb/05c69058', 'usb/04b79058', 'usb/05c69091', 'usb/05c6901f', 'usb/05c6905b', 'usb/05c690ad'):
            plain = resolve(key, product='Qualcomm HS-USB')
            for prop in ('family', 'gps', 'metrics', 'bands'):
                self.assertNotIn(prop, plain)
            row = resolve(key, 'RXMG1')
            self.assertEqual(row.pop('family'), 'compal')
            self.assertEqual(row.pop('gps'), 'compal')
            self.assertEqual(row.pop('metrics'), 'usb/05c690d6')
            self.assertEqual(row, plain)
        self.assertEqual(resolve('usb/05c69091')['adb'], '1')

    def test_direct_service_enforces_access_before_radio_commands(self):
        dev = SimpleNamespace(profile='usb/0489e0b4', protocol='qmi', id='test',
                              lease=None, check=lambda: None)
        with self.assertRaises(NetworkError):
            Device.reserve(dev)
        owner = Owner.__new__(Owner)
        owner.device = dev
        self.assertEqual(owner.band_access({}), 'off')
        dev.profile = 'usb/03f00857'
        self.assertEqual(owner.band_access({}), 'read')
        owner.radio_lock, owner.lock = Lock(), Lock()
        owner.sample = dict(at=monotonic(), direct=dict(busy=False, external=False), direct_bands=True)
        with patch('direct_link.command') as command, self.assertRaises(NetworkError):
            owner.bands('setbands', 'test', ['3'])
        command.assert_not_called()
        dev.protocol = 'mbim'
        self.assertEqual(owner.band_access({}), 'off')
        dev.profile = 'usb/03f09d1d'
        self.assertEqual(owner.band_access({}), 'write')


@unittest.skipUnless(which('busybox'), 'OpenWrt shell required')
class SharedCases(unittest.TestCase):
    def test_additional_oem_compositions_share_readers_without_changing_dialers(self):
        for key, model, expected in (
                ('119990c3', 'EM7565', '11999091'), ('413c81a3', 'DW5570', '11999071'),
                ('413c81a4', 'DW5570e', '11999071'), ('2c7c0307', 'EM06-E', '2c7c0306'),
                ('2c7c0307', 'EM12-G', '2c7c0512'), ('2c7c0307', '', '2c7c0512')):
            key = 'usb/' + key
            row = resolve(key, model)
            self.assertEqual(row['metrics'], 'usb/' + expected)
            self.assertEqual(ash('profile_get "$KEY" metrics "$MODEL"', KEY=key, MODEL=model), row['metrics'])
            self.assertFalse(set(row) & {'bands', 'at_layout', 'prefer', 'driver', 'coldplug', 'newid'})
        self.assertEqual(resolve('usb/2c7c0307', 'Quectel EM12G-MSFT')['bands'], '2c7c0512EM12G-MSFT')
        self.assertNotIn('bands', resolve('usb/2c7c0307', 'EM12G-MSFT2'))
        self.assertNotIn('metrics', resolve('usb/413c81b5'))

    def test_reference_pcie_id_requires_a_confirmed_model(self):
        key = 'pci/17cb0309'
        for model, revision, match in (('Qualcomm', '', False), ('T99W6400', '', False),
                                       ('DP25-42843-47', '', False), ('DW5934e', '', True),
                                       ('T99W640', '', True), ('DP25-42843-47', 'FDE2.F0.0', True)):
            row = resolve(key, model, revision)
            expected = 'pci/105be11d' if match else ''
            self.assertEqual(row.get('metrics', ''), expected)
            self.assertEqual(ash('profile_resolve "$KEY" "$MODEL" "$REV" "" "" "" "" metrics',
                                 KEY=key, MODEL=model, REV=revision), expected)
            self.assertFalse(set(row) & {'bands', 'driver', 'esim', 'prefer', 'fcc'})

    def test_sierra_standalone_has_no_lte_anchor(self):
        gstatus = ('!GSTATUS:\r\nSystem mode: NR5G PS state: Not attached\r\n'
                   'NR5G TAC: 000001    NR5G Cell ID: 100000001 (4294967297)\r\n'
                   'NR5G band: n78    NR5G Carrier ID: 0\r\n'
                   'NR5G dl bw: 80 MHz    NR5G ul bw: Unknown\r\n'
                   'NR5G Rx chan: 630000\r\n'
                   'NR5G(sub6) Rx0 RSSI (dBm): -80.3  NR5G(sub6) Rx1 RSSI (dBm): -70.1\r\n'
                   'NR5G RSRP (dBm): -98    NR5G RSRQ (dB): -10\r\nNR5G SINR (dB): 0.0')
        for pid in ('119990d3', '119990e3'):
            for pci, want in (('0', '0'), ('1007', '1007'), ('1008', None), ('---', None), ('1,2', None)):
                calls = []
                def query(cmd):
                    calls.append(cmd.lower())
                    return gstatus if 'gstatus' in cmd.lower() else '!NRPCI:  ' + pci + '\r\nOK'
                row = run_profile('usb/' + pid, query, mode='5G')
                self.assertEqual(calls, ['at!gstatus?', 'at!nrpci?'])
                self.assertEqual(row['mode'], '5G SA | n78 (3500 MHz)')
                self.assertEqual(row['pband'], 'n78 (3500 MHz) @80 MHz')
                self.assertEqual(row.get('pci'), want)
                self.assertEqual(row['cid_dec'], '4294967297')
                self.assertEqual(row['tac_d'], '1')
                self.assertFalse(set(row) & {'s1band', 's1rsrp', 'neighbors'})
                self.assertEqual([row[k] for k in ('earfcn','rssi','rsrp','rsrq','sinr')],
                                 ['630000','-70.1','-98','-10','0.0'])
        for fmt in ('78', 'N78'):
            calls = []
            def no_channel(cmd):
                calls.append(cmd)
                return gstatus.replace('n78', fmt).replace('630000', '---').replace('80 MHz', '---')
            row = run_profile('usb/119990d3', no_channel, mode='5G')
            self.assertEqual(len(calls), 1)
            self.assertTrue(row['pband'].startswith('n78 '))
            self.assertFalse(set(row) & {'earfcn', 'pci'})
        row = run_profile('usb/119990d3', lambda cmd: 'System mode: NR5G\nNR5G band: ---\n'
                          'NR5G TAC: FFFF  NR5G Cell ID: FFFFFFFF (4294967295)', mode='5G')
        self.assertFalse(set(row) & {'pband','pci','earfcn','tac_d','cid_dec','s1band'})

    def test_hotspot_requires_an_identified_orbic_module(self):
        key = 'usb/05c6f622'
        other = resolve(key, 'Qualcomm')
        self.assertFalse(set(other) & {'driver', 'metrics', 'bands', 'label'})
        for model in ('RC400L', 'Orbic RC400L'):
            self.assertEqual(resolve(key, model).get('metrics'), 'usb/2cb701a2')
        calls = []
        def query(cmd):
            calls.append(cmd.lower())
            return '+CESQ: 99,99,255,255,21,45'
        self.assertEqual(run_profile(key, query, model='RC400L'), {'rsrp': '-96', 'rsrq': '-9.5'})
        self.assertEqual(calls, ['at+cesq'])

    def test_fm101_and_compal_cesq_scales(self):
        def query(cmd):
            return '+CESQ: 99,99,255,255,21,45,65,57,50' if cmd.lower() == 'at+cesq' else ''
        for code in ('2cb701a2', '2cb701a4', '413c8213', '413c8215'):
            key = 'usb/' + code
            self.assertEqual(run_profile(key, query), {'rsrp': '-96', 'rsrq': '-9.5'})
            self.assertEqual(run_profile(key, lambda _: '+CESQ: 99,99,255,255,35,255'), {})
            self.assertEqual(run_profile(key, lambda _: '+CESQ: 99,99,255,255,0,0'),
                             {'rsrp':'-141', 'rsrq':'-20'})
            self.assertFalse(set(resolve(key)) & {'driver', 'bands', 'prefer', 'mm_only', 'fcc', 'esim'})
        self.assertEqual(run_profile('usb/2cb701a3', self.fail), {})
        self.assertEqual(run_profile('usb/05c690ad', self.fail, model='Generic'), {})
        row = run_profile('usb/05c690ad', query, mode='5G', model='RXM-G1')
        self.assertEqual([row[k] for k in ('rsrp','rsrq','sinr')], ['-100','-11','1.5'])
        row = run_profile('usb/05c690ad', lambda _: '+CESQ: 99,99,255,255,21,45,255,255,255',
                          mode='5G', model='RXM-G1')
        self.assertFalse(set(row) & {'rsrp','rsrq','sinr'})

    def test_le910cx_lte_rfsts(self):
        reply = '#RFSTS: "001 01",1300,-97,-70,-9.5,0001,35,64,19,0,0000001,"","Test, Test",3,3,155\r\nOK'
        for pid in ('34', '35', '36', '37', '38', '3b', '3c'):
            key = 'usb/1bc710' + pid
            calls = []
            row = run_profile(key, lambda cmd: calls.append(cmd.lower()) or reply)
            self.assertEqual(calls, ['at#rfsts'])
            self.assertEqual([row[k] for k in ('earfcn','rsrp','rssi','rsrq','txpower','sinr','pband')],
                             ['1300','-97','-70','-9.5','3.5 dBm','11','B3 (1800 MHz)'])
            self.assertFalse(set(resolve(key)) & {'bands','driver','usb_dial','prefer','mm_only'})
        row = run_profile(key, lambda _: reply.replace(',35,', ',,').replace(',3,3,155', ',3,255,255'))
        self.assertNotIn('txpower', row)
        self.assertNotIn('sinr', row)
        self.assertEqual(row['pband'], 'B3 (1800 MHz)')
        self.assertEqual(run_profile(key, lambda _: reply.replace('-97','255')), {})
        self.assertEqual(run_profile(key, self.fail, mode='3G'), {})

    def test_sierra_umts_channel_and_strongest_primary_rssi(self):
        for key in ('119990c3', '413c81a3', '413c81a4', '11999071', '119990d3'):
            calls = []

            def query(command):
                calls.append(command.lower())
                if command.lower() == 'at!gstatus?':
                    return ('!GSTATUS:\r\nSystem mode:   WCDMA    PS state: Attached\r\n'
                            'WCDMA band: WCDMA 2100\r\nWCDMA channel: 10762\r\n'
                            'RxM RSSI C0: -93     RxD RSSI C0: -79\r\n'
                            'RxM RSSI C1: -50     RxD RSSI C1: ---\r\n')
                return ''

            with self.subTest(key=key):
                row = run_profile('usb/' + key, query, mode='3G')
                self.assertEqual(row['earfcn'], '10762')
                self.assertEqual(row['pband'], 'B1 (2100 MHz)')
                self.assertEqual(row['rssi'], '-79')
                self.assertNotIn('at!lteinfo?', calls)

    def test_sierra_umts_idle_sentinels_are_not_signal_or_channel(self):
        def query(command):
            return ('System mode: WCDMA\nWCDMA band: WCDMA 2100\nWCDMA channel: 0\n'
                    'RxM RSSI C0: --- RxD RSSI C0: -255')

        row = run_profile('usb/119990c3', query, mode='3G')
        self.assertEqual(row.get('mode'), 'WCDMA')
        for field in ('rssi', 'earfcn', 'pband'):
            self.assertFalse(row.get(field))

    def test_sierra_payload_without_final_ok_is_not_polled_twice(self):
        calls = []
        def query(command):
            calls.append(command.lower())
            if command.lower() == 'at!gstatus?':
                return '!GSTATUS:\\nSystem mode: LTE\\nLTE band: B3 LTE bw: 15 MHz'
            return '!LTEINFO:\\nServing:\\n'
        run_profile('usb/119990c3', query, model='EM7565')
        self.assertEqual(calls, ['at!gstatus?', 'at!lteinfo?'])

    def test_shared_1e2d_profiles_keep_the_reported_model(self):
        from profile_catalog import model_alias
        for pid in ('00b3', '00b7', '00b8', '00b9', '00f1', '00f2', '00f3', '00f4'):
            key = 'usb/1e2d' + pid
            self.assertEqual(model_alias('DELL T99W175', key), 'DELL T99W175')
            self.assertEqual(resolve(key, 'DELL T99W175')['metrics'], key)

    def test_zte_0016_requires_an_exact_model(self):
        key = 'usb/19d20016'
        for model in ('', 'ZTE LTE Modem', 'MF286D', 'MF286R', 'MF286A1', 'Other MF286', 'MF289'):
            with self.subTest(model=model):
                self.assertIsNone(handler(key, resolve(key, model, 'MF286A'), True))
                self.assertIsNone(select(key, model, 'MF286A')[0])
                self.assertIsNone(select(key, product=model)[0])
        self.assertIsNone(handler(key, resolve(key, 'MF286D', product='MF286'), True))
        for port in ('busy', 'denied', 'unlocked'):
            self.assertEqual(select(key, 'MF286', port=port), (None, []))

    def test_zte_band_masks_and_legacy_board_selection(self):
        key = 'usb/19d20016'
        script = '\n'.join(shell_functions(BANDS, ('bandstohex',))) + '''
RES=$ROOT/modemband
cat() { echo "$BOARD"; }
sms_tool() { echo "$*"; }
. "$RES/$FILE"
_DEVICE=/dev/ttyUSB7
getinfo
getsupportedbands
setbands "1 3 7"
setbands default
'''
        for model, supported in [('MF286', '1 3 7 8 20 28'), ('MF286A', '1 2 3 5 7 8 20 38'),
                                 ('MF289F', '1 3 7 8 20 28 32 38')]:
            with self.subTest(model=model):
                name = 'ZTE ' + model
                file, calls = select(key, '+CGMM: "' + name + '"')
                self.assertEqual(file, '19d20016' + model)
                self.assertEqual(calls, ['AT+CGMM'])
                self.assertEqual(select(key, product=name), (file, []))
                queries = []
                def query(command):
                    queries.append(command)
                    return '+ZNLOCKBAND: 45,0'
                result = run_profile(key, query, model=name, bands=True)
                self.assertEqual(queries, ['at+znlockband?'])
                self.assertEqual(result['supported'], supported)
                self.assertEqual(result['enabled'].strip(), '1 3 7')
                mask = sum(1 << (int(b) - 1) for b in supported.split())
                for profile, board in ((file, 'zte,mf286d'), ('19d21432', 'zte,' + model.lower())):
                    self.assertEqual(ash(script, FILE=profile, BOARD=board).splitlines(), [
                        name, supported, '-d /dev/ttyUSB7 at at+znlockband=1,0,45,0',
                        f'-d /dev/ttyUSB7 at at+znlockband=1,0,{mask:x},0'])

    def test_every_regional_sibling_uses_its_own_handler(self):
        for line in (CAT / 'catalog.tsv').read_text().splitlines():
            if 'variants=' not in line or line.startswith('#'):
                continue
            key = line.split()[0]
            row = resolve(key)
            models = row['variants'].split(',')
            if row.get('base_variant'):
                models.append(row['base_variant'])
            for model in models:
                short = model.rsplit('-', 1)[0]
                firmware = model.replace('-', '') + 'AA'
                expected = key[4:] + ('' if model == row.get('base_variant') else model)
                for reported, rev, product in ((model, '', 'USB'), (short, firmware, 'USB'),
                                               ('', '', model)):
                    with self.subTest(key=key, model=reported, rev=rev, product=product):
                        policy = resolve(key, reported, rev, product=product)
                        self.assertEqual(handler(key, policy, True), expected)
                        name, calls = select(key, reported, rev, product)
                        self.assertEqual(name, expected)
                        if product == model:
                            self.assertEqual(calls, [])

    def test_regional_profiles_match_on_real_shell_and_linux(self):
        for code, model, rev, expected in (
                ('0512', 'EM12-G', 'EM12GMSFTAA', 'EM12-G'),
                ('0512', 'EM12G', 'EM12GMSFTAA', 'EM12G-MSFT'),
                ('0512', 'EM12G', 'EM12GPAR', 'EM12-G'),
                ('0900', 'RG500U-EB', '', 'RG500U-EB'),
                ('0900', 'RM500U-CNV', '', ''),
                ('0900', 'RM500U', '+CGMR: RM500UCNVAA', ''),
                ('0900', 'RM500U', '+CGMR: RM500UEAA', 'RM500U-EA'),
                ('0900', 'RM500U', '', None),
                ('0900', 'RM500U', 'RM500UXX', None),
                ('030b', 'Quectel EG120K-EA', '', 'EG120K-EA'),
                ('0800', 'RG500Q', '', 'RG500Q-EA'),
                ('0800', 'RG500Q', 'RG500QXX', None),
                ('0800', 'RM500Q', '', None),
                ('0800', 'RM500Q', 'Revision: RM500QGLAB', 'RM500Q-GL'),
                ('0800', 'RM500Q', 'Revision: OTHER', None),
                ('0306', 'EP06', '', None),
                ('0306', 'EP06', 'EP06ELAR', 'EP06-E'),
                ('0306', 'EP06-A', '', 'EP06-A'),
                ('0512', 'EM160R-GL', '', 'EM160R-GL'),
                ('0800', '../../another/invalid', '', None)):
            key = 'usb/2c7c' + code
            with self.subTest(model=model, rev=rev):
                want = key[4:] + expected if expected is not None else None
                row = resolve(key, model, rev, proto='qmi', owner='direct', product='USB')
                self.assertEqual(handler(key, row, True), want)
                result, calls = select(key, model, rev)
                self.assertEqual(result, want)
                self.assertTrue(calls in (['AT+CGMM'], ['AT+CGMM', 'AT+CGMR']), calls)

    def test_no_probing_blocked_ports_or_guessing_on_failure(self):
        self.assertEqual(select('usb/2c7c0512', 'EM12G', 'EM12GMSFTAA', product='EM12G'),
                         ('2c7c0512EM12G-MSFT', ['AT+CGMM', 'AT+CGMR']))
        self.assertEqual(select('usb/2c7c0512', product='EM12-G'), ('2c7c0512EM12-G', []))
        self.assertEqual(select('usb/2c7c0512', product='EM12G', port='busy'), (None, []))
        for state in ('busy', 'denied', 'unlocked'):
            self.assertEqual(select('usb/2c7c0900', 'RG500U-EB', port=state), (None, []))
        self.assertEqual(select('usb/2c7c0900', product='RG500U-EB'), ('2c7c0900RG500U-EB', []))
        self.assertEqual(select('usb/2c7c0900', ''), (None, ['AT+CGMM']))
        self.assertEqual(select('usb/2c7c030b', '+CME ERROR: 3'), (None, ['AT+CGMM']))

    def test_one_new_row_reuses_parsers_without_usb_side_effects(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            stage_profiles(directory)
            with (directory / 'modem/catalog.tsv').open('a') as catalog:
                catalog.write('usb/00000000\t-\tmetrics=usb/03f09d1d bands=19d20581\n')
                catalog.write('usb/00000000\tfirmware=TEST,owner=mm,proto=mbim\tslots=qmi\n')
            key = 'usb/00000000'
            policy = resolve(key, 'test', 'TEST123', proto='mbim', owner='mm', directory=directory)
            self.assertEqual(policy['slots'], 'qmi')
            self.assertNotIn('slots', resolve(key, 'test', 'TEST123', proto='qmi', owner='mm', directory=directory))
            self.assertEqual(handler(key, policy, False, directory), 'usb/03f09d1d')
            self.assertEqual(select(key, directory=directory), ('19d20581', []))
            self.assertEqual(ash('''profile_metrics usb/00000000 test TEST123 mbim mm
echo "$_metrics_handler:$PROFILE_TS_SENSORS:$(profile_get usb/00000000 PROFILE_USB_AT_IFACE)"''',
                                 directory), 'usb/03f09d1d::')
            self.assertNotIn('PROFILE_USB_AT_IFACE', policy)
            self.assertEqual(ash('profile_resolve usb/00000000 test TEST123 mbim mm "" "" slots',
                                 directory), 'qmi')

    def test_hilink_json_publishes_the_same_debug_capability_as_settings(self):
        identity, = shell_functions((RES / 'hilink.sh').read_text(), ('_web_identity',))
        for code, expected in (('19d2:0558', 'enable'), ('19d2:1557', 'enable'), ('12d1:0000', 'enable'),
                               ('19d2:0536', 'ready'), ('19d2:0581', 'ready'), ('0000:0000', '')):
            body = identity + """
_vidpid_for() { echo "$CODE"; }
echo "{"
_web_identity test
echo '"done":true}'
"""
            self.assertEqual(json.loads(ash(body, CODE=code))['web_debug'], expected)
            self.assertEqual(ash('profile_get "$CODE" web_debug', CODE=code), expected)

    def test_managed_transport_is_bound_to_the_selected_bus(self):
        with TemporaryDirectory() as work:
            for name, driver in (('1-1', 'cdc_mbim'), ('1-2', 'qmi_wwan')):
                iface = Path(work) / (name + ':1.0')
                (iface / 'usbmisc/cdc-wdm0').mkdir(parents=True)
                (iface / 'driver').symlink_to('/drivers/' + driver)
            linker = (CAT / 'catalog.sh').read_text().replace('/sys/bus/usb/devices', work)
            for path, proto, expected in (('1-1', 'modemmanager', 'mbim:mm'),
                                          ('1-2', 'modemmanager', 'qmi:mm'),
                                          ('1-3', 'modemmanager', ':mm'),
                                          ('1-1', 'mbimp', 'mbim:mm'),
                                          ('1-2', 'qmiraw', 'qmiraw:direct')):
                output = ash(linker + '\nprofile_link "$BUS" "$PROTO"; echo "$PROFILE_PROTO:$PROFILE_OWNER"',
                             BUS=path, PROTO=proto)
                self.assertEqual(output, expected)

    def test_missing_registry_rejects_multiple_band_devices(self):
        with TemporaryDirectory() as work:
            functions = FUNCTIONS.replace('/sys/bus/usb/devices', work)
            body = functions + """
RES=$ROOT/modemband
if _band_single_usb; then echo "$_AMP"; fi
"""
            for bus in ('1-1', '1-2'):
                node = Path(work) / bus
                node.mkdir()
                (node / 'idVendor').write_text('2c7c\n')
                (node / 'idProduct').write_text('0800\n')
                self.assertEqual(ash(body), bus if bus == '1-1' else '')

    def test_exclusion_follows_owner_and_keeps_user_choice(self):
        names = ('_is_kernel_proto', '_proto_for_path', '_mm_excluded')
        source = list(shell_functions((RES / 'lib.sh').read_text(), ('_proto_cls', 'proto_in')))
        source.extend(shell_functions((RES / 'mm-inhibit.sh').read_text(), names))
        source.append("""
CFG=5gmodem
uci() {
    case "$3" in
        *.mm_exclude) echo "$OVERRIDE" ;;
        *.iface_proto) echo "$PROTO" ;;
        *) return 1 ;;
    esac
}
if _mm_excluded 1-1; then echo excluded; else echo managed; fi
""")
        for proto in ('qmi', 'qmiraw', 'mbim', 'fibocom', 'atc', 'xmm', 'mbimp', 'modemmanager'):
            for override in ('', '0', '1'):
                excluded = (override == '1' if override else proto not in ('mbimp', 'modemmanager'))
                self.assertEqual(ash(chr(10).join(source), PROTO=proto, OVERRIDE=override),
                                 'excluded' if excluded else 'managed')

    def test_exact_device_sets_for_usb_and_modemmanager_setup(self):
        dell = {'413c:81d7', '413c:81e0', '413c:81e4', '413c:81e6', '413c:81d8'}
        self.assertEqual(set(ash('profile_usb_ids fcc=foxconn').split()), dell | {'0489:e0b4', '0489:e0b5'})
        self.assertEqual(set(ash('profile_usb_ids usbmode_fix=1').split()), dell | {'03f0:9d1d'})
        self.assertEqual(set(ash('profile_usb_ids fibocom=unisoc').split()),
                         {'2cb7:0a04', '2cb7:0a05', '2cb7:0a06', '2cb7:0a07'})
        self.assertEqual(ash('profile_usb_ids mm_only=1'), '')
        self.assertEqual(ash('profile_get 8087:095a fibocom'), 'xmm')
        self.assertEqual(ash('profile_get 2cb7:000b fibocom'), 'xmm')
        self.assertEqual(ash('profile_get 2cd2:0001 fibocom'), 'r11e')
        self.assertEqual(ash('profile_get 2cb7:0007 fibocom'), '')

    def test_luci_gets_the_same_family_as_the_dialer(self):
        source = (RES / 'modemswitch.sh').read_text()
        block = source[source.index('\nuiprofile)'):source.index('\nwdmdrv)')]
        for code, result in (('2cb7:0a04', 'fibocom=unisoc'), ('19d2:0536', 'web_debug=ready'),
                             ('12d1:0000', 'web_debug=enable'), ('0000:0000', '')):
            script = 'set -- uiprofile "$CODE"; case "$1" in' + block + 'esac'
            self.assertEqual(ash(script, CODE=code), result)

    def test_scoped_family_override_and_owner(self):
        for family in ('foxconn', 'compal'):
            fields = resolve('usb/1e2d00b7', 'generic', proto='qmi', owner='direct', family=family)
            shell = ash('profile_resolve usb/1e2d00b7 generic "" qmi direct "" "$FAMILY"', FAMILY=family)
            self.assertEqual(dict(x.split('=', 1) for x in shell.splitlines()), fields)
            self.assertEqual(fields['gps'], 'compal' if family == 'compal' else 'foxconn')
