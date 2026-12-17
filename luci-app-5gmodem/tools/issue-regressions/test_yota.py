"""Network-only Gemtek Yota sticks use a DHCP interface and a web API."""
import json
import tempfile
import unittest

from test_android_samsung import HILINK, IS_TETHER, LIB, Stand
from test_runtime_audit import SHARE, function, shell


class YotaSession(unittest.TestCase):
    def read(self, state, extra=''):
        parser = '\n'.join(function(name, 'hilink.sh') for name in ('_human', '_yota_fields', 'yota_metrics_json'))
        script = parser + r'''
awk() { busybox awk "$@"; }
_hl_path() { echo 1-1; }
_hl_ctx() { _HC_A=192.0.2.1; }
_yota_get() { printf '%s\n' "$REPLY"; }
opname_brand() { return 1; }
sig_percent() { echo 60; }
jsafe() { printf '%s' "$1"; }
_web_identity() { :; }
yota_metrics_json 1-1
'''
        raw = f'InterfaceType=lte\nState={state}\n3GPP.RSRP=-90\n{extra}'
        result = shell(script, dict(REPLY=raw, PATH='/usr/bin:/bin', RES=str(SHARE)))
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return json.loads(result.stdout)

    def test_radio_identity_and_session_on_gemtek(self):
        data = self.read('Connected', '''DeviceName=Yota modem WLTUBA-107
3GPP.IMEISV=99
3GPP.IMEI=123456789012345
3GPP.IMSI=000000000000000
3GPP.UICC-ID = 00000000000000000001F
3GPP.MSISDN=+00000000000
3GPP.CenterFreq=3300000
3GPP.RSSI=-69
3GPP.RSRQ=-10
3GPP.SINR=13
3GPP.TxPWR=13
3GPP.CI=1234501
3GPP.LAC=001A
ReceivedBytes=2097152
SentBytes=1024
''')
        self.assertEqual((data['imei'], data['imsi'], data['iccid'], data['phone']),
                         ('123456789012345', '000000000000000', '00000000000000000001', '+00000000000'))
        self.assertEqual((data['mode'], data['earfcn'], data['pband']), ('LTE B7', '3300', 'B7'))
        self.assertEqual((data['rssi'], data['csq'], data['rsrq'], data['sinr']), ('-69', '22', '-10', '13'))
        self.assertEqual((data['txpower'], data['enbid'], data['lac_hex']), ('13 dBm', str(0x12345), '001A'))
        self.assertEqual((data['rx'], data['tx'], data['rx_bytes'], data['tx_bytes']),
                         ('2.0 MiB', '1.0 KiB', '2097152', '1024'))

    def test_swift_downlink_khz(self):
        prefix = 'DeviceName=Modem YOTA 4G LTE\nFirmwareVersion=1.10 (04/08/2016)\n3GPP.CenterFreq='
        for freq, channel, band in [(1842400, '1574', 'B3'), (1842000, '1570', 'B3'),
                                    (2650000, '3050', 'B7'), (806000, '6300', 'B20')]:
            data = self.read('Connected', prefix + str(freq) + '\n3GPP.TxPWR=-70')
            self.assertEqual((data['earfcn'], data['pband']), (channel, band))
            self.assertNotIn('txpower', data)
        data = self.read('Connected', prefix + '1842400\n3GPP.EARFCN=3300')
        self.assertEqual(data['earfcn'], '3300')
        for freq in ('1842401', '1880000', '821000', '2690000'):
            self.assertNotIn('earfcn', self.read('Connected', prefix + freq))

    def test_same_display_name_with_legacy_channel_encoding(self):
        prefix = 'DeviceName=Modem YOTA 4G LTE\nFirmwareVersion=01.00.13.999\n3GPP.CenterFreq='
        for freq, channel in [('3048000', '3048'), ('1842000', '1842')]:
            self.assertEqual(self.read('Connected', prefix + freq)['earfcn'], channel)

    def test_use_channel_table_and_ignore_stale_or_ambiguous_values(self):
        data = self.read('Connected', '3GPP.CenterFreq=6275000\n3GPP.eNBID=001AB\n3GPP.ICCID=0000000000000000002\n')
        self.assertEqual((data['pband'], data['enbid'], data['iccid']), ('B20', '427', '0000000000000000002'))
        data = self.read('Connected', '3GPP.CenterFreq=3300000\n3GPP.EARFCN=1650\n')
        self.assertEqual((data['earfcn'], data['pband']), ('1650', 'B3'))
        for state, freq in [('Connected', '3300123'), ('Connected', '99999000'), ('Connected', '0'),
                            ('Connecting', '3300000'), ('No SIM', '3300000')]:
            data = self.read(state, f'3GPP.CenterFreq={freq}\n3GPP.TxPWR=230\nReceivedBytes=256\n'
                                    '3GPP.UICC-ID=00000****\n3GPP.IMSI=00000...\n3GPPxIMEI=123456789012345')
            self.assertEqual((data['imei'], data['imsi'], data['iccid']), ('', '', ''))
            for key in ('earfcn', 'pband', 'txpower', 'rx', 'tx'):
                self.assertNotIn(key, data)

    def test_no_sim_clears_previous_subscription_but_keeps_device_identity(self):
        data = self.read('No SIM', '3GPP.IMEI=123456789012345\n3GPP.IMSI=000000000000000\n'
                         '3GPP.UICC-ID=00000000000000000001\n3GPP.MSISDN=+00000000000\n'
                         '3GPP.SPN=Test\n3GPP.CI=01234501\n3GPP.CenterFreq=3300000\n')
        self.assertEqual((data['sim_state'], data['registration']), ('absent', 'SIM not inserted'))
        self.assertEqual(data['imei'], '123456789012345')
        for field in ('imsi', 'iccid', 'phone', 'operator_name', 'cid_hex', 'enbid'):
            self.assertEqual(data[field], '')
        self.assertNotIn('pband', data)

    def test_operator_ip_and_seconds_come_from_the_active_session(self):
        data = self.read('Connected ', 'IP = 192.0.2.9\nConnectedTime=00629\n')
        self.assertIs(data['data_connected'], True)
        self.assertEqual(data['ipaddr'], '192.0.2.9')
        self.assertEqual(data['conn_time_sec'], '629')
        self.assertEqual(data['conn_time'], '0d, 00:10:29')
        data = self.read('Connected', '3GPP.RoamingStatus=1\nConnectedTime=90061\n')
        self.assertEqual(data['registration'], '5')
        self.assertEqual(data['conn_time'], '1d, 01:01:01')
        self.assertNotIn('ipaddr', data)
        self.assertEqual(self.read('Connected', 'ConnectedTime=0')['conn_time_sec'], '0')

    def test_stale_session_is_ignored_even_with_signal(self):
        for state in ('Scanning', 'Connecting', 'Disconnected', 'No SIM', 'Unknown'):
            data = self.read(state, 'IP=192.0.2.9\nConnectedTime=629')
            self.assertIs(data['data_connected'], False)
            self.assertNotIn('ipaddr', data)
            self.assertNotIn('conn_time_sec', data)
            self.assertEqual(data['conn_time'], '-')

    def test_no_fake_address_or_timer_when_unavailable(self):
        for ip, seconds in (('', ''), ('0.0.0.0', 'unknown'), ('192.0.2.256', '-1'),
                            ('192.0.2.3"', '99s'), ('127.0.0.1', '99999999999')):
            data = self.read('Connected', f'IP={ip}\nConnectedTime={seconds}')
            self.assertIs(data['data_connected'], True)
            self.assertNotIn('ipaddr', data)
            self.assertNotIn('conn_time_sec', data)


