"""Offline cross-platform contracts. No system devices or accounts are used."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from openstick import Expired
from profile_bands import band_call, selection, shared_view
from profile_catalog import band_file, capabilities, key_for, model_alias, profile_key, reported_model, stage_profiles
from profile_probes import lcd_measurements, merge_radio, radio_snapshot
from profile_runtime import _prepare, readable, run_profile
from radio_common import RES
from web import Website
from web_access import Access


class SharedProfiles(unittest.TestCase):
    def test_fibocom_shared_usb_and_pcie(self):
        def read(cmd):
            return {'AT+GTSENRDTEMP=1': '+GTSENRDTEMP: 1,38000',
                    'AT+GTACT?': '+GTACT: 17,3,6,101,103,5078',
                    'AT+CGMM?': 'FM350-GL'}.get(cmd, '')
        for key in ('usb/0e8d7127', 'usb/0e8d7126', 'pci/14c34d75'):
            with self.subTest(key=key):
                row = run_profile(key, read, model='FM350-GL')
                self.assertEqual(row['mtemp'], '38.0 &deg;C')
                bands = run_profile(key, read, model='FM350-GL', bands=True)
                self.assertEqual(bands['enabled'].split(), ['1','3'])
                self.assertEqual(bands['enabled5gnsa'].split(), ['78'])
        self.assertFalse(readable('AT+GTSENRDTEMP=1;+CFUN=0'))
        self.assertFalse(readable('AT+GTACT=1'))

    def test_owner_preserves_profile_metrics_and_rejects_stale_links(self):
        def network():
            return dict(id='mm:test', name='Example', state='connected', mode='4G',
                        connection={'interface': 'test0', 'bearer': 'test'},
                        metrics={'values': {}}, serving_cell={'id': 42})
        owner = network()
        owner.update(profile_bands={'enabled': '3'}, band='B3', temp=0, signal=70,
                     luci={'s1band': 'B7', 'antports': '2', 'imei': '000000000000000'},
                     details={'identity': {'imsi': '000000000000000'}}, inbox=[{'text': 'test'}])
        owner['metrics']['values']['rsrp'] = -95
        snap = radio_snapshot(owner, 20)
        self.assertNotIn('inbox', snap)
        self.assertNotIn('000000000000000', str(snap))
        target = network()
        self.assertTrue(merge_radio(target, snap))
        self.assertEqual(target['luci'], {'s1band': 'B7', 'antports': '2'})
        self.assertEqual(target['profile_bands'], owner['profile_bands'])
        self.assertEqual(target['connection']['seconds'], 20)
        self.assertEqual(target['metrics']['values']['rsrp'], -95)
        self.assertEqual(target['temp'], 0)
        self.assertFalse(merge_radio(dict(network(), id='mm:other'), snap))
        for change in (dict(mode='3G'), dict(state='registered'), dict(serving_cell={'id': 43}),
                       dict(connection={'interface': 'test0', 'bearer': 'other'})):
            target = dict(network(), **change)
            self.assertTrue(merge_radio(target, snap))
            self.assertNotIn('luci', target)
        self.assertEqual(radio_snapshot(None, None), {})

    def test_alias_uses_openwrt_rules_without_changing_raw_model(self):
        self.assertEqual(model_alias('HP lt4120 Snapdragon X5 LTE'), 'HP lt4120')
        self.assertEqual(model_alias('Generic', 'usb/03f09d1d'), 'HP lt4120')
        self.assertEqual(model_alias('Generic', '03f0:0857'), 'HP lt4220')
        self.assertEqual(model_alias('SIMCOM_Example OK'), 'SIMCom Example')
        self.assertEqual(model_alias('Example $(echo X)'), 'Example $(echo X)')
        self.assertEqual(model_alias('Example Snapdragon 5G'), 'Example Snapdragon 5G')
        self.assertEqual(reported_model(dict(name='Example', details=dict(reported_model='Example-X'))),
                         'Example-X')

    def test_only_placeholder_soc_model_uses_board_name(self):
        with patch.object(Path, 'read_text', return_value='Example board\0'):
            self.assertEqual(model_alias('0', 'soc/05c68916'), 'Example board')
            self.assertEqual(model_alias('Real model', 'soc/05c68916'), 'Real model')
            self.assertEqual(model_alias('0', 'usb/00000000'), '0')

    @patch('profile_probes._snapshot')
    def test_older_lcd_name_keeps_temperature_and_cells(self, snapshot):
        raw = 'HP lt4120 Snapdragon X5 LTE'
        snapshot.side_effect = [
            dict(modem=dict(name=raw, state='connected', operator='Test'),
                 link=dict(interface='test0'), serving_cell=dict(pci=123), neighbors=[dict(pci=0)]),
            dict(model=raw, oper='Test', band='B3', temp=27)]
        modem = dict(name=model_alias(raw), details=dict(reported_model=raw), state='connected',
                     connection=dict(interface='test0'), metrics=dict(values={}))
        self.assertTrue(lcd_measurements(modem))
        self.assertEqual(modem['name'], 'HP lt4120')
        self.assertEqual((modem['temp'], modem['band'], modem['neighbors'][0]['pci']), (27, 'B3', 0))

    def test_new_openwrt_profile_and_alias_without_linux_registration(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage_profiles(root)
            for name in ('lib.sh', 'android-probe.sh', 'android-cells.dex', 'android-metrics.awk', 'gps.sh'):
                self.assertEqual((root / name).read_bytes(), (RES / name).read_bytes())
            for name in ('modem', 'modemband'):
                files = lambda base: {p.relative_to(base) for p in (base / name).rglob('*') if p.is_file()}
                self.assertEqual(files(root), files(RES))
            key = 'usb/00000000'
            (root / 'modem' / key).write_text('. "$RES/modem/usb/test_alias"\n')
            (root / 'modem/usb/test_alias').write_text("""
