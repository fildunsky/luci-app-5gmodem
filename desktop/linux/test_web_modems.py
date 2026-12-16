from ipaddress import IPv4Interface
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import unittest
from threading import Event
from time import sleep
from unittest.mock import patch

from luci_adapter import metrics
import web_modems
import usb_at
from web_modems import USBPanel, WebModem, panels

# Exercise the packaged shell parsers, substituting only USB and the HTTP transport.
HTTP = r"""
curl() {
    case "$*" in
        */api/webserver/SesTokInfo*) echo '<SesInfo>fake</SesInfo><TokInfo>fake</TokInfo>' ;;
        */api/device/information*) echo '<DeviceName>E0000</DeviceName><SoftwareVersion>1</SoftwareVersion>' ;;
        */api/device/signal*) echo '<rsrp>-85dBm</rsrp><rssi>-61dBm</rssi><pci>23</pci><cell_id>65792</cell_id><earfcn>1650</earfcn><band>3</band>' ;;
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

    def test_bands_preserve_other_radio_groups(self):
        device = self.device()
        data = device.bands('mgmtjson',[])['bands']
        self.assertEqual(data['enabled'],[1,3])
        self.assertEqual(data['currentmode'],'4')
        with self.assertRaises(ValueError):
            device.bands('setall',['lte=7'])
        device.bands('setall',['lte=3'])
        self.assertEqual((Path(device.work.name)/'other').read_text().strip(),'400000')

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
            self.assertIn(rule.api, ['hilink', 'zte', 'asr', 'mt60', 'at', 'yota', 'yota-zte', 'netgear'])
            queries.append(vidpid + ' ' + rule.product)
            expected.append(f"{rule.mode} {rule.api} {'1' if ':' in key else ''}")
            if rule.product:
                queries.append(vidpid + ' other')
                expected.append('rejected')
        result = run(['/bin/sh', '-c', script], env={'RES':str(base)}, check=True,
                     input='\n'.join(queries) + '\n', capture_output=True, text=True, timeout=5)
        self.assertEqual(result.stdout.splitlines(), expected)