class YotaComposition(unittest.TestCase):
    def test_network_only_stick_needs_no_saved_profile_or_at_port(self):
        for product in ('002d', '003a'):
            with self.subTest(product=product), tempfile.TemporaryDirectory() as root:
                stand = Stand(root, '15a9', product)
                (stand.usb / 'product').write_text('Modem YOTA 4G LTE\n')
                stand.ecm()
                records = stand.listmodems()
                self.assertEqual(len(records), 1)
                modem = records[0]
                self.assertEqual(modem['vidpid'], '15a9:' + product)
                self.assertEqual(modem['net'], ['usb0'])
                self.assertEqual((modem['tty'], modem['wdm']), ([], []))
                self.assertNotIn('tether', modem)

    def test_rndis_stick_is_not_a_phone_even_with_an_old_tether_section(self):
        with tempfile.TemporaryDirectory() as root:
            stand = Stand(root, '15a9', '002d')
            stand.rndis()
            records = stand.listmodems("5gmodem.m_1_1=modem\n5gmodem.m_1_1.kind='tether'\n")
            self.assertNotIn('tether', records[0])
            self.assertNotEqual(stand.run(IS_TETHER + 'is_tether 1-1', LIB, HILINK).returncode, 0)

    def test_other_ethernet_adapters_are_not_modems(self):
        for vendor, product in (('15a9', 'ffff'), ('1234', '002d')):
            with self.subTest(vendor=vendor), tempfile.TemporaryDirectory() as root:
                stand = Stand(root, vendor, product)
                stand.ecm()
                self.assertEqual(stand.listmodems(), [])


