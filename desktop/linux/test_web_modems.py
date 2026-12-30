from ctypes import memmove, sizeof, string_at
from ipaddress import IPv4Interface
import json
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory
import unittest
from threading import Event
from time import sleep
from unittest.mock import patch

from luci_adapter import LuCIAdapter, metrics
from telemetry import Telemetry
import web_modems
import usb_at
from web_modems import USBPanel, WebModem, panels

# Exercise the packaged shell parsers, substituting only USB and the HTTP transport.
HTTP = r"""
curl() {
    case "$*" in
        */api/webserver/SesTokInfo*) echo '<SesInfo>fake</SesInfo><TokInfo>fake</TokInfo>' ;;
        */api/device/information*) echo '<DeviceName>E0000</DeviceName><SoftwareVersion>1</SoftwareVersion>' ;;
        */api/device/signal*) echo '<rsrp>-85dBm</rsrp><rssi>-61dBm</rssi><pci>23</pci><cell_id>65792</cell_id><earfcn>DL:1650 UL:19650</earfcn><band>3</band><cqi0>8</cqi0><tac>123</tac><txpower>PPusch:6dBm</txpower>' ;;
        */api/monitoring/status*) echo '<ConnectionStatus>901</ConnectionStatus><CurrentNetworkType>19</CurrentNetworkType><WanIPAddress>192.0.2.2</WanIPAddress>' ;;
        */api/monitoring/traffic-statistics*) echo '<CurrentConnectTime>100</CurrentConnectTime><CurrentDownload>2048</CurrentDownload><CurrentUpload>1000</CurrentUpload>' ;;
        */api/net/current-plmn*) echo '<Numeric>00101</Numeric><FullName>Example</FullName>' ;;
        */api/net/net-mode-list*) echo '<LTEBandList><Value>5</Value></LTEBandList>' ;;
        */api/net/net-mode*)
            [ -s mask ] || echo 5 > mask
            case "$*" in
                *NetworkMode*) printf %s "$*" | xval NetworkBand > other
                  printf %s "$*" | xval LTEBand > mask
                  echo '<response>OK</response>' ;;
                *) echo "<NetworkMode>03</NetworkMode><NetworkBand>400000</NetworkBand><LTEBand>$(cat mask)</LTEBand>" ;;
            esac ;;
        */api/device/control*) echo '<response>OK</response>' ;;
        */api/user/state-login*) echo '<password_type>4</password_type>' ;;
        */api/user/login*) touch login_called; echo '<response>OK</response>' ;;
        */api/sms/sms-count*) echo "<LocalInbox>$(cat count 2>/dev/null || echo 1)</LocalInbox><LocalMax>500</LocalMax><SimMax>15</SimMax>" ;;
        */api/sms/sms-list*)
            case "$*" in
                *'<BoxType>2'*) echo '<response></response>' ;;
                *) echo '<response><Message><Index>8</Index><Phone>0000000000</Phone><Date>2026-01-01</Date><Content>Example</Content></Message></response>' ;;
            esac ;;
        */api/sms/delete-sms*) touch deleted; echo '<response>OK</response>' ;;
        */status)
            [ -s yota_status ] && cat yota_status || return 1 ;;
        *modem_main_state*) echo '{"modem_main_state":"modem_init_complete","network_type":"LTE","lte_rsrp":"-95","rmcc":"001","rmnc":"01","network_provider":"Example"}' ;;
        *cmd=net_select*) if [ -f zte_auto ]; then echo '{"net_select":"WCDMA_AND_LTE"}'
                          else echo '{"net_select":"Only_LTE"}'; fi ;;
        *BearerPreference=WCDMA_AND_LTE*) touch zte_auto; echo '{"result":"success"}' ;;
        *) return 1 ;;
    esac
}
"""


class USBTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        driver = self.root / 'profile.sh'
        content = web_modems.DRIVER.read_text()
        driver.write_text(content.replace('operation="$1"', HTTP+'\noperation="$1"'))
        replace = patch('web_modems.DRIVER',driver)
        replace.start()
        self.addCleanup(replace.stop)

    def device(self, vidpid='12d1:14dc'):
        panel = USBPanel('1-1','1',vidpid,'usb0','192.0.2.1')
        mock = patch('web_modems.panels',return_value=[panel])
        mock.start()
        self.addCleanup(mock.stop)
        device = WebModem(panel)
        self.addCleanup(device.close)
        return device

    def test_netgear_aircard_and_nighthawk_registration(self):
        for aircard in (True, False):
            with self.subTest(aircard=aircard):
                body = ('System mode: LTE    PS state: Not attached\nEMM state: Deregistered\n'
                        'LTE band (cell 1): B3\nLTE bw (cell 1): 20 MHz\n'
                        'LTE Rx chan (cell 1): 1300\nRSRP (cell 1) (dBm): -80.3\n'
                        'RSSNR (cell 1) (dB): 0\nPhy Cell ID (cell 1): 0\nCell ID (cell 1): 1'
                        if aircard else
                        'System mode: LTE    PS state: Attached\nEMM state: Registered\n'
                        'PCC:\nLTE band: B3\nLTE Rx chan: 1300\nPhysical Cell ID: 0\n'
                        'SCC1:\nLTE band: B7\nLTE Rx chan: 3000')
                stub = """_ng_at() {
    if [ "$2" = ATI ]; then echo "Model: Fixture"; else
        printf '%s\\n' '!GSTATUS:
Current Time: 0  Mode: ONLINE
%s'
    fi
}
""" % ('%s', body)
                driver = self.root/'netgear.sh'
                driver.write_text(web_modems.DRIVER.read_text().replace('operation="$1"',stub+'operation="$1"'))
                with patch('web_modems.DRIVER',driver):
                    row = json.loads(self.device('0846:68e1').run('metrics'))
                self.assertEqual((row['pci'], row['earfcn']), ('0','1300'))
                if aircard:
                    self.assertEqual((row['registration'], row['conn_status']), ('0','OFFLINE'))
                    self.assertEqual((row['pband'],row['rsrp'],row['sinr']), ('B3 @20 MHz','-80.3','0'))
                else:
                    self.assertEqual((row['registration'],row['mode'],row['s1band']), ('1','LTE-A','B7'))

    def test_router_catalog_shared_with_openwrt(self):
        helper, = web_modems.shell_functions((web_modems.RES / 'lib.sh').read_text(), ('usb_gadget_vid',))
        script = helper.replace('/usr/share/5gmodem/', str(web_modems.RES) + '/') + '''
for vid in 0525 1d6b 0bda; do
    if usb_gadget_vid "$vid"; then echo "$vid"; fi
done'''
        found = run(['/bin/sh', '-c', script], capture_output=True, text=True, check=True)
        self.assertEqual(found.stdout.splitlines(), ['0525', '1d6b'])
        for vid in found.stdout.splitlines():
            self.assertEqual(web_modems.web_profile(vid + ':0104').api, 'router')

    @patch('web_modems.usb_socket')
    @patch('web_modems.HTTPConnection')
    @patch('web_modems.activation_time', return_value=70)
    @patch('web_modems.monotonic', return_value=100)
    @patch('web_modems.interface_network', return_value=dict(interface='usb0', ipv4='192.0.2.2',
                                                              rx_bytes=4096, tx_bytes=2048))
    def test_router_telemetry_reaches_network_and_priorities(self, network, clock, activated, http, sock):
        panel = USBPanel('1-1', '1', '0525:a4a1', 'usb0', '192.0.2.1', 'cdc_ncm')
        device = WebModem(panel)
        self.addCleanup(device.close)
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = (b'{"model":"UFI003","oper":"Example","sig":67,"mode":"4G+",'
                                      b'"band":"B3","ca":"B3+B1","rsrp":-88,"sinr":0,"temp":47,'
                                      b'"temps":"pmic=47.1 bad=xxx","rx":7,"tx":8,"can_restart":true}')
        with patch('web_modems.panels', return_value=[panel]):
            modem = device.read()
            with self.assertRaises(ValueError):
                device.run('restart')
        sock.assert_called_once_with('usb0', '192.0.2.1', 3)
        http.return_value.request.assert_called_once_with('GET', '/cgi-bin/5gmodem-tele')
        self.assertEqual(modem['capabilities'], [])
        row = metrics(modem, 0)
        self.assertEqual((row['modem'], row['protocol'], row['tether']), ('UFI003', 'ncm', 'router'))
        self.assertEqual((row['mode'], row['pband'], row['signal']), ('LTE-A | B3+B1', 'B3', '67'))
        self.assertEqual((row['rsrp'], row['sinr'], row['temps']), ('-88', '0', 'pmic=47.1'))
        self.assertEqual((row['rx_bytes'], row['tx_bytes'], row['conn_time_sec']), (4096, 2048, '30'))
        self.assertFalse(row['can_restart'])
        tele = Telemetry(self.root / 'tele.json').sample(modem)
        self.assertEqual((tele['mode'], tele['band'], tele['ca'], tele['temp']), ('4G+', 'B3', 'B3+B1', 47))
        adapter = object.__new__(LuCIAdapter)
        adapter.config = {'main': {}}
        adapter.snapshots = ([modem], 0)
        self.assertEqual(adapter.modems()[0]['backend'], 'router')
        link = dict(name='usb0', kind='ethernet', preferred='4', metrics={'4':100}, editable=True, address='192.0.2.2')
        with patch('luci_adapter.network_inventory', return_value=[link]):
            priority, = adapter.route_list()
            self.assertEqual((priority['type'], priority['label'], priority['metric']), ('modem', 'Example', 100))
        network.return_value['ipv6'] = 'fd00::2'
        with patch('web_modems.panels', return_value=[panel]):
            local = device.read()
        self.assertNotIn('ipv6', local['connection'])
        self.assertEqual(local['luci']['ipaddr6'], '-')
        response.read.return_value = b'{"model":"UFI003","sim_state":"absent","oper":"Example","sig":67}'
        with patch('web_modems.panels', return_value=[panel]):
            waiting = device.read()
        self.assertEqual(waiting['sim_state'], 'absent')
        self.assertNotEqual(waiting['state'], 'connected')
        self.assertIsNone(waiting['operator'])
        self.assertIsNone(waiting['signal'])
        with patch('web_modems.panels', side_effect=[[panel], []]):
            self.assertIsNone(device.read())

    @patch('web_modems.usb_socket')
    @patch('web_modems.HTTPConnection')
    def test_usb_ethernet_needs_real_router_telemetry(self, http, sock):
        device = self.device('1d6b:0104')
        reply = http.return_value.getresponse.return_value
        for status, body in [(302, b'{}'), (404, b'{}'), (200, b'<html>'), (200, b'{}'),
                             (200, b'{"model":"Linux"}'), (200, b'{"model":"Linux","sig":true}'),
                             (200, b'{"model":"Example","sig":45}' + b' ' * 16384)]:
            with self.subTest(status=status, length=len(body)):
                reply.status, reply.read.return_value = status, body
                self.assertIsNone(device.read())
        self.assertEqual(http.return_value.request.call_count, 7)
        self.assertEqual(http.return_value.close.call_count, 7)

    @patch('web_modems.monotonic', return_value=100)
    @patch('web_modems.panels')
    @patch.object(WebModem, 'read')
    def test_router_poll_timeout_expires_and_unplug_clears_immediately(self, read, panels_mock, clock):
        panel = USBPanel('1-1', '1', '0525:a4a1', 'usb0', '192.0.2.1', 'cdc_ncm')
        panels_mock.return_value = [panel]
        source = web_modems.WebModems()
        self.addCleanup(source.close)
        sample = dict(transport='router')
        read.side_effect = [sample, TimeoutError(), TimeoutError(), sample]
        self.assertEqual(source.read(set()), [])
        device = source.modems[panel.key]
        device.pending.result(timeout=2)
        self.assertEqual(source.read(set()), [sample])
        for start, expected in [(110, [sample]), (125, [])]:
            clock.return_value = start
            source.read(set())
            self.assertIsInstance(device.pending.exception(timeout=2), TimeoutError)
            self.assertEqual(source.read(set()), expected)
        clock.return_value = 156
        source.read(set())
        device.pending.result(timeout=2)
        self.assertEqual(source.read(set()), [sample])
        panels_mock.return_value = []
        self.assertEqual(source.read(set()), [])
        self.assertNotIn(panel.key, source.modems)

    def test_yota_status_with_signal_before_registration(self):
        device = self.device('15a9:002d')
        status = Path(device.work.name) / 'yota_status'
        for state, expected in [('Scanning', 'searching'), ('Connecting', 'searching'), ('Connected', 'connected'),
                                ('Disconnected', 'searching'), ('Unknown', 'searching')]:
            with self.subTest(state=state):
                status.write_text(f'InterfaceType=lte\r\nState={state}\r\n3GPP.RSRP=-90\r\n3GPP.SINR=12\r\n'
                                  'IP=192.0.2.9\r\nConnectedTime=629\r\n3GPP.CenterFreq=3300000\r\n'
                                  '3GPP.IMEI=123456789012345\r\n3GPP.IMSI=000000000000001\r\n'
                                  '3GPP.UICC-ID=00000000000000000001\r\n3GPP.RSSI=-69\r\n'
                                  'ReceivedBytes=2048\r\nSentBytes=1024\r\n')
                modem = device.read()
                self.assertEqual(modem['state'], expected)
                active = state == 'Connected'
                self.assertEqual(modem['connection'].get('seconds'), 629 if active else None)
                self.assertEqual(modem['connection'].get('ipv4'), '192.0.2.9' if active else None)
                self.assertIs(modem['luci']['data_connected'], active)
                self.assertEqual(modem['mode'], 'LTE B7' if active else 'LTE')
                row = metrics(modem, 0)
                self.assertEqual((row['imei'], row['imsi'], row['iccid']),
                                 ('123456789012345', '000000000000001', '00000000000000000001'))
                self.assertEqual(row['rssi'], '-69')
                self.assertEqual(row.get('pband'), 'B7' if active else None)
                self.assertEqual(modem['connection'].get('rx_bytes'), 2048 if active else None)
                self.assertEqual(modem['luci']['rsrp'], '-90')
                self.assertEqual(modem['luci']['sinr'], '12')
                self.assertEqual(modem['luci']['no_at'], '1')
        status.write_text(status.read_text().replace('State=Unknown', 'State=No SIM'))
        row = metrics(device.read(), 0)
        self.assertEqual(row['sim_state'], 'absent')
        self.assertEqual(row['imei'], '123456789012345')
        self.assertFalse(any(row.get(key) for key in ('imsi', 'iccid', 'phone')))

    def test_yota_swift_frequency(self):
        device = self.device('15a9:002d')
        (Path(device.work.name) / 'yota_status').write_text(
            'DeviceName=Modem YOTA 4G LTE\nInterfaceType=lte\nState=Connected\n'
            '3GPP.CenterFreq=1842400\n3GPP.RSSI=-61\nConnectedTime=16055\n')
        modem = device.read()
        self.assertEqual(modem['mode'], 'LTE B3')
        self.assertEqual(modem['connection']['seconds'], 16055)
        row = metrics(modem, 0)
        self.assertEqual((row['pband'], row['earfcn'], row['csq']), ('B3', '1574', '26'))

    def test_huawei_debug_signal(self):
        device = self.device('12d1:1566')
        row = metrics(device.read(), 2)
        self.assertEqual(row['pband'], 'B3')
        self.assertEqual(str(row['pci']), '23')
        self.assertEqual(str(row['earfcn']), '1650')
        self.assertEqual(row['cqi'], '8')
        self.assertEqual(row['tac_dec'], '123')
        self.assertEqual(row['txpower'], '6 dBm')

    def test_hilink_network(self):
        device = self.device()
        modem = device.read()
        row = metrics(modem, 2)
        self.assertEqual(row['backend'],'hilink')
        self.assertEqual(row['operator_mnc'],'01')
        self.assertEqual(row['ipaddr'],'192.0.2.2')
        self.assertEqual(row['rsrp'],'-85')
        self.assertEqual(row['pband'],'B3')
        self.assertEqual(row['enbid'],'257')
        self.assertEqual(row['conn_time_sec'],'100')
        self.assertTrue(row['signal'])
        self.assertFalse((Path(device.work.name)/'login_called').exists())
        self.assertTrue(device.dispatch('modem.restart',{})['success'])
        with patch('web_modems.panels',return_value=[]),self.assertRaises(ValueError):
            device.dispatch('modem.restart',{})

    def test_web_access(self):
        device = self.device()
        device.login('example','')
        self.assertTrue((Path(device.work.name)/'login_called').exists())
        with self.assertRaises(ValueError):
            device.login('example','a\nb')

    def test_panel_preset_is_model_specific_and_a_refusal_suppresses_it(self):
        device = self.device('19d2:0581')
        device.directory = self.root
        item = dict(id=device.panel.key, name='ZTE GW510-U', luci={'imei': '000000000000000'})
        self.assertFalse(device.login_options(dict(item, name='Unknown OEM'))['preset'])
        with patch.object(device, 'run', side_effect=ValueError('Rejected')) as submit:
            self.assertTrue(device.login_options(item)['preset'])
            submit.assert_not_called()
            for _ in range(2):
                with self.assertRaises(ValueError):
                    device.login('example', 'synthetic', item=item, preset=True)
            self.assertEqual(submit.call_count, 1)
        self.assertFalse(device.login_options(item)['preset'])
        self.assertTrue(device.login_options(dict(item, luci={'imei':'123456789012345'}))['preset'])
        marker, preference = device.panel_policy(item)
        self.assertIsNone(preference)
        self.assertEqual(marker.read_bytes(), b'')
        self.assertNotIn(item['luci']['imei'], marker.name)
        with patch.object(device, 'run', return_value='ok') as submit:
            device.login('example', 'changed', item=item)
            submit.assert_called_once()
        self.assertFalse(device.login_options(item)['preset'])
        huawei = self.device('12d1:14dc')
        huawei.directory = self.root
        self.assertTrue(huawei.login_options(dict(item, name='E3372'))['preset'])
        self.assertFalse(huawei.login_options(dict(item, name='E3372-325'))['preset'])

    def test_model_account_is_shared_but_declines_are_per_modem(self):
        def plug():
            device = self.device('19d2:0581')
            device.directory = self.root
            return device
        first = plug()
        one = dict(id=first.panel.key, name='ZTE GW510-U', luci={'imei':'123456789012345'})
        two = dict(one, luci={'imei':'310260123456789'})
        self.assertEqual(first.login_options(one)['account'], 'GW510-U')
        with patch.object(first, 'run', return_value='ok') as submit:
            first.restore_login(one)
            submit.assert_not_called()
            first.login(web_modems.PANEL_USER, web_modems.PANEL_USER, item=one, preset=True, remember=True)
            first.restore_login(one)
            submit.assert_called_once()
        second = plug()
        self.assertTrue(second.login_options(two)['automatic'])
        with patch.object(second, 'run', side_effect=ValueError('Rejected')) as submit:
            for item in (dict(two, name='GW510-U OEM'), dict(two, name='MF79U'), dict(two, luci={})):
                second.restore_login(item)
            submit.assert_not_called()
            second.restore_login(two)
            second.restore_login(two)
            submit.assert_called_once()
        again = plug()
        with patch.object(again, 'run', return_value='ok') as submit:
            again.restore_login(dict(two, name='GW510-U'))
            submit.assert_not_called()
            again.login('example', 'changed', item=two)
            submit.assert_called_once()
        original = plug()
        with patch.object(original, 'run', return_value='ok') as submit:
            original.restore_login(one)
            original.restore_login(one)
            submit.assert_called_once()
        self.assertTrue(original.login_options(one)['automatic'])
        self.assertFalse(original.login_options(one)['manual'])
        self.assertTrue(original.login_options(two)['manual'])
        for path in (self.root / 'panel').iterdir():
            self.assertEqual(path.read_bytes(), b'')
            self.assertNotIn(one['luci']['imei'], path.name)
        original.forget_login(one)
        self.assertFalse(plug().login_options(one)['automatic'])

    def test_panel_restore_failure_keeps_live_readings_and_survives_restart(self):
        modem = self.device('19d2:0581')
        modem.directory = self.root
        row = dict(backend='hilink', modem='ZTE GW510-U', imei='123456789012345', signal='62')
        item = dict(id=modem.panel.key, luci=row)
        _, preference = modem.panel_policy(item)
        preference.parent.mkdir()
        preference.touch()
        for attempt in (1, 0):
            with patch.object(modem, 'run', side_effect=lambda op, **kw: json.dumps(row) if op == 'metrics' else 'error') as run:
                self.assertEqual(modem.read()['signal'], 62)
                self.assertEqual(modem.read()['signal'], 62)
                self.assertEqual(sum(call.args[0] == 'login' for call in run.call_args_list), attempt)
            modem = self.device('19d2:0581')
            modem.directory = self.root

    def test_bands_preserve_other_radio_groups(self):
        device = self.device()
        data = device.bands('mgmtjson',[])['bands']
        self.assertEqual(data['enabled'],[1,3])
        self.assertEqual(data['currentmode'],'4')
        with self.assertRaises(ValueError):
            device.bands('setall',['lte=7'])
        device.bands('setall',['lte=3'])
        self.assertEqual((Path(device.work.name)/'other').read_text().strip(),'400000')

    def test_hilink_usage_without_reading_messages(self):
        from luci_adapter import LuCIAdapter
        device = self.device('12d1:1566')
        class Adapter:
            def call_device(self, op, args, modem):
                return device.dispatch(op, args)
        (Path(device.work.name)/'count').write_text('230')
        modem = device.read()
        with patch.object(device, 'messages', side_effect=AssertionError):
            self.assertEqual(LuCIAdapter.sms_call(Adapter(), 'status', [], modem),
                             'Storage type: ME, used: 230, total: 500, web: 1, read-only: 0')

    def test_sms_index_is_not_identity(self):
        device = self.device()
        message, = device.dispatch('sms.list',{})
        self.assertEqual(message['text'],'Example')
        with self.assertRaises(ValueError):
            device.dispatch('sms.delete',{'id':'other/8'})
        self.assertFalse((Path(device.work.name)/'deleted').exists())
        device.dispatch('sms.delete',{'id':message['id']})
        self.assertTrue((Path(device.work.name)/'deleted').exists())

    def test_staged_f90_metrics_use_the_shared_ipv6_parser(self):
        from profile_catalog import stage_profiles
        staged = self.root / 'profiles'
        stage_profiles(staged)
        device = self.device('19d2:0536')
        with (Path(device.work.name) / 'shared.sh').open('a') as f:
            f.write("""
ip() { :; }
_zte_get() {
    echo '{"modem_main_state":"modem_init_complete","network_type":"LTE","ppp_status":"ppp_connected","wa_inner_version":"OLAX_F90_TEST","ipv6_wan_ipaddr":"2001:db8::1","lte_rsrp":"-95"}'
}
""")
        with patch.object(usb_at, 'sample', return_value={}), patch.object(web_modems, 'RES', staged):
            modem = device.read()
        self.assertEqual(modem['name'], 'Olax F90')
        self.assertEqual(modem['connection']['ipv6'], '2001:db8::1')

    def test_debug_requires_intact_net_only_layout(self):
        panel = self.device('19d2:0558').panel
        usb = self.root / panel.bus
        function = usb / '1-1:1.0'
        (function / 'net' / panel.interface).mkdir(parents=True)
        for key, value in dict(idVendor='19d2', idProduct='0558', devnum='1', bNumInterfaces='1').items():
            (usb / key).write_text(value)
        def eligible():
            return web_modems.normal_usb_layout(panel, self.root)
        self.assertFalse(eligible())
        (function / 'bInterfaceClass').write_text('02')
        self.assertTrue(eligible())
        for path in ('ttyUSB0', 'tty/ttyACM0', 'usbmisc/cdc-wdm0'):
            (function / path).parent.mkdir(exist_ok=True)
            (function / path).touch()
            self.assertFalse(eligible())
            (function / path).unlink()
        (usb / 'bNumInterfaces').write_text('2')
        self.assertFalse(eligible())
        adb = usb / '1-1:1.1'
        adb.mkdir()
        (adb / 'bInterfaceClass').write_text('ff')
        self.assertFalse(eligible())
        (adb / 'bInterfaceClass').write_text('0a')
        self.assertTrue(eligible())
        (usb / 'devnum').write_text('2')
        self.assertFalse(eligible())

    @patch('web_modems.which', return_value='/usr/bin/adb')
    @patch('web_modems.normal_usb_layout', return_value=True)
    def test_zte_debug_once_across_polling_and_usb_reset(self, layout, adb):
        device = self.device('19d2:1405')
        device.debug_switch = web_modems.DebugSwitch()
        folder = Path(device.work.name)
        with (folder / 'shared.sh').open('a') as f:
            f.write("""
_zte_get() { echo '{"modem_main_state":"modem_init_complete","network_type":"LTE","hardware_version":"GW510U-MB_B","lte_rsrp":"-95"}'; }
_zte_set() { echo "$2" >> requests; echo '{"result":"set_devicemode successfully!"}'; }
_tenda_on() { return 1; }
""")
        with patch.dict(web_modems.os.environ, FIVEGMODEM_AUTO_DEBUG='0'):
            self.assertEqual(device.read()['luci']['web_debug'], 'enable')
        with patch.dict(web_modems.os.environ, FIVEGMODEM_AUTO_DEBUG='1'):
            self.assertIsNone(device.read())
            self.assertEqual(device.read()['luci']['rsrp'], '-95')
        self.assertEqual((folder / 'requests').read_text().splitlines(),
                         ['goformId=SET_DEVICE_MODE&debug_enable=1', 'goformId=REBOOT_DEVICE'])
        returned = USBPanel('1-1', '2', '19d2:1405', 'usb0', '192.0.2.1')
        self.assertFalse(device.debug_switch.reserve(returned))
        with patch('web_modems.monotonic', return_value=web_modems.monotonic() + 180):
            self.assertFalse(device.debug_switch.reserve(returned))
        layout.assert_called_once_with(device.panel)

    @patch('web_modems.which', return_value='/usr/bin/adb')
    @patch('web_modems.normal_usb_layout', return_value=True)
    def test_zte_debug_refusal_preserves_telemetry_and_ready_profile_never_switches(self, layout, adb):
        for code in ('19d2:0581', '19d2:0536', '19d2:1405', '12d1:14dc'):
            device = self.device(code)
            device.debug_switch = web_modems.DebugSwitch()
            row = {'modem': 'ZTE GW510-U' if code == '19d2:0581' else 'Example'}
            self.assertFalse(device.auto_debug(row))
        layout.assert_not_called()
        device = self.device('19d2:0558')
        device.debug_switch = web_modems.DebugSwitch()
        folder = Path(device.work.name)
        with (folder / 'shared.sh').open('a') as f:
            f.write("""
_zte_set() { echo "$2" >> requests; echo '{"result":"unsuccessfully"}'; }
""")
        with patch.dict(web_modems.os.environ, FIVEGMODEM_AUTO_DEBUG='1'):
            for _ in range(2):
                self.assertEqual(device.read()['luci']['rsrp'], '-95')
        self.assertEqual((folder / 'requests').read_text().splitlines(), ['goformId=SET_DEVICE_MODE&debug_enable=1'])

    def test_zte_measurements(self):
        device = self.device('19d2:1405')
        self.assertEqual(device.read()['luci']['rsrp'],'-95')
        modes = device.bands('mgmtjson',[])['bands']
        self.assertEqual(modes['currentmode'],'4')
        self.assertTrue(modes['nobandctl'])
        self.assertEqual(device.bands('setmode', ['1']), 'ok')
        self.assertEqual(device.bands('getmode', []), '1')
        with self.assertRaises(ValueError):
            device.bands('setall',['lte=1'])

    def test_zte_decodes_each_snapshot_once_without_evaluating_fields(self):
        device = self.device('19d2:1405')
        folder = Path(device.work.name)
        python = folder / 'python'
        python.write_text('#!/bin/sh\necho run >> calls\nexec "' + sys.executable + '" "$@"\n')
        python.chmod(0o700)
        with (folder / 'shared.sh').open('a') as f:
            f.write(r"""
PYTHON=./python
_zte_get() { cat snapshot; }
""")
        for value in ('-96', '-89'):
            (folder/'snapshot').write_text(json.dumps({
                'modem_main_state':'modem_init_complete', 'network_type':'LTE',
                'network_provider':'Test $(touch executed)', 'lte_rsrp':value,
                'unused':'a\nlte_rsrq=-7', 'ignored':{'lte_pci':'100'}, 'lte_pci':0,
            }))
            radio = device.read()['luci']
            self.assertEqual(radio['rsrp'], value)
            self.assertNotEqual(radio.get('rsrq'), '-7')
            self.assertEqual(radio.get('pci'), '0')
        self.assertEqual((folder/'calls').read_text().splitlines(), ['run', 'run'])
        self.assertFalse((folder/'executed').exists())
        (folder/'snapshot').write_text('{"modem_main_state":')
        with self.assertRaises(ValueError):
            device.read()

    def test_hybrid_no_sim_keeps_radio_but_drops_carrier_and_session(self):
        at = dict(PROFILE_PORT='/dev/null', ZEMSCIQ='+ZEMSCIQ: 1,16,257,0,1,"00101",9,1300,3,51,22,0',
                  ZSINR='+ZSINR: 8,5,0,0', ZRSSI='+ZRSSI: -73,1,-70,0', CGACT='+CGACT: 1,1')
        for state, status, stale in (
                ('modem_sim_undetected', 'SIM not inserted', False),
                ('modem_sim_undetected', 'SIM not inserted', True),
                ('modem_sim_destroy', 'SIM failure', True),
                ('modem_destroy', 'SIM failure', True)):
            with self.subTest(state=state, stale=stale):
                device = self.device('19d2:0536')
                reply = dict(modem_main_state=state, network_type='Limited Service')
                if stale:
                    reply.update(network_provider_fullname='Old carrier', rmcc='001', rmnc='02',
                                 ppp_status='ppp_connected', wan_ipaddr='192.0.2.2', realtime_time='42',
                                 sim_imsi='000000000000000')
                with (Path(device.work.name) / 'shared.sh').open('a') as f:
                    f.write("\n_zte_get() { echo '" + json.dumps(reply) + "'; }\n")
                with patch.object(usb_at, 'sample', return_value=at):
                    row = device.read()['luci']
                self.assertEqual(row['registration'], status)
                self.assertFalse(row['data_connected'])
                self.assertEqual(row['mode'], 'Limited Service')
                self.assertEqual([row[k] for k in ('pband', 'pci', 'earfcn', 'rsrp')], ['B3', '9', '1300', '-90'])
                for key in ('operator_name', 'operator_mcc', 'operator_mnc', 'imsi', 'ipaddr', 'conn_time_sec'):
                    self.assertFalse(row.get(key), key)
                self.assertEqual(row['conn_status'], 'ppp_disconnected')

    def test_hybrid_ready_sim_still_uses_at_carrier(self):
        device = self.device('19d2:0536')
        with (Path(device.work.name) / 'shared.sh').open('a') as f:
            f.write("""
_zte_get() { echo '{"modem_main_state":"modem_init_complete","network_type":"Limited Service"}'; }
""")
        at = dict(PROFILE_PORT='/dev/null', ZEMSCIQ='+ZEMSCIQ: 1,16,257,0,1,"00101",9,1300,3,51,22,0',
                  CGACT='+CGACT: 1,1')
        with patch.object(usb_at, 'sample', return_value=at):
            row = device.read()['luci']
        self.assertEqual((row['operator_mcc'], row['operator_mnc'], row['mode']), ('001', '01', 'LTE B3'))
        self.assertTrue(row['data_connected'])

    def test_hybrid_search_discards_stale_ppp_and_bars_but_keeps_live_at(self):
        device = self.device('19d2:0581')
        with (Path(device.work.name)/'shared.sh').open('a') as f:
            f.write("""
_zte_get() {
    echo '{"modem_main_state":"modem_init_complete","network_type":"No Service","ppp_status":"ppp_connected","signalbar":"5"}'
}
""")
        at = dict(PROFILE_PORT='/dev/null', ZEMSCIQ='+ZEMSCIQ: 1,16,257,0,1,"00101",9,1300,3,51,22,0',
                  CGACT='+CGACT: 1,1')
        inactive = dict(at, CGACT='+CGACT: 1,0\n+CGACT: 2,0')
        active = dict(at, CGACT='+CGACT: 1,0\n+CGACT: 2,1')
        with patch.object(usb_at, 'sample', side_effect=[at, {}, inactive, active]):
            self.assertEqual(device.read()['luci']['pband'], 'B3')
            waiting = device.read()
            self.assertEqual((waiting['state'], waiting['signal']), ('searching', 0))
            self.assertFalse(waiting['luci']['pband'])
            self.assertEqual(device.read()['state'], 'searching')
            self.assertEqual(device.read()['state'], 'connected')

    @patch('web_modems.monotonic', return_value=100)
    @patch('web_modems.panels')
    @patch.object(WebModem, 'read')
    def test_hilink_lost_request_retries_and_never_extends_snapshot(self, read, panels_mock, clock):
        panel = USBPanel('1-1', '1', '19d2:0581', 'usb0', '192.0.2.1')
        panels_mock.return_value = [panel]
        source = web_modems.WebModems()
        self.addCleanup(source.close)
        sample = dict(transport='hilink')
        read.side_effect = [TimeoutError(), sample, ValueError('timeout'), TimeoutError(), sample]
        self.assertEqual(source.read(set()), [])
        device = source.modems[panel.key]
        self.assertIsInstance(device.pending.exception(timeout=2), TimeoutError)
        self.assertEqual(source.read(set()), [])
        clock.return_value = 105
        source.read(set())
        device.pending.result(timeout=2)
        self.assertEqual(source.read(set()), [sample])
        self.assertIsInstance(device.pending.exception(timeout=2), ValueError)
        self.assertEqual(source.read(set()), [sample])
        clock.return_value = 110
        source.read(set())
        self.assertIsInstance(device.pending.exception(timeout=2), TimeoutError)
        self.assertEqual(source.read(set()), [sample])
        clock.return_value = 130
        self.assertEqual(source.read(set()), [])
        device.pending.result(timeout=2)
        panels_mock.return_value = []
        self.assertEqual(source.read(set()), [])

    @patch('usb_at.uname')
    @patch('usb_at.CDLL', side_effect=OSError)
    def test_zte_usbfs_without_libusb(self, library, uname):
        uname.return_value.machine = 'armv7l'
        panel = self.device('19d2:0581').panel
        node = self.root / 'usb'
        node.touch()
        info = node, 4, 4, 132
        operations = []
        def usb_request(dev, code, arg):
            operations.append(code)
            if code in (0x8004550f, 0x80045510):
                self.assertEqual(arg.value, 4)
                return 0
            self.assertEqual(code, 0xc0005502 | (sizeof(usb_at._Bulk) << 16))
            if arg.ep == 4:
                self.assertEqual(string_at(arg.data, arg.length), b'AT+ZRSSI\r')
                return arg.length
            self.assertEqual(arg.ep, 132)
            if arg.timeout == 8:
                raise TimeoutError()
            reply = b'+ZRSSI: -60,0,-59,1\r\nOK\r\n'
            memmove(arg.data, reply, len(reply))
            return len(reply)
        with patch.object(usb_at, 'channel', return_value=info), patch.object(usb_at, 'ioctl', usb_request):
            with usb_at.claim(panel, info) as transfer:
                usb_at.drain(transfer)
                self.assertEqual(usb_at.read_reply(transfer, 'AT+ZRSSI', 'ZRSSI'), '+ZRSSI: -60,0,-59,1')
        self.assertEqual((operations[0], operations[-1], len(operations)), (0x8004550f, 0x80045510, 5))
        with patch.object(usb_at, 'channel', return_value=None), patch.object(usb_at, 'ioctl') as io:
            with self.assertRaises(OSError), usb_at.claim(panel, info):
                self.fail('Changed USB identity')
            io.assert_not_called()

    def test_zte_hybrid_metrics_and_bands(self):
        device = self.device('19d2:0581')
        with (Path(device.work.name)/'shared.sh').open('a') as f:
            f.write("\nzx_wan_stats() { echo '88|2048|3000'; }\nzx_wanip() { echo 192.0.2.2; }\n")
        data = dict(PROFILE_PORT='/dev/null', ZEMSCIQ='+ZEMSCIQ: 1,16,257,0,1,"00101",9,1300,3,51,22,0',
                    ZSINR='+ZSINR: 8,5,0,0', ZRSSI='+ZRSSI: -73,1,-70,0', CGACT='+CGACT: 1,1')
        with patch.object(usb_at, 'sample', return_value=data):
            modem = device.read()
            row = metrics(modem, 0)
            self.assertFalse(row['can_debug'])
            self.assertIn('at', modem['capabilities'])
            with patch.object(usb_at, 'manual', return_value='OK') as send:
                self.assertEqual(device.dispatch('at.send', {'command': 'AT'}), {'text': 'OK'})
                send.assert_called_once_with(device.panel, 'AT')
            self.assertEqual((row['conn_time_sec'], row['rx'], row['tx']), ('88','2.0 KiB','2.9 KiB'))
            self.assertEqual(modem['connection']['rx_bytes'], 2048)
            self.assertEqual(modem['connection']['tx_bytes'], 3000)
            self.assertEqual((row['pband'], row['pci'], row['earfcn']), ('B3', '9', '1300'))
            self.assertEqual((row['rsrq'],row['sinr'],row['rssi']), ('-9.0','8.5','-73'))
        masks = {'ZLTEAMTBAND':'+ZLTEAMTBAND: 197,0,8,0,32,0,0,0,0',
                 'ZLTEBAND':'+ZLTEBAND: 5,0,0,0,0,0,0,0,0'}
        with patch.object(usb_at, 'sample', side_effect=[{}, masks]):
            view = device.bands('mgmtjson', [])['bands']
            self.assertEqual([x['band'] for x in view['supported']], [1,3,7,8,20,38])
            self.assertEqual(view['enabled'], [1,3])
            self.assertFalse(view.get('readonly'))
            self.assertTrue(view['mode_writable'])

    def test_locked_panel_does_not_report_an_empty_store(self):
        device = self.device('19d2:0581')
        with patch.object(web_modems.usb_sms, 'read', return_value=['preview']) as usb:
            self.assertEqual(device.dispatch('sms.list', {}), ['preview'])
            usb.assert_called_once_with(device.panel, include_new=False)
            with self.assertRaises(ValueError):
                device.dispatch('sms.delete', {'id': 'usb/1'})
            usb.reset_mock()
            with (Path(device.work.name)/'shared.sh').open('a') as f:
                f.write("""
_zte_sms_fetch() { echo '{"messages":[]}'; }
""")
            self.assertEqual(device.dispatch('sms.list', {}), [])
            usb.assert_not_called()

    def test_zte_poll_and_serialize_band_edits(self):
        device = self.device('19d2:0581')
        masks = {'ZLTEAMTBAND':'+ZLTEAMTBAND: 197,0,8,0,32,0,0,0,0',
                 'ZLTEBAND':'+ZLTEBAND: 5,0,0,0,0,0,0,0,0'}
        stop = Event()
        def fail(*args):
            stop.wait(3)
            raise OSError('Busy')
        with patch.object(usb_at, 'sample', return_value=masks), patch.object(usb_at, 'mode', return_value='4'), \
                patch.object(usb_at, 'apply_bands', side_effect=fail) as write:
            self.assertEqual(device.bands('mgmtjson', [])['bands']['currentmode'], '4')
            self.assertEqual(device.bands('setall', ['lte=1 3'])['state'], 'done')
            write.assert_not_called()
            result = device.bands('setall', ['lte=3'])
            try:
                self.assertEqual(result['state'], 'pending')
                self.assertEqual(device.bands('applyresult', []), result)
                self.assertEqual(device.bands('jsonrefresh', []), {'pending': True})
                with self.assertRaises(ValueError):
                    device.bands('setall', ['lte=1'])
                with self.assertRaises(ValueError):
                    device.bands('setmode', ['4'])
            finally:
                stop.set()
            for _ in range(100):
                if not device.applying:
                    break
                sleep(.01)
            done = device.bands('applyresult', [])
            self.assertEqual(done['id'], result['id'])
            self.assertEqual(done['state'], 'done')
            self.assertEqual(done['failed'][0]['what'], 'lte')
            write.assert_called_once()

    def test_web_modem_adb_precedence_and_no_serial_fallback_to_alias(self):
        usb = self.root/'1-1'
        (usb/'1-1:1.0/net/usb0').mkdir(parents=True)
        (usb/'idVendor').write_text('19d2')
        (usb/'idProduct').write_text('0581')
        self.assertTrue(web_modems.web_first('1-1', self.root))
        (usb/'idProduct').write_text('0000')
        self.assertFalse(web_modems.web_first('1-1', self.root))
        self.assertEqual(usb_at.interface_for('19d2:0581'), 4)
        self.assertIsNone(usb_at.interface_for('19d2:0536'))
        self.assertIsNone(usb_at.interface_for('00:../test'))

    def test_only_requested_usb_response_is_forwarded(self):
        frames = iter([b'',b'\r\n+CEREG: 1\r\n+ZRSSI: -80',b',1,-79,0\r\nOK\r\n'])
        self.assertEqual(usb_at.read_reply(lambda *_: next(frames),'AT+ZRSSI','ZRSSI'),'+ZRSSI: -80,1,-79,0')
        frames = iter([b'',b'\r\n+ZRSSI: -80,1,-79,0\r\nERROR\r\n'])
        self.assertEqual(usb_at.read_reply(lambda *_: next(frames),'AT+ZRSSI','ZRSSI'),'')

    @patch('web_modems.which',return_value='curl')
    @patch('web_modems.ipv4',return_value=IPv4Interface('192.0.2.2/24'))
    def test_usb_ownership(self, *_):
        usb = self.root/'1-1'
        dev = usb/'1-1:1.0'
        dev.mkdir(parents=True)
        for key,value in dict(idVendor='12d1', idProduct='14dc',devnum='4').items():
            (usb/key).write_text(value)
        net = self.root/'net'
        (net/'usb0').mkdir(parents=True)
        (net/'usb0'/'device').symlink_to(dev)
        (dev/'driver').symlink_to(self.root/'cdc_ether')
        route = self.root/'route'
        route.write_text('Iface Destination Gateway Flags\nusb0 00000000 010200C0 0003\n')
        self.assertEqual(next(panels((), net, route)).address, '192.0.2.1')
        self.assertEqual(list(panels({'1-1'},net,route)), [])
        (usb/'idProduct').write_text('1566')
        (dev/'ttyUSB0').mkdir()
        (dev/'bInterfaceClass').write_text('ff')
        self.assertEqual(next(panels((), net, route)).interface, 'usb0')
        (dev/'usbmisc'/'cdc-wdm0').mkdir(parents=True)
        self.assertEqual(list(panels((),net,route)), [])

    @patch('web_modems.which', return_value='curl')
    @patch('web_modems.ipv4', return_value=IPv4Interface('192.0.2.2/24'))
    def test_web_profile_exact_ids_product_and_control_port(self, *_):
        usb = self.root / '1-1'
        dev = usb / '1-1:1.0'
        dev.mkdir(parents=True)
        (usb / 'devnum').write_text('2')
        net = self.root / 'net'
        (net / 'usb0').mkdir(parents=True)
        (net / 'usb0/device').symlink_to(dev)
        (dev / 'net/usb0').mkdir(parents=True)
        (dev / 'driver').symlink_to(self.root / 'cdc_ether')
        route = self.root / 'route'
        route.write_text('Iface Destination Gateway Flags\nusb0 00000000 010200C0 0003\n')
        for vidpid, product, api in [
                ('0525:a4a1', 'NCM Gadget', 'router'), ('1d6b:0104', 'Linux', 'router'),
                ('18d1:d001', 'HandsomeMod Device', 'router'), ('18d1:d001', 'Android', None),
                ('0bda:8153', 'Ethernet', None),
                ('1286:4e31', 'Mobile Modem', 'asr'), ('0e8d:2004', 't60_extchg_k62', 'mt60'),
                ('0e8d:2004', 'Android', None), ('15a9:003a', 'Modem', 'yota'),
                ('15a9:ffff', 'Ethernet', None), ('19d2:0536', 'Modem', 'zte'),
                ('19d2:0581', 'Modem', 'zte')]:
            with self.subTest(vidpid=vidpid, product=product):
                for name, value in zip(('idVendor', 'idProduct'), vidpid.split(':')):
                    (usb / name).write_text(value)
                (usb / 'product').write_text(product)
                found = list(panels((), net, route))
                self.assertEqual(len(found), int(api is not None))
                if found:
                    self.assertEqual(web_modems.web_profile(found[0].vidpid).api, api)
        (dev / 'ttyUSB0').mkdir()
        self.assertEqual(len(list(panels((), net, route))), 1)
        self.assertTrue(web_modems.web_first('1-1', self.root))
        (dev / 'usbmisc/cdc-wdm0').mkdir(parents=True)
        self.assertFalse(web_modems.web_first('1-1', self.root))
        self.assertEqual(list(panels((), net, route)), [])

    def test_asr_does_not_attempt_login_when_polling(self):
        device = self.device('1286:4e31')
        with (Path(device.work.name) / 'shared.sh').open('a') as f:
            f.write('\n_asr_login() { touch unexpected; return 1; }\n')
        row = device.read()
        self.assertEqual(row['capabilities'], ['web_access'])
        self.assertEqual(row['luci']['web_auth'], 'fail')
        self.assertFalse((Path(device.work.name) / 'unexpected').exists())
        with (Path(device.work.name) / 'shared.sh').open('a') as f:
            f.write("""
_asr_ck() { echo ./test-status; }
_asr_call() { echo '<sysinfo><sys_mode>17</sys_mode><rssi>54</rssi><wan_conn_status>connected</wan_conn_status></sysinfo>'; }
""")
        (Path(device.work.name) / 'test-status').write_text('test')
        modem = device.read()
        self.assertEqual(modem['state'], 'connected')
        self.assertEqual(modem['luci']['rsrp'], '-86')
        self.assertNotIn('restart', modem['capabilities'])

    def test_mt60_uses_zte_parser_with_its_own_units(self):
        device = self.device('0e8d:2004')
        with (Path(device.work.name) / 'shared.sh').open('a') as f:
            f.write("""
_zte_get() { echo '{"ppp_status":"ppp_connected","network_type":"LTE","rsrp":"-83","rsrq":"-9","sinr":"150"}'; }
""")
        row = device.read()['luci']
        self.assertEqual((row['rsrp'], row['rsrq'], row['sinr']), ('-83', '-9', '15'))
        self.assertIn('MT60', row['modem'])

    def test_entire_web_catalog_resolves_identically_on_openwrt_and_linux(self):
        base = web_modems.RES
        keys = []
        for line in (base / 'modem/catalog.tsv').read_text().splitlines():
            if line and not line.startswith('#') and any(v.startswith('web=') for v in line.split()):
                key = line.split()[0].split('/')[1]
                keys.append(key if len(key) == 4 else key[:4] + ':' + key[4:])
        self.assertIn('15a9:002d', keys)
        self.assertIn('12d1', keys)
        helper, = web_modems.shell_functions((base / 'lib.sh').read_text(), ('usb_web_profile',))
        helper = helper.replace('/usr/share/5gmodem/', '$RES/')
        script = helper + r'''
while read -r id product; do
    if usb_web_profile "$id" "$product"; then
        echo "$USB_WEB_MODE $USB_WEB_API $USB_WEB_EXACT"
    else
        echo rejected
    fi
done
'''
        queries, expected = [], []
        for key in keys:
            self.assertRegex(key, r'^[0-9a-f]{4}(:[0-9a-f]{4})?$')
            vidpid = key if ':' in key else key + ':ffff'
            rule = web_modems.web_profile(vidpid)
            self.assertEqual(rule.exact, ':' in key)
            self.assertIn(rule.mode, ['mixed', 'hybrid', 'net', 'probe', 'rndis'])
            self.assertIn(rule.api, ['hilink', 'zte', 'asr', 'mt60', 'at', 'yota', 'yota-zte', 'netgear', 'mm200'])
            for product in rule.product.split('/'):
                queries.append(vidpid + ' ' + product)
                if rule.api == "mm200" and product == "Android":
                    expected.append("probe mm200 ")
                    continue
                expected.append(f"{rule.mode} {rule.api} {'1' if ':' in key else ''}")
            if rule.product:
                queries.append(vidpid + ' other')
                expected.append('rejected')
        result = run(['/bin/sh', '-c', script], env={'RES':str(base)}, check=True,
                     input='\n'.join(queries) + '\n', capture_output=True, text=True, timeout=5)
        self.assertEqual(result.stdout.splitlines(), expected)


