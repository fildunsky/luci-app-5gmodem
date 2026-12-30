"""Exercise the actual shared shell selector and rescan transaction on a private USB tree."""
from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import serial_at
from profile_catalog import RES, model_alias, reported_model, shell_functions
from profile_probes import ProfileProbes
from profile_runtime import run_profile
from usb_rules import at_hints


class USBSelection(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.modem = self.root / 'modem'
        self.modem.mkdir()
        for name in ('catalog.tsv', 'resolve.awk'):
            shutil.copyfile(RES / 'modem' / name, self.modem / name)
        for name in ('modem/catalog.sh', 'modem/at-role.sh', 'at-rescan.sh', 'noatports.sh'):
            source = (RES / name).read_text().replace('/sys/', str(self.root) + '/sys/')
            (self.root / name).write_text(source.replace('/tmp/5gmodem', str(self.root)))
        self.commands = '''
RES=$PWD
_catalog_dir=$PWD/modem
. "$_catalog_dir/catalog.sh"
. "$RES/at-rescan.sh"
. "$RES/noatports.sh"
'''
        self.usb = self.root / 'sys/bus/usb/devices'
        self.attach('1-1', '6005', ['02', '0a', 'ff', 'ff', 'ff'], 7)
        self.attach('1-2', '0125', ['ff'] * 5, 15)

    def attach(self, path, pid, classes, first):
        node = self.usb / path
        node.mkdir(parents=True)
        for name, value in dict(idVendor='2c7c', idProduct=pid, bConfigurationValue='1',
                                bNumInterfaces=' ' + str(len(classes))).items():
            (node / name).write_text(value + '\n')
        for n, cls in enumerate(classes):
            interface = node / f'{path}:1.{n}'
            interface.mkdir()
            (interface / 'bInterfaceNumber').write_text(f'{n:02x}\n')
            (interface / 'bInterfaceClass').write_text(cls + '\n')
            if cls != 'ff':
                continue
            tty = 'ttyUSB' + str(first)
            first += 1
            (interface / tty).mkdir()
            entry = self.root / 'sys/class/tty' / tty
            entry.mkdir(parents=True)
            (entry / 'device').symlink_to(interface / tty)

    def shell(self, script):
        p = subprocess.run(['busybox', 'ash', '-c', self.commands + script], cwd=self.root,
                           text=True, capture_output=True, timeout=5)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def hint(self, suffix):
        return subprocess.run(['sh', 'modem/at-role.sh', 'ttyUSB' + str(suffix)],
                              cwd=self.root, capture_output=True, text=True, timeout=5).stdout.strip()

    def fox(self, vendor='1e2d', product='00b3'):
        self.attach('1-3', product, ['02', '0a'] + ['ff'] * 5, 40)
        node = self.usb / '1-3'
        (node / 'idVendor').write_text(vendor + '\n')
        for n, proto in enumerate(['40', 'ff', '60', '30', '01'], 2):
            interface = node / f'1-3:1.{n}'
            (interface / 'bInterfaceSubClass').write_text('42\n' if n == 6 else 'ff\n')
            (interface / 'bInterfaceProtocol').write_text(proto + '\n')
        return node

    def test_strict_fox_at_and_service_ports(self):
        node = self.fox()
        ports = ' '.join('/dev/ttyUSB' + str(i) for i in [44, 43, 42, 41, 9, 40])
        self.assertEqual(self.shell('profile_at_candidates 1-3 ' + ports), '/dev/ttyUSB40')
        self.assertEqual(self.hint(40), 'ID_MM_PORT_TYPE_AT_PRIMARY=1')
        self.assertEqual(self.hint(42), 'ID_MM_PORT_TYPE_GPS=1')
        for n in (41, 43, 44):
            self.assertEqual(self.hint(n), 'ID_MM_PORT_IGNORE=1')
        self.assertIn('00b3', at_hints(self.modem / 'catalog.tsv', '/test'))
        self.shell('! tty_no_at /dev/ttyUSB40')
        for n in range(41, 45):
            self.shell(f'tty_no_at /dev/ttyUSB{n}')
        (node / '1-3:1.2/bInterfaceProtocol').unlink()
        self.assertEqual(self.shell('profile_at_candidates 1-3 ' + ports), '')
        self.shell('tty_no_at /dev/ttyUSB40')

    def test_rxm_qmi_only_dun_is_at(self):
        self.attach('1-4', '90ad', ['ff']*5 + ['08', 'ff'], 30)
        node = self.usb/'1-4'
        (node/'idVendor').write_text('05c6\n')
        for i, pair in enumerate(('ff30', '4201', '0000', '0000', 'ffff', '0650', 'ffff')):
            d = node / f'1-4:1.{i}'
            (d/'bInterfaceSubClass').write_text(pair[:2]+'\n')
            (d/'bInterfaceProtocol').write_text(pair[2:]+'\n')
        ports = ' '.join('/dev/ttyUSB'+str(i) for i in [31, 33, 30, 7, 35, 34, 32])
        self.assertEqual(self.shell('profile_at_candidates 1-4 '+ports), '/dev/ttyUSB32')
        self.assertEqual(self.hint(32), 'ID_MM_PORT_TYPE_AT_PRIMARY=1')
        self.assertEqual(self.hint(33), 'ID_MM_PORT_TYPE_GPS=1')
        self.assertEqual(self.hint(30), 'ID_MM_PORT_TYPE_QCDM=1')
        self.assertEqual(self.hint(31), '')
        (node/'1-4:1.1/bInterfaceProtocol').write_text('ff\n')
        self.assertEqual(self.hint(32), '')

    def test_fm101_and_telit_layouts_skip_other_serial_ports(self):
        for i, (vid, pid, classes, expected) in enumerate((
                ('2cb7','01a2',['02','0a'] + ['ff']*4, [0]),
                ('2cb7','01a3',['02','0a','ff'], []),
                ('2cb7','01a4',['02','0a'] + ['ff']*5, [1]),
                ('05c6','f622',['e0','0a'] + ['ff']*5, [1]),
                ('1bc7','1037',['ff']*5, [2,3]),
                ('1bc7','1038',['ff']*4, [1,2]))):
            path, start = f'2-{i+1}', 50 + 10 * i
            self.attach(path, pid, classes, start)
            (self.usb/path/'idVendor').write_text(vid+'\n')
            ports = ' '.join('/dev/ttyUSB'+str(start+n) for n in reversed(range(classes.count('ff'))))
            self.assertEqual(self.shell('profile_at_candidates '+path+' '+ports),
                             ' '.join('/dev/ttyUSB'+str(start+n) for n in expected))
        self.assertEqual(self.hint(60), 'ID_MM_PORT_TYPE_GPS=1')

    def test_other_oem_layouts_require_complete_signature(self):
        node = self.fox()
        ports = '/dev/ttyUSB42 /dev/ttyUSB40'
        rows = [line.split()[0][4:] for line in (self.modem / 'catalog.tsv').read_text().splitlines()
                if line.endswith(' at_layout=FOX')]
        self.assertTrue({'04b79058', '05c69025', '05c690d5', '05c690d6', '413c81e0', '0489e0b4'} <= set(rows))
        for code in rows:
            (node / 'idVendor').write_text(code[:4] + '\n')
            (node / 'idProduct').write_text(code[4:] + '\n')
            proto = node / '1-3:1.4/bInterfaceProtocol'
            proto.write_text('60\n')
            self.assertEqual(self.shell('profile_at_candidates 1-3 ' + ports), '/dev/ttyUSB40', code)
            proto.write_text('00\n')
            self.assertEqual(self.shell('profile_at_candidates 1-3 ' + ports), ports, code)

    def test_shared_messages_only_on_current_modem(self):
        self.fox()
        code = (RES / 'ensureports.sh').read_text().replace('/sys/', str(self.root) + '/sys/')
        code = code.replace('/usr/share/5gmodem', str(self.root)).replace('-c "$PORT"', '-n "$PORT"')
        (self.root / 'quirks.sh').touch()
        (self.root / 'lib.sh').write_text(r'''
sms_send_port() { :; }
dial_port_for_path() { :; }
mm_owns_path() { return 1; }
uci() {
    case "$2:$3" in
        get:*.active_modem) echo 1-3 ;;
        get:*.at_port) echo /dev/ttyUSB40 ;;
        get:*.shared_at_port) echo 0 ;;
        get:5gmodem.sms.*) echo /dev/ttyUSB42 ;;
        set:*) echo "$3" ;;
    esac
}
''')
        result = self.shell(code)
        for key in ('readport', 'sendport', 'ussdport', 'atport'):
            self.assertIn(f'5gmodem.sms.{key}=/dev/ttyUSB40', result)
        self.assertNotIn('shared_at_port=', result)
        self.assertIn('"ok":0', self.shell('set -- /dev/ttyUSB9\n' + code))
        self.assertIn('"ok":0', self.shell('set -- /dev/ttyUSB42\n' + code))

    def test_compal_hotplug_never_borrows_identical_sibling(self):
        node = self.fox('05c6', '90d5')
        (node / 'devnum').write_text('8\n')
        self.attach('1-4', '90d5', ['02', '0a'] + ['ff'] * 5, 50)
        sibling = self.usb / '1-4'
        (sibling / 'idVendor').write_text('05c6\n')
        (sibling / 'devnum').write_text('9\n')
        source = (RES.parents[2] / 'etc/hotplug.d/usb/70-5gmodem-sms-modems').read_text()
        worker = source[source.index('\tpath="${DEVPATH##*/}"'):source.index('\tuci commit 5gmodem\n)')]
        worker = worker.replace('/sys"$DEVPATH"', str(self.usb) + '"$DEVPATH"')
        worker = worker.replace('/sys$DEVPATH', str(self.usb) + '$DEVPATH')
        worker = worker.replace('/usr/share/5gmodem/atprobe.sh', 'probe')
        stubs = r"""
DEVPATH=/1-3 generation=8
sleep() { :; }
uci() { echo "${selected:-1-3}"; }
tty_usbpath() { case "$1" in *USB4?) echo 1-3 ;; *) echo 1-4 ;; esac; }
bg_at_off() { return 1; }
mm_owns_path() { return 1; }
dial_port_for_path() { :; }
at_lock() { ! tty_no_at "$1"; }
at_unlock() { :; }
probe() { echo probe "$1"; [ "$fail" != 1 ]; }
set_if_empty() { echo "$1" "$2"; }
"""
        self.assertEqual(self.shell(stubs + worker).splitlines(),
                         ['probe /dev/ttyUSB40'] + [k + ' /dev/ttyUSB40' for k in
                          ('readport', 'sendport', 'ussdport', 'atport')])
        self.assertEqual(self.shell(stubs + 'fail=1\n' + worker).splitlines(), ['probe /dev/ttyUSB40'] * 8)
        self.assertEqual(self.shell(stubs + 'selected=1-4\n' + worker), '')
        self.assertEqual(self.shell(stubs + 'generation=7\n' + worker), '')

    def test_auto_selection_and_linux_hint(self):
        for pid in ('6001', '6002', '6004', '6005', '6026'):
            (self.usb / '1-1/idProduct').write_text(pid + '\n')
            self.assertEqual(self.shell('profile_at_candidates 1-1 /dev/ttyUSB7 /dev/ttyUSB9 /dev/ttyUSB17 /dev/ttyUSB8'),
                             '/dev/ttyUSB8 /dev/ttyUSB9')
            self.assertEqual(self.hint(8), 'ID_MM_PORT_TYPE_AT_PRIMARY=1')
            self.assertEqual(self.hint(7), 'ID_MM_PORT_IGNORE=1')
            self.assertEqual(self.hint(9), 'ID_MM_PORT_TYPE_AT_SECONDARY=1')
        self.assertIn('6005', at_hints(self.modem / 'catalog.tsv', '/test'))

    def test_sms_search_excludes_dialer_and_diagnostics(self):
        drop = next(shell_functions((RES / 'lib.sh').read_text(), ('drop_dial_port',)))
        setup = drop + """
dial_port_for_path() { echo /dev/ttyUSB9; }
tty_poll_unsafe() { return 1; }
"""
        self.assertEqual(self.shell(setup + 'drop_dial_port 1-1 /dev/ttyUSB7 /dev/ttyUSB9 /dev/ttyUSB8'),
                         '/dev/ttyUSB8')
        self.assertEqual(self.shell(setup + 'drop_dial_port 1-1 /dev/ttyUSB7 /dev/ttyUSB9'), '')

    def test_detect_rejects_stale_device_only_in_automatic_mode(self):
        check = next(shell_functions((RES / 'detect.sh').read_text(), ('_dev_ok',)))
        setup = check + """
_dt_am=1-1
uci() { echo "$auto"; }
tty_poll_unsafe() { return 1; }
poll_send_settle() { return 1; }
"""
        self.shell(setup + """
auto=1
! _dev_ok /dev/ttyUSB7 && _dev_ok /dev/ttyUSB8 && _dev_ok /dev/ttyUSB9 || exit 1
auto=0
_dev_ok /dev/ttyUSB7
""")

    def test_ec200a_automatic_messaging_port(self):
        # Keep the actual USB selector, UCI migration loop and port-role checks.
        script = (RES / 'ensureports.sh').read_text()
        script = script[script.index('_path=$(uci', script.index('\n_path=$(uci')):]
        script = script.replace('/sys/', str(self.root) + '/sys/').replace('-c "', '-e "')
        for n in (8, 9, 17):
            (self.root / f'ttyUSB{n}').touch()
        setup = """
uci() {
    case "$2:$3" in
        get:*.active_modem) echo 1-1 ;;
        get:*.auto_port) echo "$auto" ;;
        get:*.at_port) echo ttyUSB8 ;;
        get:*.shared_at_port) echo "$shared" ;;
        get:*.sms.*) echo "$current" ;;
        set:*) echo "$3" ;;
    esac
}
dial_port_for_path() { echo "$dial"; }
mm_owns_path() { [ "$mm" = yes ]; }
sms_send_port() { :; }
pick_sms_port() { echo ttyUSB9; }
auto=1 current=ttyUSB9
"""
        data = self.shell(setup + script)
        for option in ('readport', 'sendport', 'ussdport', 'atport'):
            self.assertIn(f'5gmodem.sms.{option}=ttyUSB8', data)
        for extra in ('auto=0', 'current=ttyUSB17', 'mm=yes', 'dial=ttyUSB8', 'shared=0', 'PORT=ttyUSB9'):
            self.assertNotIn('=ttyUSB8', self.shell(setup + extra + '\n' + script), extra)

    def test_other_layouts(self):
        self.attach('1-3', '0901', ['02', '0a'] + ['ff'] * 7, 25)
        self.attach('1-4', '0900', ['e0', '0a'] + ['ff'] * 5, 35)
        for path, first, last, expected in [('1-2', 15, 18, '17 18'), ('1-3', 25, 31, '25 30'),
                                             ('1-4', 35, 39, '37 38')]:
            ports = ' '.join('/dev/ttyUSB' + str(i) for i in range(first, last+1))
            self.assertEqual(self.shell(f'profile_at_candidates {path} {ports}').replace('/dev/ttyUSB', ''), expected)
        self.assertEqual(self.hint(28), 'ID_MM_PORT_IGNORE=1')
        self.assertEqual(self.hint(15), "ID_MM_PORT_TYPE_QCDM=1")
        self.assertEqual(self.hint(16), 'ID_MM_PORT_TYPE_GPS=1')

    def test_changed_layout_and_unknown_id_keep_previous_order(self):
        ports = '/dev/ttyUSB7 /dev/ttyUSB9 /dev/ttyUSB8'
        for file, value in [('1-1:1.0/bInterfaceClass', 'ff'), ('idProduct', 'ffff')]:
            attr = self.usb / '1-1' / file
            saved = attr.read_text()
            attr.write_text(value + '\n')
            self.assertEqual(self.shell('profile_at_candidates 1-1 ' + ports), ports)
            self.assertEqual(self.hint(8), '')
            attr.write_text(saved)

    def test_binary_and_oversize_model(self):
        for data in (b'junk\x00OK', b'\x80\xff', b'x' * 23000):
            (self.root / 'reply').write_bytes(data)
            self.assertEqual(self.shell('at_text_file reply && echo accepted || echo invalid'), 'invalid')
            text = data.decode(errors='replace')
            self.assertFalse(model_alias(text))
            self.assertEqual(reported_model({'details': {'reported_model': text}, 'name': 'EC200A'}), 'EC200A')
        (self.root / 'reply').write_bytes(b'AT+CGMM\r\nEC200A\r\nOK\r\n')
        self.shell('at_text_file reply')

    def test_openwrt_probe_rejects_binary_and_accepts_quoted_names(self):
        tool = self.root / 'sms_tool'
        tool.write_text('#!/bin/sh\ncat reply\n')
        tool.chmod(0o755)
        script = (RES / 'atprobe.sh').read_text().replace('/usr/share/5gmodem', str(self.root))
        script = script.replace('/tmp/5gmodem', str(self.root))
        for reply, valid in [(b'AT+CGMM\r\n+CGMM: "EC200A"\r\nOK\r\n', True),
                             (b'EC200A\n', True), (b'EC200A\x00\n', False),
                             (b'EC200A\n\xff', False), (b'ERROR\n', False), (b'', False)]:
            (self.root / 'reply').write_bytes(reply)
            proc = subprocess.run(['busybox', 'ash', '-c', script, 'probe', '/dev/null', 'model'],
                                  cwd=self.root, timeout=5, env=dict(os.environ, PATH=f'{self.root}:/usr/bin:/bin'))
            self.assertEqual(proc.returncode == 0, valid, reply)

    def test_ec200a_telemetry_survives_invalid_identity(self):
        def query(command):
            if command.upper() == 'AT+QNWINFO':
                return '+QNWINFO: "FDD LTE","00101","LTE BAND 3",1300'
            if command.upper() == 'AT+QENG="SERVINGCELL"':
                return ('+QENG: "servingcell","NOCONN","LTE","FDD",001,01,0000001,12,'
                        '1300,3,5,5,0001,-95,-10,-70,15')
            if command.upper() == 'ATI':
                return 'Quectel\nEC200A\nRevision: BAD\x00' + 'x' * 23000
            return None

        row = run_profile('usb/2c7c6005', query)
        self.assertNotIn('firmware', row)
        self.assertIn('B3', row['mode'])
        self.assertEqual([row[k] for k in ('rsrp', 'rsrq', 'rssi', 'sinr')], ['-95', '-10', '-70', '15'])

    def test_linux_serial_identity(self):
        with patch.object(serial_at.termios, 'tcflush'), patch.object(serial_at.os, 'write', return_value=8), \
                patch.object(serial_at, 'select', return_value=([1], [1], [])), \
                patch.object(serial_at.os, 'read', side_effect=[b'EC200A\x00\r\nOK\r\n', b'EC200A\r\nOK\r\n']):
            with self.assertRaises(serial_at.NetworkError):
                serial_at.exchange(1, 'AT+CGMM', 1)
            self.assertEqual(serial_at.exchange(1, 'AT+CGMM', 1), 'EC200A')

    def rescan(self, extra='', reason='blocked'):
        probe = self.root / 'atprobe.sh'
        probe.write_text('#!/bin/sh\necho "probe $*" >> events\n[ "$1" = /dev/ttyUSB8 ]\n')
        probe.chmod(0o755)
        return self.shell('''
_POLL_AM=1-1 _SN_DEVICE_GEN=7 _MKEY=1_1_ _hl_sec=m_1_1
_own_ttys="/dev/ttyUSB7 /dev/ttyUSB8 /dev/ttyUSB9 /dev/ttyUSB17"
PORTOK=portok
uci() {
    case "$2:$3" in
        get:*.auto_port) echo "${auto:-1}" ;;
        get:*.no_at) echo "${disabled:-0}" ;;
        get:*.path) echo 1-1 ;;
        get:*.network) echo wwan ;;
        get:*.proto) echo "${setting_proto:-dhcp}" ;;
        get:*.active_modem) echo "${setting_active:-1-1}" ;;
        get:*.at_port) echo /dev/ttyUSB7 ;;
        set:*) echo "$3" >> events ;;
    esac
}
uptime_s() { echo "${setting_now:-100}"; }
modem_generation() { echo "${setting_gen:-7}"; }
mm_owns_path() { [ "$mm" = yes ]; }
tty_usbpath() { echo 1-1; }
dial_port_for_path() { echo /dev/ttyUSB9; }
tty_poll_unsafe() { return 1; }
at_dialer_busy() { return 1; }
at_long_busy() { return 1; }
at_lock() { [ "$busy" != yes ]; }
at_unlock() { :; }
logger() { :; }
flock() { :; }
: > events
''' + extra + f'\nrescan_at /dev/ttyUSB7 {reason}\ncat events')

    def test_replace_stale_port_without_changing_other_modem(self):
        self.assertEqual(self.rescan('setting_active=1-2').splitlines(),
                         ['probe /dev/ttyUSB8 model', '5gmodem.m_1_1.at_port=/dev/ttyUSB8'])

    def test_silent_port_requires_repeated_failure(self):
        self.assertFalse(self.rescan(reason='silent'))
        self.assertFalse(self.rescan('setting_now=103', 'silent'))
        self.assertIn('device=/dev/ttyUSB8', self.rescan('setting_now=118', 'silent'))

    def test_protected_modes(self):
        for setting in ('auto=0', 'disabled=1', 'setting_proto=modemmanager', 'setting_proto=atc', 'setting_gen=8', 'mm=yes', 'busy=yes'):
            self.assertFalse(self.rescan(setting), setting)

    def test_new_mm_port_invalidates_old_sample(self):
        probes = ProfileProbes()
        self.addCleanup(probes.close)
        item = dict(id='mm:test', details=dict(profile='usb/2c7c6005'), capabilities=['at'],
                    transport='mm', state='connected', primary_port='ttyUSB8', ports=['ttyUSB8'])
        with patch.object(probes.cell_executor, 'submit') as submit:
            submit.return_value.done.return_value = True
            submit.return_value.result.return_value = None
            probes.fill_profile(item, None)
            probes.fill_profile(item, None)
            self.assertEqual(submit.call_count, 1)
            item.update(primary_port='ttyUSB15', ports=['ttyUSB15'])
            probes.fill_profile(item, None)
            self.assertEqual(submit.call_count, 2)