class WebStickDHCP(unittest.TestCase):
    def setup_stick(self, interface='modem', device='usb0', proto='dhcp', extra='', claimed=''):
        network = (f"network.{interface}=interface\nnetwork.{interface}.device='{device}'\n"
                   f"network.{interface}.proto='{proto}'\nnetwork.{interface}.metric='70'\n{extra}")
        with tempfile.TemporaryDirectory() as root:
            stand = Stand(root, '15a9', '002d')
            stand.ecm()
            stand.listmodems()  # Stage lib.sh with the synthetic sysfs paths.
            setup = '\n'.join(function(n, 'msw/hilink.sh') for n in
                              ('iface_user_off', 'hilink_manual_dhcp', 'setup_hilink'))
            result = shell(setup + r'''
. "$RES/lib.sh"
CFG=5gmodem
uci() {
    [ "$1" != -q ] || shift
    case "$1:$2" in
        show:network|show:network.*) printf '%s\n' "$NETWORK" ;;
        show:5gmodem) printf '%s\n' "$CLAIMED" ;;
        get:*) _uci_snap_line "$NETWORK" "$2=" || return 1; _uci_snap_get "$NETWORK" "$2" ;;
        set:*|delete:*) echo "$*" ;;
    esac
}
ucitx_take() { :; }
ucitx_drop() { :; }
ensure_section() { echo m_1_1; }
olax_mt60_usb() { return 1; }
stamp_iface_owner() { :; }
drop_stale_ifaces() { :; }
logger() { :; }
ubus() { :; }
ifup() { echo "ifup $1" >&3; }
setup_hilink 1-1 usb0 3>&1
''', dict(RES=str(stand.root / 'share'), NETWORK=network, CLAIMED=claimed, PATH='/usr/bin:/bin'))
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return result.stdout.splitlines()

    def test_existing_dhcp_client_is_reused_and_its_metric_is_preserved(self):
        actions = self.setup_stick()
        self.assertIn('set 5gmodem.m_1_1.network=modem', actions)
        self.assertIn('ifup modem', actions)
        self.assertFalse(any('modem2' in line or '.metric' in line for line in actions))

    def test_disabled_manual_client_stays_disabled(self):
        actions = self.setup_stick(extra="network.modem.auto='0'")
        self.assertIn('set 5gmodem.m_1_1.network=modem', actions)
        self.assertFalse(any(line.startswith('ifup ') or '.auto' in line for line in actions))

    def test_foreign_or_unrelated_interfaces_are_left_alone(self):
        for options in (dict(device='usb1'), dict(proto='static'), dict(extra="network.modem.modem_path='1-2'"),
                        dict(claimed="5gmodem.m_1_2.network='modem'"), dict(interface='wan')):
            with self.subTest(options=options):
                actions = self.setup_stick(**options)
                expected = 'modem' if 'interface' in options else 'modem2'
                self.assertIn('set 5gmodem.m_1_1.network=' + expected, actions)
                self.assertIn('ifup ' + expected, actions)
