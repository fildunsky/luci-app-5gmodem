"""Run USB discovery, migration and autosetup against the same fake interfaces."""
import os
import tempfile
import unittest

from test_android_samsung import Stand, rewrite
from test_runtime_audit import SHARE, function, shell


class WebProfiles(unittest.TestCase):
    def stick(self, vidpid, product='Mobile Modem'):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        stick = Stand(folder.name, *vidpid.split(':'))
        (stick.usb / 'product').write_text(product + '\n')
        return stick

    def run_shell(self, stick, body, **kwargs):
        src = '\n'.join((SHARE / name).read_text() for name in ('lib.sh', 'msw/hilink.sh'))
        stubs = r"""
CFG=5gmodem
modem_vidpid() { echo "$VIDPID"; }
uci() {
    case "$1 $2 $3" in
      '-q show 5gmodem') echo "5gmodem.m_1_1.kind='$KIND'" ;;
      '-q get 5gmodem.m_1_1.kind') echo "$KIND" ;;
      '-q get 5gmodem.m_1_1.vidpid') echo "$VIDPID" ;;
      '-q get 5gmodem.m_1_1.product') echo "$PRODUCT" ;;
      '-q get 5gmodem.m_1_1.network') echo modem ;;
      '-q get 5gmodem.m_1_1.iface_proto') echo dhcp ;;
      '-q get 5gmodem.m_1_1.want_proto') echo "$WANT" ;;
      '-q get network.modem.disabled') echo "$OFF" ;;
      '-q get network.modem') echo interface ;;
      '-q get network.modem.device') echo "$NET" ;;
      '-q get network.modem.proto') echo "$PROTO" ;;
      '-q get network.modem.modem_path') echo "$OWNER" ;;
      '-q get network.modem.modem_kind') echo tether ;;
      '-q set '*|'-q delete '*) echo "$2 $3" ;;
      '-q commit '*) return 0 ;;
      *) return 1 ;;
    esac
}
is_iphone() { return 1; }
logger() { :; }
note_foreign_uci() { :; }
ifup() { echo unexpected-ifup; }
"""
        vp = ':'.join((stick.usb / n).read_text().strip() for n in ('idVendor', 'idProduct'))
        env = dict(os.environ, VIDPID=vp, PRODUCT=(stick.usb/'product').read_text().strip(),
                   NET='usb0', PROTO='dhcp', OWNER='1-1', KIND='', RES=str(stick.root/'share'))
        env.update(kwargs)
        result = shell(rewrite(src + '\n' + stubs + '\n' + body, stick.root), env)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result)
        return result.stdout.strip()

    def route(self, stick, kind=''):
        return self.run_shell(stick, '''
if is_hilink 1-1; then echo web
elif is_tether 1-1; then echo phone
else echo direct
fi
''', KIND=kind)

    def test_cached_operator_disappears_only_on_explicit_sim_loss(self):
        stick = self.stick('19d2:0536')
        source = (SHARE / 'listmodems.sh').read_text()
        block = source[source.index('\t_opname=""\n\t_opif='):source.index('\t[ -n "$OUT" ]', source.index('_opmetrics='))]
        setup = """
path=1-1
_sec=m_1_1
esc() { echo "$1"; }
jsonfilter() { case "$4" in '@.registration') echo "$REG" ;; esac; }
echo snapshot > "/tmp/5gmodem/metrics_$(snap_key "$path").json"
echo Cached > "/tmp/5gmodem/$CACHE"
"""
        for cache in ('op_modem', 'netpri_op_modem'):
            for reg in ('SIM not inserted', 'SIM failure', '1', ''):
                with self.subTest(cache=cache, registration=reg):
                    result = self.run_shell(stick, setup + block + 'echo "$_opname|$_opplmn"',
                                            CACHE=cache, REG=reg)
                    self.assertEqual(result, '|' if reg.startswith('SIM ') else 'Cached|')
            (stick.root / 'tmp' / cache).unlink()

    def test_hilink_ethernet_survives_debug_ports(self):
        stick = self.stick('12d1:1566')
        stick.ecm()
        stick.serial()
        row, = stick.listmodems()
        self.assertTrue(row['tty'])
        self.assertEqual(row['net'], ['usb0'])
        self.assertEqual(self.route(stick), 'web')
        port = stick.interface(4, 'ff', 'ff', 'ff', 'cdc_mbim')
        (port / 'usbmisc/cdc-wdm0').mkdir(parents=True)
        self.assertEqual(self.route(stick, 'hilink'), 'direct')

    def test_huawei_signal_and_overlapping_gateway(self):
        src = function('_huawei_radio', 'hilink.sh')
        for data, result in [
            ('<mode>7</mode><band>3</band><earfcn>DL:1300 UL:19300</earfcn>'
             '<pci>0</pci><dlbandwidth>10MHz</dlbandwidth><txpower>PPusch:-5dBm PPucch:3dBm</txpower>'
             '<tac>10</tac><cqi0>12</cqi0><cell_id>65792</cell_id>'
             '<rsrp>-90dBm</rsrp><rsrq>-7.5dB</rsrq><sinr>10dB</sinr>',
             '3|1300|0|10|-5|10|12|65792|-90|-7.5||10'),
            ('<earfcn>0</earfcn><pci>504</pci><band>0</band>', '|0||||||||||'),
            ('<mode>2</mode><band>1</band>', '')]:
            proc = shell(src + "\necho '" + data + "' | _huawei_radio")
            self.assertEqual(proc.stdout.strip(), result, proc.stderr)
        proc = shell(function('api_get', 'hilink.sh') + r"""
_hl_ctx() { _HC_A=192.0.2.1; _HC_D=usb0; _HC_S=192.0.2.2; }
_sess_get() { echo mock; }
curl() { echo "$*"; }
api_get /api/device/signal 1-1
""")
        self.assertIn('--interface if!usb0', proc.stdout)
        self.assertIn('--noproxy *', proc.stdout)

    def test_composite_zte_before_and_after_serial_binding(self):
        for vp in ('19d2:0536', '19d2:0581'):
            with self.subTest(vp=vp):
                stick = self.stick(vp)
                stick.ecm()
                stick.adb()
                for serial in (False, True):
                    if serial:
                        stick.serial()
                    row, = stick.listmodems(refresh=serial)
                    self.assertEqual(row['net'], ['usb0'])
                    self.assertEqual(bool(row['tty']), serial)
                    self.assertEqual(self.route(stick), 'web')
                    self.assertEqual(self.run_shell(stick, 'hl_web_metrics m_1_1 && echo yes'), 'yes')

    def test_unknown_debug_interface_does_not_make_an_ethernet_adapter_a_modem(self):
        stick = self.stick('19d2:ffff')
        stick.ecm()
        stick.adb()
        self.assertEqual(stick.listmodems(), [])

    def test_ufi_rndis_and_at_share_one_record(self):
        stick = self.stick('05c6:90b4')
        stick.rndis()
        stick.adb()
        stick.serial()
        row, = stick.listmodems()
        self.assertEqual(row['net'], ['usb0'])
        self.assertEqual(len(row['tty']), 1)
        self.assertEqual(self.route(stick), 'web')
        serial = self.stick('05c6:90b4')
        serial.serial()
        self.assertEqual(self.route(serial, 'hilink'), 'direct')

    def test_control_port_overrides_web_settings(self):
        for vp, driver in [('05c6:90b4', 'qmi_wwan'), ('19d2:0581', 'cdc_mbim')]:
            stick = self.stick(vp)
            stick.rndis()
            stick.serial()
            port = stick.interface(4, 'ff', 'ff', 'ff', driver)
            (port / 'usbmisc/cdc-wdm0').mkdir(parents=True)
            row, = stick.listmodems()
            self.assertEqual(row['net'], [])
            self.assertEqual(self.route(stick), 'direct')
            self.assertEqual(self.route(stick, 'hilink'), 'direct')

    def test_product_guard_and_migration(self):
        migration = (SHARE.parents[2] / 'etc/uci-defaults/fix_bogus_hilink.sh').read_text()
        migration = migration.replace('/etc/config/5gmodem', '/usr/share/5gmodem/lib.sh')
        for vp, product, keep in [('1286:4e31', 'Mobile Modem', True),
                                  ('05c6:90b4', 'Mobile Modem', True),
                                  ('0e8d:2004', 't60_extchg_k62', True),
                                  ('0e8d:2004', 'Android', False),
                                  ('15a9:003a', 'Mobile Modem', True),
                                  ('2c7c:0800', 'Mobile Modem', False)]:
            with self.subTest(vp=vp, product=product):
                stick = self.stick(vp, product)
                stick.rndis()
                stick.listmodems()
                self.assertEqual(self.route(stick) == 'web', keep)
                events = self.run_shell(stick, migration, KIND='hilink')
                self.assertEqual('delete 5gmodem.m_1_1.kind' in events, not keep)

    def test_autosetup_only_repairs_same_dhcp_link_in_place(self):
        branch = (SHARE / 'modemswitch.sh').read_text().split('\nautosetup)\n')[1].split('\n\t;;\n')[0]
        body = """
set -- autosetup
jsonfilter() { cat; }
setup_one_modem() { echo unexpected-setup; }
""" + branch
        for vp, kind in [('15a9:002d', 'tether'), ('1286:4e31', ''), ('0e8d:2004', 'tether')]:
            stick = self.stick(vp, 't60_extchg_k62' if vp == '0e8d:2004' else 'Mobile Modem')
            stick.rndis()
            entry = stick.root / 'share/listmodems.sh'
            entry.write_text('#!/bin/sh\necho 1-1\n')
            entry.chmod(0o755)
            events = self.run_shell(stick, body, KIND=kind)
            self.assertIn('set 5gmodem.m_1_1.kind=hilink', events)
            self.assertIn('delete network.modem.modem_kind', events)
            self.assertNotIn('set network.', events)
            self.assertNotIn('unexpected', events)
            if vp == '0e8d:2004':
                self.assertIn('set 5gmodem.m_1_1.hl_api=zte', events)
            for changed in (dict(NET='usb1'), dict(PROTO='static'), dict(OWNER='1-2')):
                self.assertEqual(self.run_shell(stick, body, KIND=kind, **changed), '')

    def test_ufi_return_to_direct_keeps_manual_and_disabled_interfaces(self):
        stick = self.stick('05c6:90b4')
        port = stick.interface(0, 'ff', 'ff', 'ff', 'qmi_wwan')
        (port / 'usbmisc/cdc-wdm0').mkdir(parents=True)
        for name, script in [('mkiface.sh', 'echo "$MODEM_PATH $*" > "$RES/called"'),
                             ('listmodems.sh', """echo '{"path":"1-1"}'"""),
                             ('ensureports.sh', ':'), ('modemswitch.sh', ':')]:
            entry = stick.root / 'share' / name
            entry.write_text('#!/bin/sh\n' + script + '\n')
            entry.chmod(0o755)
        body = function('setup_one_modem', 'msw/setup.sh') + r'''
fg360_native() { return 1; }
usb_path_present() { return 0; }
ensure_section() { echo m_1_1; }
active_path() { echo 1-1; }
at_for_path() { :; }
setup_one_modem 1-1
wait
'''
        called = stick.root / 'share/called'
        for change, expected in [({}, 'auto'), ({'WANT': 'modemmanager'}, 'modemmanager'),
                                 ({'OWNER': '1-2'}, None), ({'OFF': '1'}, None)]:
            with self.subTest(change=change):
                called.unlink(missing_ok=True)
                output = self.run_shell(stick, body, KIND='hilink', **change)
                self.assertIn('delete 5gmodem.m_1_1.kind', output)
                self.assertNotIn('unexpected', output)
                if expected:
                    self.assertEqual(called.read_text().strip(), '1-1 modem ' + expected)
                else:
                    self.assertFalse(called.exists())
