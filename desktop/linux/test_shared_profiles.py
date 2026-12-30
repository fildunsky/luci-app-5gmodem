"""Offline cross-platform contracts. No system devices or accounts are used."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from openstick import Expired
from profile_bands import band_call, selection, shared_view
from profile_catalog import band_file, capabilities, key_for, model_alias, profile_key, reported_model, stage_profiles
from profile_probes import apply_profile, lcd_measurements, merge_radio, radio_snapshot
from profile_runtime import _prepare, readable, run_profile
from radio_common import RES
from telemetry import Telemetry
from web import Website
from web_access import Access


class SharedProfiles(unittest.TestCase):
    def test_shared_foxconn_compositions(self):
        from profile_catalog import resolve
        for key in ('usb/05c69025', 'usb/05c690d5'):
            self.assertEqual(resolve(key, 'RXM-G1')['gps'], 'compal')
            self.assertNotEqual(resolve(key, 'T99W368X').get('generic_label'), 'T99W368')
            self.assertEqual(resolve(key, 'Qualcomm T99W368')['generic_label'], 'T99W368')
            for model in ('T99W368', 'T99W175'):
                spec = resolve(key, model, product='VOS_5G')
                self.assertEqual(spec['metrics'], key)
                self.assertEqual(spec['generic_label'], model)
                replies = {'AT+CGMM': model,
                           'AT+VZWRSRP?': '+VZWRSRP: 23,525,-820,15,1275,-980',
                           'AT+VZWRSRQ?': '+VZWRSRQ: 15,1275,-90,23,525,-130'}
                data = run_profile(key, lambda c: replies.get(c.upper()), model=model)
                self.assertEqual([(n['pci'], n['rsrq']) for n in data['neighbors']],
                                 [('23', '-13'), ('15', '-9')])

    def test_compal_lte_reads_the_fifth_qcsq_field_only_on_the_right_model(self):
        replies = {'AT+CESQ': '+CESQ: 99,99,255,255,20,45',
                   'AT+BINFO': '<LTE PCC INFO>\ntx_pwr: 19.5 dBm,pa_gain_state 0',
                   'AT$QCSQ': '$QCSQ: -125,-2,0,0, -72\r\nOK'}
        def read(cmd):
            return replies.get(cmd.upper())

        # A previously confirmed product/revision must survive an unavailable
        # second CGMM query (e.g. while using a managed AT transport).
        for key in ('05c690d5', '05c690d6', '05c69025', '1e2d00b7', '05c69058',
                    '04b79058', '05c69091', '05c6901f', '05c690ad'):
            with self.subTest(key=key):
                identity = dict(product='VOS_5G') if key != '05c69025' else dict(revision='SG500M2-X.1')
                data = run_profile('usb/' + key, read, **identity)
                self.assertEqual((data.get('rssi'), data.get('txpower')), ('-72', '19.5 dBm'))
                modem = {'metrics': {'values': {}}}
                apply_profile(modem, data)
                self.assertEqual(modem['metrics']['values']['csq'], 20)
                modem['metrics']['values']['csq'] = 17
                apply_profile(modem, data)
                self.assertEqual(modem['metrics']['values']['csq'], 17)
        replies['AT+BINFO'] = '<LTE PCC INFO>\nTX POWER INFO:<INVALID>\nLTE RRC STATE:IDLE_CAMPED_NORMAL'
        for value in ('-125,-2,0,0', '-125,-2,0,0,0', '-125,-2,0,0,-256', '1,2,3,4,-78x'):
            replies['AT$QCSQ'] = '$QCSQ: ' + value
            data = run_profile('usb/05c690d5', read, model='RXM-G1')
            self.assertNotIn('rssi', data)
            self.assertNotIn('txpower', data)
            self.assertEqual(data['tx_idle'], '1')
        for model, mode in (('Foxconn T99W175', '4G'), ('RXM-G1', '3G')):
            trace = {}
            replies['AT+CGMM'] = model
            run_profile('usb/05c690d5', read, model=model, mode=mode, trace=trace)
            self.assertNotIn('AT$QCSQ', trace['commands'])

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
        self.assertEqual(self.site.options(), dict(mode='open', peer=False, lan=False))
        self.assertNotIn(b'OpenStick', self.site.page(''))
        token = self.site.login({})
        self.assertFalse((self.directory / 'access').exists())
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
        current = self.site.login(dict(password='test-only'))
        self.assertTrue(current)
        self.assertTrue(Access(self.directory / 'access').verify('test-only'))
        self.assertEqual((self.directory / 'access').stat().st_mode & 0o777, 0o600)
        self.assertNotIn(b'test-only', (self.directory / 'access').read_bytes())
        self.site.change_password(self.site.session(current), dict(old='test-only', password=''))
        self.assertEqual(self.site.options()['mode'], 'open')
        self.assertTrue(self.site.login({}))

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


class FibocomRadio(unittest.TestCase):
    # Synthetic GTCCINFO and GTCAINFO samples. The same shell profile runs on OpenWrt.
    LTE = '1,4,001,01,00,00,250,11,101,100,14,255,51,20'
    NR = '1,9,001,01,00,00,635000,33,5078,500,67,255,77,65'
    PCC = 'PCC:101,11,250,100,2,1,1,1,-90'
    SCC = 'SCC1:2,0,103,22,1500,100,255,2,1,3,1,-89'
    NR_PCC = 'PCC: 5078,33,635000,500,4,1,4,1,-88'
    CESQ = '+CESQ: 99,99,255,255,20,51,67,74,63'

    def sample(self, *rows, mode='4G', key='usb/0e8d7127'):
        response = '\r\n'.join(rows)
        return run_profile(key, lambda cmd: response if 'GTCAINFO' in cmd else '', mode=mode, model='FM350-GL')

    def test_endc_even_with_lte_registration(self):
        for key in ('usb/0e8d7127', 'usb/0e8d7126', 'pci/14c34d75'):
            with self.subTest(key=key):
                row = self.sample(self.NR, self.LTE, self.PCC, self.SCC, self.NR_PCC, self.CESQ, key=key)
                self.assertTrue(row['mode'].startswith('5G NSA | B1'))
                self.assertEqual((row['rsrp'], row['pci'], row['s1rsrp']), ('-90', '11', '-89'))
                self.assertEqual(row['s2band'], 'n78 (3500 MHz) @100 MHz')
                self.assertEqual([row['s2'+f] for f in ('state','pci','earfcn','rsrp','rsrq','sinr','mimo','mod')],
                                 ['activated','33','635000','-80','-11.0','10.0','4','256QAM'])
                self.assertNotIn('s2rssi', row)

    def test_profile_and_telemetry_agree_without_changing_the_link_state(self):
        row = self.sample(self.LTE, self.NR, self.PCC, self.SCC, self.NR_PCC)
        modem = {'mode': '4G', 'luci': row}
        telemetry = Telemetry('unused')
        data = telemetry.sample(modem)
        self.assertEqual((data['mode'], data['ca']), ('5G NSA', 'B1+B3+n78'))
        self.assertEqual(modem['mode'], '4G')
        row['s2state'] = 'deactivated'
        self.assertEqual(telemetry.sample(modem)['mode'], '4G')

    def test_fallbacks_and_unequal_cells(self):
        row = self.sample(self.LTE, self.PCC, self.NR_PCC, self.CESQ)
        self.assertEqual((row['s1rsrp'], row['s1rsrq'], row['s1sinr']), ('-83','-10.0','8.0'))
        for nr in (self.NR.replace('635000','635001'), self.NR.replace(',33,',',34,'),
                   self.NR.replace('5078','5077')):
            row = self.sample(self.LTE, nr, self.PCC, self.NR_PCC, self.CESQ)
            self.assertEqual(row['s1rsrp'], '-88')
            self.assertNotIn('s1rsrq', row)
            self.assertNotIn('s1sinr', row)

    def test_claim_neighbor_and_deactivated_carrier_do_not_imply_nsa(self):
        row = self.sample(self.LTE, '2,9,001,01,00,00,635000,33,67,255,77,65', self.PCC,
                          'SCC1:1,0,5078,33,635000,500,255,4,1,3,1,-88', mode='5G | 4G')
        self.assertTrue(row['mode'].startswith('LTE | B1'))
        self.assertNotIn('s1band', row)
        self.assertTrue(self.sample(self.LTE, self.PCC, self.SCC)['mode'].startswith('LTE-A |'))

    def test_missing_and_standalone(self):
        unknown = self.NR.replace('67,255,77,65','255,255,255,255')
        sa = self.sample(unknown, self.NR_PCC.replace('-88','255'), '+CESQ:99,99,255,255,20,51')
        self.assertTrue(sa['mode'].startswith('5G SA | n78'))
        self.assertFalse({'rsrp','rsrq','sinr','s1band'} & sa.keys())
        sa = self.sample(self.NR, self.NR_PCC)
        self.assertEqual((sa['rsrp'], sa['rsrq'], sa['sinr']), ('-80','-11.0','10.0'))
        row = self.sample(self.LTE, self.NR, self.PCC, 'SCC2:2,0,5078,33,635000,500,255,4,1,3,1,-88')
        self.assertEqual(row['s1band'], 'n78 (3500 MHz) @100 MHz')
        self.assertEqual(row['s1mod'], '64QAM')
        self.assertNotIn('s2band', row)