class MM200Test(unittest.TestCase):
    def test_only_exact_product_and_shared_web_parser(self):
        import json
        import tempfile
        import subprocess
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'product').write_text('other')
            self.assertIsNone(web_modems.panel_profile(root, '05c6:f00e'))
            (root/'product').write_text('MM200-1')
            self.assertEqual(web_modems.panel_profile(root,'05c6:f00e').api,'mm200')
            (root/'shared.sh').write_text(web_modems.shared_driver())
            (root/'curl').write_text("""#!/bin/sh
 case "$*" in
   *mark_title.w.xml*) echo '<title><netstatus>9</netstatus><cspn>Test</cspn></title>' ;;
   *mark_conn.w.xml*) echo '<status><netstatus>9</netstatus><op_mode>LTE,LTE</op_mode></status>' ;;
   *) exit 1 ;;
 esac
""")
            (root/'curl').chmod(0o700)
            result = subprocess.run(['/bin/sh',str(web_modems.DRIVER),'metrics'],cwd=tmp,
                env={'WEB_API':'mm200','USB_ID':'05c6:f00e','USB_PATH':'1-1','PEER':'192.0.2.1',
                     'USB_INTERFACE':'eth1','PATH':tmp+':/usr/bin:/bin'},capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            row=json.loads(result.stdout)
            self.assertEqual((row['modem'],row['mode'],row['operator_name']),('MM200-1','LTE','Test'))
            import sys
            (root/'cat').write_text('#!/bin/sh\ncase "$1" in */product) echo UZ801 ;; *) exec /bin/cat "$@" ;; esac\n')
            (root/'cat').chmod(0o700)
            (root/'curl').write_text("""#!/bin/sh
 case "$*" in
   *1001*) echo '{"results":[{"netmode":"LTE","netstatus":"Connected","oper":"Test","rssi":3}]}' ;;
   *1029*) echo '{"results":[{"fwversion":"UZ801-test","dbm":"-77 dBm"}]}' ;;
   *1003*) echo '{"results":[{"down_bytes":16,"up_bytes":8}]}' ;;
   *) exit 1 ;;
 esac
""")
            env={'WEB_API':'mm200','USB_ID':'05c6:f00e','USB_PATH':'1-1','PEER':'192.0.2.1',
                 'USB_INTERFACE':'eth1','PATH':tmp+':/usr/bin:/bin','PYTHON':sys.executable}
            result = subprocess.run(['/bin/sh',str(web_modems.DRIVER),'metrics'],cwd=tmp,
                env=env,capture_output=True,text=True,check=True)
            row=json.loads(result.stdout)
            self.assertEqual((row['modem'],row['rssi'],row['rx_bytes']),('UZ801','-77','16384'))
            self.assertNotEqual(subprocess.call(['/bin/sh',str(web_modems.DRIVER),'restart'],cwd=tmp,env=env),0)