O=$(sms_tool -d "$DEVICE" at 'AT+CSQ')
RSSI=$(echo "$O" | cut -d, -f1)
EARFCN=1300
PBAND=$(band4g "$(earfcn2band "$EARFCN")")
sms_tool -d "$DEVICE" at 'AT+CFUN=0'
""")
            (root / 'modemband/00000000').write_text("""
getsupportedbands() { echo "1 3 8"; }
getbands() { at_query "$_DEVICE" 'AT+BANDS?'; }
""")
            commands = []
            def read(command):
                commands.append(command)
                return {'AT+CSQ': '-82,0', 'AT+BANDS?': '1 8'}[command]
            self.addCleanup(_prepare.cache_clear)
            data = run_profile(key, read, resources=root)
            self.assertEqual(data['rssi'], '-82')
            self.assertTrue(data['pband'].startswith('B3'))
            bands = shared_view(run_profile(key, read, bands=True, resources=root))
            self.assertEqual([o['band'] for o in bands['supported']], [1, 3, 8])
            self.assertEqual(bands['enabled'], [1, 8])
            self.assertEqual(commands, ['AT+CSQ', 'AT+BANDS?'])

    def test_real_hp_profile_and_same_pci_on_two_channels(self):
        data = run_profile('usb/03f09d1d', lambda cmd:
                           '$QCRSRP: 12,1300,-87,12,3150,-92\r\n$QCRSRQ: 12,1300,-9,12,3150,-11\r\n$QCSQ: -74,10')
        self.assertEqual(data['earfcn'], '1300')
        self.assertEqual(data['rssi'], '-74')
        self.assertEqual([c['earfcn'] for c in data['neighbors']], ['1300', '3150'])
        self.assertEqual(capabilities('usb/03f09d1d')['PROFILE_TS_SENSORS'], 'pa,pa_1')

    def test_rg500_vendor_mask_same_as_in_luci(self):
        def read(cmd):
            if 'ue_capability_band' in cmd:
                return '+QNWPREFCFG: "gw_band",1:5'
            if 'gw_band' in cmd:
                return '+QNWPREFCFG: "gw_band",' + current
            return 'OK'
        for current in ('1:8', '1', '3:8:19'):
            with self.subTest(current=current):
                data = shared_view(run_profile('usb/2c7c0800', read, model='Quectel RG500Q-EA', bands=True))
                self.assertEqual(data['supported3g'], [{'band': b} for b in (1, 2, 3, 4, 5, 6, 8, 19)])
                self.assertEqual(data['enabled3g'], [int(b) for b in current.split(':')])

    def test_device_keys_are_not_paths(self):
        self.assertIsNone(key_for({'details': {'profile': '../../invalid'}}))
        self.assertEqual(run_profile('usb/../lib.sh', self.fail), {})
        self.assertIsNone(band_file('usb/2c7c0800', 'unknown'))
        self.assertEqual(band_file('usb/2c7c0800', 'RG500Q-EA'), '2c7c0800RG500Q-EA')
        with TemporaryDirectory() as tmp:
            bus = Path(tmp) / 'usb'
            bus.mkdir()
            dev = Path(tmp) / 'test'
            dev.mkdir()
            (dev / 'subsystem').symlink_to(bus)
            (dev / 'idVendor').write_text('03f0\n')
            (dev / 'idProduct').write_text('9d1d\n')
            self.assertEqual(profile_key(dev / 'usb-port'), 'usb/03f09d1d')

    def test_disallow_writes_during_metrics(self):
        for command in ('AT+CFUN=0', 'AT+QPOWD', 'AT+CSQ;+CFUN=1', 'AT+RESET', 'AT+CSQ\nAT'):
            self.assertFalse(readable(command))
        self.assertTrue(readable('AT+QENG="servingcell"'))

    def test_mm_selection_keeps_other_groups(self):
        radio = dict(available=['egsm', 'eutran-3', 'eutran-7', 'utran-1', 'utran-8', 'ngran-78'],
                     selected=['egsm', 'eutran-3', 'utran-8', 'ngran-78'])
        self.assertEqual(selection(radio, ['3g=1']), ['egsm', 'eutran-3', 'ngran-78', 'utran-1'])
        for changes in (['3g=7'], ['3g='], ['lte=1'], ['lte=3', 'lte=7'], ['other=1']):
            with self.assertRaises(ValueError):
                selection(radio, changes)

    @patch('profile_bands.mmcli')
    def test_readback_required(self, mmcli):
        mmcli.return_value = ('modem.generic.supported-bands.value[1] : eutran-3\n'
                              'modem.generic.supported-bands.value[2] : eutran-8\n'
                              'modem.generic.current-bands.value[1] : eutran-3')
        with self.assertRaisesRegex(ValueError, 'confirm'):
            band_call({'id': 'mm:/test'}, 'setall', ['lte=8'])

    @patch('profile_probes._snapshot')
    def test_lcd_does_not_transfer_metrics_to_other_links(self, snapshot):
        snapshot.return_value = dict(modem=dict(name='Example', state='connected'),
                                     link=dict(interface='test0'), serving_cell=dict(pci=123))
        modem = dict(name='Example', state='connected', connection=dict(interface='test1'))
        self.assertTrue(lcd_measurements(modem))
        self.assertNotIn('serving_cell', modem)


class ApplicationAccess(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        desktop = SimpleNamespace(features=SimpleNamespace(directory=self.directory), adapter=object())
        with patch('web.russian_catalog', return_value={}):
            self.site = Website(self.directory, '127.0.0.1', desktop=desktop)

    def test_initial_password_optional_and_changed_without_device(self):
        self.assertEqual(self.site.options(), dict(mode='setup', peer=False, lan=False))
        self.assertNotIn(b'OpenStick', self.site.page(''))
        with self.assertRaises(Expired):
            self.site.login({})
        token = self.site.login(dict(setup=True, password=''))
        self.assertEqual(self.site.options()['mode'], 'open')
        second = self.site.login({})
        session = self.site.session(token)
        self.site.change_password(session, dict(old='', password='test-only'))
        self.assertEqual(self.site.options()['mode'], 'password')
        with self.assertRaises(Expired):
            self.site.session(second)
        with self.assertRaises(Expired):
            self.site.login(dict(password='incorrect'))
        with self.assertRaises(Expired):
            self.site.login(dict(setup=True, password=''))
        self.assertTrue(self.site.login(dict(password='test-only')))
        self.assertTrue(Access(self.directory / 'access').verify('test-only'))
        self.assertEqual((self.directory / 'access').stat().st_mode & 0o777, 0o600)
        self.assertNotIn(b'test-only', (self.directory / 'access').read_bytes())

    def test_corrupt_access_record_is_not_first_run(self):
        (self.directory / 'access').write_bytes(b'')
        self.assertEqual(self.site.options()['mode'], 'password')
        with self.assertRaises(Expired):
            self.site.login(dict(setup=True, password=''))


class GenericModemTests(unittest.TestCase):
    def test_primary_port_determines_control_not_usb_id(self):
        from profile_catalog import control_type
        ports = [("ttyUSB1", 3), ("cdc-wdm0", 7), ("cdc-wdm1", 6), ("mobile", 2)]
        for name, result in [("ttyUSB1", "at"), ("cdc-wdm0", "mbim"), ("cdc-wdm1", "qmi")]:
            self.assertEqual(control_type({"Ports": ports, "PrimaryPort": name}), result)
        self.assertEqual(control_type({"Ports": [("mobile", 2)]}), "modemmanager")

    def test_no_at_port_uses_physical_cell_and_separate_secondary(self):
        from profile_probes import apply_cells
        item = {"mode": "4G", "metrics": {"rat": "lte", "values": {"rsrp": -80}}}
        pcc = {"cell-type": 5, "earfcn": 1700, "physical-ci": "0", "serving": True,
               "rsrp": -90, "rsrq": -11, "tac": "A", "ci": "D"}
        scc = dict(pcc, earfcn=3200, **{"serving-cell-type": 2})
        neighbor = dict(pcc, earfcn=500, serving=False)
        apply_cells(item, [pcc, scc, neighbor, neighbor, dict(neighbor, **{"physical-ci": "FFFF"})])
        self.assertEqual(item["band"], "B3")
        self.assertEqual(item["luci"]["s1band"], "B7")
        self.assertEqual(item["serving_cell"], {"tac": 10, "id": 13, "pci": 0, "earfcn": 1700})
        self.assertEqual(item["metrics"]["values"], {"rsrp": -80, "rsrq": -11})
        self.assertEqual([x["band"] for x in item["neighbors"]], ["B1"])

    def test_temporary_mm_timeout_does_not_disable_measurements(self):
        from profile_probes import _vendor_read
        from gi.repository import GLib, Gio
        from unittest.mock import Mock
        manager = Mock()
        item = {"id": "mm:/synthetic"}
        manager.call.side_effect = GLib.Error("timeout")
        self.assertEqual(_vendor_read(manager, item, "usb/00000000", False), ({}, None))
        manager.call.side_effect = Gio.DBusError.new_for_dbus_error(
            "org.freedesktop.ModemManager1.Error.Core.Unauthorized", "denied")
        self.assertIsNone(_vendor_read(manager, item, "usb/00000000", False))
