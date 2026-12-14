"""Network-only Gemtek Yota sticks use a DHCP interface and a web API."""
import tempfile
import unittest

from test_android_samsung import HILINK, IS_TETHER, LIB, Stand
from test_runtime_audit import function, shell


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
